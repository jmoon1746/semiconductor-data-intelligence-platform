# Data Intelligence Platform

AI 기반 데이터 분석 및 Engineering Decision Support 플랫폼

Historical Data와 Synthetic Streaming Data로 PostgreSQL, Kafka, ClickHouse, Grafana, AI Insight Layer를 설계하고 검증하는 Data Engineering 포트폴리오 프로젝트입니다. 약 1년 계획으로 Claude Code와 협업하며 진행하고 있습니다.

핵심은 저장된 데이터를 **Analytics, Insight, Engineering Decision Support**로 바꾸는 일과, 분석 결과를 엔지니어가 판단에 쓸 수 있는 형태로 요약하는 AI 계층입니다. 두 데이터 소스(Historical Dataset, Synthetic Streaming Generator)는 그 재료입니다.

**진행 상태 (2026-11-12 기준):** Phase 0~4와 5b는 구현과 검증을 마쳤습니다. Phase 5는 일부 완료했고, Phase 6(Hardening, 문서와 검증을 보강해 완성도를 높이는 단계)을 진행하고 있습니다.
- Phase 2: 첫 Yield·Defect 분석.
- Phase 3: Sensor Generator → Kafka → ClickHouse. 2025-01 약 295만 건을 유실·중복 없이 적재했고, 장애 상황도 실측했습니다.
- Phase 4: Materialized View(MV) 기반 Analytics 계층, Join 전략 Benchmark, Grafana.
- Phase 5: AI Insight 파이프라인·검증·Grafana. 규칙 기반 Provider로 주입한 이상 징후 3건을 모두 찾았습니다. Claude(LLM) Provider는 아직 실행하지 않았습니다.
- Phase 5b: Synthetic 공정 Route(6단계), Route 단계 기반 센서 v2, Lot 단위 Synthetic 수율 영향 시나리오와 비교 분석. 마지막 독립 리뷰 라운드에서 영역별로 남은 지적이 없었습니다.

**실제 데이터와 Synthetic 데이터를 구분합니다.** 실제 데이터는 WM-811K 웨이퍼 맵과 거기서 계산한 Yield뿐입니다. 장비, Recipe, 공정 Route, 센서 값, 수율 손실 시나리오는 모두 Synthetic이며, 그 결과는 실제 FAB 성과가 아닙니다.

설계 결정을 기록한 문서(ADR, Architecture Decision Record) 가운데 011·013·014·015는 아직 Proposed(확정 전) 상태입니다. 상세 현황은 [`docs/roadmap.md`](docs/roadmap.md)에 있습니다.

## 왜 이 프로젝트를 하는가

저는 3년 차 Database Engineer(PostgreSQL / EDB Postgres Advanced Server)이며, Data Engineering과 AI Engineering으로 역량을 확장하고 있습니다. 작은 데모들을 나열하는 대신, 다음과 같은 질문에 근거를 가지고 답할 수 있는 하나의 일관된 시스템을 만드는 것이 목표입니다.

- 왜 단순 polling이 아니라 Kafka인가? (→ [ADR-001](docs/decisions/001-core-tech-stack.md))
- 왜 PostgreSQL 하나로 다 처리하지 않고 ClickHouse를 함께 쓰는가?
- 왜 Historical Data Load와 Streaming을 분리했는가? (→ [ADR-002](docs/decisions/002-historical-data-load-not-recurring-batch.md))
- 왜 Alert가 아니라 Analytics와 Insight인가? (→ [ADR-003](docs/decisions/003-analytics-platform-scope.md))
- AI Insight Layer는 어떻게 근거 없는 말을 지어내지(hallucination) 않도록 설계했는가? (→ [`docs/ai-insight.md`](docs/ai-insight.md), [ADR-004](docs/decisions/004-ai-insight-decision-support-not-automation.md), [ADR-006](docs/decisions/006-ai-insight-generator-stored-results.md))
- 실제 성능은 어떻게 나오고, 왜 그런가?
- AI를 어떻게 활용했고, 어디까지가 사람의 판단이었는가? (→ [`docs/ai-collaboration.md`](docs/ai-collaboration.md))

Example Domain은 **반도체 웨이퍼 제조**입니다. 다만 아키텍처는 반도체나 제조업에만 맞춘 것이 아니고, 다른 도메인에도 쓸 수 있는 **범용 AI 기반 데이터 분석 아키텍처**를 목표로 합니다.

약 1년 로드맵과 현재 진행 단계는 [`docs/roadmap.md`](docs/roadmap.md)를 참고하세요.

## Architecture (요약)

```
Historical Dataset (WM-811K) ─→ Historical Loader (one-time) ─┐
                                                                 ├─→ ClickHouse ─→ Analytics ─→ AI Insight ─→ Dashboard
Synthetic Sensor Generator ─→ Kafka ─→ Analytics Pipeline ─────┘
Metadata (Equipment/Product/Recipe/Lot/Config) ─────────────────────────────────→ PostgreSQL ───────↗

Phase 5b (전부 Synthetic, 실제 Yield는 읽기만 함):
Lot ─→ Process Route 이력 (PostgreSQL) ─→ 센서 v2 (Kafka → ClickHouse) ─→ 이상 탐지
                                    └──→ Synthetic 수율 영향 시나리오 (ClickHouse) ─→ 시나리오 비교 분석
```

Kafka는 Streaming/Event-Processing 아키텍처를 보여주려고 넣었습니다. 실시간 데이터 수집이나 Alert/Monitoring 제품을 만드는 것은 이 프로젝트의 범위가 아닙니다 (→ [ADR-003](docs/decisions/003-analytics-platform-scope.md)). **AI Insight Layer는 Analytics 결과를 엔지니어가 읽을 수 있는 Insight와 Candidate Cause로 요약합니다. 생성한 Insight는 기록으로 저장하지만, 원본 데이터와 분석 데이터를 수정하거나 스스로 조치하지 않습니다.**

전체 근거와 다이어그램은 [`docs/architecture.md`](docs/architecture.md)에 있습니다.

## Quick Start

로컬에서 PostgreSQL, ClickHouse, Kafka, Grafana를 Docker로 띄웁니다. Python은 3.9 이상이고 의존성은 [`requirements.txt`](requirements.txt)에 있습니다.

```bash
cp .env.example .env    # 값을 채운다
docker compose up -d
docker compose ps        # 서비스가 모두 healthy인지 확인

./scripts/migrate.sh postgres apply     # Metadata Schema 적용
./scripts/migrate.sh clickhouse apply   # Analytics Schema 적용
./scripts/kafka_topics.sh apply         # Topic 생성 (자동 생성은 꺼져 있음)
```

데이터 적재와 생성, 분석 실행 순서는 [`docs/runbook.md`](docs/runbook.md)의 "로컬 환경"에 있습니다. WM-811K 원본 파일은 저장소에 없으므로 직접 내려받아 `data/raw/`에 둬야 합니다. Grafana는 http://127.0.0.1:3000 에서 열립니다.

테스트는 대부분 DB 없이 돕니다.

```bash
python3 -m unittest process.test_route process.test_generate_route process.test_synthetic_yield
for d in analytics streaming ingestion insight; do python3 -B -m unittest discover -s $d -p "test_*.py"; done
```

`process.test_generate_route`의 일부와 `analytics`의 쿼리 008 테스트는 로컬 DB가 있을 때만 실행되고, 없으면 건너뜁니다.

Host의 기존 PostgreSQL(5432)과 충돌하지 않도록 Docker PostgreSQL은 Host `15432` Port를 씁니다. 버전 선택 이유, Port/Volume/Network 구성, Health Check, Persistence, Troubleshooting 등 전체 내용은 [`docs/environment.md`](docs/environment.md)를, 스키마 자체는 [`docs/data-dictionary.md`](docs/data-dictionary.md)(SSOT)를 참고하세요.

## Data

- **Historical Seed Data (1회성 적재):** [WM-811K Wafer Map dataset](http://mirlab.org/dataSet/public/) — 실제 웨이퍼 결함 패턴 데이터, 811,457장(약 21.3%만 라벨링됨, 실측 확인. [`docs/domain-model.md`](docs/domain-model.md) 참고). 테스트/분석용 참조 데이터로 한 번만 적재하며, 반복 수신되는 피드가 아닙니다 (→ [ADR-002](docs/decisions/002-historical-data-load-not-recurring-batch.md)).

  이 데이터셋의 License(Copyright 2015 Jyh-Shing Roger Jang)는 재배포/가공을 허용하되 아래 인용을 요구합니다:
  > Ming-Ju Wu, Jyh-Shing Roger Jang, and Jui-Long Chen, "Wafer Map Failure Pattern Recognition and Similarity Ranking for Large-Scale Data Sets," in IEEE Transactions on Semiconductor Manufacturing, vol. 28, no. 1, pp. 1-12, Feb. 2015, doi: 10.1109/TSM.2014.2364237.
  >
  > MIR-WM811K: Dataset for wafer map failure pattern recognition, 2015. http://mirlab.org/dataset/public/
- **Streaming(Synthetic):** 이 프로젝트에서 만든 Sensor Generator가 Time-Series Sensor Event를 생성합니다. 실제 Fab 장비에서 측정한 값이 아니라 설계 가정에 따른 합성 값입니다.
- **공정 Route와 수율 영향(Synthetic):** 6단계 Route 이력과 Lot 단위 수율 손실 시나리오도 합성입니다. 실제 Yield 테이블은 바꾸지 않고 별도 테이블과 뷰에 둡니다([ADR-014](docs/decisions/014-synthetic-process-route.md), [ADR-015](docs/decisions/015-synthetic-yield-impact-layer.md)).

## Tech Stack과 선택 이유

| Layer | 선택 | 이유 (요약) |
|---|---|---|
| Metadata / OLTP | PostgreSQL | Equipment/Product/Recipe/Lot의 관계적 무결성; 기존 DB Engineer 역량을 제대로 된 데이터 모델링으로 확장 |
| Time-series / OLAP | ClickHouse | 대용량 Sensor Event, Yield/Defect 집계 처리 |
| Streaming transport | Kafka | Streaming/Event-Processing 아키텍처 증명; Raw Ingestion과 계속 진화하는 Analytics 로직을 Decoupling |
| Analytics | ClickHouse Materialized View | AI Insight Layer와 Dashboard가 읽는 Yield/Defect/Sensor 집계 계층. [`docs/architecture.md`](docs/architecture.md) §Analytics Pipeline 참고 |
| AI Insight (제품 기능) | Claude API | Analytics 결과를 엔지니어가 읽을 수 있는 Insight + Candidate Cause로 요약. 자동화가 아닌 Decision Support. [`docs/ai-insight.md`](docs/ai-insight.md) 참고 |
| Visualization | Grafana | Analytics Dashboard(Trend, Pareto) + AI Summary panel |
| AI-assisted development (프로세스) | Claude Code | 구현, 코드 리뷰, 문서화, 테스트 생성. [`AI_ENGINEERING.md`](AI_ENGINEERING.md) 참고 |

각 선택의 Trade-off 분석은 [`docs/decisions/`](docs/decisions/)의 ADR에 있습니다. 선택한 것과 함께 기각한 선택지와 그 이유도 적었습니다.

## Repository 구조

```
├── CLAUDE.md              # 이 저장소에서 AI와 협업하는 규칙
├── AI_ENGINEERING.md      # AI 협업 철학
├── docker-compose.yml     # PostgreSQL, ClickHouse, Kafka, Grafana 로컬 개발 환경
├── .env.example           # 환경변수 템플릿 (실제 값은 .env, Git에 커밋되지 않음)
├── docs/
│   ├── architecture.md
│   ├── roadmap.md
│   ├── domain-model.md      # WM-811K 데이터 조사(실측), Domain 이해, Logical Model, ERD
│   ├── data-dictionary.md   # Single Source of Truth — 모든 실제 스키마의 기준
│   ├── data-model.md         # Superseded, 설계 초기 추론만 남음 (data-dictionary.md 참고)
│   ├── environment.md       # 로컬 개발 환경 실행/검증 가이드
│   ├── ai-insight.md        # AI Decision Support Layer 설계
│   ├── performance.md
│   ├── runbook.md
│   ├── glossary.md
│   ├── ai-collaboration.md
│   └── decisions/           # ADR
├── postgres/
│   ├── init/                 # Container 최초 기동 시 실행되는 초기화 SQL
│   └── migrations/           # Metadata Schema Migration (ADR-008: 순수 SQL + 추적 테이블)
├── clickhouse/
│   ├── init/                 # Container 최초 기동 시 실행되는 초기화 SQL
│   └── migrations/           # Analytics Schema Migration
├── ingestion/                 # WM-811K historical (one-time) loader
├── streaming/                 # 센서 Generator v1(sensor_generator.py), v2(sensor_v2.py), 점검 스크립트
├── process/                   # Synthetic 공정 Route 생성기, Synthetic 수율 영향, 롤백 SQL(process/sql/)
├── analytics/                 # 분석 스크립트와 쿼리(analytics/queries/)
├── analysis/                  # 분석 산출물(보고서 .md, .csv, 정답 시나리오)
├── insight/                   # AI Insight Generator (analytics 읽기 → Provider 호출 → insight 기록 저장)
├── grafana/                   # Datasource·Dashboard provisioning, 대시보드 생성 스크립트
└── scripts/
    ├── migrate.sh             # Migration 적용/상태 확인 스크립트 (ADR-008)
    ├── kafka_topics.sh        # Kafka Topic 정의
    └── streaming_failure_drill.sh
```

## Background

- Database Engineering 경험: PostgreSQL 계열 DB 전환 프로젝트에서 데이터 추출·변환·적재, 분산키·파티션 설계, 정합성 검증을 담당했습니다. SAP ASE → EDB 이관과 Snowflake → WarehousePG(Greenplum) DW 전환을 수행했습니다.
- 이 프로젝트는 그 기반을 Data Engineering(Streaming Pipeline + Historical Data Load), AI Engineering(AI-assisted development 프로세스), Manufacturing Analytics(Yield/Defect/Lot 분석)로 확장합니다.

## License

아직 정하지 않았습니다. 라이선스를 명시하기 전까지는 이 저장소의 코드를 재사용하거나 재배포할 수 있는 허락을 주지 않습니다. WM-811K 데이터셋의 이용 조건은 위 Data 항목의 원 저작자 License를 따릅니다.
