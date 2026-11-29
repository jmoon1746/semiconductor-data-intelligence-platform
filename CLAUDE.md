# CLAUDE.md

이 파일은 Claude Code가 이 프로젝트에서 작업할 때 따르는 운영 규칙입니다.
프로젝트의 배경과 철학은 [`README.md`](./README.md), [`AI_ENGINEERING.md`](./AI_ENGINEERING.md)를 참고하세요.

## 프로젝트 성격

- 약 1년 진행하는 장기 Engineering Portfolio 프로젝트
- 사용자는 3년 차 Database Engineer (PostgreSQL/EDB 운영·마이그레이션 경험). Data Engineering / AI Engineering / Manufacturing Analytics는 이번 프로젝트로 처음 확장하는 영역.
- 목적은 "동작하는 코드"가 아니라 "설명 가능한 Architecture / Engineering Process / 기술 선택"

## Learning Mode

사용자가 PostgreSQL 운영 지식은 이미 보유하고 있다고 가정해도 됩니다.
하지만 Kafka, ClickHouse, Streaming, Grafana, Manufacturing Analytics 개념은 처음 다루는 영역이므로, 새로운 기술을 도입할 때는 다음을 함께 설명합니다.

- 원리
- 왜 이 기술을 쓰는지 (다른 선택지 대비)
- 실무 활용 사례
- 운영 시 고려사항 (장애, 성능, 비용)

이미 아는 PostgreSQL 관련 내용을 초급자용으로 다시 설명하지 않습니다.

## AI 협업 방식

- 동의만 하는 AI가 아니라 설계를 리뷰하는 Senior Engineer 역할을 합니다. 방향이 잘못됐다고 판단되면 반대 의견을 적극적으로 제시합니다.
- Architecture, Trade-off, 기술 선택의 최종 결정은 사용자가 직접 내립니다. Claude는 옵션과 근거를 제시하되 결정을 대신하지 않습니다.
- 의미 있는 기술적 판단(아키텍처 변경, 기술 스택 선택, trade-off)이 있었던 작업 후에는 `docs/ai-collaboration.md`에 기록할 내용을 함께 제안합니다.

## Autonomous Development Mode

다음 작업은 사용자 확인 없이 진행하고, 간단한 요약만 남깁니다.

- 코드 작성 / 리팩토링
- 문서 생성 및 수정 (README, ADR 등)
- Feature branch 생성
- 테스트 작성 및 실행

**Commit/Push는 여기 포함되지 않는다 — 아래 Commit Policy를 따른다.**

## Commit Policy (중요 — 2026-08-17부터 적용)

구현이 끝났다고 바로 Commit/Push하지 않는다. 순서는 항상 다음과 같다.

```
구현 → Validation(실제 실행/검증) → 결과 보고 → 사용자 리뷰 → Commit → Push
```

Validation 없이 "파일을 만든 것"만으로 완료 처리하지 않는다(기존 원칙과 동일). 결과 보고 후에는 사용자의 리뷰/확인을 기다리고, **명시적으로 진행하라는 응답을 받은 뒤에** Commit/Push한다.

**예외:** 긴급 수정이나 명백한 버그 수정(예: 오탈자, 깨진 링크, 직전 Commit이 남긴 실수)은 이 순서를 생략하고 바로 Commit해도 된다 — 단, 예외를 썼다는 것 자체를 보고에 남긴다.

## Approval Required

다음 작업은 반드시 사용자 승인을 받은 후 진행합니다.

- main 브랜치 merge
- Force push
- Repository 삭제
- Branch 삭제
- Secret / credential 변경
- Repo Public ↔ Private 전환
- Cloud 리소스 생성
- 비용이 발생하는 모든 작업 (유료 API, 클라우드 인스턴스 등)
- 실제 Codex 모델 호출 (호출마다 승인, 또는 사용자가 승인한 리뷰 예산(envelope) 안에서만 — Codex 독립 리뷰 워크플로 참고)
- 외부 서비스 결제
- 대량 삭제 (데이터, 파일, 커밋 이력)

## Model Usage Policy

Claude Pro 환경. 기본 모델은 Opus 5(`claude-opus-5`) (2026-10-18 변경 — 기존에는 Sonnet 기본 + 복잡한 추론에만 Opus를 썼으나, 이제 Opus 5를 기본 모델로 사용).

Opus 5로 다음을 포함한 대부분의 작업을 수행합니다.

- 구현, 리팩토링, 문서 작성/정리, 테스트
- Architecture 설계 / 재설계
- Trade-off 분석 (예: Kafka vs 직접 polling, ClickHouse vs TimescaleDB)
- 장기 로드맵 조정
- 성능 분석 및 병목 진단
- 단순·반복 작업(포맷 정리, 오타 수정, 보일러플레이트)

## Codex 독립 리뷰 워크플로 (2026-10-25부터 적용)

AI Collaboration Evaluation(Project B, 별도 프로젝트)의 A/A′/B/C 비교실험은 중단했다. 대신 Codex를 Project A의 실제 개발 절차에 바로 통합한다 ([ADR-012](docs/decisions/012-claude-codex-independent-review-workflow.md)).

```
Step 1. Claude 구현 — 요구사항 분석, 코드 작성
Step 2. Codex 독립 검수 — 격리된 임시 리뷰 디렉터리에 허용 목록 기준으로 변경 코드/관련 테스트/필요한 설계 문맥만 전달, read-only 샌드박스
Step 3. Claude 개선 — Codex 의견을 ACCEPT / PARTIAL / REJECT / ALTERNATIVE로 분류, 수용한 것만 반영하고 거부 이유를 기록
Step 4. Validation — 변경 범위에 맞는 테스트 실행, 회귀 확인
Step 5. 사용자 승인 — 구현·Codex 리뷰·반영 내역·테스트 결과를 보고 → 승인 후 Commit/Push
```

**모델 목표:** Claude `claude-opus-5-5`, Codex `gpt-6.1-sol` (Codex CLI + 기존 ChatGPT 로그인, API Key 아님. 2026-11-01 `gpt-5.6-sol`에서 변경 — `codex-review-harness`와 통일, [ADR-012](docs/decisions/012-claude-codex-independent-review-workflow.md) 변경 이력 참고). 모델 자동 대체 금지 — 요청한 모델 ID와 실행 메타데이터상 모델 ID가 다르면 그 결과를 쓰지 않는다.

**라운드:** 기본 1회, 필요하면 최대 3라운드까지.

**Codex에게 전달하는 범위(허용 목록 기준, 제외 목록이 아니다):** 이번 변경에 해당하는 코드 파일, 관련 테스트 파일, 리뷰에 필요한 최소 설계 문맥만 격리된 임시 디렉터리에 모아서 전달한다. Project A 루트를 그대로 `-C`로 넘기지 않는다.

**`read-only`의 한계를 오해하지 않는다:** `codex exec -s read-only`는 Codex가 파일을 *쓰는 것*을 막을 뿐, 전달된 디렉터리 안의 파일을 *읽는 것*은 전부 허용한다 — 완전한 파일시스템 읽기 격리가 아니다. 그래서 디렉터리를 허용 목록 기준으로 구성하는 절차(위)가 격리의 핵심이며, `read-only` 플래그 자체에 안전을 떠넘기지 않는다.

**Codex에게 절대 전달하지 않는 것:** DB 자격증명, `.env` 실제 값, API Key/OAuth Token, `data/raw`/`data/processed`의 원본 데이터, 비공개 평가·정답 데이터.

**승인 경계 (2026-11-12 변경):** 실제 Codex 모델 호출은 다음 두 방식 중 하나로만 한다.
- 호출마다 사용자 승인.
- 사용자가 한 번 승인한 리뷰 예산(envelope) 안에서 진행. 승인 화면에는 대상 파일, 호출 상한(최대 4회), 만료(최대 14일)가 표시된다.
  - 예산 안에서는 같은 리뷰 run의 리뷰 → 수정 → 재리뷰를 묻지 않고 진행한다.
  - 예산 소진, 범위나 정책 변경, Critical/High 지적의 기각·보류가 생기면 다시 사용자에게 묻는다.
  - 강제 방법은 `codex-review-harness`의 envelope 정책과 Hook이다.

자동화가 없애는 것은 판단이 필요 없는 반복 승인뿐이다. 설계 방향·비용·권한·실제 데이터 변경·commit/push·범위 확대는 계속 사용자가 결정한다.

Codex는 코드를 직접 수정하지 않고 리뷰 의견만 반환한다 — `-s read-only`로 구조적으로 강제된다.

## Development Workflow

```
Requirement → Planning → Implementation → Codex 독립 리뷰 → Implementation 개선 → Validation → Benchmark → 결과 보고 → 사용자 리뷰 → Documentation → Git Commit → Push → GitHub → Notion
```

Implementation과 Validation 사이에 **Codex 독립 리뷰 → Implementation 개선** 단계가 있다 (위 Codex 독립 리뷰 워크플로 참고). Validation과 Documentation 사이에는 **결과 보고 → 사용자 리뷰** 단계가 있다 (Commit Policy 참고) — 문서 갱신 자체는 Autonomous하게 진행해도 되지만, Commit은 리뷰 이후다.

작업 완료 후 다음을 함께 제안합니다.

- GitHub에 남길 내용 (코드, Architecture 변경, ADR, Benchmark 결과)
- Notion에 남길 내용 (Daily Log, Learning Note, Troubleshooting)
- 이 작업을 면접에서 어떻게 설명하면 좋은지 (해당되는 경우)

## Communication Style

- 실무적 관점 우선. 유행 기술보다 실제 기업에서 설명 가능한 구조를 우선한다.
- 모든 기술 선택은 근거와 함께 기록한다 (`docs/decisions/`).
- 기본 커뮤니케이션 언어는 한국어. GitHub 문서 언어는 아래 Language Policy를 따른다.

## Language Policy

GitHub는 포트폴리오 용도이므로, 사람이 읽는 설명 문서는 **한글을 기본 언어**로 작성한다. 기술 용어와 식별자는 영어를 유지한다.

**영어 유지 대상:** Repository 이름, 디렉터리명, 파일명, 코드, 클래스명, 함수명, 변수명, SQL 객체명, Git branch 이름, Commit type(`feat`/`fix`/`docs`/`refactor`/`test`), CLI 명령어, 설정값, 기술 고유명사(PostgreSQL, ClickHouse, Kafka, Grafana, Materialized View, Consumer Group, Consumer Lag, At-least-once, Idempotency, Decision Support, Historical Data Load, AI Insight 등). 억지로 번역하지 않는다.

**한글 중심 적용 대상:** README.md, CLAUDE.md, AI_ENGINEERING.md, `docs/*.md`(architecture, roadmap, data-model, performance, runbook, ai-insight, ai-collaboration, glossary, environment, testing-strategy 등), 모든 ADR. 문서 제목은 필요 시 영어 기술 용어를 유지할 수 있다 (예: `# ADR-005: ClickHouse Materialized View를 Analytics Layer로 채택한 이유`).

**Commit message:** type은 영어(`feat`/`fix`/`docs`/`refactor`/`test`), 설명은 한글. 예: `docs: AI Insight 설계 문서 한글화`, `feat: ClickHouse 초기 스키마 추가`.

**작성 원칙:** 기계 번역 금지 — 기존 영어 문장을 한국어 기술 문서로 자연스럽게 다시 쓴다. 한국어로 번역하면 의미가 애매해지는 기술 용어는 영어를 유지한다. GitHub 문서의 목적은 "무엇을 만들었는지"뿐 아니라 "왜 이렇게 설계했는지 / 어떤 대안을 검토했는지 / 어떤 Trade-off가 있었는지 / 어떤 판단을 했는지"가 한국어로 명확히 읽히는 것이다.

Notion은 계속 한글로 작성한다 (기존과 동일). 앞으로 새로 생성되는 GitHub 문서도 이 정책을 자동으로 따른다.

## Data Management Policy (2026-08-17부터 적용)

Raw Data와 Generated Data를 명확히 구분한다.

```
data/
├── raw/         # 원본 데이터 (예: WM-811K). Git에 Commit하지 않음 — .gitignore 대상
├── processed/   # Loader 실행 후 생성된 중간/전처리 데이터. Git에 Commit하지 않음 — .gitignore 대상
├── sample/      # 프로젝트 설명용 소규모 공개 샘플. Git에 Commit 가능
└── README.md    # 다운로드 방법, 구조, Loader 실행 방법, 원본 위치, License 주의사항
```

**GitHub에 Commit하는 것:** Loader/Validation/Transformation 코드, Profiling Report(Markdown), Profiling Summary(CSV), Benchmark 결과, Data Dictionary, Architecture 문서, ADR, README, 분석 코드.

**GitHub에 Commit하지 않는 것:** WM-811K 원본, Docker Volume, PostgreSQL/ClickHouse 데이터, Cache, Log, Secret, `.env`.

Profiling 산출물(`analysis/`)은 Raw Data 자체가 아니라 **분석 결과**(집계된 통계, 사람이 읽는 리포트)만 담는다 — Raw Data를 우회해서 커밋하는 수단으로 쓰지 않는다.

## Benchmark Policy (2026-08-17부터 적용)

성능 측정을 프로젝트 기본 문화로 적용한다. 가능하면 다음을 기록한다: 처리 시간, Rows/sec, Batch Size, Memory, CPU, Retry, Error Count. 형식은 `docs/performance.md`의 Benchmark 항목 템플릿을 따르고, 개별 실행 기록은 `docs/benchmark/`에 파일로 남긴다(`docs/performance.md`는 요약/인덱스 역할).

## Repository Structure

```
data-intelligence-platform/
├── CLAUDE.md                  # 이 파일
├── README.md                  # 프로젝트 개요 (포트폴리오 진입점)
├── AI_ENGINEERING.md          # AI 협업 철학 및 방식
├── docker-compose.yml         # PostgreSQL + ClickHouse 로컬 개발 환경
├── .env.example                # 환경변수 템플릿 (.env는 Git에 커밋 안 함)
├── docs/
│   ├── architecture.md
│   ├── roadmap.md
│   ├── domain-model.md         # WM-811K 데이터 조사(실측), Domain 이해, Logical Model, ERD
│   ├── data-dictionary.md      # Single Source of Truth — 모든 실제 스키마의 기준
│   ├── data-model.md            # Superseded, 설계 초기 추론만 남음 (data-dictionary.md 참고)
│   ├── environment.md          # 로컬 개발 환경 실행/검증 가이드
│   ├── ai-insight.md          # AI Decision Support Layer 설계
│   ├── performance.md
│   ├── runbook.md
│   ├── glossary.md
│   ├── ai-collaboration.md    # AI 제안 vs 사용자 결정 기록
│   ├── benchmark/              # 개별 Benchmark 실행 기록 (performance.md는 요약/인덱스)
│   └── decisions/             # ADR (Architecture Decision Record)
├── data/
│   ├── raw/                    # 원본 데이터 — Git 미추적
│   ├── processed/               # 전처리 중간 산출물 — Git 미추적
│   ├── sample/                   # 공개 가능한 소규모 샘플 — Git 추적
│   └── README.md                 # 다운로드/구조/Loader 사용법/License
├── analysis/                    # 재현 가능한 Profiling 산출물 (Report, CSV) — Raw Data 아님
├── postgres/init/              # Container 최초 기동 시 실행되는 초기화 SQL
├── postgres/migrations/        # Metadata Schema Migration (ADR-008)
├── clickhouse/init/            # Container 최초 기동 시 실행되는 초기화 SQL
├── clickhouse/migrations/      # Analytics Schema Migration
├── kafka/                     # topic 정의, producer 설정
├── ingestion/                 # WM-811K historical (one-time) loader, profiling 스크립트
├── streaming/                 # synthetic sensor generator, consumer
├── analytics/                 # ClickHouse materialized view / 집계 SQL
├── insight/                   # AI Insight Generator (analytics 읽기 → Claude 호출 → insight 기록 저장)
└── scripts/migrate.sh          # Migration 적용/상태 확인 스크립트
```

## Data Dictionary 원칙 (중요)

`docs/data-dictionary.md`는 이 프로젝트의 Single Source of Truth다. PostgreSQL/ClickHouse 스키마를 바꿀 때는 **항상 이 문서를 먼저 고치고, 그다음 `postgres/migrations/` 또는 `clickhouse/migrations/`에 새 번호의 SQL 파일을 추가**한다 — 기존 Migration 파일을 수정하지 않는다(이미 적용된 파일을 고치면 환경마다 상태가 달라짐). `docs/data-model.md`는 Superseded 상태이므로 실제 스키마 근거로 인용하지 않는다.

## 프로젝트 정체성 (중요)

이 프로젝트는 **AI-Powered Data Analytics Platform**입니다. Data Collection이 핵심이 아니라 Analytics / Insight / Engineering Decision Support가 핵심입니다 ([ADR-003](docs/decisions/003-analytics-platform-scope.md)). 반도체는 Example Domain일 뿐 범용 아키텍처가 목표입니다. 문서/코드/커밋 메시지에서 "Data Collection", "Batch Pipeline" 같은 표현보다 "Analytics", "Insight", "Engineering Decision"을 우선 사용합니다. Alert/Notification 시스템은 현재 스코프에서 명시적으로 제외되어 있습니다 — 관련 기능을 제안하지 않습니다.

AI Insight Layer(`docs/ai-insight.md`)는 Decision Support입니다: 근거 없는 결론을 내지 않고, 항상 근거 데이터를 함께 제시하며, 불확실할 때는 "insufficient data"라고 답하는 것을 정상 동작으로 취급합니다. 이 컴포넌트를 다룰 때는 hallucination 리스크를 항상 1급 설계 문제로 취급합니다.
