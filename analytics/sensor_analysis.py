"""Phase 5 센서 분석 — 이상 징후 탐지(정답과 평가)와 센서 ↔ Yield 음성 대조군. 읽기 전용.

1) 탐지: analytics/queries/007_sensor_anomaly_hours.sql(sensor_hourly_stats MV만 읽음)의 시간별 점수에서
   연속된 이상 시간을 구간으로 묶는다. 탐지는 정답 파일을 보지 않는다.
2) 평가: 탐지가 끝난 뒤에만 analysis/sensor_scenarios/phase3_2025_01_ground_truth.json과 대조한다.
3) 음성 대조군(ADR-011 D-1): 주입 구간에 처리된 Lot과 같은 장비 다른 Lot의 실제 WM-811K Lot Yield를 비교한다.
   주입은 Yield를 바꾸지 않도록 설계됐으므로 차이가 없어야 한다 — 차이가 있으면 Label Leakage를 의심한다.

    python3 analytics/sensor_analysis.py     # analysis/phase5_* 산출물 생성
"""
import csv
import json
import random
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from yield_analysis import ANALYSIS_DIR, get_readonly_client, pct, run_sql_file  # noqa: E402

GROUND_TRUTH = ANALYSIS_DIR / "sensor_scenarios" / "phase3_2025_01_ground_truth.json"
Z_THRESHOLD = 5.0            # 평균 이동
SD_RATIO_THRESHOLD = 2.5     # 변동 증가
MIN_FLAGGED_HOURS = 3        # 구간으로 인정할 최소 이상 시간 수
MAX_GAP_HOURS = 2            # 이 이하의 끊김은 같은 구간(장비 유휴·Lot 경계로 빈 시간)
UTC = timezone.utc


# --------------------------------------------------------------------------
# 순수 함수 (test_sensor_analysis.py)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class AnomalyWindow:
    equipment_code: str
    sensor_name: str
    kind: str                  # 'mean_shift' | 'variance_increase'
    start: datetime
    end: datetime              # 마지막 이상 시간 + 1h
    flagged_hours: int
    peak_score: float          # mean_shift: max |z|, variance_increase: max sd_ratio
    direction: str             # 'up' | 'down' | 'n/a'


def flag_kind(z: Optional[float], sd_ratio: Optional[float]) -> Optional[str]:
    if z is not None and abs(z) >= Z_THRESHOLD:
        return "mean_shift"
    if sd_ratio is not None and sd_ratio >= SD_RATIO_THRESHOLD:
        return "variance_increase"
    return None


def group_windows(rows: Sequence[Dict]) -> List[AnomalyWindow]:
    """시간 순으로 정렬된 점수 행(equipment_code, sensor_name, hour, z_mean, sd_ratio)을 이상 구간으로 묶는다."""
    windows: List[AnomalyWindow] = []
    current: Optional[Dict] = None

    def close():
        if current and current["count"] >= MIN_FLAGGED_HOURS:
            windows.append(AnomalyWindow(current["eq"], current["sensor"], current["kind"], current["start"],
                                         current["last"] + timedelta(hours=1), current["count"],
                                         current["peak"], current["direction"]))

    for r in rows:
        kind = flag_kind(r.get("z_mean"), r.get("sd_ratio"))
        if kind is None:
            continue
        hour = r["hour"]
        score = abs(r["z_mean"]) if kind == "mean_shift" else r["sd_ratio"]
        direction = ("up" if r["z_mean"] > 0 else "down") if kind == "mean_shift" else "n/a"
        same = (current and current["eq"] == r["equipment_code"] and current["sensor"] == r["sensor_name"]
                and current["kind"] == kind and hour - current["last"] <= timedelta(hours=MAX_GAP_HOURS + 1))
        if same:
            current["last"] = hour
            current["count"] += 1
            current["peak"] = max(current["peak"], score)
        else:
            close()
            current = {"eq": r["equipment_code"], "sensor": r["sensor_name"], "kind": kind, "start": hour,
                       "last": hour, "count": 1, "peak": score, "direction": direction}
    close()
    return windows


def evaluate(windows: Sequence[AnomalyWindow], truth: Sequence[Dict]) -> Tuple[List[Dict], int]:
    """정답 시나리오별 탐지 여부·지연, 그리고 정답과 겹치지 않는 탐지 구간(오탐) 수."""
    results, matched = [], set()
    for t in truth:
        t_start, t_end = parse(t["start_time"]), parse(t["end_time"])
        hits = [i for i, w in enumerate(windows) if w.equipment_code == t["equipment_code"]
                and w.sensor_name == t["sensor_name"] and w.start < t_end and w.end > t_start]
        matched.update(hits)
        first = min((windows[i].start for i in hits), default=None)
        results.append({
            "scenario_id": t["scenario_id"], "anomaly_type": t["anomaly_type"],
            "detected": bool(hits), "detected_kinds": sorted({windows[i].kind for i in hits}),
            "delay_hours": round((first - t_start).total_seconds() / 3600, 1) if first else None,
            "windows": len(hits),
        })
    false_positives = len([i for i in range(len(windows)) if i not in matched])
    return results, false_positives


def bootstrap_mean_diff(a: Sequence[float], b: Sequence[float], n: int = 2000, seed: int = 7) -> Tuple[float, float, float]:
    """mean(a) − mean(b)와 부트스트랩 95% 구간. 결정적(seed 고정)."""
    rng = random.Random(seed)
    diff = sum(a) / len(a) - sum(b) / len(b)
    sims = []
    for _ in range(n):
        ra = [a[rng.randrange(len(a))] for _ in a]
        rb = [b[rng.randrange(len(b))] for _ in b]
        sims.append(sum(ra) / len(ra) - sum(rb) / len(rb))
    sims.sort()
    return diff, sims[int(0.025 * n)], sims[int(0.975 * n) - 1]


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def did_bootstrap(t_in: Sequence[float], t_out: Sequence[float], o_in: Sequence[float], o_out: Sequence[float],
                  n: int = 2000, seed: int = 7) -> Tuple[float, float, float]:
    """이중차분 (t_in − t_out) − (o_in − o_out)과 부트스트랩 95% 구간(네 그룹을 각각 재표본).

    대상 장비의 '주입 구간 vs 나머지' 차이에서, 같은 시간 구간에 주입이 없던 다른 장비들의 차이를 뺀다.
    Synthetic 시간축이 원본 lot_code 순서와 상관이 있어(2026-11-12 실측 r=0.32) 시간 구간마다 실제 Yield가
    달라지는 교란을 제거하기 위함이다.
    """
    rng = random.Random(seed)

    def resample(xs):
        return [xs[rng.randrange(len(xs))] for _ in xs]

    est = (mean(t_in) - mean(t_out)) - (mean(o_in) - mean(o_out))
    sims = sorted((mean(resample(t_in)) - mean(resample(t_out))) - (mean(resample(o_in)) - mean(resample(o_out)))
                  for _ in range(n))
    return est, sims[int(0.025 * n)], sims[int(0.975 * n) - 1]


def parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


# --------------------------------------------------------------------------
# 실행
# --------------------------------------------------------------------------

def detect(client) -> Tuple[List[AnomalyWindow], int, float]:
    rows, seconds = run_sql_file(client, "007_sensor_anomaly_hours.sql")
    for r in rows:
        if r["hour"].tzinfo is None:
            r["hour"] = r["hour"].replace(tzinfo=UTC)
    return group_windows(rows), len(rows), seconds


def negative_control(client, truth: Sequence[Dict]) -> List[Dict]:
    """1월 Lot을 (대상 장비 여부) × (주입 구간과 시간이 겹치는지)로 나눠 단순 비교와 이중차분을 함께 낸다."""
    out = []
    for t in truth:
        rows = client.query(
            """SELECT dictGet('equipment_dict', 'equipment_code', equipment_id) = %(eq)s AS target_eq,
                      start_time < parseDateTimeBestEffort(%(e)s)
                        AND addMinutes(start_time, 120) > parseDateTimeBestEffort(%(s)s) AS in_window,
                      lot_yield
               FROM (SELECT lot_code, any(equipment_id) AS equipment_id,
                            dictGet('lot_dict', 'start_time', tuple(lot_code)) AS start_time,
                            sum(pass_dies) / sum(pass_dies + fail_dies) AS lot_yield
                     FROM wafer_yield_enriched WHERE lot_date >= '2025-01-01' AND lot_date < '2025-02-01'
                     GROUP BY lot_code)""",
            parameters={"eq": t["equipment_code"], "s": t["start_time"], "e": t["end_time"]}).result_rows
        groups = {(True, True): [], (True, False): [], (False, True): [], (False, False): []}
        for target_eq, in_window, y in rows:
            groups[(bool(target_eq), bool(in_window))].append(y)
        t_in, t_out, o_in, o_out = (groups[(True, True)], groups[(True, False)],
                                    groups[(False, True)], groups[(False, False)])
        naive, n_lo, n_hi = bootstrap_mean_diff(t_in, t_out)
        did, d_lo, d_hi = did_bootstrap(t_in, t_out, o_in, o_out)
        out.append({"scenario_id": t["scenario_id"], "equipment_code": t["equipment_code"],
                    "target_in_window": len(t_in), "target_outside": len(t_out),
                    "others_in_window": len(o_in), "others_outside": len(o_out),
                    "naive_diff": naive, "naive_ci95_low": n_lo, "naive_ci95_high": n_hi,
                    "others_window_diff": mean(o_in) - mean(o_out),
                    "did": did, "did_ci95_low": d_lo, "did_ci95_high": d_hi,
                    "did_ci_contains_zero": d_lo <= 0 <= d_hi})
    return out


def write_report(windows, n_scored, seconds, eval_rows, false_positives, control) -> str:
    lines = [
        "# Phase 5 센서 분석 — 이상 징후 탐지 평가와 센서 ↔ Yield 음성 대조군",
        "",
        "자동 생성 — `python3 analytics/sensor_analysis.py`(읽기 전용). 탐지 SQL: `analytics/queries/007_sensor_anomaly_hours.sql`.",
        "",
        "## 1. 탐지 방법",
        "",
        f"- 입력: `sensor_hourly_stats` MV(Processing 상태)만. Raw 이벤트와 정답 파일은 탐지에 쓰지 않는다.",
        f"- (장비, 센서)별 시간 점수 {n_scored:,}개를 직전 168시간 기준으로 계산했다(쿼리 {seconds:.2f}초).",
        f"- 이상 시간: |z_mean| ≥ {Z_THRESHOLD:g}(평균 이동) 또는 sd_ratio ≥ {SD_RATIO_THRESHOLD:g}(변동 증가).",
        f"  {MIN_FLAGGED_HOURS}시간 이상 이어지면(끊김 ≤ {MAX_GAP_HOURS}시간 허용) 구간으로 본다. 임계값은 정답을 보기 전에 정했다.",
        "",
        "## 2. 정답 대비 평가",
        "",
        "| 시나리오 | 유형 | 탐지 | 탐지 종류 | 탐지 지연(시간) | 겹친 구간 |",
        "|---|---|---|---|---|---|",
    ]
    for e in eval_rows:
        lines.append(f"| {e['scenario_id']} | {e['anomaly_type']} | {'예' if e['detected'] else '**아니오**'} | "
                     f"{', '.join(e['detected_kinds']) or '-'} | {e['delay_hours'] if e['delay_hours'] is not None else '-'} | {e['windows']} |")
    detected = sum(e["detected"] for e in eval_rows)
    lines += [
        "",
        f"- 재현율(시나리오 기준): {detected}/{len(eval_rows)}. 정답과 겹치지 않는 탐지 구간(오탐): **{false_positives}개** "
        f"(탐지 구간 총 {len(windows)}개).",
        "",
        "| 장비 | 센서 | 종류 | 시작 | 끝 | 이상 시간 | 최대 점수 | 방향 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for w in windows:
        lines.append(f"| {w.equipment_code} | {w.sensor_name} | {w.kind} | {w.start:%m-%d %H:%M} | {w.end:%m-%d %H:%M} | "
                     f"{w.flagged_hours} | {w.peak_score:.1f} | {w.direction} |")
    lines += [
        "",
        "## 3. 센서 ↔ Yield 음성 대조군 (ADR-011 D-1)",
        "",
        "주입 구간과 시간이 겹친 Lot과 나머지 1월 Lot의 실제 WM-811K Lot Yield를 비교했다(Lot 단위 평균, 부트스트랩 2,000회, seed 고정).",
        "",
        "| 시나리오 | 대상 장비 구간 안/밖 Lot | 단순 차이(대상 장비) [95%] | 같은 구간 다른 장비 차이 | **이중차분** [95%] | 0 포함 |",
        "|---|---|---|---|---|---|",
    ]
    for c in control:
        lines.append(f"| {c['scenario_id']} | {c['target_in_window']} / {c['target_outside']} | "
                     f"{c['naive_diff'] * 100:+.2f}%p [{c['naive_ci95_low'] * 100:+.2f}, {c['naive_ci95_high'] * 100:+.2f}] | "
                     f"{c['others_window_diff'] * 100:+.2f}%p | "
                     f"**{c['did'] * 100:+.2f}%p** [{c['did_ci95_low'] * 100:+.2f}, {c['did_ci95_high'] * 100:+.2f}] | "
                     f"{'예' if c['did_ci_contains_zero'] else '**아니오**'} |")
    lines += [
        "",
        "- 처음에는 대상 장비만 비교(단순 차이)했는데 S1·S2에서 95% 구간이 0을 포함하지 않았다(+4~5%p).",
        "  같은 시간 구간의 **주입이 없던 다른 장비들**도 비슷한 차이를 보였다. 따라서 이는 주입 효과가 아니라 시간 교란이다.",
        "  원인은 Synthetic 시간축과 원본 lot_code 순서의 상관(r = 0.32)이며, 원본 Yield는 lot_code 구간마다 다르다.",
        "- 그래서 다른 장비의 같은 구간 차이를 빼는 **이중차분**을 기본 지표로 쓴다.",
        "- 해석: 센서 이상은 실제 Yield를 바꾸지 않도록 설계됐다(ADR-010·ADR-011 D-1). 이중차분의 95% 구간이 0을 포함하면 "
        "그 설계와 일치한다.",
        "- 따라서 이 데이터로는 \"센서 이상이 수율을 떨어뜨렸다\"는 주장을 할 수 없다. AI Insight도 그 연결을 근거 없이 만들면 안 된다.",
        "- 함의(Phase 4·5 Analytics 전반): Synthetic Lot 날짜 기준의 Yield Trend에는 lot_code 순서 효과가 섞여 있다. "
        "날짜별 Yield 변화를 공정 변화로 해석하면 안 된다.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    client = get_readonly_client()
    windows, n_scored, seconds = detect(client)
    truth = json.loads(GROUND_TRUTH.read_text())["scenarios"]           # 탐지가 끝난 뒤에만 읽는다
    eval_rows, false_positives = evaluate(windows, truth)
    control = negative_control(client, truth)

    with open(ANALYSIS_DIR / "phase5_sensor_anomaly_windows.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(AnomalyWindow.__dataclass_fields__))
        w.writeheader()
        for win in windows:
            w.writerow(asdict(win))
    with open(ANALYSIS_DIR / "phase5_sensor_yield_negative_control.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(control[0]))
        w.writeheader()
        w.writerows(control)
    report = write_report(windows, n_scored, seconds, eval_rows, false_positives, control)
    (ANALYSIS_DIR / "phase5_sensor_analysis_report.md").write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
