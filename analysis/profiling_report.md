# WM-811K Profiling Report

자동 생성됨 — `python3 ingestion/profile_wm811k.py`. Raw Data는 포함하지 않음(집계 결과만).

## 실행 환경

- Python: 3.9.6, pandas: 2.3.3
- Platform: macOS-26.5-arm64-arm-64bit
- 원본 파일: `data/raw/MIR-WM811K/Python/WM811K.pkl` (2023.0 MB)

## 요약

- 총 Wafer 수: 811,457
- 고유 Lot 수: 46,293
- 라벨 있음: 172,950 (21.31%)
- 라벨 없음: 638,507 (78.69%)

## Failure Pattern 분포

상세: `analysis/failure_distribution.csv`

| failure_pattern   |   count |   pct_of_total |   pct_of_labeled |
|:------------------|--------:|---------------:|-----------------:|
| none              |  147431 |        18.1687 |          85.2449 |
| Edge-Ring         |    9680 |         1.1929 |           5.597  |
| Edge-Loc          |    5189 |         0.6395 |           3.0003 |
| Center            |    4294 |         0.5292 |           2.4828 |
| Loc               |    3593 |         0.4428 |           2.0775 |
| Scratch           |    1193 |         0.147  |           0.6898 |
| Random            |     866 |         0.1067 |           0.5007 |
| Donut             |     555 |         0.0684 |           0.3209 |
| Near-full         |     149 |         0.0184 |           0.0862 |
| UNLABELED         |  638507 |        78.6865 |         nan      |

## Train/Test Split

상세: `analysis/label_statistics.csv`

| split     |   count |   pct_of_total |
|:----------|--------:|---------------:|
| Training  |   54355 |         6.6984 |
| Test      |  118595 |        14.6151 |
| UNLABELED |  638507 |        78.6865 |

## Benchmark (docs/CLAUDE.md Benchmark Policy)

| 지표 | 값 |
|---|---|
| pkl 로딩 시간 | 5.53s |
| Profiling(집계) 시간 | 0.43s |
| 총 처리 시간 | 5.96s |
| 처리량 | 136,263 rows/sec |
| Peak Memory (RSS) | 2716 MB |
| Batch Size | 전체 파일 1회 로딩 (Batch 처리 아님) |
| Retry / Error Count | 0 / 0 (단순 읽기 전용 Profiling — 재시도 로직 없음, Historical Loader 구현 시 해당 지표 추가 예정) |

## 산출물

- `analysis/dataset_summary.csv`
- `analysis/failure_distribution.csv`
- `analysis/label_statistics.csv`

(공개 샘플 데이터는 이 스크립트가 아니라 `ingestion/generate_synthetic_sample.py`가 생성한다 — Raw Data를 그대로 노출하지 않기 위해 의도적으로 분리했다.)
