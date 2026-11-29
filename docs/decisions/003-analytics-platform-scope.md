# ADR-003: 프로젝트 스코프는 Analytics/Insight/Decision Support — Data Collection이나 Alerting이 아님

- **Status:** Accepted
- **Date:** 2026-08-08
- **Deciders:** Project author (명시적 방향 전환 — `docs/ai-collaboration.md` 참고)

## 배경

이 프로젝트는 원래 "Manufacturing Data Platform"으로 Framing되어 있었고, 이 이름은 제조 데이터를 *모으고 저장하는 것*을 중심에 둡니다. 검토 과정에서 이 Framing이 기각됐습니다: 두 데이터 소스(WM-811K Historical Dataset, Synthetic Sensor Generator) 모두 오직 다른 무언가를 위한 재료로만 존재하며, 둘 다 이 프로젝트가 풀어야 할 실제적이고 지속적인 데이터 수집 문제를 대표하지 않습니다(WM-811K는 한 번만 적재됨; Sensor Generator는 이 프로젝트를 위해 만든 Simulation이지 실제 수집 과제가 아님). "데이터 수집"을 계속 프로젝트 Framing의 중심에 두면 실제 엔지니어링 난이도와 가치가 어디에 있는지를 왜곡해서 전달하게 됩니다.

별개로, Architecture에 Kafka가 존재한다는 사실이 그 위에 실시간 Alerting/Monitoring 제품을 짓고 싶어지는 암묵적인 유인을 만들었습니다("Stream이 있는데 왜 거기다 Alert를 안 걸어"라는 자연스러운 방향). 이는 검토됐고 명시적으로 기각됐습니다.

## 결정

프로젝트를 **AI-Powered Data Analytics Platform**(Repository 이름으로는 "Data Intelligence Platform"이라고도 부름)으로 재정의합니다. 목적은: 두 데이터 소스의 데이터를 저장하고, 분석하고, AI를 활용해 분석 결과를 엔지니어가 의사결정에 쓸 수 있는 Insight로 바꾸는 것입니다. 반도체 도메인은 Example Domain일 뿐 경계가 아닙니다 — 목표는 범용 AI 기반 Analytics 아키텍처입니다.

**Real-time Alert/Notification System은 현재 스코프에서 명시적으로 제외됩니다.**

## 대안

| 옵션 | 기각 이유 |
|---|---|
| "Manufacturing Data Platform" Framing을 유지하고 Analytics를 여러 기능 중 하나로 취급 | 잘못된 것을 중심에 둡니다 — Data Collection/저장은 이 프로젝트의 난이도나 차별점이 있는 지점이 아닙니다. 모든 문서와 다이어그램이 계속 "데이터를 모으는 것"이 핵심인 것처럼 암시하게 됩니다. |
| Kafka 위에 Alert/Notification 시스템을 짓기(예: Sensor 이상 징후나 Yield 하락 감지 시 Threshold 기반 Paging) | Analytics/Insight/Decision Support와는 다른 분야인 Operations/Monitoring 관심사(Alert 라우팅, On-call 시맨틱, Noise/Fatigue 튜닝) 쪽으로 프로젝트를 끌고 갑니다. 둘 다에 노력을 분산하면 어느 쪽도 제대로 하지 못합니다. 이 프로젝트는 기능 개수보다 분석 품질과 설명 가능한 Architecture를 명시적으로 우선합니다 (Project Charter 참고). |
| Analytics와 Alerting을 둘 다 축소해서 함께 만들기 | 이 프로젝트의 다른 곳(예: ADR-002)에서 더 작은 스코프 결정을 기각한 것과 같은 이유로 기각합니다: 실제 요구사항 없이 기능 목록을 채우기 위한 기능을 만들지 않습니다. 여기엔 진짜 Alerting 요구사항이 없습니다 — 이건 On-call Rotation이 있는 운영 시스템이 아니라 포트폴리오 프로젝트입니다. |

## Trade-off

- **Positive:** 이제 모든 Architecture 결정이 최적화할 단일하고 일관된 목표(Analytics 품질과 설명 가능성)를 가지며, Collection·Streaming·Operations 관심사로 주의가 분산되지 않습니다.
- **Positive:** 프로젝트에서 가장 차별화되는 컴포넌트(AI Insight / Decision Support Layer, → [ADR-004](004-ai-insight-decision-support-not-automation.md))가 덧붙인 기능이 아니라 중심이 되도록 직접적으로 가능하게 합니다.
- **Negative / accepted trade-off:** 이 프로젝트는 Real-time Alerting/Notification 시스템 설계(Paging, Escalation, Alert Fatigue 튜닝)를 보여주지 않습니다 — 일부 Data/Platform Engineer 직무에서는 정당한 역량 영역입니다. 의도적으로 받아들인 것입니다; 특정 지원 대상이 이를 특별히 중요하게 본다면, 이 프로젝트 스코프에 억지로 넣기보다 별도로 다뤄야 할 Gap입니다.
- **Follow-up:** `architecture.md`, `roadmap.md`, `README.md`를 Data Collection이 아니라 Analytics/Insight/Decision Support 언어를 우선하도록 갱신.

## 재검토 시점

Alerting에 대한 구체적이고 실제적인 요구사항이 생기면("있으면 좋을 것 같다"가 아니라) — 예를 들어 특정 지원 대상이 On-call/Alerting 시스템 설계를 명시적으로 요구하는 경우. 그 시점에는 Analytics/Insight 핵심에 섞지 않고, 명확히 분리된 선택적 모듈로 스코프를 잡습니다.
