# Roadmap

Kickoff: 2026-08. 목표: 동작하고, Benchmark되고, 문서화된 플랫폼. **2027년 1분기 무렵 Portfolio-ready 마일스톤**을 잡습니다. 이 시점 이후에도 프로젝트를 멈추지 않고 계속 심화합니다.

이건 확정된 약속이 아니라 계획입니다 — Benchmark와 실제 구현이 예상 못 한 제약을 드러내면 Phase가 바뀔 수 있습니다. 로드맵의 실질적인 변경은 조용히 다시 쓰는 대신 `docs/ai-collaboration.md`에 짧게 기록합니다.

## ✅ Checkpoint (2026-08-30) — 여기까지 완료됨

Phase 0~2의 핵심이 실제로 구현되고 검증됐다. 새 세션에서 이어갈 때는 아래 요약과 Phase 3의 "다음 Phase 시작점" 박스만 읽으면 바로 이어갈 수 있다.

| 영역 | 상태 | 근거 |
|---|---|---|
| Infrastructure / Docker | ✅ PostgreSQL 17 + ClickHouse 24.8, Docker Compose | [`environment.md`](environment.md), [ADR-007](decisions/007-docker-isolated-db-not-host-reuse.md) |
| PostgreSQL Metadata Layer | ✅ Schema 5개 테이블 + Factory Metadata 데이터(Product 11/Recipe 22/Equipment 21/Lot 46,293) | [`data-dictionary.md`](data-dictionary.md), [ADR-010](decisions/010-factory-metadata-design.md) |
| ClickHouse Historical Data | ✅ `wafer_map` 811,457행 전체 적재 | [`benchmark/2026-08-17-historical-loader.md`](benchmark/2026-08-17-historical-loader.md) |
| WM-811K Data Profiling | ✅ 원본 파일 직접 로드·실측(문헌 인용 아님) | [`domain-model.md`](domain-model.md), `analysis/profiling_report.md` |
| Historical Ingestion | ✅ `ingestion/historical_loader.py`, 실패 0건 | [ADR-009](decisions/009-historical-loader-reliability.md) |
| Idempotency / Recovery | ✅ ClickHouse(자연키 사전확인)·PostgreSQL(`ON CONFLICT`) 둘 다 재실행 검증 완료 | ADR-009, ADR-010 |
| Factory Metadata (Product/Recipe/Equipment/Lot) | ✅ Label Leakage 없이 결정적 생성 | [ADR-010](decisions/010-factory-metadata-design.md) |
| Synthetic Timeline | ✅ `lot.start_time`/`end_time`, Equipment Queue 기반, 2025-01-01~07-14 | ADR-010 §B~§C |
| Equipment Queue | ✅ 21대, 시간 겹침 0건(전수 검사) | [`benchmark/2026-08-30-factory-metadata.md`](benchmark/2026-08-30-factory-metadata.md) |
| Kafka / Streaming | ✅ (2026-11-12) Generator → Kafka(KRaft) → ClickHouse Kafka 엔진. 2025-01 2,946,240건 유실·중복 0, E2E p95 1.85s, 장애 실측 | [ADR-011](decisions/011-synthetic-sensor-event-model.md), [ADR-013](decisions/013-sensor-stream-delivery-semantics.md), [`benchmark/2026-11-12-streaming-pipeline.md`](benchmark/2026-11-12-streaming-pipeline.md) |
| Analytics Layer / Dashboard | ✅ (2026-11-12) MV 연쇄(`wafer_yield`→`yield_daily`·`defect_pareto_daily`, `sensor_hourly_stats`) 합계 정확히 일치, Grafana 대시보드 | [`benchmark/2026-11-12-analytics-layer.md`](benchmark/2026-11-12-analytics-layer.md) |
| AI Insight | 🟡 (2026-11-12) 파이프라인·검증·저장·Grafana 완료, 규칙 기반 Provider로 주입 이상 징후 3/3 Candidate. **LLM(Claude) 실행은 비용 승인 대기** | [`ai-insight.md`](ai-insight.md), `analysis/phase5_ai_insight_evaluation.md` |
| Process Route · Synthetic 수율 영향 | 🟡 (2026-11-12) 6단계 Synthetic Route(277,758 단계 이력, 겹침·순서 위반 0), 센서 v2(2,053,095건, v1 보존), Lot 단위 Synthetic 손실 시나리오 8개와 비교 분석. **독립 리뷰 대기, ADR Proposed** | [ADR-014](decisions/014-synthetic-process-route.md), [ADR-015](decisions/015-synthetic-yield-impact-layer.md), `analysis/phase5b_route_synthetic_yield.md` |

**ADR 현황:** ADR-001(Proposed) 외 ADR-002~010·012 Accepted. ADR-011(Sensor Event Model)·ADR-013(전달 시맨틱)은 2026-11-12 구현·실측 완료, **Proposed — 사용자 확인 대기**. ADR-014(Synthetic Process Route)·ADR-015(Synthetic 수율 영향 계층)도 구현·검증 완료, **Proposed — 리뷰·사용자 확인 대기**.

## Phase 0 — Foundations (2026-08)

- [x] 프로젝트 Charter, Repo Scaffolding, 문서 구조
- [x] 로컬 개발 환경 — PostgreSQL + ClickHouse (→ [`environment.md`](environment.md), [ADR-007](decisions/007-docker-isolated-db-not-host-reuse.md))
- [ ] 로컬 개발 환경 — Kafka, Grafana (Streaming/Dashboard가 실제로 필요해지는 Phase 3/4에서 추가 — 쓰이지 않을 인프라를 미리 띄워두지 않는다는 원칙, [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md)/[ADR-005](decisions/005-analytics-pipeline-materialized-views.md)와 같은 논리)
- [ ] ADR 프로세스 확립 (첫 ADR: Core Tech Stack)
- [ ] CI Skeleton (lint, 기본 체크) — 아직 전체 파이프라인은 아님

**Exit criteria (개정):** 원래는 4개 서비스를 한 번에 기동하는 것을 기준으로 했으나, 실제 필요 시점에 맞춰 서비스를 추가하는 방식으로 조정 — PostgreSQL/ClickHouse는 `docker compose up`으로 기동 및 Health Check/Connection/Persistence 검증 완료 (→ `environment.md`). Kafka/Grafana는 각각 Phase 3/4 진입 시 같은 방식으로 추가하고 이 Exit criteria를 그때 마저 충족시킨다. ADR-001은 아직 Proposed 상태로 남아 있음 — 벤치마크 근거가 쌓이면 Accepted로 승격 검토.

## Phase 1 — Metadata Layer (2026-09)

- [x] Data Understanding: WM-811K 실측 조사(원본 파일 직접 로드), Domain 이해(실존 vs. Synthetic 구분), Logical Data Model, ERD (→ [`domain-model.md`](domain-model.md))
- [x] Data Dictionary(SSOT) 작성 (→ [`data-dictionary.md`](data-dictionary.md))
- [x] Migration 도구 선정 — 순수 SQL + 경량 추적 테이블, 실제 구현/적용/Idempotency 검증까지 완료 (→ [ADR-008](decisions/008-plain-sql-migrations.md), Status: Accepted)
- [x] PostgreSQL Metadata Schema(빈 테이블) 실제 적용: Product, Recipe, Equipment, EquipmentConfiguration, Lot (`postgres/migrations/`, `scripts/migrate.sh postgres apply`로 검증)
- [x] **Factory Metadata 설계 및 구현** — Product 11개(die_count 클러스터링), Recipe 22개(Product당 v1/v2), Equipment 21개(`stable_hash(lot_code) % 21`, Failure Pattern과 완전히 독립), Lot 46,293개 전부 결정적으로 생성(`ingestion/generate_factory_metadata.py`, [ADR-010](decisions/010-factory-metadata-design.md), Status: Accepted). Equipment별 Queue 기반 스케줄링으로 시간 겹침 0건 실측 검증 (→ [`benchmark/2026-08-30-factory-metadata.md`](benchmark/2026-08-30-factory-metadata.md))

**Exit criteria:** 충족 — 스키마/Migration/Factory Metadata 전부 실제 적용 및 검증 완료. `wafer_count` 합계가 ClickHouse `wafer_map`과 정확히 일치(811,457), `failure_pattern`이 PostgreSQL 어디에도 노출되지 않음을 스키마 조회로 확인.

## Phase 2 — Historical Data Load (2026-10)

- [x] mirlab.org 원본에서 License/인용 요구사항 확인 — 완료(재배포/가공 허용, 저작권 고지 + 논문 2건 인용 조건, → `domain-model.md` §1)
- [x] Wafer Map/Defect 데이터용 ClickHouse Analytics Schema 실제 적용 (`clickhouse/migrations/`, `wafer_map`/`sensor_events` 생성 및 검증 완료 — Materialized View는 Phase 4로 유지)
- [x] WM-811K 1회성 Historical Loader 구현 및 실제 811,457건 전체 적재 완료 (`ingestion/historical_loader.py`) — Idempotency/Recovery/Failure Handling 설계는 [ADR-009](decisions/009-historical-loader-reliability.md), 실측 결과는 [`benchmark/2026-08-17-historical-loader.md`](benchmark/2026-08-17-historical-loader.md). Sentinel 값(`domain-model.md` "중요 발견") 처리 포함, Failure Pattern 분포·고유 Lot 수·중복 여부까지 Source와 전부 일치 확인
- [x] 첫 실제 Analytics 쿼리: Lot별 Yield, Defect Pattern 분포 — 2026-11-12 완료.
  - 쿼리는 `analytics/queries/`, 실행은 `analytics/yield_analysis.py`, 결과는 `analysis/yield_analysis_report.md`, 성능은 [`benchmark/2026-11-12-yield-analysis.md`](benchmark/2026-11-12-yield-analysis.md).
  - Die 가중 Yield 93.3%, 웨이퍼 평균 90.3%, Yield 분모(`die_count`) 전수 정합성 확인.
  - Die 수 구간으로 층화한 기준선 대비 초과 손실 Die Pareto에서 Edge-Ring이 48.6%를 차지하고, 상위 4개 Pattern이 86.6%다(연관이며 원인 귀속은 아님).

**Exit criteria:** 충족(2026-11-12) — WM-811K 전체 적재 및 조회 가능(811,457건, 실패 0건), 적재 시간/처리량/재실행 Idempotency Benchmark 문서화, 첫 Analytics(Wafer/Lot Yield, Defect Pattern 분포)와 Query Latency 측정 완료. Cold Cache Latency는 미측정(읽기 전용 세션).

## Phase 3 — Streaming Pipeline (2026-11 – 2026-12)

> ### 🚩 다음 Phase 시작점 (2026-08-30 Checkpoint에서 남김)
>
> **첫 작업은 구현이 아니라 설계다.** Synthetic Sensor Generator가 Phase 1에서 이미 만들어진 **Equipment Queue/Synthetic Timeline**(ADR-010, `lot.start_time`/`end_time`, Equipment별 비중첩 Queue)과 어떻게 연결되는지부터 확정해야 한다 — Kafka 구현은 그 이후다.
>
> 확정해야 할 것 (구현 전 설계 문서/ADR로 먼저 정리):
> 1. **Sensor Event Model**: 어떤 Sensor(`sensor_name`)를 만들지, 값의 분포/단위는 무엇인지 — `equipment_configuration`(ADR-010에서 Type별로 이미 넣어둔 `chamber_pressure_target`/`process_temp_c` 같은 대표 Config Key)과 자연스럽게 연결되는 것이 좋다.
> 2. **Equipment Queue와의 연결 규칙**: 어떤 Equipment가 어느 Lot을 처리 중인 동안(`lot.start_time`~`end_time`)에만 그 Equipment의 Sensor Event가 발생하는지, 아니면 유휴 시간(전체 Timeline의 최대 47%, `docs/benchmark/2026-08-30-factory-metadata.md` 참고)에도 Idle 상태의 Sensor 값을 낼지.
> 3. **Failure Pattern과의 관계(중요, ADR-010 원칙 재확인)**: WM-811K의 실제 `failure_pattern`을 Sensor 이상 징후 생성의 입력으로 쓰지 않는다 — Synthetic Process Condition(의도적 Drift/이상 구간)을 먼저 설계하고, 거기서 결과가 나오게 한다. 이 설계 문서가 그 "원인 주입"을 어떻게 할지 구체화하는 자리다.
> 4. 위 세 가지가 확정된 뒤에만 Kafka Topic 설계·Producer·Consumer 구현으로 넘어간다.
>
> 이 설계는 **아직 시작하지 않았다** — 다음 세션의 첫 대화가 이 설계 논의여야 한다.
>
> **갱신(2026-11-12):** 위 세 가지는 [ADR-011](decisions/011-synthetic-sensor-event-model.md)로 정리하고 구현했다.
> 2026-10-18 프로토타입의 v2 설계를 21대 전체로 넓혔다.
> 사용자 확인이 남은 결정은 두 가지다.
> - D-1: 센서 주입이 실제 Yield를 바꾸지 않음
> - D-2: 콘솔 Producer 사용

- [x] Sensor Event Model 및 Equipment Queue 연결 규칙 설계 — [ADR-011](decisions/011-synthetic-sensor-event-model.md)(Proposed)
- [x] Synthetic Equipment Sensor Generator 구현 — `streaming/sensor_generator.py`(결정적 생성, `--rate`, 주입 시나리오와 정답 파일)
- [x] Kafka Topic 설계 — `sensor-events`(3 Partition, key = equipment_code, 보관 7일, JSON) `scripts/kafka_topics.sh`
- [x] Consumer → ClickHouse Sink, 전달 시맨틱 — ClickHouse Kafka 엔진 + MV, Dead-letter, [ADR-013](decisions/013-sensor-stream-delivery-semantics.md)(At-least-once + 결정적 event_id, Proposed)

**Exit criteria:** 충족(2026-11-12).
- 2025-01 백필 2,946,240건이 유실·중복 0으로 도착했다. End-to-end 지연 p50 1.02초, p95 1.85초.
- 장애 동작 실측(Consumer 정지·재개, Broker 재시작, 깨진 메시지)은 [`benchmark/2026-11-12-streaming-pipeline.md`](benchmark/2026-11-12-streaming-pipeline.md)에 있다.
- 실측에서 결함 1건(Broker와 같은 컨테이너의 Producer가 재시작 때 함께 종료)을 찾아 고쳤다.
- **미검증:** 소비 도중 ClickHouse 재시작 시 중복이 생기는지.

## Phase 4 — Analytics Layer & Dashboard (2027-01)

- [x] ClickHouse Materialized View — `clickhouse/migrations/004_analytics_layer.sql`: `wafer_yield`, `wafer_yield_enriched`, `yield_daily`, `defect_pareto_daily`, `sensor_hourly_stats`(층별 합계 일치 확인)
- [x] PostgreSQL ↔ ClickHouse Join 전략과 Benchmark — 서버 XML Dictionary(`lot_dict` 등) vs 쓰기 시점 비정규화 vs Rollup. 같은 결과에서 657 ms → 20 → 8.1 → 4.2 ms. architecture.md §8은 **혼합**으로 확정
- [x] Grafana Analytics Dashboard — Yield Trend, Defect Pareto, Top Defect Pattern Trend, Equipment Trend, Sensor Trend(장비·센서 변수), AI 패널. `grafana/build_dashboard.py --verify`로 패널 10개 쿼리 검증
- [x] `performance.md` 기록 — [`benchmark/2026-11-12-analytics-layer.md`](benchmark/2026-11-12-analytics-layer.md)

**Exit criteria:** 충족(2026-11-12). Kafka → `sensor_events` → `sensor_hourly_stats` → Grafana Sensor Trend로 End-to-end 조회가 된다. Join 전략에 실측 숫자가 있다.
Yield Trend의 날짜는 Synthetic Lot 날짜이고, lot_code 순서 효과가 섞여 있다(Phase 5 분석 참고). 날짜별 변화를 공정 변화로 해석하지 않는다.

## Phase 5 — AI Insight / Decision Support Layer (2027-02)

- [x] Sensor ↔ Yield/Defect 분석 — `analytics/sensor_analysis.py`, `analysis/phase5_sensor_analysis_report.md`.
  - 이상 탐지: 3/3, 오탐 0.
  - 음성 대조군: 단순 비교에서 보인 +4~5%p는 시간 교란(Synthetic 시간축과 lot_code 순서의 상관 r = 0.32)이었다. 이중차분으로는 3개 시나리오 모두 0을 포함했다.
- [x] `ai_insight`(PostgreSQL 009, 제약으로 규칙 강제) + Generator(`insight/`).
  - 구성: Context → Provider → 근거 검증·용어 Lint·코드 기반 confidence → 저장.
  - Claude Provider(`claude-opus-5-5`, 구조화 출력)는 구현과 테스트만 했다. **실행은 비용 승인 대기.** 스케줄 Job 등록은 하지 않았다(수동 실행).
- [x] Grafana AI 패널 — "Candidate Causes — Requires Verification", 끌 수 없는 검증 배지, 최신 요약
- [~] 첫 수동 평가 — `analysis/phase5_ai_insight_evaluation.md`. 규칙 기반 Provider(`offline-rule-v1`)로 주입 3건 모두 정확한 장비·센서·구간의 Candidate를 냈다. **LLM 평가는 미실시**
- [~] 문서 최신화 — 이 로드맵, ADR-011·013, ai-insight.md, data-dictionary, architecture, runbook을 갱신했다.

**Exit criteria:** **부분 충족.** 주입 이상 징후를 정확히 짚는 근거 연결 Candidate 레코드(`ai_insight.insight_id = 1`)는 있다. 다만 생성자가 LLM이 아니라 규칙 기반이다. "AI" Insight 기준으로는 Claude Provider를 실행·평가해야 충족된다.

## Phase 5b — 공정 흐름 · 장비 이상 · Synthetic 수율 영향 (2026-11-12 추가)

목표: 공정 흐름(Route)을 모델링하고, 장비 이상 조건에 따라 Synthetic 수율 손실이 어떻게 변하는지, 개선 가설의 효과와 한계는 무엇인지 비교한다. **실제 FAB 수율 개선을 주장하지 않는다.**

- [x] ADR-014 Synthetic Route `R-SYN-6`(PHOTO→ETCH→DEPO→CMP→IMPL→FURN, 단순화 가정).
  - PostgreSQL 010 — `process_route`, `route_step`(반복·순서 변경 지원), `lot_step_history`, `synthetic_dataset`, `data_quality_issue`, 검증 뷰 2개.
  - `process/generate_route.py`: 결정적 FIFO 배정, v1 장비 고정. 겹침·순서 위반 0, 재생성 해시 일치.
- [x] 센서 v1 보존 + v2 별도 생성.
  - v1은 `sensor_events.v1`로 등록했다. 2025-02-03 부재와 2025-02-04 부분 유실(68,054건)은 `data_quality_issue`에 기록했다.
  - v2는 ClickHouse 005, Topic `sensor-events-v2`, `streaming/sensor_v2.py`. 2025-01 2,053,095건, 유실·중복 0.
- [x] ADR-015 Lot 단위 Synthetic 수율 영향.
  - ClickHouse 006 — `synthetic_yield_scenario`, `synthetic_yield_effect`, 뷰 `wafer_yield_scenario`.
  - `process/synthetic_yield.py`. 실제 Yield 체크섬 불변, 경계 위반 0.
- [x] 시나리오 비교 — `analytics/route_scenario_analysis.py`, `analysis/phase5b_route_synthetic_yield.md`.
  - 비교 대상: baseline / anomaly / 민감도 ×0.5·×2 / 격리 가설(대응 지연 0·4·12·24h).
  - 실제 Yield 음성 대조군과 정답 없는 원인 후보 평가를 함께 냈다.
- [x] 독립 코드 리뷰(Codex). 영역마다 마지막 라운드가 clean이다.
  - 실제 호출은 리뷰 A·A2·B·C 4회, 예산(envelope) 재리뷰 7회로 총 11회다.
  - 지적 22건(High 2, Medium 16, Low 4) 중 기각은 0건이다.
- [ ] ADR-014·015 Accepted 전환(사용자 승인 대기 — 두 ADR 모두 전환을 제안해 둠)

**Phase 5b 종료 기준 (2026-11-12 확정).** 모두 충족해야 종료한다.
1. **필수 테스트:** DIP 전체 테스트와 하네스 테스트가 통과한다.
2. **실제 데이터 불변:** `wafer_yield`·`lot`·센서 v1 체크섬이 생성 전 값과 같다.
3. **독립 리뷰:** 코드 영역(Route / 센서 v2·Synthetic 수율 / 분석)마다 독립 리뷰의 마지막 라운드가 clean이다.
   - 예외: 리뷰 예산을 다 쓰고도 clean이 아니면, 남은 항목을 심각도와 함께 "알려진 미해결"로 기록하고 종료할 수 있다.
   - 단, High 이상이 남아 있으면 종료하지 않는다.
   - **재리뷰 상한:** 영역당 추가 예산은 1개(최대 2회)까지다. 무제한으로 반복하지 않는다.
4. **ADR:** ADR-014·015 내용이 구현·검증 결과와 일치한다. Accepted 전환은 사용자 승인으로만 한다.
5. **Git:** 기능 브랜치에 로컬 커밋한다. Push는 별도 승인이다.
6. **이번에 하지 않는 것:** 새 하네스 기능, 추가 Synthetic 모델 확장(아래 2차 후보).

- [ ] **2차 후보 — 범위 미승인(실행하지 않음).** 기존 계획과의 관계:
  - 격리 시 재배정·처리량 비용: ADR-015 Trade-off "Follow-up"과 계획 원장 `decision_needed`(격리 가설 한계)에 대응한다. Route 생성기(ADR-014)를 다시 돌려야 하므로 새 데이터셋 버전이 필요하다.
  - Edge 위치 손실 모델: ADR-015 결정 3 "확장 구조"의 2차 단계다. 스키마는 `effect_model` 열로 준비돼 있다. `die_grid` 좌표를 읽는 새 생성 로직이 필요하다.
  - 탐지 기준선 개선: Phase 5b 분석에서 High 후보 Recall이 0.5에 그친 원인이다. 쿼리 007(v1)·008(v2)의 이동 기준선이 이상 값을 흡수한다. Phase 5 AI Insight 입력에도 영향이 있다.

## Phase 6 — Hardening & 포트폴리오 완성도 (2027-03)

- [~] Before/After Benchmark를 동반한 성능 튜닝
  - 2026-11-12: Phase 5b 쿼리 기준선을 쟀다. 병목은 없었다. 시나리오 집계만 −31% 개선했다([`benchmark/2026-11-12-phase5b-queries.md`](benchmark/2026-11-12-phase5b-queries.md)).
  - 남은 것: ClickHouse vs TimescaleDB 비교(ADR-001이 약속한 측정), 동시 부하.
- [ ] 현실적인 장애 시나리오(Kafka 다운, ClickHouse Disk 압박, Consumer Lag)에 대해 `runbook.md` 완성
  - 남은 실험은 데이터를 새로 쓰거나 컨테이너를 재시작한다. 사용자 승인 뒤에 진행한다.
- [x] 프로젝트 외부인이 따라올 수 있도록 README/architecture 문서 재검토
  - 2026-11-12: README(진행 상태, 실제·Synthetic 구분, Quick Start, 저장소 구조), architecture §11, `requirements.txt`.
- [~] 설명 연습: 모든 ADR을 2분 안에 말로 설명할 수 있는가?

**마일스톤: Portfolio-ready 상태**(외부에 설명할 수 있는 완성도).

## Phase 7 — Stretch / Ongoing (2027-04 이후)

"Portfolio-ready"에 필수는 아니고, 관심사에 따라 진행:

- [ ] Scale-out 실험 (Multi-broker Kafka, ClickHouse Cluster) — 비용 발생, `CLAUDE.md`에 따른 승인 필요
- [ ] 반도체 도메인 너머로 일반화 (하드코딩된 Wafer/Lot 용어 대신 설정 기반 도메인 모델)
- [ ] 실제 Fab Protocol(SECS/GEM) 탐색 — 반드시 구현하지는 않는 Research Spike
- [ ] Cloud 배포가 발생하면 비용/운영 문서화
- [ ] **Orchestration(예: Airflow) — 진짜 반복/주기적 Batch 요구사항이 생겼을 때만** (예: 실제로 스케줄에 맞춰 도착하는 새 데이터 소스, Incremental Reprocessing 필요). 선제적으로 계획하지 않음 — → [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md).

## 명시적 Non-goal (현재 기준)

- 범용 Multi-tenant SaaS 제품을 만들지 않습니다.
- Production 등급 HA/DR을 목표하지 않습니다 — 조용히 무시하지 않고 알려진 한계로 문서화합니다 (→ `runbook.md`).
- 특정 Phase가 명시적으로 요구하기 전까지 특정 Cloud Provider에 얽매이지 않습니다 (비용 발생 시 어차피 승인 필요 — → `CLAUDE.md`).
- WM-811K를 위한 반복/오케스트레이션 Batch Pipeline을 만들지 않습니다 — 1회성 Historical Seed Load이지 Live Batch Feed가 아닙니다. → [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md).
