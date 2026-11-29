### WM-811K Profiling — 2026-08-17

**질문:** WM-811K 원본(`.pkl`, 811,457 rows)을 pandas로 로딩하고 집계 Profiling까지 하는 데 시간/메모리가 얼마나 드는가? Historical Loader(ClickHouse 적재)를 설계하기 전에, 최소한 "읽고 집계하는 것"의 비용을 먼저 안다.

**환경:**
- MacBook (Apple Silicon, arm64), macOS 26.5
- Python 3.9.6, pandas 2.3.3, numpy
- 원본 파일: `data/raw/MIR-WM811K/Python/WM811K.pkl`, 2023.0 MB, 로컬 디스크(OS 파일 캐시 영향 있음 — 아래 해석 참고)

**방법:** `python3 ingestion/profile_wm811k.py` 실행. `time.perf_counter()`로 로딩/집계 구간 분리 측정, `resource.getrusage(RUSAGE_SELF).ru_maxrss`로 Peak Memory(RSS) 측정. 동일 스크립트를 2회 연속 실행해서 재현성 확인(두 실행 모두 산출물 수치 동일).

**결과:**

| 지표 | 값 |
|---|---|
| pkl 로딩 시간 | 5.27s |
| Profiling(집계) 시간 | 0.42s |
| 총 처리 시간 | 5.69s |
| 처리량 | 142,573 rows/sec |
| Peak Memory (RSS) | 3,323 MB |
| Batch Size | 전체 파일 1회 로딩 (Batch 처리 아님) |
| Retry / Error Count | 0 / 0 |

**해석:** pandas `read_pickle`이 전체 시간의 93%(5.27s/5.69s)를 차지 — 집계 자체(`value_counts`류 대신 `.map()` + `groupby`로 구현, 이전 초안에서 unhashable numpy 배열 때문에 `value_counts()`가 멈췄던 문제를 회피한 결과)는 0.42s로 빠르다. Peak Memory 3.3GB는 원본 파일(2GB) 대비 약 1.65배 — pandas가 pickle을 역직렬화하며 Python 객체(각 Wafer의 numpy 배열)로 펼치는 오버헤드로 해석된다. 이 측정은 OS 파일 캐시가 이미 데워진 상태(직전에 같은 파일을 여러 번 읽은 뒤)에서 이뤄졌으므로, 완전히 Cold한 최초 실행(Clone 직후)은 Disk I/O가 추가되어 더 걸릴 수 있다 — Cold 상태 측정은 하지 않았다.

**Follow-up:** Historical Loader가 ClickHouse에 실제로 쓰는 단계까지 포함하면 이 숫자는 하한선일 뿐이다 — INSERT 방식(단건 vs. 배치 vs. Native Protocol)에 따라 전체 소요 시간이 크게 달라질 것으로 예상되며, 그건 Historical Loader 구현 시 별도 Benchmark로 남긴다. Peak Memory 3.3GB는 이 파일을 그대로 한 번에 메모리에 올리는 전략이 계속 통할지(더 큰 데이터셋을 다룰 때) 재검토할 지점으로 남겨둔다.
