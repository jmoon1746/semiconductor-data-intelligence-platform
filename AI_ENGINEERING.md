# AI Engineering Philosophy

이 문서는 이 프로젝트를 만드는 데 AI(Claude Code)를 *어떻게* 활용했는지, 그리고 그 과정 자체가 왜 구현 디테일이 아니라 포트폴리오의 일부인지를 설명합니다.

## 이 프로젝트에서 AI를 쓰는 두 가지 방식 — 혼동하지 말 것

| | **AI-assisted development** (이 문서) | **AI Insight Layer** (제품 기능) |
|---|---|---|
| 정체 | Claude Code가 프로젝트 구축을 돕는 것 | 플랫폼 자체를 구성하는 컴포넌트 |
| 역할 | 구현, 리뷰, 문서화, 테스트 | Analytics를 읽어 엔지니어를 위한 Insight로 요약 |
| 동작 시점 | 개발 중, 이 대화/세션 안에서 | 운영 중, 스케줄에 따라, 실행 중인 시스템의 일부로 |
| 기록 위치 | 이 파일, `docs/ai-collaboration.md` | [`docs/ai-insight.md`](docs/ai-insight.md), [ADR-004](docs/decisions/004-ai-insight-decision-support-not-automation.md) |
| 경계해야 할 실패 유형 | 무비판적 동의, 검증 없는 결정 | 근거 없이 그럴듯하게 들리는 인과 주장 (Hallucination) |

둘 다 포트폴리오 서사에서 중요하지만 서로 다른 면접 질문에 답합니다 — "이걸 만들 때 AI를 어떻게 활용했는가" vs "이 시스템 안에서 AI가 어떻게 동작하는가". 문서에서도, 대화에서도 이 둘을 섞어서 설명하지 않습니다.

## 핵심 원칙

목표는 "AI가 코드를 대신 짜는 것"이 아닙니다. 목표는 AI를 활용해 생산성과 품질을 높이면서도, 모든 Architecture 결정을 이해하고 소유하는 엔지니어로 남는 것입니다.

구체적으로:

| AI가 하는 일 | 사람이 하는 일 |
|---|---|
| 구현 | Architecture 결정 |
| 코드 리뷰 | Trade-off 평가 |
| 문서 초안 | 최종 기술 선택 |
| 테스트 생성 | AI 제안의 채택/기각 |
| 리팩토링 | Benchmark 결과 해석 |
| 1차 트러블슈팅 | 무엇을 배포할지 결정 |

독립 리뷰에서 나온 지적을 받아들일지처럼 반복되는 판단은 사람이 정한 규칙 안에서 AI가 하고, 사람은 그 규칙과 결정 지점을 정합니다(→ [ADR-012](docs/decisions/012-claude-codex-independent-review-workflow.md)).

## 포트폴리오에서 이게 왜 중요한가

동작하는 CRUD 앱을 AI에게 만들어달라고 하는 건 누구나 할 수 있습니다. 흉내 내기 어려운 것 — 그리고 채용 대화에서 실제로 가치 있는 것 — 은 이 시스템이 왜 지금 이런 모습인지, AI가 무엇을 제안했고 사람이 그걸 그대로 받아들였는지·수정했는지·기각했는지를 설명할 수 있는 능력입니다. [`docs/ai-collaboration.md`](docs/ai-collaboration.md)가 그 과정을 기록하는 로그입니다: 문제 정의 → AI 제안 → 검토 → 최종 결정 → Trade-off → 이유 → 회고.

## "동의만 하는 AI가 아니라 리뷰하는 AI"가 실제로 의미하는 것

운영 규칙(`CLAUDE.md`에 명시)은 Claude Code가 동의하지 않을 때 침묵하지 않고 반론을 제기하도록 요구합니다. 이건 의도적인 선택입니다 — 결정을 확인만 해주는 AI 어시스턴트는 잘못된 확신을 만들어내기 때문에 리뷰가 아예 없는 것보다 나쁩니다. 의견 차이와 최종 결정의 이유는 매끄럽게 지워지지 않고 그대로 기록됩니다.

## Model Usage Policy

- 초기에는 **Claude Sonnet**을 기본으로 쓰고, **Claude Opus**는 Architecture 설계, Trade-off 분석, 성능 진단처럼 추론이 복잡한 작업에만 썼습니다.
- 2026-10부터는 Opus를 기본 모델로 씁니다. 현재 기준은 [`CLAUDE.md`](CLAUDE.md)에 있습니다.

## Boundaries

일부 작업은 주변 작업이 아무리 일상적이어도 항상 명시적인 사람의 승인이 필요합니다: `main` merge, force-push, repo/branch 삭제, secret 변경, repo 공개 범위 전환, cloud 리소스 프로비저닝, 비용이 발생하는 모든 작업. 전체 목록은 [`CLAUDE.md`](CLAUDE.md)를 참고하세요. 일상적인 작업(코드/문서/테스트 작성, feature branch 생성)은 요약만 남기고 자율적으로 진행합니다. Commit과 Push는 검증 결과를 보고하고 사람이 확인한 뒤에 합니다.

## 면접에서는 이렇게 드러납니다

"이 프로젝트에서 AI를 어떻게 활용했나요"라는 질문에 대한 답은 "AI가 코드를 대신 짜줬다"가 아닙니다. 답은: AI가 구현을 가속하고 리뷰 과정에서 문제를 잡아냈지만, 모든 Architecture 결정 — 그리고 제가 AI를 기각하거나 수정한 모든 사례 — 는 `docs/ai-collaboration.md`와 `docs/decisions/`의 ADR에 기록되어 있습니다. 그 로그가 증거입니다.
