# ADR-004: AI Insight Layer는 Decision Support이지 자율적 의사결정이 아님

- **Status:** Accepted
- **Date:** 2026-08-08
- **Deciders:** Project author

## 배경

Analytics/Insight 플랫폼으로의 스코프 전환([ADR-003](003-analytics-platform-scope.md)) 이후, 프로젝트는 운영 중인 시스템 안에서 AI의 역할이 정확히 무엇인지 구체적으로 정의해야 합니다(AI-assisted *개발*과는 구분됨 — `AI_ENGINEERING.md` 참고). 제조 Trend를 설명해달라는 요청(예: "왜 Yield가 떨어졌나")을 받은 LLM은 유창하고 그럴듯하지만 *틀린* 인과 설명을, 틀렸다는 신호 없이 만들어낼 수 있습니다 — 이는 잘 알려진 LLM 실패 유형(Hallucination)이며, 제조 맥락에서 "Decision Support"라는 이름으로 포장되면 특히 위험합니다. 이 프로젝트가 포트폴리오이고 실제 위험이 아니라 시뮬레이션된 것이라 해도 마찬가지입니다.

## 결정

AI Insight Layer는 엄격하게 **Decision Support**로 스코프를 잡습니다:

- 사전 집계된 Analytics만 읽고(Raw Event Stream은 절대 읽지 않음), 다음을 만듭니다: 평이한 언어의 요약, 각각 구체적인 근거에 연결된 순위 매겨진 Candidate Root-cause 가설, 검증 제안.
- 어떤 종류의 자율적 행동도 **하지 않습니다** (Alert 없음, 자동 응답 없음, 다른 시스템 Trigger 없음).
- 원본 데이터를 **저장하지 않습니다** — 오직 자신이 생성한 Insight 레코드만 저장하며, 이는 하위 Analytics를 대체하지 않고 참조합니다.
- 입력이 확신 있는 가설을 뒷받침하지 못할 때 불확실성("원인을 판단할 근거 부족")은 유효하고, 기대되며, 요구되는 출력입니다 — 피해야 할 실패가 아닙니다.

전체 설계: [`ai-insight.md`](../ai-insight.md).

## 대안

| 옵션 | 기각 이유 |
|---|---|
| AI가 직접 행동을 Trigger하게 함 (예: Lot을 자동으로 Hold 표시, Ticket 자동 생성) | 포트폴리오용 Decision Support 데모를 자율 행동 시스템으로 바꾸며, 이 프로젝트가 현실적으로 검증할 수 있는 것보다 훨씬 높은 신뢰성 기준을 요구합니다(정확성을 확인할 실제 Fab Feedback Loop가 없음). 또한 ADR-003에서 명시적으로 기각한 Alert/Automation 스코프를 다시 열게 됩니다. |
| "더 풍부한" Context를 위해 Raw Sensor/Event Stream을 Prompt에 직접 투입 | 더 비싸고 느리며 — 결정적으로 — 신뢰성 설계가 작동하는 방식이 아닙니다: 사전 집계 자체가 데이터 품질 단계입니다(Trend가 신호임), Raw Stream을 Prompt에 넣으면 근거 인용(주장을 구체적으로 조회 가능한 집계에 연결하는 것)을 깔끔하게 구현하기 훨씬 어려워집니다. |
| Prompt를 단순하게 유지하기 위해 "근거 인용"과 "데이터 부족 표명" 요구사항을 생략 | 더 자신 있게 들리지만 신뢰도는 더 낮은 출력을 만들어냅니다 — 이 ADR이 막으려는 바로 그 실패 유형입니다. 여기서의 단순함은 잘못된 절약입니다. |

## Trade-off

- **Positive:** AI Insight Layer는 명확하고 방어 가능한 계약을 가집니다: 근거에 연결된 제안을 내놓고 사람이 검증합니다 — AI-assisted 개발에 이미 확립된 "AI가 제안하고 사람이 결정한다" 원칙(`AI_ENGINEERING.md`)을 제품 자체에도 일관되게 적용한 것입니다.
- **Positive:** 이 컴포넌트의 성공 기준을 테스트 가능하게 만듭니다 — "똑똑하게 들리는가"가 아니라 "모든 주장이 근거로 추적 가능한가, 그리고 그래야 할 때 정확히 판단을 보류하는가"입니다 (→ `ai-insight.md` §Reliability, roadmap Phase 5 평가).
- **Negative / accepted cost:** 근거 인용과 사후 추적 장치를 만드는 것은 "그냥 API를 호출하고 응답을 출력하는 것"을 넘어서는 실질적인 추가 엔지니어링 작업입니다. 이를 생략하면 이 컴포넌트의 핵심 주장(신뢰 가능한 Decision Support)이 근거 없는 것이 되기 때문에 받아들입니다.
- **Follow-up:** `docs/data-model.md`의 `ai_insight` 테이블은 이 계약을 강제 가능하고 감사 가능하게 만들기 위해 `evidence`, `prompt_version`, `outcome` 필드를 구체적으로 담고 있습니다 — 문서 속 희망 사항이 아닙니다.

## 재검토 시점

사후 정확도 추적(roadmap Phase 5+)이 가설 품질 기준을 꾸준히 충족한다는 것을 보여주면 — 그 시점에 *좁게 스코프를 잡은* 확장(예: 여전히 사람이 Trigger하고 여전히 근거를 인용하는 대화형 Query 인터페이스)을 별도 ADR로 검토할 수 있습니다. 자율적 행동은 그와 무관하게 계속 스코프 밖이며, 이 ADR이 미리 승인하지 않는 훨씬 더 신중한 별도의 결정이 필요합니다.
