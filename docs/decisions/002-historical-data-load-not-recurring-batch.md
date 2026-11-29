# ADR-002: WM-811K를 반복 Batch Pipeline이 아닌 1회성 Historical Data Load로

- **Status:** Accepted
- **Date:** 2026-08-08
- **Deciders:** Project author (AI의 초기 Framing을 뒤집음 — `docs/ai-collaboration.md` 참고)

## 배경

초기 Architecture 초안(`architecture.md` v0.1, ADR-001)은 WM-811K Ingestion 경로를 "Batch Pipeline"이라고 이름 붙였고, 이는 실제 Fab의 주기적 Batch Job과 비슷한 반복적·스케줄 기반 Ingestion 프로세스를 암시했습니다. 검토 과정에서 이것이 오해의 소지가 있다고 지적됐습니다: WM-811K는 자연스러운 반복이 없는 정적 학술 데이터셋입니다 — 어떤 주기로도 새 데이터가 들어오지 않습니다. 실제 Use Case는 테스트와 분석에 쓰이는 **Historical/Reference Seed Dataset**이며, 한 번만 적재됩니다. 이를 "Batch Pipeline"이라 부르고 그 주변에 Scheduling/Incremental-load 장치를 짓는 것은, Architecture 다이어그램을 Streaming 쪽과 더 대칭적으로 보이게 하려는 목적으로 존재하지 않는 요구사항을 지어내는 것입니다.

## 결정

WM-811K Ingestion은 **1회성 Historical Data Loader**(`ingestion/`)로 구현합니다: Scheduler, Incremental/Delta-load 로직, Orchestration 없이 수동 또는 1회 실행하는 Python 스크립트. Streaming Pipeline(Kafka를 통한 Synthetic Sensor 데이터)이 이 프로젝트의 실제 연속적/시간 기반 Ingestion 시연으로 남습니다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| WM-811K를 가짜 "일별 Lot"으로 인위적으로 쪼개 스케줄에 맞춰 Replay해서 반복 Batch Job을 시뮬레이션 | 가리킬 "Batch Pipeline"을 갖기 위해서만, 실제 사용을 반영하지 않는 요구사항을 만들어냅니다. 대응하는 실제 문제 없이 Scheduling/Idempotency/Backfill 복잡성만 추가합니다. Streaming Pipeline이 이미 시간 기반 Ingestion 패턴을 정직하게 보여줍니다. |
| 실제 반복 Job이 생기기 전에 지금 바로 Airflow(또는 유사 Orchestrator) 도입 | 성급한 인프라 도입입니다. Orchestration 도구는 Scheduling, 의존성 관리, Retry/Backfill 문제를 해결하는데, 단일 1회성 적재에는 이 중 어느 것도 아직 존재하지 않습니다. 지금 추가하면 요구사항이 아니라 이력서 키워드에 의해 움직이는 것이 되고, 이는 이 프로젝트가 내세우는 "설명 가능하고 근거 기반인 기술 선택"이라는 목표와 충돌합니다. |
| "Batch Pipeline"이라는 이름은 유지하되 실제로는 1회성 적재로 구현 | 즉시 기각 — 이 이름은 (면접관을 포함한) 어떤 독자에게도 설계를 잘못 전달하게 되고, 이는 이 프로젝트의 핵심 전제인 *설명 가능한* Architecture를 직접적으로 훼손합니다. "Batch Pipeline을 설명해달라"는 질문에 정직한 답이 다이어그램과 맞지 않게 됩니다. |

## Trade-off

- **Positive:** 이름과 구현이 이제 실제 요구사항과 일치합니다. 절대 변하지 않는 데이터를 위해 가짜 Scheduling/Incremental-load 로직을 만드는 낭비가 없습니다.
- **Positive:** 더 깔끔한 Mental Model을 강제합니다 — 이 프로젝트는 서로 다르게 동작하면서도 둘 다 "Batch"라고 주장하는 두 개의 Ingestion 패턴 대신, 정확히 하나의 연속 Ingestion 패턴(Streaming/Kafka)과 하나의 Reference-data Seeding 패턴(Historical Load)을 가집니다.
- **Negative / accepted trade-off:** 이 프로젝트는 기본적으로 반복 Batch Job/Orchestration 역량(예: Airflow DAG, Backfill 처리, Idempotent Scheduled Job)을 보여주지 않습니다 — 실제 Data Engineering 직무가 중요하게 보는 패턴입니다. 이는 간과가 아니라 의도적인 스코프 Trade-off입니다: Orchestrator를 연습하기 위해 가짜 데이터 소스를 지어낼 가치는 없습니다. 이 역량 Gap이 특정 지원 대상에게 실제로 중요하다면, WM-811K에 억지로 끼워 맞추기보다 별도로(예: 작은 독립 연습으로) 다뤄야 합니다.
- **Follow-up:** 지금은 필요 없음. `ingestion/`은 DAG가 아니라 단순 스크립트로 유지합니다.

## 재검토 시점

프로젝트에 진짜 반복/주기적 데이터 소스가 등장하면(예: 실제로 스케줄에 맞춰 도착하는 새 데이터셋, 또는 증가하는 데이터의 Incremental Reprocessing 요구사항). 그 시점에 Orchestrator(Airflow 등)를 그 실제 요구사항에 국한된 별도 ADR로 평가합니다 — 나중에 WM-811K에 끼워 맞추지 않습니다.
