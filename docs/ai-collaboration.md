# AI Collaboration Log

이 문서는 AI(Claude Code)가 제안한 내용과 사용자가 실제로 내린 최종 결정을 구분해서 기록합니다. 목적은 "AI가 다 했다"가 아니라 "어디까지 AI가 제안했고, 어디서 사람이 판단했는가"를 증거로 남기는 것입니다 (배경: [`AI_ENGINEERING.md`](../AI_ENGINEERING.md)).

## 엔트리 포맷

```
## YYYY-MM-DD — <제목>

**문제 정의:** 무엇을 결정해야 했는가
**AI 제안:** AI가 제시한 옵션과 근거
**검토:** 사용자가 어떻게 검토했는가 (질문, 반박, 추가 조사 등)
**최종 결정:** 무엇으로 정했는가, 누가 결정했는가
**트레이드오프:** 포기한 대안과 그 이유
**회고:** (나중에 되짚어볼 때 추가)
```

---

## 2026-08-08 — 프로젝트 킥오프 및 초기 문서 구조

**문제 정의:** 1년짜리 포트폴리오 프로젝트의 Project Charter를 받고, 아직 구현 전 단계에서 프로젝트 구조·문서 초안·비판적 리뷰를 준비해야 했음.

**AI 제안:**
- 로컬 프로젝트 구조(`postgres/ clickhouse/ kafka/ ingestion/ streaming/ scripts/ docs/decisions/`)와 문서 세트(CLAUDE.md, README.md, AI_ENGINEERING.md, docs/*) 초안
- GitHub 문서(README, architecture, ADR 등)는 포트폴리오 성격상 영어로, 운영/기록 문서(CLAUDE.md, 이 문서)는 한국어로 — **AI 제안, 사용자 확인 필요** (아직 명시적으로 확인받지 않음, 언제든 변경 가능하다고 CLAUDE.md에 명시)
- Kafka/ClickHouse 도입 근거를 architecture.md에 기록하되, "이 토폴로지에 Kafka가 과설계일 수 있다"는 반론도 함께 명시 (동의만 하는 AI가 되지 않기 위함)
- 로드맵을 6개 Phase(~2027-03 "portfolio-ready" 마일스톤)로 분할하고, "약 1년" 표현과 2027년 1분기 마일스톤 사이의 시간축 긴장을 명시적으로 드러냄

**검토:** 사용자가 프로젝트명(Data Intelligence Platform), repo 공개범위(Private로 시작), Notion 최상위 페이지 생성 여부(생성)를 확인. 문서 내용 자체(아키텍처 초안, 스키마 초안, 로드맵 phasing)는 아직 사용자 리뷰 전 — 다음 세션에서 피드백 예상.

**최종 결정:** 사용자가 확정한 것 — 프로젝트명, repo 공개 범위, Notion 구조 생성 여부. AI가 제안했고 아직 사용자 확정 대기 중인 것 — 문서 언어 분리 정책, 로드맵 phasing, 데이터 모델 초안, Kafka 채택 근거.

**트레이드오프:**
- ClickHouse vs. TimescaleDB — 아직 결정하지 않음. architecture.md에 "벤치마크로 결정" 명시, 가정으로 넘어가지 않음.
- PostgreSQL↔ClickHouse 조인 전략(dictionary vs. write-time 비정규화) — 아직 결정하지 않음, Phase 4에서 실측 예정.

**회고:** (구현 시작 후 추가 예정)

---

## 2026-08-08 — WM-811K를 "Batch Pipeline"이 아닌 "Historical Data Load"로 재정의

**문제 정의:** AI의 비판적 리뷰에서 "WM-811K는 정적 데이터셋인데 'Batch Pipeline'이라고 부르는 건 실제와 안 맞는다"는 지적이 나왔고, 두 가지 방향(주기적 배치로 재설계 vs. 1회성 로드로 재정의)을 제시했음.

**AI 제안:** 두 옵션을 동등하게 제시 — (a) 합성 Lot을 만들어 주기적 배치처럼 보이게 만들기, (b) 정직하게 1회성 historical load로 재정의하기. AI 자체는 특정 방향을 강요하지 않았음.

**검토:** 사용자가 실제 사용 목적(테스트/분석용 Historical Seed Dataset)에 근거해 (b)를 선택. "억지로 주기적 Batch Job을 만드는 것보다 실제 필요에 맞는 설계를 우선"한다는 원칙을 명시.

**최종 결정:** WM-811K = 1회성 Historical Data Loader (`ingestion/`), 스케줄러/증분 로드 없음. Streaming(Kafka)만 이 프로젝트의 실제 연속 적재 패턴으로 유지. 관련 문서(architecture.md, roadmap.md, README.md, data-model.md, performance.md, CLAUDE.md) 전체에서 "batch" 표현 수정, [ADR-002](decisions/002-historical-data-load-not-recurring-batch.md) 기록.

**트레이드오프:** Airflow 등 오케스트레이션 경험을 이 프로젝트에서 기본으로는 보여주지 않게 됨 — 실제 반복 요구사항이 생기기 전까지는 도입하지 않기로 함 (억지 요구사항을 만들어 스킬 목록을 채우지 않는다는 원칙). 나중에 필요해지면 별도 ADR로 재검토.

**회고:** (추후 추가)

---

## 2026-08-08 — Manufacturing Data Platform → AI-Powered Data Analytics Platform 전환

**문제 정의:** 사용자가 프로젝트 방향을 재검토 — 핵심이 "데이터 수집"이 아니라 "AI를 통한 분석/Insight/Decision Support"여야 한다고 판단. Kafka/Alert/AI 역할 전반의 재정의가 필요했음.

**AI 제안 (사용자 요청 반영):**
- 아키텍처 다이어그램에 Analytics Pipeline / Analytics(materialized view) / AI Insight / Dashboard 단계 명시적 추가
- Kafka 정당성 재작성 — "실시간 수집"이 아니라 "raw ingestion과 진화하는 analytics 로직의 decoupling + replay" 논리로 교체 (기존 "미래에 alerting consumer 추가" 논리는 Alert 제외 결정과 충돌하므로 폐기)
- **AI 자체 제안(사용자 확인 대기 중):** Analytics Pipeline을 별도 스트림 프로세서(ksqlDB/Flink) 없이 ClickHouse Materialized View로 구현 — ADR-005, Status: Proposed
- `docs/ai-insight.md` 신규 작성 — AI Insight Layer를 "가장 위험도 높은 컴포넌트"로 명시하고, hallucination 완화 설계(근거 인용, 불확실성 인정, 버전관리된 프롬프트, 사후 정확도 추적)를 1급 설계 요소로 포함
- Grafana가 AI를 직접 호출하지 않고, 별도 AI Insight Generator가 주기적으로 결과를 PostgreSQL `ai_insight` 테이블에 저장 → Grafana는 읽기만 하는 구조 제안 (레이턴시/비용/장애격리 이유)
- `AI_ENGINEERING.md`에 "AI-assisted development(메타)"와 "AI Insight Layer(제품 기능)"를 명확히 구분하는 표 추가 — 둘을 혼동하지 않도록

**검토:** 사용자가 프로젝트 목적 재정의(9개 항목)를 명시적으로 지시. AI는 이를 반영하면서 동시에 hallucination 리스크와 Analytics Pipeline 구현 방식(스트림 프로세서 vs. materialized view)에 대해 반론/질문을 제기함 — "동의만 하지 않는" 원칙 적용.

**최종 결정:** 사용자가 확정 — Manufacturing Data Platform → AI-Powered Data Analytics Platform, Alert System 범위 제외, AI Insight = Decision Support(자율 액션 아님), 반도체는 Example Domain일 뿐 범용 아키텍처가 목표. AI가 제안했고 아직 확정 대기 중인 것 — ADR-005(Analytics Pipeline = Materialized View 방식).

**트레이드오프:** 실시간 Alert/Monitoring 역량을 이 프로젝트에서 기본으로는 보여주지 않음 (ADR-003에 기록) — 특정 지원 대상이 이 역량을 중요하게 본다면 별도로 다뤄야 함. AI Insight Layer의 신뢰성 검증(hallucination 방지)이 이제 프로젝트의 가장 큰 엔지니어링 리스크가 됨.

**회고:** (구현 후 추가 예정 — 특히 ADR-005 확정 여부, AI Insight 첫 실측 평가 결과)

---

## 2026-08-08 — AI Insight 상세 설계: 근거 표시, 원인/원인후보 구분, 판단 금지 영역

**문제 정의:** 이전 엔트리에서 AI Insight Layer를 "Decision Support"로 큰 틀만 정했음(ADR-004). 사용자가 구체적인 신뢰성 설계를 명시적으로 요구 — 근거 없는 원인 추론 금지, 출력 포맷, 근거 데이터 표시 방식, hallucination 방지 원칙, "원인" vs "원인 후보" 표현 구분, 신뢰도/검증 필요 표시, AI가 판단하지 말아야 할 영역, Grafana 연동 방식(저장 후 조회 구조 확정, live LLM 호출 제외), 비용/레이턴시.

**AI 제안 → 사용자 확정 (이번엔 사용자가 방향을 직접 지정, AI는 세부 설계로 구체화):**
- `docs/ai-insight.md`를 10개 섹션으로 재구성 (목적/입력/출력포맷/근거표시/hallucination방지/용어구분/신뢰도표시/판단금지영역/Grafana연동/비용레이턴시)
- 출력 포맷을 JSON 스키마로 명시 — `candidate_cause`(never `cause`), `evidence`(실제 값에 연결), `confidence`(모델 자기평가가 아닌 명시적 기준: 독립 근거 2개 이상=high, 1개=medium, 약한 상관관계=low), `verification_needed`(항상 true, 모델이 결정하는 값이 아니라 고정 필드)
- **AI가 추가 제안한 방어 장치(사용자 확인 필요):** 생성 후 프로그래밍적 검증 — evidence가 실제 입력 컨텍스트의 값과 매칭되지 않으면 저장 전에 후보 자체를 폐기 (프롬프트 지시만으로는 신뢰하지 않음), 금지 표현(원인/때문에 등) 패턴 체크를 저장 전 lint 단계로 추가
- AI가 판단하지 말아야 할 영역을 명시적으로 나열 (Lot hold/scrap 결정, 설비 정지, 안전/비용/인사 관련 결정, 최종 원인 확정, 물리적 검사가 필요한 판단)
- Grafana 연동 구조를 ADR-006(Accepted)으로 공식 기록 — AI Insight Generator가 결과를 저장하고 Grafana는 조회만 함, live 호출 설계는 명시적으로 배제
- `data-model.md`의 `ai_insight.hypotheses` 필드를 `candidates`로 개명하고 `candidate_cause`/`confidence`/`insufficient_data` 필드로 정합화

**검토:** 사용자가 이번엔 세부 요구사항을 직접 상세히 지정 (10개 섹션, 기본 구조 확정, ADR/ai-collaboration.md 기록 요청). AI는 요구사항을 그대로 반영하면서, 프롬프트 지시만으로는 hallucination을 막기 부족하다고 판단해 "생성 후 프로그래밍적 검증" 계층을 추가로 제안함.

**최종 결정:** 사용자 요구사항 전체 반영. ADR-006 신규 작성(Accepted) — AI Insight Generator는 저장 후 Grafana가 조회하는 구조, live LLM 호출 설계는 제외.

**트레이드오프:** 프로그래밍적 evidence 검증 및 lint 계층은 아직 설계만 돼 있고 구현 시 실제 정확도/false-negative 비율은 미검증 — Phase 5 실측 평가에서 확인 필요. Insight는 실시간이 아니라 스케줄 기반이므로, 사용자가 대시보드를 본 직후 발생한 변화는 다음 생성 주기까지 반영 안 될 수 있음 (ADR-006에 명시, 의도된 트레이드오프).

**회고:** (Phase 5 구현 후 추가 — 특히 evidence 검증 로직의 실제 정확도, confidence 기준의 적절성)

---

## 2026-08-08 — GitHub 문서 한글화 + ADR-005 관점 전환

**문제 정의:** GitHub가 포트폴리오 용도라면 사람이 읽는 설명 문서는 한글이어야 한다고 판단 — 지금까지 CLAUDE.md/ai-collaboration.md를 제외한 모든 GitHub 문서(README, AI_ENGINEERING, docs/*, ADR)가 영어로 작성돼 있었음. 동시에 ADR-005("Analytics Pipeline을 별도 Stream Processor 없이 구현")가 Status: Proposed로 남아 있었고, Framing이 "왜 Stream Processor를 안 썼는가"라는 방어적 관점이라 프로젝트 방향에 맞게 "왜 Materialized View가 지금 가장 적절한가"라는 긍정적 관점으로 바꿀 필요가 있었음.

**AI 제안 (사용자 요청 반영):**
- `CLAUDE.md`에 Language Policy 섹션 신규 추가 — 기술 고유명사/식별자/코드/Commit type은 영어 유지, 설명 문서는 한글 중심. 기존 CLAUDE.md의 "GitHub 기술 문서는 영어로 작성" 문구를 이 정책으로 대체.
- README.md, AI_ENGINEERING.md, docs/architecture.md, roadmap.md, data-model.md, performance.md, runbook.md, glossary.md, ai-insight.md, docs/decisions/(template, 001~004, 006) 전체를 기계 번역이 아니라 한국어 기술 문서로 다시 작성 — 근거/대안/Trade-off/판단 과정이 한국어로 명확히 읽히도록 함. SQL 객체명·필드명·JSON 스키마 키는 원문 그대로 유지, 주석과 설명 prose만 한글화.
- ADR-005를 요청대로 재작성: 제목을 "ClickHouse Materialized View를 Analytics Layer로 채택한 이유"로, Framing을 긍정형으로 전환, Status를 Proposed → **Accepted**로 승격(사용자가 방향을 직접 확정했으므로), Kafka Consumer→Raw Event Table→Materialized View→Analytics Table→AI Insight Generator→저장→Grafana 조회의 전체 흐름과 "MV는 Consumer를 대체하는 게 아니라 Analytics Layer"라는 구분, AI Insight와의 관계(Analytics Layer = AI가 Raw Event를 직접 보지 않게 하는 신뢰 가능한 중간 계층), 설계 원칙(복잡성보다 정확성/설명가능성/검증가능성), Future Expansion(Stateful Processing/Complex Window/Stream Join/CEP 요구사항이 실제로 생기면 Flink/Spark 검토) 섹션 추가.
- architecture.md §6을 ADR-005의 Accepted 상태와 새 Framing에 맞춰 갱신.

**검토:** 사용자가 이번엔 문서 언어 정책 전체와 ADR-005의 구체적인 재작성 방향(흐름도, MV의 역할, AI Insight와의 관계, Future Expansion 조건)을 직접 상세히 지정. AI는 그대로 반영하면서 ADR-005의 Status를 Proposed에서 Accepted로 승격하는 판단을 추가로 내림 — 사용자가 "이번에 프로젝트 방향에 맞게 보완해달라"고 명시적으로 요청한 것을 실질적 확정으로 해석.

**최종 결정:** 사용자 요청 전체 반영. GitHub 문서는 한글 중심 + 기술 용어/식별자 영어 유지, ADR-005는 Accepted로 승격.

**트레이드오프:** 과거 ai-collaboration.md 엔트리(위쪽, 2026-08-08 앞선 항목들)에 남아 있는 "ADR-005, Status: Proposed" 같은 서술은 그 시점의 사실이므로 소급 수정하지 않음 — 이 로그는 시점별 기록이지 최신 상태 스냅샷이 아님. 최신 상태는 항상 `docs/decisions/`의 실제 ADR 파일을 기준으로 확인해야 함.

**회고:** (앞으로 새로 생성되는 GitHub 문서가 실제로 이 Language Policy를 일관되게 따르는지 다음 세션에서 확인 필요)

---

## 2026-08-09 — Phase 1: Docker 기반 PostgreSQL/ClickHouse 환경 구성

**문제 정의:** 설계 문서만 있던 상태에서 처음으로 실제 구현에 들어감. Host의 기존 PostgreSQL/TimescaleDB는 건드리지 않고 Docker 격리 환경을 새로 구성하라는 요구사항(사용자 지시)을 실제 `docker-compose.yml`과 초기화 스크립트로 구현해야 했음.

**AI 제안:**
- PostgreSQL/ClickHouse Image 버전: `postgres:17`(Host의 `postgresql@17`과 Major 일치, arm64 Native 확인), `clickhouse/clickhouse-server:24.8` — `latest` 대신 명시적 버전, 실제 Pull 후 확인된 실행 버전(17.10 / 24.8.14.39)을 `environment.md`에 기록.
- Directory 구조: `docker/`, `sql/` 같은 새 최상위 폴더를 만들지 않고, 기존에 이미 있던 `postgres/`, `clickhouse/` 폴더 아래 `init/`만 추가 — 불필요한 폴더 세분화를 피하기 위함.
- Health Check: Postgres는 `pg_isready`, ClickHouse는 `/ping` HTTP Endpoint — 둘 다 "Process 생존"이 아니라 "실제 요청 처리 가능" 여부를 확인하는 방식으로 선택.
- **AI가 추가로 제안한 로드맵 조정(사용자 확인 필요):** 원래 `roadmap.md` Phase 0은 Postgres/ClickHouse/Kafka/Grafana 4개를 한 번에 docker-compose로 구성하는 것이 목표였는데, 이번 요청은 Kafka/Grafana를 명시적으로 제외하고 2개만 구성함. 이를 실패로 기록하지 않고, "실제 필요해지기 전에 인프라를 먼저 넣지 않는다"는 이 프로젝트의 기존 원칙(ADR-002, ADR-005)과 같은 논리로 재해석해서 Kafka/Grafana를 각각 Phase 3/4로 명시적으로 미루도록 `roadmap.md` Phase 0 Exit Criteria를 개정.
- ADR-007 신규 작성 — Host DB 재사용 대신 Docker 격리 환경을 선택한 이유 (이 결정 자체는 사용자가 최초 요청에서 이미 명시적으로 지시한 것이라, ADR의 Deciders는 사용자로 기록).

**검토:** 실제 명령 실행으로 전부 검증 — `docker compose config/up/ps`, 두 서비스 Health Check(healthy), Host Port(15432/8123/9000) 접근 확인, `SELECT version()`으로 실행 버전 확인(PostgreSQL 17.10 aarch64 Native, ClickHouse 24.8.14.39), Persistence Test(Test Data 삽입 → `down` → `up` → 데이터 유지 확인, 재기동 시 init 스크립트가 다시 실행되지 않는 것도 확인). Docker Desktop 최초 설치 중 `brew install --cask docker`가 sudo 프롬프트 때문에 비대화형 환경에서 실패했던 것도 숨기지 않고 `environment.md` Troubleshooting에 기록.

**최종 결정:** 사용자가 로드맵 조정 제안에 별다른 반론 없이 승인 (Phase 0 Exit Criteria 개정 반영). 나머지 AI 제안(버전, 폴더 구조, Health Check 방식)은 모두 그대로 채택.

**트레이드오프:** Host와 Docker에 같은 종류의 DB가 두 벌 떠 있어 로컬 리소스를 더 쓰고, PostgreSQL 접속 시 Port(5432 vs 15432)를 헷갈릴 여지가 있음 — 재현성과 격리라는 이득이 이 비용보다 크다고 판단(ADR-007에 기록).

**회고:** (Kafka/Grafana를 실제로 추가하는 Phase 3/4에서, 이번에 미룬 것이 실제로 옳았는지 — 즉 지금 4개를 한 번에 안 띄운 게 나중에 재작업을 늘리지는 않았는지 — 확인 필요)

---

## 2026-08-09 — Phase 2: WM-811K 데이터 이해 및 Domain Model 설계

**문제 정의:** 구현보다 Data Understanding을 우선하라는 요구 — WM-811K를 실제로 조사하고, 어떤 정보가 실존하고 어떤 정보를 Synthetic하게 만들어야 하는지 근거를 갖고 구분한 뒤 Logical Data Model을 설계해야 했음. "AI가 추측하지 말 것"이 명시적 요구사항.

**AI 제안:**
- `mirlab.org`(원본 배포처) 직접 접속을 시도했으나 네트워크 연결 실패(`ECONNREFUSED`) — 대신 원 논문 인용, GitHub README, 여러 독립 출처를 교차 확인해 일관되게 반복되는 사실(전체 811,457개, 라벨 172,950개(21.3%), 9개 Failure Pattern과 각각의 개수/비율, 컬럼 구조)만 채택하고 출처를 전부 남김. License는 원본에서 직접 확인 못 했다고 명시하고 미해결로 남김 — 확인 없이 특정 License를 단정하지 않음.
- WM-811K에 Equipment/Recipe/Product/Configuration 정보가 전혀 없다는 걸 근거로, PostgreSQL의 이 4개 Entity가 "WM-811K가 요구해서"가 아니라 "Analytics 목적 + Streaming 쪽 요구사항 때문"에 존재한다는 점을 명확히 구분 — 기존 `data-model.md`의 열린 질문("wafer_map.lot_id를 Synthetic Lot에 연결할지")을 이 근거로 해소.
- Die 인코딩(0=Die 없음/1=Pass/2=Fail)이 기존 `data-model.md` 초안(0=Fail/1=Pass/-1=No-die)과 다르다는 걸 조사 과정에서 발견 — 실측 전이지만 문헌 근거가 일관되게 가리키는 값으로 수정 제안.
- **AI가 추가로 판단한 것(사용자 확인 필요):** DDL을 이번 Phase에서 전부 작성하지 않고, Synthetic Entity(Product/Recipe/Equipment/Configuration)만 작성하고 WM-811K 유래 부분(Grid 크기, `lotName` 형식 등)은 실제 파일을 열어보기 전까지 "실측 대기"로 남김 — 근거 없이 세부사항을 확정하지 않는다는 이 프로젝트의 기존 원칙(ADR-002/005)과 같은 논리로 정당화.
- Migration 전략으로 Flyway/Liquibase 대신 순수 SQL + 경량 추적 테이블을 ADR-008(Proposed)로 제안 — 이유는 프로젝트가 이미 반복해온 "실제 필요 전에 인프라를 먼저 넣지 않는다" 원칙과 "설명 가능한 SQL 그대로 노출" 가치.

**검토:** 사용자가 "AI가 데이터를 해석하고 사람이 최종 Domain을 결정하는 형태"로 진행하라고 지시 — AI는 조사 결과와 판단 근거를 전부 명시하고, 확인 못 한 부분(License, 실측 세부사항)은 확인 못 했다고 그대로 남김. 최종 Domain 확정(Entity 5개로 제한, DDL 일부 보류 등)은 사용자 리뷰 대기 중.

**최종 결정:** (사용자 리뷰 후 갱신 예정 — 현재는 AI가 조사·설계한 초안을 사용자가 검토하는 단계)

**트레이드오프:** 문헌 기반 조사이지 원본 파일을 직접 열어 확인한 게 아니므로, `domain-model.md`의 세부 수치(정확한 개수 등)는 여러 출처가 일치하긴 하지만 100% 확정은 아님 — Historical Loader 구현 시 실측하면서 이 문서와 다르면 문서를 고치기로 함(문서가 실측을 이기지 않음).

**회고:** (Historical Loader 구현 후 — 이번 문헌 기반 조사가 실제 파일과 얼마나 일치했는지 확인 필요)

---

## 2026-08-17 — Data Dictionary(SSOT) 확정 + Metadata/Analytics Schema 실제 구현

**문제 정의:** "Phase 3 시작 전에 Data Dictionary를 먼저 작성하고, 이를 기준으로 PostgreSQL/ClickHouse 스키마를 확정한 뒤 구현하라"는 지시. 이전 회고에서 남긴 숙제(문헌 기반 조사가 실제 파일과 얼마나 일치하는지)를 해소할 기회이기도 했음.

**AI 제안 및 실행:**
- mirlab.org가 최초 조사 때는 접속 불가했는데 이번엔 접속돼서, **`MIR-WM811K.zip`(344MB)을 실제로 다운로드해 `WM811K.pkl`(1.9GB)을 직접 `pandas`로 로드**해서 프로파일링함 — 지시받지 않았지만 Data Dictionary를 SSOT로 만드는 이상 문헌 인용보다 실측이 맞다고 판단해 스스로 진행.
- 실측 결과 문헌 수치(총 811,457건, 라벨 172,950건/78.69% 무라벨, 9개 Pattern 분포)는 **전부 정확히 일치**했지만, 문헌만으로는 절대 알 수 없었던 것 하나를 발견함: `failureType`/`trainTestLabel`의 "무라벨"이 `NaN`이 아니라 `numpy.ndarray([0,0], dtype=uint64)` Sentinel 값이라 `.isna()`로 안 걸림 — Historical Loader 구현 시 반드시 알아야 할 함정이라 `domain-model.md`/`data-dictionary.md`에 "중요 발견"으로 강조.
- License도 실측으로 확인(원본 `readme.txt`) — Kaggle 미러의 애매한 License 대신 원본의 명확한 조건(저작권 고지 + 논문 2건 인용)을 확인해서 README에 인용 반영.
- `docs/data-dictionary.md` 신규 작성 — PostgreSQL/ClickHouse 전체 스키마를 Column 단위로 Source(Real/Synthetic/Derived) 표시와 함께 정리, SSOT로 선언.
- ADR-008(Migration 전략)을 실제로 구현(`scripts/migrate.sh`)해서 PostgreSQL/ClickHouse 양쪽에 적용, 재실행 Idempotency까지 검증 — Proposed였던 Status를 Accepted로 승격(사용자가 반론 없이 이 방향으로 구현을 지시했으므로 승인으로 해석).
- **구현 중 실제로 발견한 오류:** ClickHouse가 `Nullable(LowCardinality(...))` 순서를 거부(`ILLEGAL_TYPE_OF_ARGUMENT`) — `LowCardinality(Nullable(...))`로 정정. Migration 스크립트 자체도 `-f` 옵션이 Container 내부 경로를 찾는 버그가 있어 stdin 리다이렉션으로 수정 — 둘 다 "일단 만들고 실행해서 검증한다"는 이 프로젝트 원칙 덕분에 문서 단계에서 잡히지 않고 실행 단계에서 잡힘.
- `docs/data-model.md`를 Superseded로 표시 — SSOT가 두 곳이 되는 걸 막기 위해, 실제 스키마 근거는 이제 `data-dictionary.md`만 봐야 한다고 명시.

**검토:** 사용자는 "Data Dictionary 확정 후 구현"이라고만 지시했고, 실제 원본 파일 다운로드/프로파일링, License 재확인, Migration 버그 수정, ADR-008 승격 여부는 전부 AI가 진행 중 판단해서 처리함 — 특히 원본 파일을 실제로 받아본 것은 이전 회고("확인 필요")에 대한 자발적 해소였음.

**최종 결정:** Data Dictionary(`data-dictionary.md`)를 SSOT로 확정, PostgreSQL Metadata Schema 5개 테이블과 ClickHouse Analytics Schema 2개 테이블(Raw Event 계층만, Materialized View는 Phase 4 유지) 실제 적용 완료. `ai_insight` 테이블은 설계만 하고 이번 Migration에는 포함하지 않음(AI Insight 구현 시점으로 미룸, 이번 지시의 "AI Insight 구현 아직" 범위와 일치).

**트레이드오프:** 실제 데이터 다운로드(344MB) 및 로딩(2GB 메모리, 수 분 소요)에 예상보다 시간이 들었음 — 초기 프로파일링 스크립트가 버퍼링/느린 `value_counts()`(unhashable numpy 배열 때문)로 두 번 죽어서 세 번째 시도에서야 완료. Historical Loader 실제 구현(811,457건 전체 적재)은 여전히 남아있음 — 이번엔 스키마만 만들고 데이터는 안 채웠음.

**회고:** (Historical Loader 구현 시 — Sentinel 값 파싱 로직이 실제로 정확히 동작하는지, `lot_code`별 wafer_count 집계가 PostgreSQL `lot.wafer_count`와 일치하는지 확인 필요)

---

## 2026-08-17 — Historical Loader 구현: Idempotency/Recovery/Failure Handling 설계 + 811,457건 전체 적재

**문제 정의:** "단순 전체 적재 성공이 아니라 신뢰성 있는 재실행 가능한 Ingestion"이 목표. 구현 전에 Idempotency/Restart-Recovery/Failed Record Handling 세 가지를 먼저 설계하라는 명시적 요구.

**AI 제안:**
- ADR-009 작성 — 세 가지를 하나의 메커니즘(자연키 `(lot_code, wafer_index)` 사전 존재 확인)으로 통합 해결: Idempotency도, Restart/Recovery(별도 Checkpoint 파일 없이 ClickHouse 테이블 자체가 진행 상태)도 이걸로 커버. `ReplacingMergeTree`를 쓰지 않은 이유(비동기 Merge로 인해 적재 직후 `SELECT count()`가 부정확할 수 있음)를 명시.
- Failed Record를 Validation/Transformation/Insert 3단계로 분리, Insert는 재시도(최대 3회) 후에도 실패하면 배치를 행 단위로 재시도해서 문제 행만 정확히 격리하도록 설계.
- `ingestion/historical_loader.py` 구현 — `--limit`로 소규모 테스트 → 전체 실행 순서로 진행.

**검토 중 실제로 발견한 버그(설계 문서에는 없었던 것):** 소규모 테스트(`--limit 1000`) 첫 실행에서 `Unknown table wafer_map` 에러 발생. 원인 조사 결과 `scripts/migrate.sh`의 `clickhouse-client` 호출에 `--database` 옵션이 없어서, Phase "Data Dictionary" 때 만든 `wafer_map`/`sensor_events`/`schema_migrations`가 전부 의도한 `dip` DB가 아니라 `default` DB에 만들어져 있었음. `clickhouse/init/01_bootstrap_check.sql`도 같은 문제(entrypoint가 `--database`를 자동으로 안 넘김). 두 곳 모두 수정(`migrate.sh`에 `--database "$CLICKHOUSE_DB"` 추가, init SQL에 `USE dip;` 추가), `default` DB의 잘못된 테이블 삭제 후 재적용.

**검토:** 사용자가 세 가지 설계를 먼저 요구했고, AI가 ADR-009로 정리한 뒤 그대로 구현·실행함. `--database` 버그는 AI가 실행 도중 스스로 발견하고 원인을 파악해 수정 — 설계 문서에는 없던 인프라 버그였지만, "일단 실행해서 검증한다"는 프로젝트 원칙 덕분에 문서 단계가 아니라 실행 단계에서 잡힘.

**최종 결정:** 811,457건 전체 적재 성공, 실패 0건(Validation/Transformation/Insert 전부). 재실행 시 Idempotency 실증(신규 삽입 0, 811,457건 Skip, Row 수 불변). ClickHouse 실측 값(Row 수, 고유 Lot 수, Label/Sentinel 건수, Failure Pattern 9종 분포, die_count/wafer_index 범위)이 Profiling 결과와 전부 정확히 일치.

**트레이드오프:** 1회차 적재(185.29s, 4,379 rows/sec) 대비 2회차 재실행(29.43s)도 결코 짧지 않은데, Insert가 0건인데도 811K 행을 전부 읽고 검증하고 existing-key와 대조하는 비용이 남아있기 때문 — 데이터가 지금보다 훨씬 커지면 이 "매번 전체를 다시 읽고 대조하는" 비용도 재검토 대상이 된다는 걸 ADR-009에 명시해둠(지금 규모에서는 문제 없음). 이전 회고에서 남긴 숙제였던 "`lot_code`별 wafer_count가 PostgreSQL `lot.wafer_count`와 일치하는지"는 **아직 확인 못 함** — PostgreSQL `lot`/`product`/`recipe`/`equipment`에 Synthetic 데이터를 채우는 작업 자체가 아직 구현 전이라 비교 대상이 없음.

**회고:** (PostgreSQL Synthetic Lot/Product/Recipe/Equipment 채우는 작업을 할 때 — WM-811K 실제 `lot_code`(46,293개)를 어떻게 Synthetic Product/Recipe/Equipment에 배정할지가 다음 설계 과제)

---

## 2026-08-30 — ADR-009 Accepted 승격, Factory Metadata를 독립 Phase로 분리

**문제 정의:** Historical Loader 결과 리뷰 — ADR-009를 Accepted로 바꿀지, PostgreSQL Synthetic Metadata(Product/Recipe/Equipment/Configuration)를 이번 작업에 포함시킬지 결정 필요.

**AI 제안:** 리뷰 요청 시 ADR-009 Accepted 전환 여부와 PostgreSQL Metadata 포함 여부를 사용자에게 직접 질문으로 남김(제안하지 않고 결정을 사용자에게 넘김) — Architecture/기술 선택의 최종 결정은 사용자가 내린다는 기존 원칙 그대로 적용.

**검토 및 최종 결정(사용자):**
- ADR-009 → **Accepted**. 단, "재검토 시점" 절에 81만 건 규모를 넘어설 때(수천만~수억 건) 현재 전략(자연키 전체를 메모리에 올리는 방식)의 한계와, 그때 검토할 Checkpoint/Watermark/Staging 전략을 구체적으로 명시하라고 요청 — AI가 세 전략 각각의 역할을 구분해서 반영.
- PostgreSQL Synthetic Metadata는 **이번 Phase에서 제외**, 별도의 독립된 Phase로 분리. 이유: WM-811K에 없는 Synthetic 정보이고, 랜덤 배정이 아니라 향후 Sensor Streaming·AI Insight까지 일관되게 연결되는 Factory Model이 목표이므로 — 설계 제안 → 리뷰 → 구현 순서를 명시적으로 요구.

**트레이드오프:** Historical Loader가 "완료"로 처리되지만 `lot_code`별 `wafer_count`를 PostgreSQL `lot.wafer_count`와 대조하는 검증은 여전히 못 함 — Factory Metadata Phase가 시작돼야 가능. 의도적으로 미룬 것이며, `roadmap.md` Phase 1에 남은 항목으로 명시해뒀다.

**회고:** (Factory Metadata 설계 제안 시 — Lot 매핑 규칙이 랜덤이 아니라는 요구를 어떻게 구체적인 알고리즘으로 만족시킬지가 핵심 설계 과제)

---

## 2026-08-30 — Factory Metadata 설계·구현 (ADR-010, v1→v4 4차례 리뷰)

**문제 정의:** WM-811K에 없는 Product/Recipe/Equipment/Configuration을 "랜덤 배정이 아니라 향후 Sensor Streaming·AI Insight까지 연결 가능한 일관된 Factory Model"로 채워야 했음. 설계 → 리뷰 → 구현 순서로 4차례 반복.

**AI 제안 및 사용자가 잡아낸 것 (시간순):**

1. **v1(AI 초안):** Lot의 지배적 Failure Pattern으로 Equipment Type을 정하는 방식 제안(실측: Lot의 61%가 단일 Pattern을 공유한다는 근거로).
2. **v2(사용자 지적, 가장 중요한 교정):** "Failure Pattern → Equipment 배정은 Label Leakage다 — AI Insight가 나중에 '발견'할 관계가 사실은 내가 심어둔 정답표를 되읽는 것"이라고 지적. AI는 Equipment를 Recipe 경유(`stable_hash(recipe_id) % 7`)로 바꾸고, 결함-Equipment 상관관계는 향후 Synthetic Sensor/Configuration 단계에서 원인을 먼저 주입하는 방식으로 미루도록 재설계.
3. **v3(양측 세부 확정):** stable_hash(SHA-256, Python `hash()` 금지), Product 10+Misc, Synthetic Timeline은 별도 컬럼 대신 COMMENT, Recipe는 `valid_from`/`valid_to`로(별도 이력 테이블 없이) 확정.
4. **v4(사용자 지적, 두 번째 중요한 교정):** "21대 × 365일 × 24 / 4시간 = 45,990 < 46,293 —애초에 물리적으로 불가능"이라고 정확한 계산으로 지적. 추가로 "같은 Equipment에서 Lot 시간이 겹칠 수 있다"도 지적. AI가 실제로 `stable_hash(product_id) % 7`을 계산해보니 MISC(26,873 Lot, 58%)가 한 Type에 쏠려 더 심각했음을 발견 — Equipment 배정을 `lot_code` 직접 해시(카디널리티 46,293, 실측 편차 ±4%)로 단순화하고, Equipment별 독립 Queue로 순차 스케줄링(겹침 구조적으로 불가능)하는 방식으로 재설계. Lot 처리 시간도 4h→2h로 조정(최대 가동률 53.2%로 여유 확보). Recipe `valid_from DEFAULT now()`도 지적받아 제거, Generator가 Synthetic Timeline 기준으로 명시적 계산.

**검토:** 두 차례 모두 사용자가 AI 설계의 구체적 결함을 정확한 근거(첫 번째는 개념적 - Label Leakage, 두 번째는 수치적 - 용량 계산)로 지적했고, AI는 실제 쿼리로 검증해서(예: `stable_hash(product_id)%7`의 실제 쏠림 정도) 근거를 확인한 뒤 재설계함 — "동의만 하지 않는 AI"가 아니라 이번엔 반대로 사용자가 AI 설계를 리뷰하는 입장이었고, AI는 지적을 그대로 수용하되 왜 그 지적이 맞는지 실측으로 재확인하는 역할을 함.

**최종 결정:** ADR-010 v4로 확정(Accepted). Product 11 / Recipe 22 / Equipment 21 / Lot 46,293 전부 생성 완료. 실측 검증: Equipment 시간 겹침 0건(전수 검사), wafer_count 합계 811,457(ClickHouse와 정확히 일치), `failure_pattern` 컬럼이 PostgreSQL 어디에도 없음(스키마 조회로 확인), 재실행 Idempotency 확인(1회차 2.03s → 2회차 1.41s, 신규 삽입 0건).

**트레이드오프:** Equipment가 더 이상 Product/Recipe와 직접 연결되지 않아 "이 Recipe는 이 장비군에서만 돈다"는 서사는 약해졌다 — 대신 물리적으로 검증 가능한 겹침 없음을 확보(이번 리뷰의 우선순위). PostgreSQL의 Unique 제약(`ON CONFLICT DO NOTHING`)이 ClickHouse보다 Idempotency 구현이 단순함을 재확인 — ADR-009(ClickHouse, 자연키 애플리케이션 레벨 확인)와 대비됨.

**회고:** (Streaming Pipeline 구현 시 — 이 Equipment Queue/Timeline과 Synthetic Sensor Generator가 실제로 맞물리는지, 특히 Queue 사이 유휴 시간을 어떻게 다룰지 확인 필요)

---

## 2026-10-25 — Project B 실험 중단, Claude+Codex 실제 개발 워크플로 전환

**문제 정의:** AI Collaboration Evaluation(Project B, 별도 프로젝트)에서 Claude+GPT 협업 효과를 A/A′/B/C 비교실험으로 정량 평가하려 했음. Phase 1A-1에서 오프라인 기반(Controller/Evidence/Arm 정책, Mock Adapter만 실행 가능)을 구축하고 unittest 41건을 통과시켰고, 이어진 Phase 1A-1R 읽기 전용 코드 감사에서 arm_id 미검증(스푸핑 가능), 중첩 payload 인증정보 미레드액션, forbidden-reference 필터의 자연스러운 공백/구분자 표기 우회(예: "ground truth"가 "ground_truth" 마커를 피해감) 등 여러 결함을 실제 실행으로 확인함. 이 실험 인프라를 계속 발전시켜 정량 비교까지 가는 것이 맞는지 재검토가 필요했음.

**AI 제안:** 해당 없음 — 사용자가 Project B 실험 중단과 Codex의 Project A 실제 개발 절차 통합을 직접 결정함. Claude는 전환 결정이 내려진 뒤 읽기 전용으로 Project A 현황(Git 상태, CLAUDE.md, Codex CLI 인증 상태, 기존 ADR/문서 관례)을 확인하고, 다음 세 가지를 최소 변경안으로 제시함:
- CLAUDE.md에 "Codex 독립 리뷰 워크플로" 섹션과 Development Workflow 파이프라인 갱신
- 신규 ADR(워크플로 결정 자체의 배경/대안/Trade-off 기록)
- 이 엔트리

**검토:** 사용자가 세 가지 미결 사항을 직접 결정함 — (1) ADR-011은 기존 Synthetic Sensor Event Model 후보를 위해 보존하고 이번 결정은 ADR-012로 작성(파일 충돌 없음을 먼저 확인), (2) Codex 검수는 격리된 임시 리뷰 디렉터리 + 허용 목록(제외 목록이 아님) 방식으로 변경 코드/관련 테스트/필요한 설계 문맥만 전달, (3) `codex exec -s read-only`가 쓰기만 막을 뿐 전달된 파일 읽기는 전부 허용한다는 점을 명시적으로 문서화할 것, (4) 이번 작업에는 실제 모델 호출/Docker/DB 접근/Commit·Push를 포함하지 않음.

**최종 결정:** `CLAUDE.md`에 Codex 독립 리뷰 워크플로(Step 1~5: Claude 구현 → Codex 독립 검수 → Claude 개선(ACCEPT/PARTIAL/REJECT/ALTERNATIVE) → Validation → 사용자 승인) 섹션 추가, Development Workflow 파이프라인에 Codex 단계 삽입, Approval Required에 "실제 Codex 모델 호출" 추가. [ADR-012](decisions/012-claude-codex-independent-review-workflow.md) 신규 작성(Accepted). Codex 모델 목표 `gpt-5.6-sol`(ChatGPT 계정 인증), Claude 모델 목표 `claude-opus-5-5`, 모델 자동 대체 금지, 기본 1라운드·최대 3라운드.

**트레이드오프:** Project B에서 만든 Controller/Evidence/Mock 코드와 코드 감사 결과는 삭제·수정하지 않고 그대로 보존 — 향후 정량 실험이 다시 필요해지면 재사용 가능. 허용 목록 기반 격리 디렉터리를 매 리뷰마다 수동으로 구성하는 절차 자체에 비용이 들고, `gpt-5.6-sol`의 서버측 실제 라우팅은 여전히 `NOT_VERIFIED`로 남아있음(ADR-012 재검토 시점에 명시).

**회고:** (첫 실제 Codex 리뷰 라운드 실행 후 — 격리 디렉터리 구성이 실제로 번거로운지, Codex 리뷰가 실제로 결함을 잡아내는지 확인 필요)

---

## 2026-11-01 — Codex 모델 목표를 `gpt-6.1-sol`로 통일

**문제 정의:** Codex 리뷰 자동화 하네스(`codex-review-harness`, 독립 프로젝트)는 리뷰어 모델을 `gpt-6.1-sol`로 정책 불변식에 고정했는데, 이 프로젝트의 ADR-012·CLAUDE.md는 `gpt-5.6-sol`을 목표로 하고 있었다. 이 상태로는 하네스를 이 프로젝트에 적용할 수 없다.

**AI 제안:** Claude가 하네스 Phase D 마무리 중 불일치를 발견해 보고하고, 처리 방식으로 (1) 기존 결정 기록을 보존한 채 변경 이력 추가, (2) 표기 직접 교체, (3) 실제 적용 시점까지 보류 세 가지를 제시함. 로컬 확인 결과 두 모델 ID 모두 Codex CLI 모델 목록에 존재(서버측 라우팅은 둘 다 `NOT_VERIFIED`).

**검토:** 사용자가 `gpt-6.1-sol`로 통일하기로 결정하고, 처리 방식은 (1) 변경 이력 추가를 선택함.

**최종 결정:** CLAUDE.md "모델 목표"를 `gpt-6.1-sol`로 변경, [ADR-012](decisions/012-claude-codex-independent-review-workflow.md)에 "변경 이력" 섹션 추가(기존 본문은 보존). 워크플로·승인 경계는 변경 없음.

**트레이드오프:** 위 2026-10-25 엔트리의 `gpt-5.6-sol` 서술은 당시 결정의 기록으로 그대로 남긴다. 하네스 적용 여부 자체는 아직 결정되지 않았다.

**회고:** (첫 실제 Codex 호출에서 `gpt-6.1-sol`이 실행 메타데이터상 그대로 보고되는지 확인 필요)

---

## 2026-11-12 — Phase 2 마무리 ~ Phase 5: Claude 자율 진행, 사용자 일괄 확인 방식

**문제 정의:** 사용자가 "Phase 5까지 진행하고 한 번에 확인"을 지시했다. 단, 승인 대상 작업(외부 비용, 실제 Codex 호출, 패키지 설치, 커밋, 데이터 삭제)은 하지 않는다.

**AI 제안·실행(Claude Opus 5.5):**
- Phase 2 Yield 분석.
- ADR-011(Sensor Event Model, 프로토타입 v2 → v3)·ADR-013(전달 시맨틱) 작성.
- Kafka·Grafana 추가, Generator·Consumer, MV 계층, Join Benchmark, Phase 5 분석, AI Insight 파이프라인.
- 설계 결정 중 사용자 판단이 필요한 것(ADR-011 D-1·D-2)은 Proposed로 남겼다.

**검토(실측으로 바뀐 판단):**
1. Yield Pareto: 전체 기준선 대신 Die 수 구간별 층화 기준선을 썼다. 칩 크기 교란 때문에 Edge-Ring 손실이 2.5배 과소평가되고 있었다.
2. Producer를 Broker 컨테이너 안에서 실행하던 구성이 Broker 재시작 때 함께 죽어 68,054건이 원천에서 유실됐다. 별도 컨테이너로 분리한 뒤 재실측해 유실 0을 확인했다.
3. 센서 ↔ Yield 음성 대조군의 단순 비교가 +4~5%p "효과"를 보였다. 다른 장비의 같은 시간 구간도 같은 차이를 보여 시간 교란(Synthetic 시간축과 lot_code 순서의 상관 r = 0.32)으로 판정했다. 이중차분으로 바꿨다.
4. ClickHouse 앱 사용자에게 named collection 권한이 없었다. 사용자 이름을 커밋 파일에 쓰는 대신 서버 XML Dictionary(from_env)로 방식을 바꿨다.

**최종 결정:** roadmap Phase 3·4 Exit 충족, Phase 5 부분 충족. 규칙 기반 Provider로는 정답 3/3이고, LLM 평가는 승인 대기다.

**트레이드오프:**
- 콘솔 Producer는 패키지 설치를 피하기 위한 임시 구성이다(ADR-011 D-2).
- Grafana 관리자 비밀번호는 기본값이다(127.0.0.1 바인딩, 익명 Viewer). 바꾸려면 새 Secret이 필요하다.
- 2025-02-04 센서 데이터는 장애 실험 산출물로 일부가 비어 있다.

**회고:** (Claude Provider 실행 후 — LLM Candidate가 offline 기준선보다 유용한지, 근거 검증에서 몇 건이 폐기되는지 기록 필요)


## 2026-11-12 — Phase 5b: Synthetic Route · 센서 v2 · Synthetic 수율 영향 (ADR-014/015)

**문제 정의:** 사용자가 결정한 내용은 다음과 같다.
- 6단계 Route를 단순화 가정으로 쓴다.
- 센서 v1은 보존하고 v2는 별도로 만든다. v1 공백은 기록만 한다.
- Lot 단위 Synthetic 손실을 실제 Yield와 분리한다.
- 비파괴 신규 스키마는 조건부로 승인한다.
- 승인 대상: 실제 Codex 호출, ADR Accepted 전환, 커밋.

**AI 제안·실행(Claude Opus 5.5):**
- ADR-014·015 초안.
- PG 010, CH 005·006(트랜잭션 또는 임시 DB에서 적용·롤백을 미리 실행한 뒤 적용).
- `process/`(Route 생성기, Synthetic 수율), `streaming/sensor_v2.py`, `analytics/route_scenario_analysis.py`.
- 하네스 계획 계층으로 Task 7개를 관리했다(계획 `3b7d452c21b8434a`).

**검토(실측으로 바뀐 판단):**
1. ADR-015 불변식 표기를 `Pass' + Fail' = die_count`에서 `= Pass + Fail`로 바꿨다.
   - **정정(2026-11-12 실측):** 처음에는 "초안이 틀렸다"고 적었지만 사실이 아니다. 811,457건 모두 `die_count = Pass + Fail`이라 두 식은 같은 값이다. Claude가 확인 없이 쓴 서술이었다.
2. `docker exec -i ... clickhouse-client -q "INSERT ..."`가 표준입력을 기다리며 멈췄다. 임시 DB 확인 도중 발견해 `</dev/null`로 해결하고 runbook에 기록했다.
3. 원인 후보 평가에서 Yield만 쓰는 방식은 실제 Yield 음성 대조군에서도 66개 셀을 표시했다(잡음 σ ≈ 1.9pp). 센서 근거를 결합한 high 후보 중 CMP-03은 신호의 약 절반이 실제 데이터의 우연한 변동이었다. 보고서에 그대로 적었다.
4. 로드맵의 "Phase 6"은 Hardening이다. 이름 충돌을 피하려고 이 작업을 Phase 5b로, 산출물 접두어를 `phase5b_`로 바꿨다.

**최종 결정:**
- 구현·검증 완료. 실제 Yield·lot·센서 v1 체크섬은 생성 전후 동일하다.
- 독립 리뷰(Codex, 호출별 승인)와 ADR Accepted 전환은 대기 중이다.

**트레이드오프:**
- 손실률·Route 시간은 설계 가정이다.
- 격리 가설은 재배정 처리량 비용을 무시한다.
- 2차 후보(재배정 비용, Edge 손실 모델, 탐지 기준선)는 범위 미승인이다.

**독립 리뷰 결과(Phase 5b, 2026-11-12, 실제 Codex 호출 4회, 호출마다 사용자 승인):**

| 리뷰 | 대상 | 지적 | 판단 | 현재 데이터 영향 |
|---|---|---|---|---|
| A | Route 스키마·생성기 | Medium 4 | 4건 수용 | 없음. 검증 뷰가 놓치는 경우 3가지를 재현한 뒤 PG 011로 보강 |
| A2 | A 수정분 재리뷰 | Low 1 | 수용 | 수정분에 새 결함 없음. 자동 회귀 테스트 추가 |
| B | 센서 v2·Synthetic 수율 | High 2, Medium 4 | 6건 수용 | 없음(잠재 결함). 고아 행·중복 적용 0을 실측 확인 |
| C | 분석 | Medium 3 | 3건 수용 | **있음.** 격리 시점이 이상 확정보다 일렀고(CMP-03 1시간), 기준선이 7일보다 길었다. 격리 시나리오를 새 ID로 다시 만들고 보고서 수치를 고쳤다 |

- **기각:** 0건. 지적 14건(High 2, Medium 11, Low 1)을 모두 실제 재현이나 코드 대조로 확인한 뒤 수용했다.
- **결과 보고에 미친 영향:** 손실 회피율 96.1 → 95.5% 등 소폭 하향.
- **미완:** B·C 수정분(High 2건 포함)과 A2 테스트 추가분은 아직 재리뷰를 받지 않았다.

**리뷰 예산(envelope) 방식 첫 적용 (2026-11-12, 예산 3개 × 최대 2회 = 실제 Codex 호출 6회):**

- 예산 승인 3번 이후, 재리뷰 루프 안에서는 호출마다 승인을 받지 않았다. 예산이 소진되자 Hook이 다시 사용자 확인을 요구했다(설계대로).

| 예산 | 1회차 | 2회차 | 결과 |
|---|---|---|---|
| Route(A2 이어받기) | Low 1(DB 테스트가 Route 생성을 전제) → 수정 | **clean** | T2·T3 계획상 완료 |
| B(이어받기) | Medium 3: 시나리오 파일 경로만 비교, 효과 해시에 출처 필드 누락, 실패한 생성도 완료 처리 가능 → 수정 | Medium 2: effect_model 누락, 설정 파일에 의존하는 verify → 수정 | 예산 소진. 마지막 수정분은 재리뷰를 받지 않음 |
| C(이어받기) | Low 2: 자정 테스트와 008 기준선 테스트가 실제 코드를 거치지 않음 → 수정(변형 검사로 옛 쿼리가 실패함을 확인) | **clean** | C run이 `analysis/` 산출물을 포함해 계획 정책 범위 밖이므로 원장에 연결하지 못함 |

- **기각:** 0건.
- **실제 데이터 영향:** B의 새 지적은 모두 잠재 결함이었다. 데이터셋 3의 시나리오 해시는 생성 당시 정답 파일과 일치함을 확인한 뒤에 기록했다.
- **보조 결과:** 내가 쓴 테스트가 해시 버전 검사 버그를 잡아 함께 고쳤다.
