# AI Insight / Decision Support Layer

Status: **v0.3 — 구현됨(2026-11-12), LLM 실행은 승인 대기.**
- 구현: `insight/`(Context → Provider → 저장 전 검증 → `ai_insight`)와 Grafana 패널.
- 검증 규칙(§4~§7)은 코드와 DB 제약으로 강제한다.
- 실행한 Provider는 규칙 기반 `offline-rule-v1`뿐이다. Claude Provider는 구현과 테스트까지만 했다(유료 API, SDK 설치 승인 필요). 평가: `analysis/phase5_ai_insight_evaluation.md`.

(이전 상태: Draft v0.2 — pre-implementation.) 이 프로젝트에서 위험도가 가장 높고 가장 차별화되는 컴포넌트입니다 — 스코프 결정은 [ADR-004](decisions/004-ai-insight-decision-support-not-automation.md)(Decision Support 스코프), 저장 구조 결정은 [ADR-006](decisions/006-ai-insight-generator-stored-results.md)(Stored Results 아키텍처, Live LLM 호출 아님)을 참고하세요.

**기본 구조 (확정):**

```
ClickHouse (Raw Event)
  → 정해진 SQL / Materialized-view 집계        (architecture.md §6, ADR-005)
  → AI Insight Generator                        (스케줄/On-demand Job, insight/)
  → Insight 결과 저장                           (PostgreSQL ai_insight 테이블)
  → Grafana가 저장된 결과를 조회                  (Live LLM 호출 절대 없음 — ADR-006)
```

Grafana가 사용자 페이지 조회마다 LLM을 직접 호출하는 설계는 검토했으나 기본 설계에서 **명시적으로 제외**했습니다 — §9와 ADR-006 참고.

## 1. 목적 (Purpose)

이미 계산된 Analytics(Yield Trend, Defect Trend, Sensor Trend)를 읽어 엔지니어가 읽을 수 있는 요약을 만듭니다: 최근 무엇이 바뀌었는지, Candidate Root Cause 후보는 무엇인지, 다음으로 확인해볼 만한 구체적인 것은 무엇인지. 이건 명시적으로 **Decision Support이지 Decision Automation이 아닙니다** — 사람이 검증할 후보를 제안할 뿐, 절대 결론을 내리거나 Alert를 보내거나 행동하지 않습니다 (ADR-004).

## 2. 입력 데이터 (Input Data)

오직 사전에 집계된 Analytics만 입력으로 쓰고, Raw Event Stream은 절대 쓰지 않습니다.

| 입력 | 출처 | Raw 데이터를 쓰지 않는 이유 |
|---|---|---|
| Yield Trend (일별, Product/Equipment별) | `yield_daily` Materialized View | 개별 Pass/Fail row가 아니라 Trend 자체가 신호임 |
| Defect Pattern 분포 | `wafer_map` 집계 | Pareto 형태의 집계가 의미 있는 단위 |
| Sensor Trend / 이상 징후 플래그 | `sensor_events`의 Equipment/Sensor/Window별 Rolling 집계(평균/표준편차) | 비용이 적게 들고, 실제 엔지니어가 보는 방식(Trend 차트)에 더 가까움 — Raw Telemetry를 그대로 Prompt에 넣는 건 둘 다 아님 |
| Lot/Equipment/Recipe Context | PostgreSQL (`lot`, `equipment`, `recipe`) | 불투명한 ID 대신 "Equipment E12"처럼 참조할 수 있도록 |

v0.1에서 의도적으로 제외: 자유 형식 로그, 작업자 메모, 외부 문서 — 이들은 Prompt Injection과 출처 추적 문제를 야기하므로, 구조화된 데이터 버전이 검증되기 전까지는 스코프 밖입니다.

## 3. 출력 포맷 (Output Format)

매 실행마다 하나의 구조화된 레코드를 생성합니다 (`ai_insight`로 저장, → [`data-model.md`](data-model.md)):

```json
{
  "generated_at": "2027-02-10T08:00:00Z",
  "scope": "daily_yield_summary",
  "summary": "Yield for Product P-12 on Equipment E07 dropped from 94.2% to 91.8% over the last 3 days.",
  "insufficient_data": false,
  "candidates": [
    {
      "rank": 1,
      "candidate_cause": "Chamber pressure drift on Equipment E07 during the affected window",
      "evidence": [
        {"metric": "sensor_trend.chamber_pressure", "equipment_id": "E07", "window": "2027-02-07..2027-02-10", "value": "+2.3 stddev vs. 30-day baseline"}
      ],
      "confidence": "medium",
      "verification_needed": true,
      "suggested_check": "Compare chamber pressure log for E07 against the recipe spec for the affected lots; check for a maintenance event in the same window."
    }
  ],
  "model_id": "claude-sonnet-5",
  "prompt_version": "v3"
}
```

이 포맷에 대한 규칙, 문서화뿐 아니라 실제로 강제됨:

- 어떤 Candidate도 근거로 뒷받침되지 않으면 `candidates`는 빈 배열이고 `insufficient_data: true`입니다 — 이는 정상적으로 기대되는 결과입니다 (§5).
- 모든 Candidate의 `evidence` 배열은 실제로 입력 Context에 포함됐던 값을 참조해야 하며, 생성 후 프로그래밍적으로 검증됩니다(§5) — Prompt만으로는 신뢰하지 않습니다.
- `candidate_cause` — 절대 `cause`가 아닙니다. 필드 이름 자체가 용어 규칙을 강제합니다(§6).
- `verification_needed`는 항상 `true`입니다 — 모델이 결정하는 값이 아니라 고정된 필드입니다(§7).

## 4. 근거 데이터 표시 방식 (Evidence Display)

- 모든 Candidate는 저장과 표시까지 `evidence` 배열을 그대로 유지합니다 — 어떤 Candidate도 연결된 지표/윈도우/값 없이 맨 텍스트로만 보여지지 않습니다.
- Dashboard는 AI 텍스트가 참조하는 같은 지표/윈도우의 Trend 차트를 그 **바로 옆에** 렌더링해서, 보는 사람이 패널을 벗어나지 않고 한눈에 주장을 확인할 수 있게 합니다.
- **프로그래밍적 안전장치:** 생성 이후, 각 `evidence` 항목은 실제로 모델에 전달된 입력 Context와 대조됩니다. Evidence가 그 Context 안의 실제 값으로 확인되지 않는 Candidate는 저장 전에 폐기됩니다 — Confidence 수준과 무관하게, 근거 없는 출력에 예외를 두지 않습니다.

## 5. Hallucination 방지 원칙 (Anti-Hallucination Principles)

- Prompt에는 구조화되고 사전 집계된 숫자 Context만 주어집니다(§2) — "이 Trend를 설명해줘"처럼 숫자 없이 추상적으로 묻지 않습니다.
- 모델에게 명시적으로 지시합니다: 주어진 입력에서 근거가 연결되지 않은 Candidate는 만들지 말 것. 어떤 것도 뒷받침되지 않으면 `insufficient_data: true`와 빈 `candidates`를 반환할 것 — 그리고 이건 대체 수단이 아니라 *정답*으로 평가됩니다.
- **Prompt뿐 아니라 생성 후 검증**: §4의 Evidence 검증은 매 생성마다 저장 전에 코드로 실행됩니다. Prompting만으로는 강제 메커니즘으로 신뢰하지 않습니다.
- 어떤 Candidate도 확정적인 원인 표현(§6 참고)을 쓸 수 없습니다 — Prompt 수준에서 강제하고, 저장 전 생성된 텍스트에 대한 가벼운 패턴 체크로도 확인합니다.
- 모든 실행은 정확한 입력 Context와 함께 저장되므로(`data-model.md`의 `candidates`/근거 필드), 어떤 주장이든 나중에 추적하고 감사할 수 있습니다 — 이것이 사후 정확도 추적(`roadmap.md` Phase 5+)을 가능하게 합니다.

## 6. "원인" vs "원인 후보" 표현 구분 (Cause vs. Candidate-Cause Terminology)

3단계로 강제되는 엄격한 용어 규칙:

- **절대 쓰지 않음**: AI Insight Layer의 어떤 출력에서도 "cause," "root cause"(결론으로서), "이유," "때문에"(확정된 의미로)를 쓰지 않습니다.
- **항상 대신 씀**: "candidate cause," "possible contributing factor," "확인 후보," "가능성 있는 요인."
- 강제 계층:
  1. **Prompt 수준**: 모델에게 Candidate Framing 언어만 쓰도록 지시하고, 채워야 할 필드 이름 자체를 `cause`가 아니라 `candidate_cause`로 줍니다.
  2. **생성 후 Lint**: 저장된 텍스트에 대한 패턴 체크가 저장 전에 확정적 원인 표현을 거부/플래그합니다.
  3. **UI 수준**: Dashboard 패널 제목은 "Root Cause Analysis"가 아니라 "Candidate Causes — Requires Verification"입니다 — 표현이 새어 들어가더라도 주변 UI 프레임이 인상을 바로잡습니다.
- 사람이 실제로 검증한 뒤에만 어떤 것을 확정된 원인으로 기록할 수 있습니다 — 이는 `ai_insight.outcome`(`confirmed` / `refuted` / `unverified`)에 사람이 직접 입력하는 필드로만 들어가며, 새로운 AI 생성 텍스트로는 절대 들어가지 않습니다.

## 7. 신뢰도/검증 필요 여부 표시 (Confidence / Verification-Needed Indicator)

- 모든 Candidate는 `confidence` 수준을 가지며 — **모델의 자기평가(신뢰할 수 있는 신호가 아님)가 아니라 명시적이고 확인 가능한 기준**에 기반합니다:
  - **high** — 서로 독립적인 근거 신호 여러 개가 같은 방향을 가리킴 (예: 같은 Window에서 Sensor 이상 징후 *그리고* Defect Pattern 변화).
  - **medium** — 단일 근거 신호, 그럴듯하지만 두 번째 독립 지표로 뒷받침되지 않음.
  - **low** — 약하거나 간접적인 상관관계만 있음.
- `verification_needed`는 모든 AI 생성 Candidate에 대해 **항상 `true`**입니다 — 모델이 설정하는 변수가 아닙니다. 이를 고정값으로 만드는 것 자체가 설계상의 안전장치입니다: 시스템이 검증이 필요 없다고 표시하는 것이 구조적으로 불가능합니다.
- Dashboard는 모든 Candidate에 대해 Confidence 수준 옆에 "⚠ AI candidate — verification required" 배지를 항상 보여주며, Candidate별로 이를 끄거나 숨길 방법이 없습니다.

## 8. AI가 판단하지 말아야 할 영역 (Out of Bounds for AI Judgment)

AI Insight Layer는 다음을 절대 결정하거나 결론짓지 않습니다.

- 생산 처분 결정 (Lot Hold / Scrap / Release).
- 설비 정지 또는 정비 트리거.
- 안전, 비용, 인사에 영향을 미치는 모든 것.
- **최종** 원인 확정 — 출력은 항상 Candidate이지 결론이 아닙니다(§6).
- Read-only 분석을 벗어나는 모든 행동: Production/Metadata 테이블에 쓰지 않고, 하위 시스템이나 Notification을 트리거하지 않습니다 ([ADR-003](decisions/003-analytics-platform-scope.md)의 Alert 제외, [ADR-004](decisions/004-ai-insight-decision-support-not-automation.md)의 자율 행동 금지 원칙과 일관됨).
- 물리적 검사나 접근할 수 없는 암묵적 도메인 전문성이 필요한 모든 것 (예: 육안 Wafer 검사의 뉘앙스) — "물리적으로 확인해볼 가치가 있다"는 데이터를 가리킬 수는 있지만, 직접 확인했다고 주장하지 않습니다.

## 9. Grafana 연동 방식 (Grafana Integration)

- **Grafana는 어떤 사용자 페이지 조회에서도 LLM을 직접 호출하지 않습니다** — 이 설계는 우선순위가 낮은 게 아니라 명시적으로 제외된 것입니다 (ADR-006).
- AI Insight Generator(`insight/`)는 Dashboard 트래픽과 독립적으로, 스케줄/On-demand로 실행되는 별도 프로세스이며 결과를 `ai_insight`(PostgreSQL)에 씁니다.
- Grafana의 AI Summary panel은 `ai_insight`(Scope별 최신 row)에 대한 평범한 쿼리이며, Text panel로 렌더링됩니다 — 다른 어떤 Grafana Data Source panel과도 같은 메커니즘입니다. 별도 Plugin이나 Live-call 로직이 필요 없습니다.
- 이는 Grafana를 순수한 시각화 계층으로 유지하고(`architecture.md` §9 Component 표와 일치), Dashboard Latency를 LLM Latency로부터 구조적으로 분리합니다.

## 10. 비용/레이턴시 고려사항 (Cost & Latency)

- **고정되고 예측 가능한 호출량**: 하루 N회의 스케줄 실행 + 가끔의 On-demand Trigger — Live-call 설계와 달리 비용이 Dashboard 트래픽에 비례하지 않습니다.
- **Latency 분리**: Insight 생성(초 단위, LLM 호출)은 Dashboard 렌더링 Latency(밀리초 단위, DB 읽기)와 완전히 분리됩니다 — Stored-results 아키텍처의 직접적인 이점입니다.
- **장애 격리**: AI Insight Generator가 실패하거나 지연되거나 모델 호출이 에러가 나도, Grafana는 Block되거나 에러를 내는 대신 마지막으로 성공한 레코드를 Timestamp와 함께 보여줍니다 — 이 계층이 다운돼도 하위의 Analytics Dashboard는 절대 영향받지 않습니다 (→ [`runbook.md`](runbook.md), 구현 후 확장 예정).
- 모델 선택(2026-11-12 갱신): `claude-opus-5-5`.
  - 사용자 결정(Sonnet 미사용)에 따라 이전의 Sonnet-first 문구를 바꿨다.
  - 구조화 출력(`output_config.format`)으로 초안 스키마를 강제하고, effort는 `high`로 둔다.
  - 거절(refusal)에는 서버측 fallback(`fallbacks: "default"`)을 켠다. 실제로 응답한 모델 ID를 `model_id`에 기록한다.
  - 실행 1회의 입력은 근거 약 27개, 수 KB의 JSON이다.
  - 비용·품질 노트는 첫 실행 뒤에 채운다.
- **구현된 confidence 규칙**(`insight/validate.py`, 모델 자기평가 아님):
  - high: 같은 장비에 센서 이상과 fleet-adjusted Yield −2%p 이하 하락이 함께 있음
  - medium: 단일 신호
  - low: 그 밖
- **Provider가 쓸 수 있는 것은 evidence_id뿐**이고, 근거 값은 코드가 입력 Context에서 붙인다. Context에 없는 id를 참조한 Candidate는 폐기한다.

## 이것이 아닌 것

- 사용자가 임의로 질문하는 Chatbot이 아닙니다 (v0.1 스코프 — 대화형 인터페이스는 나중에 가능한 확장이지 기본 설계가 아닙니다).
- 데이터 저장소가 아닙니다 — Analytics 테이블을 읽고 작은 Insight *레코드*를 쓸 뿐, Raw 데이터는 절대 쓰지 않습니다.
- Alert 시스템이 아닙니다 — Notification을 보내지 않으며, 사람이 원할 때 Dashboard를 봅니다 ([ADR-003](decisions/003-analytics-platform-scope.md)).
- 어떤 숫자의 Source of Truth도 아닙니다 — 모든 주장은 구체적인 Analytics Query 결과로 추적 가능해야 합니다(§4).

## Open Questions

- 정확한 Prompt Template — 실제 `yield_daily`/Defect 데이터가 생기면 그걸로 테스트하며 작성/반복 예정 (`roadmap.md` Phase 5).
- 실제 Fab 조사 없이 포트폴리오 맥락에서 Candidate Hypothesis의 "유용성"을 어떻게 평가할 것인가 — Synthetic Generator에 주입한 알려진 이상 징후에 대한 수동 검토와 자기 일관성 체크를 섞는 방식이 될 가능성이 큽니다.
- 정확한 Confidence 산정 규칙(§7)은 첫 초안이며 — 실제 다중 신호 상관관계 사례가 생기면 다듬어야 할 수 있습니다.
