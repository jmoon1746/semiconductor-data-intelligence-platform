# ADR-012: Claude 구현 + Codex 독립 리뷰 워크플로 채택

- **Status:** Accepted
- **Date:** 2026-10-25
- **Deciders:** 사용자 (AI Collaboration Evaluation Project B 중단과 이번 전환을 사용자가 직접 결정)

## 배경

AI Collaboration Evaluation(Project B, 별도 프로젝트)에서 Claude+GPT 협업의 효과를 A(baseline)/A′(Claude 자체 검수)/B(Claude+GPT 리뷰)/C(Claude+GPT 코드 제안) 실험군으로 정량 비교하려 했다. Phase 1A-1에서 오프라인 기반(Mock Adapter만 실행 가능한 Controller/Evidence/Arm 정책)을 구축하고 unittest 41건을 통과시켰으며, 이어진 Phase 1A-1R 읽기 전용 코드 감사에서 arm_id 미검증, 중첩 payload 인증정보 유출, forbidden-reference 필터의 공백/구분자 우회 등 여러 결함을 확인했다.

이 실험 인프라를 계속 발전시켜 정량 비교까지 가는 것보다, Codex를 Project A의 실제 개발 절차에 바로 통합해 당장 개발 품질에 도움이 되는 경로를 택하는 것이 낫다고 사용자가 판단했다.

## 결정

Project A의 개발 작업에 다음 절차를 적용한다.

```
Step 1. Claude 구현
Step 2. Codex 독립 검수 (격리된 임시 리뷰 디렉터리, 허용 목록 기준, read-only 샌드박스)
Step 3. Claude 개선 (Codex 의견을 ACCEPT / PARTIAL / REJECT / ALTERNATIVE로 분류)
Step 4. Validation (변경 범위 테스트, 회귀 확인)
Step 5. 사용자 승인 (Commit/Push는 각각 별도 승인)
```

세부 운영 규칙(모델 목표, 라운드 상한, 전달 범위, 승인 경계)은 [`CLAUDE.md`](../../CLAUDE.md)의 "Codex 독립 리뷰 워크플로" 섹션에 기록한다 — 이 ADR은 "왜 이 방향을 택했는가"를, CLAUDE.md는 "실제로 어떻게 운영하는가"를 담당한다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| Project B 식 A/A′/B/C 정량 실험을 계속 발전시킨다 | Controller/Evidence/Mock 인프라를 실제 비교 실험이 가능한 수준까지 쌓는 비용이, "지금 Project A 개발에 바로 도움이 되는 것"이라는 실익보다 크다고 사용자가 판단 |
| Codex를 전혀 쓰지 않고 Claude 단독으로 유지한다 | `AI_ENGINEERING.md`가 이미 AI 협업 방식 자체를 1급 설계 문제로 다루는 프로젝트 정체성을 갖고 있어, 독립적인 2차 리뷰어 도입이 포트폴리오 가치와 실제 결함 발견 양쪽에 부합 |
| Codex에게 Project A 저장소 전체를 read-only로 열어준다 | `.env`에 실제 DB 자격증명이 있어 저장소 루트를 통째로 노출하면 `read-only`가 쓰기만 막을 뿐 읽기는 허용한다는 한계와 충돌 — 허용 목록 기반 격리 디렉터리 방식을 채택 |

## Trade-off

- **Positive:** 실제 코드에 Codex의 독립적인 시각(정확성/보안/성능/설계/테스트 누락)이 반영됨. Project B 감사에서 드러났듯 Claude 혼자서는 놓칠 수 있는 결함(경로 검증 누락, 중첩 데이터 레드액션 공백 등 패턴)을 2차로 잡을 기회가 생김.
- **Negative / accepted risk:** Codex 호출마다 비용·레이턴시가 추가된다. `gpt-5.6-sol`의 서버측 실제 라우팅은 여전히 `NOT_VERIFIED`(Phase 1C-3 결론 유지)이며, ChatGPT 계정 기반 인증의 플랜/워크스페이스 사용량 소진 가능성도 미확정으로 남아있다. 허용 목록 기반 격리 디렉터리를 매 리뷰마다 구성하는 수동 절차 자체에 비용이 든다.
- **Follow-up:** 첫 실제 리뷰 라운드를 실행한 뒤, 격리 디렉터리 구성 절차가 실제로 번거롭지 않은지와 Codex 리뷰가 실제로 결함을 잡아내는지를 실측해 이 ADR의 "재검토 시점"을 채운다.

## 재검토 시점

- 첫 3회 실제 Codex 리뷰 라운드 실행 후, 리뷰 품질·소요 시간·비용을 실측 근거로 재검토한다.
- `gpt-5.6-sol`의 서버측 라우팅이 계속 `NOT_VERIFIED`로 남거나, ChatGPT 계정 인증이 불안정해지거나 과금 경로로 전환되면 재검토한다.
- 격리 디렉터리를 매 리뷰마다 수동으로 구성하는 비용이 실제로 커지면, 허용 목록 구성을 돕는 보조 스크립트 도입 여부를 재검토한다(이번 ADR의 범위에는 포함하지 않음).

## 변경 이력

- **2026-11-01 — Codex 모델 목표 `gpt-5.6-sol` → `gpt-6.1-sol`** (사용자 결정). 리뷰 자동화 하네스(`codex-review-harness`)가 `gpt-6.1-sol`을 정책 불변식으로 고정하고 있어, 이 프로젝트의 목표를 그쪽에 맞춰 통일했다. 두 모델 ID 모두 Codex CLI(0.163.0) 로컬 모델 목록에는 존재함을 확인했지만(`~/.codex/models_cache.json`, 2026-11-01), 서버측 실제 라우팅은 여전히 `NOT_VERIFIED`다 — 위 Trade-off/재검토 시점의 `gpt-5.6-sol` 관련 서술은 이제 `gpt-6.1-sol`에 동일하게 적용된다. 워크플로 자체(Step 1~5, 매 호출 승인, 라운드 상한)는 변경 없음. 이 하네스를 이 프로젝트에 실제로 적용할지는 여전히 별도 결정 사항이다.
