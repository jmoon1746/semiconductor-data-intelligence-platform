# ADR-006: AI Insight Generator가 결과를 저장하고, Grafana는 LLM을 절대 실시간 호출하지 않음

- **Status:** Accepted
- **Date:** 2026-08-08
- **Deciders:** Project author (명시적 지시 — `docs/ai-collaboration.md` 참고)

## 배경

AI Insight Layer([ADR-004](004-ai-insight-decision-support-not-automation.md))는 Dashboard와의 구체적인 연동 지점이 필요합니다. 가장 단순한 설계 — 사용자가 Dashboard를 볼 때마다 LLM을 실시간 호출하는 Grafana panel — 는 (동작할 수 있는 가장 단순한 방법이라는 이유로) 암묵적으로 기본값이 될 수 있었고, 어느 쪽이든 명시적인 결정이 필요했습니다.

## 결정

AI Insight Generator는 Dashboard 트래픽과 **분리된** 독립 프로세스(`insight/`)로, 스케줄 및/또는 On-demand Trigger로 실행됩니다. ClickHouse에서 고정된 SQL/Materialized-view 집계를 읽고, Claude를 호출하고, 구조화된 결과를 PostgreSQL(`ai_insight`, → [`data-model.md`](data-model.md))에 씁니다. Grafana의 AI Summary panel은 오직 저장된 `ai_insight` 테이블만 조회합니다 — 어떤 사용자 페이지 조회에서도, 어떤 상황에서도 LLM을 직접 호출하지 않습니다.

```
ClickHouse → 고정 SQL/집계 → AI Insight Generator → ai_insight (저장) → Grafana (저장된 결과 조회)
```

## 대안

| 옵션 | 기각 이유 |
|---|---|
| Grafana panel이 매 Dashboard 조회마다 LLM을 실시간 호출 | 비용이 고정/예측 가능한 대신 Dashboard 트래픽에 비례해 늘어남; Dashboard 렌더링 Latency가 LLM Latency(밀리초가 아니라 초 단위)에 종속됨; 느리거나 실패한 LLM 호출이 AI panel뿐 아니라 Dashboard 전체를 저하시키거나 망가뜨림; 생성이 하나의 통제된 파이프라인이 아니라 즉흥적으로 발생하므로 근거 검증과 용어 강제 체크(`ai-insight.md` §4–6)를 일관되게 적용하기 어려움. |
| Grafana가 Cache Miss 시 투명하게 LLM을 호출하는 Caching Proxy를 거침 | 결합을 줄이지만 없애지는 못합니다 — Cold Cache는 여전히 요청 경로에서 실시간 호출을 만들고, Scheduled-generator 설계가 아예 피하는 문제를 위해 만들고 추론해야 할 Caching 계층을 하나 더 추가합니다. |

## Trade-off

- **Positive:** 비용과 Latency가 Dashboard 사용량으로부터 완전히 분리됩니다 — AI Insight Layer를 데모용 트릭이 아니라 실제 시스템 컴포넌트로 취급하는 순간부터 핵심 요구사항입니다.
- **Positive:** 저장되는 모든 Insight는 하나의 통제된 파이프라인을 거치며, 그 안에서 근거 검증과 용어 강제(`ai-insight.md` §4–6)를 무엇이든 화면에 표시되기 전에 일관되게 적용할 수 있습니다.
- **Positive:** 장애 격리 — LLM 장애나 느린 응답이 하위 Analytics Dashboard를 절대 막거나 망가뜨리지 않습니다 (`ai-insight.md` §10).
- **Negative / accepted trade-off:** Insight의 신선도는 실시간이 아니라 생성 스케줄에 종속됩니다. 중요한 Yield 변화 직후 Dashboard를 본 사용자는 다음 스케줄/Trigger 실행까지 오래된 AI 요약을 볼 수 있습니다. 이는 받아들인 것입니다 — 사람이 의도적으로 참고하는 Decision Support 도구에 맞는 올바른 Trade-off이며, Real-time Alerting 시스템(→ [ADR-003](003-analytics-platform-scope.md)에 따라 스코프 밖)이 아닙니다.

## 재검토 시점

Insight의 오래됨(Staleness)이 (가설이 아니라) 실제 사용성 문제로 드러나면 — 예를 들어 검토 Workflow가 현재 Trigger가 허용하는 것보다 정말 빠르게 On-demand로 생성된 Insight를 필요로 한다면. 그 시점에는 (여전히 저장소에 쓰고, 여전히 조회당 실시간 호출이 아닌) On-demand "지금 생성" 버튼을 먼저 시도하고, 그다음에야 실시간 호출 설계 자체를 재검토합니다.
