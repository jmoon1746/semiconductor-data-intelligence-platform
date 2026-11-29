# Data Dictionary

**이 문서는 이 프로젝트의 Single Source of Truth(SSOT)다.** PostgreSQL(`postgres/migrations/`)과 ClickHouse(`clickhouse/migrations/`)의 모든 실제 스키마는 이 문서를 기준으로 작성한다. 스키마를 바꿀 때는 이 문서를 먼저 고치고, 그다음 Migration 파일을 쓴다 — 순서가 바뀌면 안 된다. 이 문서와 실제 DB 스키마가 어긋나면 그건 버그다.

Status: **구현·검증 완료 (2026-08-30 Checkpoint).** 아래 스키마 전부 PostgreSQL/ClickHouse에 실제 적용되고 데이터로 검증됨 — `wafer_map` 811,457행(Historical Loader), `lot`/`product`/`recipe`/`equipment`/`equipment_configuration` 46,293/11/22/21/42행(Factory Metadata Generator, ADR-010). WM-811K 관련 항목은 실제 파일을 직접 로드해서 검증했다(문헌 인용이 아니라 실측). `ai_insight`, `sensor_events`(ClickHouse, 스키마만 존재)는 각각 Phase 5, Phase 3 구현 시 데이터가 채워질 예정 — 아래 표에 그대로 표시.

## 표기 규칙

- **Source**: `Real (WM-811K)` = 원본 데이터셋 컬럼 그대로. `Derived` = 원본 데이터로부터 적재 시점에 계산. `Synthetic` = WM-811K에 없는 정보라 이 프로젝트가 생성.
- **Nullable**: 이 프로젝트 스키마 기준 (원본 데이터의 Null 여부와 다를 수 있음 — 다르면 별도 명시).
- 각 테이블 상단에 어느 Migration 파일이 이 테이블을 만드는지 표시한다(구현 후 채움).

---

## PostgreSQL — Metadata Schema

Migration: `postgres/migrations/`. 근거: [`domain-model.md`](domain-model.md) §5~§7 (Logical Model), [ADR-007](decisions/007-docker-isolated-db-not-host-reuse.md)(Docker 격리), [ADR-008](decisions/008-plain-sql-migrations.md)(Migration 방식).

### `product`

WM-811K에는 Product 정보가 전혀 없음 — 전부 Synthetic (`domain-model.md` §4). 실제로는 die_count 상위 10개 값 + Misc 1개, 총 **11행**이 채워진다 (die_count 실측 분포 기반, ADR-010 §1) — `product_code`는 `PRD-<die_count>`(예: `PRD-710`) 또는 `PRD-MISC` 형식.

| Column | Type | Nullable | Constraint | Source | 설명 |
|---|---|---|---|---|---|
| product_id | BIGSERIAL | NOT NULL | PK | Synthetic | 내부 식별자 |
| product_code | TEXT | NOT NULL | UNIQUE | Synthetic | 사람이 읽는 코드 (예: `PRD-710`, `PRD-MISC`) |
| name | TEXT | NOT NULL | — | Synthetic | 표시용 이름 |
| category | TEXT | NULL | — | Synthetic | 예: logic, memory — WM-811K는 구분 안 함, 일반화용 placeholder |
| created_at | TIMESTAMPTZ | NOT NULL | DEFAULT now() | Synthetic | 레코드 생성 시각 (Synthetic 데이터 생성 시점) |

### `recipe`

Product당 v1/v2 두 버전을 가지며, 유효 기간은 별도 이력 테이블 없이 `valid_from`/`valid_to`로 관리한다 (ADR-010 §2 — 다수 버전 이력 관리가 실제로 필요해지면 그때 별도 테이블 재검토).

| Column | Type | Nullable | Constraint | Source | 설명 |
|---|---|---|---|---|---|
| recipe_id | BIGSERIAL | NOT NULL | PK | Synthetic | 내부 식별자 |
| product_id | BIGINT | NOT NULL | FK → product | Synthetic | 이 Recipe가 적용되는 제품 |
| recipe_code | TEXT | NOT NULL | UNIQUE(recipe_code, version) | Synthetic | Recipe 식별 코드 |
| version | INT | NOT NULL | DEFAULT 1 | Synthetic | Recipe 버전 (Product당 1 또는 2) |
| parameters | JSONB | NOT NULL | DEFAULT '{}' | Synthetic | 공정 파라미터 — 공정 단계마다 형태가 달라 JSONB 채택 (`data-model.md` 열린 질문 참고) |
| valid_from | TIMESTAMPTZ | NOT NULL | (DEFAULT 없음 — Generator가 명시적 생성) | Synthetic | 이 버전이 유효해진 시점. v1=해당 Product의 가장 이른 Lot `start_time`, v2=전환 시점(ADR-010 §D, §E-5). `DEFAULT now()`를 쓰지 않는 이유: 실제 현재 시각과 2025년 Synthetic Timeline이 섞이는 걸 막기 위함 |
| valid_to | TIMESTAMPTZ | NULL | — | Synthetic | 이 버전이 유효하지 않게 된 시점. NULL=현재도 유효. v1의 `valid_to` = v2의 `valid_from` |
| created_at | TIMESTAMPTZ | NOT NULL | DEFAULT now() | Synthetic | 레코드 생성(적재) 시각 — `valid_from`(공정상 유효 시작)과는 다른 개념 |

### `equipment`

| Column | Type | Nullable | Constraint | Source | 설명 |
|---|---|---|---|---|---|
| equipment_id | BIGSERIAL | NOT NULL | PK | Synthetic | 내부 식별자 |
| equipment_code | TEXT | NOT NULL | UNIQUE | Synthetic | 장비 식별 코드 |
| equipment_type | TEXT | NOT NULL | — | Synthetic | 예: etcher, deposition, inspection |
| line_id | TEXT | NULL | — | Synthetic | 생산 라인 식별자 |
| install_date | DATE | NULL | — | Synthetic | 설치일 |
| status | TEXT | NOT NULL | DEFAULT 'active' | Synthetic | active \| maintenance \| retired |

### `equipment_configuration`

SCD Type 2 방식 — Equipment 설정의 시간 이력.

| Column | Type | Nullable | Constraint | Source | 설명 |
|---|---|---|---|---|---|
| config_id | BIGSERIAL | NOT NULL | PK | Synthetic | — |
| equipment_id | BIGINT | NOT NULL | FK → equipment | Synthetic | — |
| config_key | TEXT | NOT NULL | — | Synthetic | — |
| config_value | TEXT | NOT NULL | — | Synthetic | — |
| effective_from | TIMESTAMPTZ | NOT NULL | (DEFAULT 없음 — Generator가 명시적 생성) | Synthetic | Equipment `install_date`와 같은 2024년 Synthetic 시점 — `recipe.valid_from`과 동일한 이유로 `DEFAULT now()` 미사용 (ADR-010 §D) |
| effective_to | TIMESTAMPTZ | NULL | — | Synthetic | NULL = 현재 유효 |

### `lot`

WM-811K의 `lotName`을 자연키로 재사용하지만, 어떤 Product/Recipe/Equipment로 처리됐는지는 데이터에 없어 Synthetic 배정한다(`domain-model.md` §4 결론). 배정 규칙은 [ADR-010](decisions/010-factory-metadata-design.md) — **`failure_pattern`은 이 배정 로직 어디에도 입력되지 않는다** (Label Leakage 방지가 핵심 원칙).

**⚠️ Synthetic Timeline 명시:** `start_time`/`end_time`은 WM-811K의 실제 생산 시각이 아니다 — 같은 Equipment에 배정된 Lot끼리 시간이 겹치지 않도록, Equipment별 Queue를 2025-01-01T00:00:00Z부터 `lot_code` 오름차순으로 순차 배치해서 결정적으로 계산한 값이다(ADR-010 §B~§C, §E). PostgreSQL에 `COMMENT ON TABLE lot`과 `COMMENT ON COLUMN lot.start_time/end_time`으로 동일한 내용을 DB 스키마 자체에도 남긴다 — 별도의 `is_synthetic_timeline` Boolean 컬럼은 추가하지 않는다(모든 행이 항상 같은 값이라 정보량이 없음, ADR-010 §5).

| Column | Type | Nullable | Constraint | Source | 설명 |
|---|---|---|---|---|---|
| lot_id | BIGSERIAL | NOT NULL | PK | Synthetic | 내부 식별자 |
| lot_code | TEXT | NOT NULL | UNIQUE | **Real (WM-811K)** | 원본 `lotName` 그대로 |
| product_id | BIGINT | NOT NULL | FK → product | Synthetic | Lot 내 최빈 die_count 기준 배정 (ADR-010 §1, §6-1) |
| recipe_id | BIGINT | NOT NULL | FK → recipe | Synthetic | 같은 Product의 Lot을 (Equipment Queue 스케줄링 후 확정된) `start_time` 순으로 반씩 나눠 v1/v2 배정 — Equipment 배정과 무관하게 나중에 결정됨 (ADR-010 §E-5) |
| equipment_id | BIGINT | NOT NULL | FK → equipment | Synthetic | `stable_hash(lot_code) % 21`로 결정(Type=`//3`, 개별 대수=`%3`) — Recipe/Product를 거치지 않고 `lot_code`를 직접 해시(카디널리티가 높아 균등 분산, 실측 min 2,146/max 2,329) (ADR-010 §A) |
| wafer_count | INT | NOT NULL | — | Derived | 이 Lot에 속한 실제 Wafer 개수 (ClickHouse `wafer_map`에서 `lot_code`로 집계) |
| start_time | TIMESTAMPTZ | NOT NULL | — | **Synthetic (결정적 생성, ADR-010 §B~§C)** | WM-811K에는 날짜/시각 정보가 전혀 없음(실측 확인) — 배정된 Equipment의 Queue 안에서 `lot_code` 오름차순 순차 스케줄링으로 결정 (겹침 없음 보장) |
| end_time | TIMESTAMPTZ | NULL | — | **Synthetic (결정적 생성, ADR-010 §5~§6)** | `start_time + 2h` 고정(Equipment Queue 용량 실측 검증 후 4h→2h로 조정, ADR-010 §C) |
| status | TEXT | NOT NULL | DEFAULT 'completed' | Synthetic | Historical 데이터는 전부 완료된 것으로 취급 |

### `ai_insight`

Migration `postgres/migrations/009_create_ai_insight.sql`(2026-11-12, roadmap Phase 5).
- AI Insight Generator(`insight/`)만 쓰고, Grafana는 읽기만 한다([ADR-006](decisions/006-ai-insight-generator-stored-results.md)).
- 규칙은 문서뿐 아니라 **CHECK 제약**으로 강제한다. 위반 INSERT가 거부되는 것을 확인했다.

| Column | Type | Nullable | Source | 설명 |
|---|---|---|---|---|
| insight_id | BIGSERIAL | PK | Derived | — |
| generated_at | TIMESTAMPTZ | NOT NULL | Derived | DEFAULT now() |
| scope | TEXT | NOT NULL | Derived | 예: `equipment_health_review` |
| window_start / window_end | TIMESTAMPTZ | NOT NULL | Derived | 분석 구간. CHECK `window_end > window_start` |
| summary_text | TEXT | NOT NULL | AI/규칙 | 확정적 원인 표현이 있으면 저장 전에 고정 문구로 바꾼다(ai-insight.md §6) |
| insufficient_data | BOOLEAN | NOT NULL | Derived | CHECK: `candidates`가 빈 배열일 때만 true |
| candidates | JSONB | NOT NULL | AI/규칙 + 검증 | `[{rank, candidate_cause, evidence[], confidence, verification_needed(항상 true), suggested_check}]`. evidence 값은 Provider가 아니라 입력 Context에서 복사한다 |
| input_context | JSONB | NOT NULL | Derived | 그 실행의 입력 전체(ai-insight.md §5 추적성). data-model.md 초안 대비 추가 |
| model_id | TEXT | NOT NULL | Derived | `offline-rule-v1`(규칙 기반) 또는 실제 응답 모델 ID(예: `claude-opus-5-5`) |
| prompt_version | TEXT | NOT NULL | Derived | — |
| rejected_candidates | INTEGER | NOT NULL | Derived | 근거 검증·용어 Lint에서 폐기된 Candidate 수 |
| outcome | TEXT | NULL 허용 | **사람만** | `confirmed` / `refuted` / `unverified`(CHECK). AI는 쓰지 않는다 |

### Phase 5b 추가 — Synthetic Process Route (PostgreSQL 010, ADR-014)

전부 Synthetic이다. WM-811K에는 공정 이력이 없다.

| 테이블/뷰 | 키 | 내용 |
|---|---|---|
| `process_route` | route_id, UNIQUE(route_code, route_version) | Route 정의. `is_synthetic`은 CHECK로 항상 true. 순서를 바꾸려면 새 버전을 만든다 |
| `route_step` | (route_id, step_seq) | step_code, equipment_type, nominal_minutes, transfer_minutes, nominal_parameters. 같은 공정의 반복을 허용한다 |
| `synthetic_dataset` | dataset_id, UNIQUE(dataset_code, dataset_version) | 생성 단위 등록부: kind(lot_step_history / sensor_events / synthetic_yield), 저장 위치, 생성기·버전, seed, 파라미터, 행 수, 상태 |
| `lot_step_history` | (dataset_id, lot_id, step_seq) | Lot 단계별 장비, Recipe(Lot의 제품 Recipe), 대기 진입, 시작, 종료, `pinned_from_v1`. CHECK `queue ≤ start < end` |
| `data_quality_issue` | issue_id, UNIQUE issue_code | 알려진 품질 이슈. 숨기지 않는다. 예: `DQ-SENSOR-V1-2025-02-04-PARTIAL`(68,054건 유실), `DQ-SENSOR-V1-2025-02-03-ABSENT` |
| `v_lot_step_equipment_overlap` | — | 불변식 0행: 같은 장비의 처리 시간 겹침 |
| `v_lot_step_order_violation` | — | 불변식 0행: 대기 진입 < 이전 단계 종료, 투입 전 대기, Type 불일치, 단계 누락, Route 혼용, 데이터셋에 없는 Lot(011 보강) |

기존 `lot.equipment_id` / `start_time` / `end_time`은 바꾸지 않는다. 투입 시각은 `lot.start_time`이다. Type이 같은 단계는 v1 장비로 고정한다.

---

## ClickHouse — Analytics Schema

Migration: `clickhouse/migrations/`.
- 001~002: Raw 계층.
- 003: Streaming 경로(Phase 3).
- 004: Analytics 계층(Phase 4, [ADR-005](decisions/005-analytics-pipeline-materialized-views.md)). 아래 "Phase 3~4 추가 객체" 참고.

### `wafer_map`

WM-811K 실측 기준(`domain-model.md` §1 — 811,457 rows 직접 로드해서 확인). 아래 타입은 실측 값 범위에 맞춰 정했다: `die_grid` 값은 정확히 `{0,1,2}`뿐(uint8로 충분), `dieSize`는 3~48,099 범위의 정수값(UInt32로 충분), `waferIndex`는 1~25(UInt8로 충분).

| Column | Type | Nullable | Source | 설명 |
|---|---|---|---|---|
| lot_code | String | NOT NULL | Real (WM-811K) | 원본 `lotName`(실측 형식: `"lot1"`, `"lot2"` …) — PostgreSQL `lot.lot_code`와 조인되는 자연키 |
| wafer_index | UInt8 | NOT NULL | Real (WM-811K) | 원본 `waferIndex`, 실측 범위 1~25 |
| wafer_id | String | NOT NULL | Derived | `{lot_code}_{wafer_index}` 형태로 적재 시 생성 (원본에 별도 wafer_id 없음) |
| die_grid | Array(Array(UInt8)) | NOT NULL | Real (WM-811K) | 원본 `waferMap` 그대로. 값은 0(Die 없음)/1(Pass)/2(Fail) 세 가지뿐(실측 확인). Grid 크기는 Wafer마다 다름(실측 예: 45×48, 26×26, 53×58) |
| die_count | UInt32 | NOT NULL | Real (WM-811K) | 원본 `dieSize`, 실측 범위 3~48,099 |
| failure_pattern | LowCardinality(Nullable(String)) | NULL 허용 | Real (WM-811K) | 원본 `failureType`. **적재 시 주의(실측으로 발견): 원본에서 무라벨 행은 NaN이 아니라 `numpy.ndarray([0,0], dtype=uint64)` Sentinel 값 — Historical Loader는 `isinstance(v, str)`로 분기해서 문자열이 아니면 SQL `NULL`로 변환해야 한다** (`domain-model.md` §1 "중요 발견" 참고). 약 78.69%가 여기 해당(무라벨, 결측 아님). **Migration 적용 중 실제로 발견:** ClickHouse는 `Nullable(LowCardinality(...))` 순서를 허용하지 않고 `LowCardinality(Nullable(...))`이어야 함(`ILLEGAL_TYPE_OF_ARGUMENT`) — 문서 최초 초안의 오류를 실제 적용 과정에서 수정 |
| loaded_at | DateTime | NOT NULL | Derived | 적재 시각 (DEFAULT now()) |

`trainTestLabel`은 적재하지 않는다 — ML Train/Test Split은 이 프로젝트 목적과 무관 (`domain-model.md` §4). 이 컬럼도 무라벨 행에서 동일한 `[0,0]` Sentinel 패턴을 쓴다는 것까지 실측으로 확인했다.

### `sensor_events`

전부 Synthetic([ADR-011](decisions/011-synthetic-sensor-event-model.md)). Kafka `sensor-events` → `sensor_events_kafka`(Kafka 엔진) → `sensor_events_kafka_mv`로 채워진다(003). 2025-01 백필(2,946,240건)과 2025-02 장애 실측분이 들어 있다.

| Column | Type | Nullable | Source | 설명 |
|---|---|---|---|---|
| event_time | DateTime64(3) | NOT NULL | Synthetic | Synthetic Lot Timeline 기준(UTC) |
| event_id | UInt64 | NOT NULL | Derived | `sha256(equipment_code, sensor, event_time)` 앞 8바이트 — 결정적. 중복 불변식 `count() − uniqExact(event_id) = 0`(ADR-013) |
| equipment_id | UInt64 | NOT NULL | Synthetic | PostgreSQL `equipment.equipment_id` 참조 (FK 강제 아님) |
| lot_id | Nullable(UInt64) | NULL 허용 | Synthetic | 처리 중인 Lot. 이벤트는 Lot 처리 중에만 생긴다(ADR-011 §2) |
| sensor_name | LowCardinality(String) | NOT NULL | Synthetic | Type별 2~4개: chamber_pressure, chamber_temperature(목표값은 `equipment_configuration` 실데이터), rf_power, gas_flow, spindle_torque, slurry_flow, beam_current, exposure_dose, robot_vibration(설계 가정) |
| process_state | LowCardinality(String) | NOT NULL | Synthetic | stabilization(10분) / processing(100분) / shutdown(10분) |
| value | Float64 | NOT NULL | Synthetic | 단위는 센서별 고정(ADR-011, `streaming/sensor_generator.py`) |
| produced_at | DateTime64(3, 'UTC') | NOT NULL | Derived | Generator가 메시지를 만든 벽시계 시각 |
| ingested_at | DateTime64(3, 'UTC') | NOT NULL | Derived | ClickHouse가 행을 만든 시각. End-to-end 지연 = ingested_at − produced_at |

### Phase 3~4 추가 객체 (2026-11-12)

| 객체 | 엔진 | 내용 |
|---|---|---|
| `sensor_events_kafka` | Kafka | Consumer(그룹 `clickhouse-sensor-sink`, JSONEachRow, `kafka_handle_error_mode='stream'`) |
| `sensor_events_dlq` | MergeTree | 파싱 실패 메시지 원문·topic/partition/offset·오류 |
| `wafer_yield` | MergeTree | 웨이퍼별 `pass_dies` / `fail_dies` / `die_count` / `failure_pattern` — `die_grid` 재스캔 제거 |
| `wafer_yield_enriched` | MergeTree | `wafer_yield` + 쓰기 시점 비정규화(`lot_dict`: lot_id, product_id, recipe_id, equipment_id, `lot_date`) |
| `yield_daily` | SummingMergeTree | (date, product_id, equipment_id)별 wafers / pass_dies / fail_dies. **비율은 저장하지 않는다** — `sum(pass)/sum(pass+fail)` |
| `defect_pareto_daily` | SummingMergeTree | 위 키 + failure_pattern(무라벨은 `'(unlabeled)'`) |
| `sensor_hourly_stats` | AggregatingMergeTree | (equipment, sensor, process_state, hour)별 n / sum / sum_sq / min / max. 평균·표준편차는 조회 시 계산 |
| `lot_dict`, `equipment_dict`, `product_dict` | Dictionary(서버 XML) | PostgreSQL Metadata 캐시, LIFETIME 300~600초. `clickhouse/dictionaries/pg_metadata_dictionary.xml`(자격증명은 from_env) |

**`date`(`lot_date`)는 Synthetic Lot 날짜**다(ADR-010). 이 날짜는 원본 lot_code 순서와 상관이 있다(r = 0.32). 그래서 날짜별 Yield 변화에는 데이터셋 순서 효과가 섞여 있다(`analysis/phase5_sensor_analysis_report.md`).

### Phase 5b 추가 객체 (ClickHouse 005·006, 2026-11-12)

| 객체 | 엔진 | 내용 |
|---|---|---|
| `sensor_events_v2` | MergeTree | 센서 v2(Route 단계 기반). v1 열에 `dataset_id`(PostgreSQL `synthetic_dataset`)와 `step_seq`를 더했다. 상태: stabilization 2분 / processing / shutdown 2분 |
| `sensor_events_v2_kafka`, `_kafka_mv`, `_dlq`, `_dlq_mv` | Kafka / MV / MergeTree | Topic `sensor-events-v2`, 그룹 `clickhouse-sensor-v2-sink`. v1과 완전 분리 |
| `sensor_hourly_stats_v2` | AggregatingMergeTree | (dataset, equipment, sensor, state, step_seq, hour)별 n / sum / sum_sq / min / max |
| `synthetic_yield_scenario` | MergeTree | scenario_id, kind(baseline / anomaly / sensitivity / mitigation), 부모, 데이터셋 ID, seed, 명세 JSON, content_hash. `is_synthetic = 1`을 CONSTRAINT로 강제 |
| `synthetic_yield_effect` | MergeTree | 웨이퍼 × 원인 단위 추가 Fail Die: cause_id, effect_model(`lot_uniform`), 장비, step_seq·step_code, 단계 시작, 영향 구간, intensity, loss_rate, pass_dies_before. CONSTRAINT `extra ≤ pass_dies_before` |
| `wafer_yield_scenario` | VIEW | 시나리오 × 실제 `wafer_yield`. `scenario_pass_dies + scenario_fail_dies = real_pass + real_fail`, baseline = 실제 |

**`wafer_yield_scenario`의 수율 변화는 설계된 인과(Synthetic)다.** 실제 WM-811K에서 관찰된 관계와 섞어 보고하지 않는다(ADR-015).

---

## WM-811K 실측 결과 요약

전체 상세 근거·발견 과정은 [`domain-model.md`](domain-model.md) §1~§2를 참고. 여기서는 위 테이블 설계에 반영된 핵심 수치만 요약한다.

| 항목 | 실측값 |
|---|---|
| 총 Wafer 수 | 811,457 |
| 라벨 있음 / 없음 | 172,950(21.31%) / 638,507(78.69%) |
| 고유 Lot 수 | 46,293 |
| Lot당 Wafer 수 | 평균 17.5, 25개가 최빈값(21,762개 Lot), 1개뿐인 Lot도 3,461개 |
| `dieSize` 범위 | 3 ~ 48,099 (정수값, float로 저장) |
| `waferIndex` 범위 | 1 ~ 25 |
| `die_grid` 값 집합 | {0, 1, 2} (0=No-die, 1=Pass, 2=Fail) |
| `die_grid` 크기 | Wafer마다 다름 (예: 45×48, 26×26, 53×58) |
| 무라벨 표현 | `NaN`이 아니라 `numpy.ndarray([0,0], dtype=uint64)` Sentinel — Loader 구현 시 반드시 분기 처리 |
| License | Copyright 2015 Jyh-Shing Roger Jang, 재배포/가공 허용 조건: 저작권 고지 + 논문 2건 인용 |

원본 파일(`WM811K.pkl`, 약 1.9GB)은 License상 재배포에 문제는 없지만 용량 때문에 이 Repository에는 커밋하지 않는다 — `http://mirlab.org/dataSet/public/MIR-WM811K.zip`에서 직접 내려받아 `data/raw/`에 둔다(README Quick Start 참고).
