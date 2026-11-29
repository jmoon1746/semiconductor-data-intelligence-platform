"""Phase 2 첫 Analytics — Wafer/Lot Yield와 Defect Pattern 분포 (WM-811K, ClickHouse wafer_map).

- Yield 정의(docs/domain-model.md): Pass Die / 전체 Die. die_grid 1=Pass, 2=Fail, 0=No-die.
- 모든 쿼리는 읽기 전용 세션(`readonly=1`)으로 실행한다 — 데이터를 바꾸지 않는다.
- SQL은 analytics/queries/*.sql에 분리해 두었다(Phase 4 Materialized View 설계에서 재사용).
- 독립 검증: 결정적으로 고른 웨이퍼 표본의 die_grid를 Python(numpy)으로 다시 세어 SQL 집계와 대조한다.

실행:
    python3 analytics/yield_analysis.py            # analysis/yield_* 산출물 생성
    python3 -m unittest discover -s analytics -p "test_*.py"   # DB 없이 순수 함수 테스트
"""
import csv
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
QUERIES_DIR = Path(__file__).resolve().parent / "queries"
ANALYSIS_DIR = REPO_ROOT / "analysis"

BASELINE_PATTERN = "none"          # 결함 Pattern이 없다고 라벨된 웨이퍼 = 초과 손실의 기준선
UNLABELED = "(unlabeled)"
VALIDATION_SAMPLE_SIZE = 2000


# --------------------------------------------------------------------------
# 순수 함수 (DB 불필요, test_yield_analysis.py에서 검증)
# --------------------------------------------------------------------------

def count_dies(die_grid) -> Tuple[int, int]:
    """die_grid(2차원)의 (Pass, Fail) Die 수. 0(No-die)은 세지 않는다."""
    passed = failed = 0
    for row in die_grid:
        for v in row:
            if v == 1:
                passed += 1
            elif v == 2:
                failed += 1
    return passed, failed


@dataclass(frozen=True)
class PatternLoss:
    pattern: str
    wafers: int
    dies: int
    fail_dies: int
    fail_rate: float
    excess_fail_dies: float        # 기준선 Fail률을 넘는 손실 Die (음수면 기준선보다 좋음)
    share_of_excess: Optional[float]
    cumulative_share: Optional[float]


def compute_excess_loss_pareto(rows: Sequence[Dict]) -> Tuple[float, List[PatternLoss]]:
    """Pattern별 (wafers, pass_dies, fail_dies)로 '기준선 대비 초과 손실 Die' Pareto를 만든다.

    기준선 Fail률 = 'none' 웨이퍼 전체의 fail_dies / dies.
    excess_fail_dies(P) = fail_dies(P) - 기준선 Fail률 × dies(P).
    무라벨과 'none' 자신은 Pareto 대상에서 제외한다. share는 양(+)의 초과 손실 합계 대비 비율.
    이 값은 연관(association)이지 원인 귀속이 아니다 — 라벨은 웨이퍼 단위 분류일 뿐이다.
    """
    by_pattern = {r["pattern"]: r for r in rows}
    if BASELINE_PATTERN not in by_pattern:
        raise ValueError("baseline pattern 'none' is missing")
    base = by_pattern[BASELINE_PATTERN]
    base_dies = base["pass_dies"] + base["fail_dies"]
    if base_dies <= 0:
        raise ValueError("baseline has no dies")
    baseline_fail_rate = base["fail_dies"] / base_dies

    losses = []
    for r in rows:
        if r["pattern"] in (BASELINE_PATTERN, UNLABELED):
            continue
        dies = r["pass_dies"] + r["fail_dies"]
        if dies <= 0:
            continue
        losses.append((r["pattern"], r["wafers"], dies, r["fail_dies"], r["fail_dies"] / dies,
                       r["fail_dies"] - baseline_fail_rate * dies))
    losses.sort(key=lambda x: (-x[5], x[0]))
    positive_total = sum(x[5] for x in losses if x[5] > 0)
    out, cumulative = [], 0.0
    for pattern, wafers, dies, fail, rate, excess in losses:
        share = excess / positive_total if positive_total > 0 and excess > 0 else None
        if share is not None:
            cumulative += share
        out.append(PatternLoss(pattern, wafers, dies, fail, rate, excess, share,
                               cumulative if share is not None else None))
    return baseline_fail_rate, out


@dataclass(frozen=True)
class StratifiedLoss:
    pattern: str
    wafers: int
    dies: int
    fail_dies: int
    excess_fail_dies: float
    share_of_excess: Optional[float]
    cumulative_share: Optional[float]
    unmatched_dies: int            # 기준선('none')이 없는 Die 수 구간에 속해 비교하지 못한 Die


def compute_stratified_excess(rows: Sequence[Dict]) -> Tuple[Dict[str, float], List[StratifiedLoss]]:
    """Die 수 구간(size_band)별 'none' Fail률을 기준선으로 쓰는 초과 손실 Pareto.

    excess(P) = Σ_band [ fail_dies(P, band) − base_rate(band) × dies(P, band) ].
    'none'이 없는 구간의 Die는 비교하지 않고 unmatched_dies로 따로 센다(추정으로 채우지 않는다).
    """
    base_rates: Dict[str, float] = {}
    for r in rows:
        if r["pattern"] == BASELINE_PATTERN:
            dies = r["pass_dies"] + r["fail_dies"]
            if dies > 0:
                base_rates[r["size_band"]] = r["fail_dies"] / dies
    if not base_rates:
        raise ValueError("baseline pattern 'none' is missing")

    agg: Dict[str, Dict[str, float]] = {}
    for r in rows:
        if r["pattern"] in (BASELINE_PATTERN, UNLABELED):
            continue
        a = agg.setdefault(r["pattern"], {"wafers": 0, "dies": 0, "fail": 0, "excess": 0.0, "unmatched": 0})
        dies = r["pass_dies"] + r["fail_dies"]
        a["wafers"] += r["wafers"]
        a["dies"] += dies
        a["fail"] += r["fail_dies"]
        if r["size_band"] in base_rates:
            a["excess"] += r["fail_dies"] - base_rates[r["size_band"]] * dies
        else:
            a["unmatched"] += dies

    ordered = sorted(agg.items(), key=lambda kv: (-kv[1]["excess"], kv[0]))
    positive_total = sum(a["excess"] for _, a in ordered if a["excess"] > 0)
    out, cumulative = [], 0.0
    for pattern, a in ordered:
        share = a["excess"] / positive_total if positive_total > 0 and a["excess"] > 0 else None
        if share is not None:
            cumulative += share
        out.append(StratifiedLoss(pattern, int(a["wafers"]), int(a["dies"]), int(a["fail"]), a["excess"],
                                  share, cumulative if share is not None else None, int(a["unmatched"])))
    return base_rates, out


def pct(x: Optional[float], digits: int = 1) -> str:
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{digits}f}%"


# --------------------------------------------------------------------------
# DB 접근 (읽기 전용)
# --------------------------------------------------------------------------

def load_env() -> Dict[str, str]:
    env = {}
    for line in (REPO_ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def get_readonly_client():
    import clickhouse_connect
    env = load_env()
    return clickhouse_connect.get_client(
        host="localhost",
        port=int(env.get("CLICKHOUSE_HTTP_PORT", 8123)),
        username=env["CLICKHOUSE_USER"],
        password=env["CLICKHOUSE_PASSWORD"],
        database=env["CLICKHOUSE_DB"],
        settings={"readonly": 1},
    )


def run_sql_file(client, name: str) -> Tuple[List[Dict], float]:
    sql = (QUERIES_DIR / name).read_text()
    t0 = time.perf_counter()
    result = client.query(sql)
    seconds = time.perf_counter() - t0
    rows = [dict(zip(result.column_names, r)) for r in result.result_rows]
    return rows, seconds


def validate_sample(client, n: int = VALIDATION_SAMPLE_SIZE) -> Dict:
    """해시 순서로 고른 n장의 die_grid를 Python으로 다시 세어 SQL 집계와 비교한다."""
    result = client.query(
        "SELECT lot_code, wafer_index, die_count, die_grid, "
        "countEqual(arrayFlatten(die_grid), 1) AS p, countEqual(arrayFlatten(die_grid), 2) AS f "
        "FROM wafer_map ORDER BY cityHash64(lot_code, wafer_index) LIMIT %(n)s",
        parameters={"n": n},
    )
    mismatches = []
    for lot, idx, die_count, grid, p_sql, f_sql in result.result_rows:
        p_py, f_py = count_dies(grid)
        if (p_py, f_py) != (p_sql, f_sql) or p_py + f_py != die_count:
            mismatches.append({"lot_code": lot, "wafer_index": idx})
    return {"sampled": len(result.result_rows), "mismatches": len(mismatches), "examples": mismatches[:5]}


# --------------------------------------------------------------------------
# 산출물
# --------------------------------------------------------------------------

def write_csv(path: Path, rows: List[Dict], fields: List[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r[k] for k in fields})


def render_report(summary: Dict, histogram: List[Dict], lots: Dict, bottom: List[Dict],
                  patterns: List[Dict], baseline: float, pareto: List[PatternLoss],
                  validation: Dict, timings: Dict[str, float],
                  band_rates: Dict[str, float], stratified: List[StratifiedLoss]) -> str:
    q = summary["wafer_yield_quantiles"]
    lq, lq5 = lots["lot_yield_quantiles"], lots["lot_yield_quantiles_5plus"]
    labeled = sum(p["wafers"] for p in patterns if p["pattern"] != UNLABELED)
    lines = [
        "# Wafer/Lot Yield 및 Defect Pattern 분석 (WM-811K)",
        "",
        "자동 생성 — `python3 analytics/yield_analysis.py` (ClickHouse `wafer_map`, 읽기 전용 세션). "
        "SQL: `analytics/queries/`.",
        "",
        "## 1. Yield 정의와 데이터 정합성",
        "",
        "- Yield = Pass Die / (Pass + Fail Die). `die_grid` 값 1=Pass, 2=Fail, 0=No-die(`docs/domain-model.md`).",
        f"- 웨이퍼 {summary['wafers']:,}장, Lot {summary['lots']:,}개.",
        f"- **분모 정합성:** Pass+Fail Die 수 = 원본 `dieSize` 인 웨이퍼 "
        f"{summary['wafers_die_count_consistent']:,} / {summary['wafers']:,}. Die가 0개인 웨이퍼 {summary['wafers_without_dies']:,}.",
        f"- Yield 0%(모든 Die가 Fail)인 웨이퍼 {summary['wafers_zero_yield']:,}장, Lot 전체가 0%인 Lot "
        f"{lots['lots_zero_yield']:,}개 — 원본 그대로이며 제외하지 않았다(§6).",
        f"- **독립 검증:** 해시 순서 표본 {validation['sampled']:,}장의 `die_grid`를 Python으로 다시 세어 SQL과 대조 — "
        f"불일치 {validation['mismatches']}건.",
        "",
        "## 2. Wafer Yield",
        "",
        f"| 지표 | 값 |",
        f"|---|---|",
        f"| Die 가중 Yield (전체 Pass Die / 전체 Die) | {pct(summary['die_weighted_yield'], 2)} |",
        f"| 웨이퍼 평균 Yield | {pct(summary['wafer_mean_yield'], 2)} |",
        f"| 분위수 p1 / p5 / p25 / p50 / p75 / p95 | {' / '.join(pct(x) for x in q)} |",
        "",
        "두 평균의 차이는 Die 수가 적은 웨이퍼일수록 Yield가 낮은 경향이 있기 때문이다"
        "(웨이퍼 평균은 웨이퍼마다 같은 가중치).",
        "",
        "| Yield 구간 | 웨이퍼 수 | 비율 |",
        "|---|---|---|",
    ]
    total = sum(h["wafers"] for h in histogram)
    for h in histogram:
        lo = h["bin_start"]
        hi = "100%" if lo >= 0.95 else f"{(lo + 0.05) * 100:.0f}%"
        lines.append(f"| {lo * 100:.0f}% ~ {hi} | {h['wafers']:,} | {pct(h['wafers'] / total)} |")
    lines += [
        "",
        "## 3. Lot Yield (Die 가중)",
        "",
        f"- Lot {lots['lots']:,}개, Lot당 웨이퍼 수 p5/p50/p95 = "
        f"{' / '.join(str(int(x)) for x in lots['wafers_per_lot_quantiles'])}. "
        f"웨이퍼 5장 이상 Lot {lots['lots_with_5plus_wafers']:,}개.",
        f"- 전체 Lot Yield 분위수 p1/p5/p25/p50/p75/p95 = {' / '.join(pct(x) for x in lq)}",
        f"- 5장 이상 Lot만: {' / '.join(pct(x) for x in lq5)}",
        f"- 라벨된 웨이퍼가 하나라도 있는 Lot: {lots['lots_with_any_label']:,}개",
        "",
        "**Yield 하위 20개 Lot (웨이퍼 5장 이상):**",
        "",
        "| Lot | 웨이퍼 | Lot Yield | 라벨된 웨이퍼 | 주된 Pattern |",
        "|---|---|---|---|---|",
    ]
    for b in bottom:
        lines.append(f"| {b['lot_code']} | {b['wafers']} | {pct(b['lot_yield'])} | {b['labeled_wafers']} | "
                     f"{b['dominant_pattern'] or '-'} |")
    lines += [
        "",
        "## 4. Defect Pattern 분포와 Pattern별 Yield",
        "",
        f"- 라벨된 웨이퍼 {labeled:,}장({pct(labeled / summary['wafers'])}), 무라벨 "
        f"{summary['wafers'] - labeled:,}장. Pattern 비율은 라벨된 웨이퍼 기준.",
        "",
        "| Pattern | 웨이퍼 | 라벨 중 비율 | 'none' 제외 결함 중 비율 | 웨이퍼 평균 Yield | 중앙값 |",
        "|---|---|---|---|---|---|",
    ]
    defect_total = sum(p["wafers"] for p in patterns if p["pattern"] not in (UNLABELED, BASELINE_PATTERN))
    for p in patterns:
        if p["pattern"] == UNLABELED:
            continue
        share_lab = p["wafers"] / labeled
        share_def = "-" if p["pattern"] == BASELINE_PATTERN else pct(p["wafers"] / defect_total)
        lines.append(f"| {p['pattern']} | {p['wafers']:,} | {pct(share_lab)} | {share_def} | "
                     f"{pct(p['wafer_mean_yield'])} | {pct(p['wafer_median_yield'])} |")
    unl = next(p for p in patterns if p["pattern"] == UNLABELED)
    lines += [
        f"| (무라벨) | {unl['wafers']:,} | - | - | {pct(unl['wafer_mean_yield'])} | {pct(unl['wafer_median_yield'])} |",
        "",
        "## 5. 수율 개선 우선순위 — 기준선 대비 초과 손실 Die Pareto",
        "",
        "- 초과 손실 Die = 해당 Pattern 웨이퍼의 Fail Die − 기준선 Fail률 × 해당 Pattern 웨이퍼의 전체 Die.",
        "  웨이퍼 수가 아니라 **잃은 Die 수**로 순위를 매겨, 어느 Pattern을 줄이면 Yield가 가장 많이 오르는지를 본다.",
        "- **기준선은 Die 수 구간별로 따로 잡는다(층화).** 'none' 웨이퍼의 Fail률이 Die 수에 따라 크게 다르고"
        "(아래 표), Pattern마다 Die 수 분포가 달라서, 전체 기준선 하나로 비교하면 Die 수가 큰 Pattern"
        "(Edge-Ring, Scratch 등)의 손실이 과소평가된다.",
        "",
        "| Die 수 구간 | 'none' Fail률(기준선) |",
        "|---|---|",
    ]
    band_label = {"1_lt500": "< 500", "2_500_1500": "500 ~ 1,499", "3_1500_3000": "1,500 ~ 2,999", "4_ge3000": "≥ 3,000"}
    for band in sorted(band_rates):
        lines.append(f"| {band_label.get(band, band)} | {pct(band_rates[band], 2)} |")
    lines += [
        "",
        "| 순위 | Pattern | 웨이퍼 | Fail률 | 초과 손실 Die(층화) | 비중 | 누적 | 참고: 전체 기준선 사용 시 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    global_by_pattern = {l.pattern: l for l in pareto}
    for i, s in enumerate(stratified, 1):
        g = global_by_pattern.get(s.pattern)
        g_txt = f"{g.excess_fail_dies:,.0f}" if g else "-"
        unmatched = f" (비교 못 한 Die {s.unmatched_dies:,})" if s.unmatched_dies else ""
        lines.append(f"| {i} | {s.pattern} | {s.wafers:,} | {pct(s.fail_dies / s.dies)} | "
                     f"{s.excess_fail_dies:,.0f}{unmatched} | {pct(s.share_of_excess)} | {pct(s.cumulative_share)} | {g_txt} |")
    lines += [
        "",
        f"전체 기준선(모든 'none' 웨이퍼의 Fail률 {pct(baseline, 2)})은 참고용으로만 남긴다 — 'none' 웨이퍼는 "
        "Die 수가 작은 구간에 몰려 있어 기준선이 높게 잡힌다.",
        "",
        "",
        "## 6. 해석상 주의",
        "",
        "- 라벨은 웨이퍼의 21% 남짓에만 있다. Pattern 분포·Pareto는 라벨된 웨이퍼에 대한 결과이고, 무라벨 웨이퍼의 Pattern 구성은 알 수 없다.",
        "- 'none'은 \"유의미한 결함 Pattern이 없음\"이지 \"모든 Die Pass\"가 아니다. 'none' 웨이퍼의 평균 Yield가 "
        "무라벨 웨이퍼보다 낮게 나오므로, 라벨링 대상 선정이 무작위가 아니었을 가능성이 있다(검증하지 않음). "
        "기준선을 'none'으로 둔 초과 손실은 이 선택 편향의 영향을 받는다.",
        "- Yield 0% 웨이퍼는 대부분 무라벨이고, 라벨된 것은 모두 Near-full이다. 측정 오류인지 실제 전수 불량인지는 "
        "데이터만으로 구분할 수 없어 제외하지 않았다. 하위 Lot 순위는 이 웨이퍼들이 차지한다.",
        "- Die 수 구간 경계(500/1,500/3,000)는 분포를 나누기 위한 단순 경계값이다. 구간을 더 잘게 나누거나 "
        "제품(Product) 단위로 층화하면 수치는 달라질 수 있다.",
        "- 초과 손실은 연관(association)이며 원인 귀속이 아니다. 장비·Recipe·공정 조건은 WM-811K에 없다"
        "(이 프로젝트의 Equipment/Recipe는 Synthetic, ADR-010) — 원인 분석은 Phase 5 범위다.",
        "",
        "## 7. 실행 시간 (Benchmark)",
        "",
        "| 쿼리 | 시간(초) |",
        "|---|---|",
    ]
    for name, s in timings.items():
        lines.append(f"| {name} | {s:.2f} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    client = get_readonly_client()
    timings = {}
    t_all = time.perf_counter()
    (summary,), timings["001_wafer_yield_summary"] = run_sql_file(client, "001_wafer_yield_summary.sql")
    histogram, timings["002_wafer_yield_histogram"] = run_sql_file(client, "002_wafer_yield_histogram.sql")
    (lots,), timings["003_lot_yield_distribution"] = run_sql_file(client, "003_lot_yield_distribution.sql")
    bottom, timings["004_lot_yield_bottom"] = run_sql_file(client, "004_lot_yield_bottom.sql")
    patterns, timings["005_yield_by_defect_pattern"] = run_sql_file(client, "005_yield_by_defect_pattern.sql")
    banded, timings["006_yield_by_pattern_and_size"] = run_sql_file(client, "006_yield_by_pattern_and_size.sql")
    t = time.perf_counter()
    validation = validate_sample(client)
    timings["validation_sample"] = time.perf_counter() - t
    timings["total"] = time.perf_counter() - t_all

    if summary["wafers_die_count_consistent"] != summary["wafers"] or validation["mismatches"]:
        raise SystemExit(f"yield denominator check failed: {json.dumps(validation)}")

    baseline, pareto = compute_excess_loss_pareto(patterns)
    band_rates, stratified = compute_stratified_excess(banded)

    ANALYSIS_DIR.mkdir(exist_ok=True)
    write_csv(ANALYSIS_DIR / "yield_wafer_histogram.csv", histogram, ["bin_start", "wafers"])
    write_csv(ANALYSIS_DIR / "yield_lot_bottom20.csv", bottom,
              ["lot_code", "wafers", "lot_yield", "labeled_wafers", "dominant_pattern"])
    write_csv(ANALYSIS_DIR / "yield_by_defect_pattern.csv", patterns,
              ["pattern", "wafers", "pass_dies", "fail_dies", "wafer_mean_yield", "wafer_median_yield"])
    write_csv(ANALYSIS_DIR / "yield_defect_excess_loss_pareto.csv",
              [l.__dict__ for l in pareto],
              ["pattern", "wafers", "dies", "fail_dies", "fail_rate", "excess_fail_dies",
               "share_of_excess", "cumulative_share"])
    write_csv(ANALYSIS_DIR / "yield_defect_excess_loss_pareto_stratified.csv",
              [s.__dict__ for s in stratified],
              ["pattern", "wafers", "dies", "fail_dies", "excess_fail_dies", "share_of_excess",
               "cumulative_share", "unmatched_dies"])
    report = render_report(summary, histogram, lots, bottom, patterns, baseline, pareto, validation, timings,
                           band_rates, stratified)
    (ANALYSIS_DIR / "yield_analysis_report.md").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
