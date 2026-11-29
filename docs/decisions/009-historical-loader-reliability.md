# ADR-009: Historical Loader의 Idempotency / Recovery / Failure Handling 전략

- **Status:** Accepted — 설계대로 구현/실측 완료(811,457건 전체 적재, 재실행 Idempotency 실증, 실패 0건 — [`benchmark/2026-08-17-historical-loader.md`](../benchmark/2026-08-17-historical-loader.md)), 사용자 확인 완료
- **Date:** 2026-08-17
- **Deciders:** Project author (AI-assisted proposal, 구현·실측 결과 검토 후 승인)

## 배경

WM-811K 811,457건을 ClickHouse `wafer_map`에 적재하는 Historical Loader를 구현해야 한다. 이번 프로젝트에서 목표는 "1회 성공"이 아니라 **신뢰성 있게 재실행 가능한 Ingestion**이다 — 구현에 들어가기 전에 다음 세 가지를 먼저 설계한다: (1) 재실행해도 중복 적재되지 않는 Idempotency, (2) 적재 중 프로세스가 죽었을 때의 Restart/Recovery, (3) 실패 유형별 분류와 기록.

WM-811K는 [ADR-002](002-historical-data-load-not-recurring-batch.md)에 따라 반복 Batch Job이 아니라 1회성 Historical Seed Load다 — 이 전제가 아래 설계의 "과설계하지 않는" 판단 기준이다.

## 결정

### 1. Idempotency — 자연키 존재 여부 사전 확인

**중복 판단 기준(자연키):** `(lot_code, wafer_index)`. WM-811K 실측(`docs/domain-model.md`)에서 이 조합이 Wafer를 고유하게 식별함을 확인했다 — 같은 Lot 안에서 `waferIndex`는 중복되지 않는다.

**전략:** Loader 시작 시 ClickHouse에서 `SELECT DISTINCT lot_code, wafer_index FROM wafer_map`으로 이미 적재된 키 전체를 Python `set`으로 읽어들인다. 원본 pkl의 각 row를 처리하기 전에 이 set에 있는지 확인해서, 있으면 Skip(중복으로 카운트)하고 없으면 적재 대상에 포함한다. 배치가 성공적으로 삽입될 때마다 그 배치의 키를 in-memory set에도 추가해서, 같은 실행 내에서도 이중 삽입을 방지한다.

**ClickHouse에서 이 전략을 선택한 이유:** ClickHouse `MergeTree`는 PostgreSQL과 달리 Unique/Primary Key 제약을 강제하지 않는다. 대안인 `ReplacingMergeTree(version)`은 중복 제거가 **Background Merge 시점에 비동기로** 일어나기 때문에, 적재 직후 `SELECT count()`를 실행하면 Merge가 아직 안 끝나 중복이 그대로 보이거나, 매번 `FINAL`을 붙여야 하는데 이는 811K 규모에서도 비용이 크고 무엇보다 "적재가 끝났는데 검증 결과가 시점에 따라 달라진다"는, 이 프로젝트가 지켜온 검증 가능성 원칙과 맞지 않는다. 사전 확인 방식은 적재 직후 `SELECT count()`가 항상 정확하다 — 결과가 즉시, 결정적으로 확인 가능하다.

### 2. Restart / Recovery — 별도 Checkpoint 파일 없이, 존재 여부 확인 자체가 Checkpoint

**적재 중 프로세스가 종료되면:** 별도의 정리 작업 없이 **그냥 Loader를 다시 실행**한다. 위 Idempotency 메커니즘(ClickHouse에 이미 있는 키는 Skip)이 자동으로 "어디까지 됐는지"를 ClickHouse 테이블 자체로부터 판단하기 때문에, 처음부터 다시 돌려도 이미 적재된 811,457건 중 일부는 즉시 Skip되고 남은 부분만 새로 적재된다. 이는 배치 단위가 아니라 **행 단위**로 동작하므로, 배치 도중 일부만 반영된 채로 죽어도(예: Insert 도중 Connection 끊김) 다음 실행이 정확히 빠진 행만 채운다.

**Checkpoint/Resume 파일을 별도로 만들지 않는 이유(과설계 방지):** 81만 건 규모에서 시작 시점의 `SELECT DISTINCT` 조회는 실측 결과 수 초 이내로 끝난다(아래 실측 참고) — 별도 Checkpoint 파일(적재 진행률을 기록하는 State 파일)을 만들고 그 파일 자체의 정합성까지 관리하는 복잡도를 감수할 이유가 없다. ClickHouse 테이블 자체가 이미 신뢰 가능한 Single Source of Truth이기 때문에, 그와 별도로 "어디까지 했는지"를 파일로 관리하면 오히려 두 개의 진실(테이블 상태 vs. Checkpoint 파일 상태)이 어긋날 위험만 생긴다.

**이 전략이 깨지는 지점(다음에 재검토할 조건):** 데이터가 지금보다 훨씬 커져서(예: 수천만~수억 건) 시작 시점의 전체 키 조회 자체가 병목이 되거나, 여러 Worker가 동시에 나눠서 적재해야 하는 경우 — 그때는 명시적 Checkpoint/Partition 전략을 재검토한다. 지금은 해당 사항 없음.

### 3. Failed Record Handling — 3단계로 명확히 구분

| 단계 | 실패 예시 | 처리 |
|---|---|---|
| **Validation 실패** | `lotName`이 비어있음, `dieSize`가 0 이하, `waferMap`이 2차원 배열로 변환 안 됨 | 해당 행을 건너뛰고 `validation_failures`에 (lot_code, wafer_index 시도값, 사유) 기록. 적재 대상에서 제외 |
| **Transformation 실패** | `die_grid` 값이 `{0,1,2}` 범위를 벗어남(인코딩 가정 위반), `failureType` Sentinel 판별 로직이 예상 못 한 타입을 만남 | 해당 행을 건너뛰고 `transformation_failures`에 기록. 적재 대상에서 제외 |
| **ClickHouse Insert 실패** | 배치 Insert가 Connection 오류/Timeout으로 실패 | 지수 Backoff로 재시도(최대 3회) → 그래도 실패하면 그 배치를 **행 단위로 재시도**해서 어떤 행이 문제인지 정확히 격리 → 문제 행은 `insert_failures`에 기록하고 나머지 행은 정상 적재 |

세 실패 유형 모두 건수와 사유를 최종 리포트(`analysis/historical_load_report.md`)에 남긴다 — "실패 0건"이라고 그냥 말하지 않고, 각 단계에서 실제로 몇 건을 확인했고 왜 통과했는지 실측으로 보인다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| `ReplacingMergeTree` + `FINAL` 조회 | 위 §1에서 설명한 대로 비동기 Merge 시점 문제로 검증 결과가 시점에 따라 달라짐 — 이 프로젝트의 검증 가능성 원칙과 충돌 |
| 매 실행마다 `TRUNCATE` 후 전체 재적재 | 가장 단순하지만, 실패 후 재실행 시 이미 성공한 데이터까지 매번 다시 읽고 다시 쓰게 되어 81만 건에서도 불필요한 재작업이 발생. Restart 시나리오에서 "이미 된 건 건드리지 않는다"는 이점을 포기하게 됨 |
| 명시적 Checkpoint 파일(예: 마지막 처리한 row index 기록) | 81만 건 규모에서는 ClickHouse에 대한 존재 여부 조회만으로 충분히 빠르고 정확함 — Checkpoint 파일이라는 추가 상태를 만들고 그 파일이 실제 테이블 상태와 어긋나지 않게 관리하는 복잡도가 지금 규모에 비해 과함 |
| Insert 실패 시 전체 배치를 그냥 실패 처리하고 넘어감 | 배치 크기가 크면(예: 5,000건) 그 안에 문제 행이 1개여도 나머지 4,999건까지 유실됨 — 행 단위 재시도로 격리하는 비용이 크지 않으므로 감수할 이유가 없음 |

## Trade-off

- **Positive:** Idempotency와 Recovery를 별도 메커니즘 없이 하나(자연키 존재 확인)로 해결 — 설명하기 쉽고, 실패 시나리오가 "그냥 다시 실행하면 된다"는 한 문장으로 정리됨.
- **Positive:** 실패를 3단계로 분리해서 "무엇이 왜 실패했는지"를 구체적으로 답할 수 있음 — 면접에서 "데이터 품질을 어떻게 보장했는가"에 구체적으로 답할 근거.
- **Negative / accepted trade-off:** 시작 시점 `SELECT DISTINCT` 전체 스캔은 데이터가 커지면 느려진다 — 지금 규모(81만 건)에서는 문제 없지만 확장성의 한계를 명시적으로 인정한다.
- **Follow-up:** 실제 구현 후 아래 "재실행 시 결과" 검증으로 이 설계가 실제로 동작하는지 확인한다.

## 재검토 시점

현재 전략(자연키 전체를 메모리에 올려 존재 여부를 확인하는 방식)은 81만 건 규모에서는 실측으로 검증됐지만(existing-key 조회 0.36s), **이 방식 자체가 "전체 키 집합이 메모리에 다 들어간다"는 전제에 기대고 있다** — 이 전제가 깨지는 지점에서 재검토해야 한다.

- **데이터 규모가 수천만~수억 건 이상으로 커지는 경우**: 자연키 전체를 Python `set`에 올리는 비용(메모리 + 시작 시점 조회 시간)이 무시할 수 없어진다. 이 시점에는:
  - **Checkpoint**: "마지막으로 처리한 지점"을 명시적으로 기록해서, 재시작 시 전체 키 재조회 대신 Checkpoint 이후만 이어서 처리.
  - **Watermark**: 원본 데이터에 시간/순서 개념이 있다면(WM-811K는 없지만, 향후 실제로 주기적 데이터가 생기면) 마지막으로 처리된 Watermark 이후의 데이터만 대상으로 삼아 매번 전체를 훑지 않도록 함.
  - **Staging 테이블**: 원본을 우선 별도 Staging 테이블/영역에 그대로 적재한 뒤, 검증된 것만 최종 테이블로 옮기는 2단계 구조로 바꿔서 실패 격리와 재처리 단위를 좁힘.
- **여러 Worker가 병렬로 적재해야 하는 경우**: 지금의 단일 프로세스·단일 In-memory Set 방식은 동시성을 고려하지 않았다 — Worker 간 중복 적재를 막으려면 위 Checkpoint/Staging 전략과 함께 명시적인 Partition(예: Lot 범위로 작업 분할) 설계가 필요하다.

지금(81만 건, 단일 프로세스)은 이 재설계를 하지 않는다 — 실제 그 규모가 되기 전에 미리 만들면, 이 프로젝트가 반복적으로 지켜온 "충분한 근거 없이 먼저 만들지 않는다" 원칙과 어긋난다.
