"""WM-811K Profiling — 재현 가능한 분석 산출물 생성.

data/raw/MIR-WM811K/Python/WM811K.pkl 을 읽어 analysis/ 아래에
Profiling Report(Markdown)와 Profiling Summary(CSV)를 생성한다.

Raw Data 자체를 만들거나 저장하지 않는다 — 오직 집계된 분석 결과만 출력한다
(docs/CLAUDE.md의 Data Management Policy 참고).

실행:
    python3 ingestion/profile_wm811k.py
"""
import platform
import resource
import time
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_PKL = REPO_ROOT / "data" / "raw" / "MIR-WM811K" / "Python" / "WM811K.pkl"
ANALYSIS_DIR = REPO_ROOT / "analysis"

FAILURE_TYPES_ORDER = [
    "none", "Edge-Ring", "Edge-Loc", "Center", "Loc",
    "Scratch", "Random", "Donut", "Near-full",
]


def is_unlabeled(value) -> bool:
    """WM-811K 실측 결과: 무라벨 행은 NaN이 아니라 numpy.ndarray([0,0]) Sentinel 값이다.
    (docs/domain-model.md '중요 발견' 참고 — 문헌만으로는 알 수 없었던 실제 데이터 함정)"""
    return not isinstance(value, str)


def main():
    if not RAW_PKL.exists():
        raise FileNotFoundError(
            f"{RAW_PKL} 이 없습니다. data/README.md의 다운로드 방법을 먼저 실행하세요."
        )

    ANALYSIS_DIR.mkdir(exist_ok=True)

    t0 = time.perf_counter()
    df = pd.read_pickle(RAW_PKL)
    load_seconds = time.perf_counter() - t0

    t1 = time.perf_counter()

    total_rows = len(df)
    failure_series = df["failureType"].map(lambda v: "UNLABELED" if is_unlabeled(v) else v)
    traintest_series = df["trainTestLabel"].map(lambda v: "UNLABELED" if is_unlabeled(v) else v)

    # --- dataset_summary.csv ---
    unique_lots = df["lotName"].nunique()
    wafers_per_lot = df.groupby("lotName", sort=False).size()
    dataset_summary = pd.DataFrame([{
        "total_wafers": total_rows,
        "unique_lots": unique_lots,
        "labeled_wafers": int((failure_series != "UNLABELED").sum()),
        "unlabeled_wafers": int((failure_series == "UNLABELED").sum()),
        "die_size_min": int(df["dieSize"].min()),
        "die_size_max": int(df["dieSize"].max()),
        "die_size_median": float(df["dieSize"].median()),
        "wafer_index_min": int(df["waferIndex"].min()),
        "wafer_index_max": int(df["waferIndex"].max()),
        "wafers_per_lot_mean": round(float(wafers_per_lot.mean()), 2),
        "wafers_per_lot_median": float(wafers_per_lot.median()),
        "source_file": str(RAW_PKL.relative_to(REPO_ROOT)),
        "source_file_size_bytes": RAW_PKL.stat().st_size,
        "profiled_at_utc": pd.Timestamp.utcnow().isoformat(),
    }])
    dataset_summary.to_csv(ANALYSIS_DIR / "dataset_summary.csv", index=False)

    # --- failure_distribution.csv ---
    failure_counts = failure_series.value_counts()
    rows = []
    for label in FAILURE_TYPES_ORDER + ["UNLABELED"]:
        count = int(failure_counts.get(label, 0))
        rows.append({
            "failure_pattern": label,
            "count": count,
            "pct_of_total": round(100 * count / total_rows, 4),
            "pct_of_labeled": round(100 * count / (total_rows - int(failure_counts.get("UNLABELED", 0))), 4) if label != "UNLABELED" else None,
        })
    failure_distribution = pd.DataFrame(rows)
    failure_distribution.to_csv(ANALYSIS_DIR / "failure_distribution.csv", index=False)

    # --- label_statistics.csv ---
    tt_counts = traintest_series.value_counts()
    label_statistics = pd.DataFrame([
        {"split": "Training", "count": int(tt_counts.get("Training", 0))},
        {"split": "Test", "count": int(tt_counts.get("Test", 0))},
        {"split": "UNLABELED", "count": int(tt_counts.get("UNLABELED", 0))},
    ])
    label_statistics["pct_of_total"] = (100 * label_statistics["count"] / total_rows).round(4)
    label_statistics.to_csv(ANALYSIS_DIR / "label_statistics.csv", index=False)

    profiling_seconds = time.perf_counter() - t1
    total_seconds = time.perf_counter() - t0
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)  # bytes -> MB on macOS

    # --- profiling_report.md ---
    report = f"""# WM-811K Profiling Report

자동 생성됨 — `python3 ingestion/profile_wm811k.py`. Raw Data는 포함하지 않음(집계 결과만).

## 실행 환경

- Python: {platform.python_version()}, pandas: {pd.__version__}
- Platform: {platform.platform()}
- 원본 파일: `{RAW_PKL.relative_to(REPO_ROOT)}` ({RAW_PKL.stat().st_size / 1e6:.1f} MB)

## 요약

- 총 Wafer 수: {total_rows:,}
- 고유 Lot 수: {unique_lots:,}
- 라벨 있음: {int((failure_series != "UNLABELED").sum()):,} ({100 * (failure_series != "UNLABELED").sum() / total_rows:.2f}%)
- 라벨 없음: {int((failure_series == "UNLABELED").sum()):,} ({100 * (failure_series == "UNLABELED").sum() / total_rows:.2f}%)

## Failure Pattern 분포

상세: `analysis/failure_distribution.csv`

{failure_distribution.to_markdown(index=False)}

## Train/Test Split

상세: `analysis/label_statistics.csv`

{label_statistics.to_markdown(index=False)}

## Benchmark (docs/CLAUDE.md Benchmark Policy)

| 지표 | 값 |
|---|---|
| pkl 로딩 시간 | {load_seconds:.2f}s |
| Profiling(집계) 시간 | {profiling_seconds:.2f}s |
| 총 처리 시간 | {total_seconds:.2f}s |
| 처리량 | {total_rows / total_seconds:,.0f} rows/sec |
| Peak Memory (RSS) | {peak_rss_mb:.0f} MB |
| Batch Size | 전체 파일 1회 로딩 (Batch 처리 아님) |
| Retry / Error Count | 0 / 0 (단순 읽기 전용 Profiling — 재시도 로직 없음, Historical Loader 구현 시 해당 지표 추가 예정) |

## 산출물

- `analysis/dataset_summary.csv`
- `analysis/failure_distribution.csv`
- `analysis/label_statistics.csv`

(공개 샘플 데이터는 이 스크립트가 아니라 `ingestion/generate_synthetic_sample.py`가 생성한다 — Raw Data를 그대로 노출하지 않기 위해 의도적으로 분리했다.)
"""
    (ANALYSIS_DIR / "profiling_report.md").write_text(report)

    print(report)


if __name__ == "__main__":
    main()
