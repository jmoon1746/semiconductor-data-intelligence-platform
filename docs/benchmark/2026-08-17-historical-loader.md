### WM-811K Historical Loader — Full Load — 2026-08-17

**질문:** WM-811K 811,457건 전체를 ClickHouse `wafer_map`에 적재하는 데 걸리는 시간/처리량/메모리는 얼마인가? Idempotency(재실행 시 중복 없음)와 3단계 실패 처리(Validation/Transformation/Insert)가 설계(ADR-009)대로 실제로 동작하는가?

**환경:**
- MacBook (Apple Silicon, arm64), macOS 26.5, Docker Desktop
- ClickHouse 24.8 (Docker `dip-clickhouse`), `clickhouse-connect` Python Client (HTTP, port 8123)
- 원본: `data/raw/MIR-WM811K/Python/WM811K.pkl` (811,457 rows)
- Loader: `ingestion/historical_loader.py`, Batch Size 5,000

**방법:** `python3 ingestion/historical_loader.py --batch-size 5000` 를 **연속 2회** 실행 — 1회차는 빈 테이블에 전체 적재(Idempotency 미작동 구간 없음, 순수 Insert 성능), 2회차는 동일 명령을 그대로 재실행해서 Idempotency가 실제로 발동하는지 확인. 두 실행 모두 `time` 명령으로 Wall-clock을 교차 확인했고, 적재 후 ClickHouse에 직접 쿼리해서 Source 대비 정합성을 검증했다.

**결과:**

| 지표 | 1회차 (전체 신규 적재) | 2회차 (동일 명령 재실행) |
|---|---|---|
| Source 총 건수 | 811,457 | 811,457 |
| 신규 삽입 | 811,457 | **0** |
| 기존 중복(Skip) | 0 | **811,457** |
| Validation 실패 | 0 | 0 |
| Transformation 실패 | 0 | 0 |
| Insert 실패 | 0 | 0 |
| Batch Size / Batch 수 | 5,000 / 163 | 5,000 / 0 |
| 총 소요 시간 | 185.29s | 29.43s |
| 처리량 | 4,379 rows/sec | 27,576 rows/sec (Insert 없이 읽기+검증만) |
| Idempotency 키 조회 시간 | 0.00s (테이블 비어있음) | 0.36s (811,457개 키 조회) |
| Peak Memory (RSS) | 5,845 MB | 3,580 MB |
| CPU 사용 시간 | 173.52s (~94% of 1 core) | 29.37s (~100% of 1 core) |

**적재 후 실제 데이터 검증(ClickHouse 직접 쿼리, 1회차 기준):**

| 검증 항목 | Source(Profiling, `analysis/*.csv`) | ClickHouse 실측 | 일치 |
|---|---|---|---|
| 총 Row 수 | 811,457 | 811,457 | ✅ |
| 고유 (lot_code, wafer_index) 수 | — | 811,457 (Row 수와 동일 → 중복 없음) | ✅ |
| 고유 Lot 수 | 46,293 | 46,293 | ✅ |
| Label 있음 / Sentinel(무라벨) | 172,950 / 638,507 | 172,950 / 638,507 | ✅ |
| Failure Pattern 9종 분포 | none 147,431 / Edge-Ring 9,680 / Edge-Loc 5,189 / Center 4,294 / Loc 3,593 / Scratch 1,193 / Random 866 / Donut 555 / Near-full 149 | 위와 **정확히 동일** (SQL `GROUP BY` 결과) | ✅ |
| die_count(dieSize) 범위 | 3 ~ 48,099 | 3 ~ 48,099 | ✅ |
| wafer_index 범위 | 1 ~ 25 | 1 ~ 25 | ✅ |
| 빈 die_grid | — | 0건 | ✅ |

**해석:**
- 1회차(4,379 rows/sec)와 2회차(27,576 rows/sec, 하지만 Insert가 0건이므로 실제로는 "읽기+검증+existing-key 대조"만의 속도)를 비교하면, 순수 ClickHouse Insert 오버헤드가 전체 시간의 대부분(185s 중 상당 부분)을 차지한다는 뜻이다 — 163개 배치, 배치당 평균 약 1.1s의 Insert 소요로 추정된다.
- Idempotency 설계(ADR-009 §1)가 실측으로 검증됐다: 2회차 실행에서 811,457건 전부 Skip, 신규 Insert 0건, ClickHouse Row 수는 811,457로 변화 없음. `SELECT count()`가 즉시 정확한 값을 반환했다(ReplacingMergeTree의 비동기 Merge 문제 없이) — 설계 의도대로 동작.
- Peak Memory가 1회차(5.8GB)에서 2회차(3.6GB)보다 큰 이유는 1회차가 Insert용 Batch 객체를 계속 새로 만들고 ClickHouse 클라이언트가 전송 버퍼를 유지하기 때문으로 추정 — 811K Wafer의 가변 크기 `die_grid` 배열을 전량 다루는 것치고는 감당 가능한 수준(로컬 개발 Mac 기준)이지만, 이보다 훨씬 큰 데이터셋에서는 재검토가 필요하다(ADR-009의 "과설계 방지" 판단과 같은 맥락 — 지금 규모에서는 충분).
- Validation/Transformation 실패가 811,457건 전체에서 0건 — WM-811K는 실측 조사(`docs/domain-model.md`) 단계에서 이미 구조적 이상치가 없다는 걸 확인했으므로 예상된 결과다. Validation/Transformation 로직 자체는 소규모 테스트(`--limit 1000`)와 코드 리뷰로 정상 동작을 확인했다.

**Follow-up:** 이번 규모(81만 건, 로컬 Docker)에서는 신뢰성 있게 재실행 가능한 Ingestion이라는 목표를 실측으로 만족했다. Kafka Streaming Pipeline(다음 단계)은 이번과 다른 실패 모드(연속적 장애, 부분 배치 유실)를 다루므로 별도 Benchmark/설계가 필요하다.
