# ADR-014: Synthetic Process Route — 다단계 공정 흐름 모델

- **Status:** Proposed — 구현·검증 후 Accepted 전환은 사용자 승인 대상
- **Date:** 2026-11-12
- **Deciders:** 사용자(초기 6단계 Route 채택, 아래 설계 조건), Project author(설계·구현)

## 배경

지금까지 Lot은 장비 1대(`lot.equipment_id`)에서 120분 처리되는 모델이었다(ADR-010). 그래서 "어느 공정 단계의 어느 장비가 수율 저하와 연관되는가"라는 질문 자체를 표현할 수 없었다.

WM-811K에는 공정 이력이 **없다**. 따라서 공정 흐름은 전부 Synthetic이어야 하고, 실제 이력처럼 보이게 해서는 안 된다.

## 결정

1. **초기 Route는 `R-SYN-6` v1, 6단계다.**
   - 순서: PHOTO(Photolithography) → ETCH(Etcher) → DEPO(Deposition) → CMP → IMPL(Ion Implanter) → FURN(Furnace).
   - 실제 반도체 공정의 고정 순서가 아니라 **시뮬레이션용 단순화 경로**다. 실제 공정은 수백 단계이고, 같은 공정이 여러 번 반복된다.
2. **스키마는 순서 변경과 반복을 지원한다.**
   - `route_step`은 `(route_id, step_seq)`만 유일하다. 같은 `step_code`·장비 Type이 여러 번 나와도 된다.
   - 순서를 바꾸려면 새 Route 버전을 만든다(기존 Route는 수정하지 않는다).
3. **Lot 공정 이력은 `lot_step_history`에 둔다.** 기록 항목은 다음과 같다.
   - `(dataset_id, lot_id, step_seq)`별 route_id, equipment_id, recipe_id, queue_entered_at, start_time, end_time
   - `recipe_id`는 Lot의 제품 Recipe(ADR-010)다. 단계별 Recipe 파라미터는 `route_step.nominal_parameters`(설계 가정)로 둔다.
4. **배정 규칙(결정적).**
   - Lot을 기존 `lot.start_time`(v1 투입 시각) 순서로 투입한다.
   - 각 단계에서 Type이 맞는 장비 3대 중 가장 먼저 비는 장비에 배정한다. 동률이면 `stable_hash` 순서를 따른다.
   - 단계 사이 이송 시간은 5분, 단계 처리 시간은 `route_step.nominal_minutes`(10~15분)다.
   - **v1 호환:** `lot.equipment_id`의 Type이 Route 단계 Type과 같으면, 그 단계는 같은 장비로 고정한다(pin). 그래서 "v1에서 ETCH-02로 처리된 Lot"은 v2에서도 ETCH 단계가 ETCH-02다.
   - `lot.equipment_id`, `lot.start_time` / `end_time` 등 기존 열과 데이터는 **변경하지 않는다**.
   - Failure Pattern과 Yield는 배정의 입력이 아니다(ADR-010 원칙).
5. **검증 뷰.** 운영 불변식으로 감시한다.
   - `v_lot_step_equipment_overlap`: 같은 장비의 처리 시간 겹침
   - `v_lot_step_order_violation`: 단계 순서·시간 역전, Type 불일치, 누락 단계
6. **버전과 추적.**
   - `synthetic_dataset`이 생성 단위(dataset_code, 버전, 생성기 버전, seed, 파라미터, 행 수)를 기록한다.
   - 기존 센서 데이터는 `sensor_v1`로 등록한다.
   - v1의 알려진 공백(2025-02-04 일부, 2025-02-03 미생성)은 `data_quality_issue`에 기록한다. 숨기거나 복구하지 않는다.
7. **표현 원칙.** Route·공정 이력·대기 시간·장비 가동률은 모두 Synthetic이다. 분석 결과는 실제 FAB 운영 지표로 제시하지 않는다.

## 구현 상태 (2026-11-12, Accepted 전환 판단용)

- PostgreSQL `010_create_process_route.sql`, `011_fix_lot_step_order_violation.sql`, `process/route.py`, `process/generate_route.py`.
- 독립 리뷰 A(2026-11-12, 1회) 지적 4건(Medium)을 모두 수용했다.
  - 검증 뷰가 놓치던 경우 3가지를 재현한 뒤 011로 보강했다: 다음 단계 대기가 이전 단계 종료보다 이른 경우, 투입 전 대기, 이력이 없는 Lot.
  - 해시는 초 단위에서 마이크로초 단위로 바꿨다.
  - verify에 Route 정의·식별 검사를 더했다.
  - 재리뷰 A2(1회)에서 수정분에 새 결함은 없었다.
  - 재리뷰의 Low 1건(자동 회귀 테스트 부재)도 수용했다. `judge()` 단위 테스트 5개와, 항상 롤백하는 DB 통합 테스트 5개(`process/test_generate_route.py`)를 추가했다.
  - 이 테스트 추가분은 리뷰 예산(envelope) 재리뷰에서 다시 확인했다.
    - 1회차 Low 1건: DB 테스트가 Route 생성을 전제했다. 롤백 트랜잭션 안에서 Route를 만들도록 고쳤다.
    - 2회차: **clean**.
- 데이터셋 1: 277,758행, seed 20250101.
- **검증:**
  - 장비 겹침 뷰 0행, 순서 위반 뷰 0행.
  - 재생성 해시 = 저장 해시 = DB 행 해시.
  - `lot` md5가 전후 동일하다.
- **측정값:**
  - Lot 사이클 평균 153.8분, 최대 222분.
  - PHOTO 대기 평균 35.6분. 첫 단계에 동시 투입이 몰리는 v1 투입 패턴 때문이다.
- 센서 v1은 `sensor_events.v1`로 등록했다. 데이터 품질 이슈 2건은 `accepted_known_gap`이다.
- 센서 v2는 `sensor_events_v2`로 따로 저장한다(ClickHouse 005, Topic `sensor-events-v2`).
- **Phase 5b 종료 기준 대비(2026-11-12):** 모두 충족했다.
  - 마지막 독립 리뷰가 clean이다.
  - 하네스 계획 원장에서 T2·T3이 `done`이다(HB-8 해결 후 연결).
  - 필수 테스트가 통과했고, 실제 데이터 체크섬이 생성 전과 같다.
- **Accepted 전환 제안:** 구현과 검증 결과가 결정 내용과 일치한다. 전환 여부는 사용자가 승인한다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| `lot` 테이블에 단계 열 추가 | 단계 수가 Route마다 다르고 반복도 있어 정규화가 깨진다. 기존 열 변경은 ADR-010 데이터와 충돌한다 |
| 기존 Lot Timeline을 다단계로 다시 생성 | v1 센서 데이터·분석과의 연결이 끊긴다. 사용자 결정(v1 보존, v2 별도)과도 맞지 않는다 |
| 단계마다 120분(v1과 같은 처리 시간) | 장비 Type당 3대로는 46,293 Lot × 6단계를 Timeline 안에 처리할 수 없다(Type당 약 3만 시간 > 4,680시간). 10~15분이면 Type당 가동률이 약 55~83%다(실측) |
| 실제 공정 순서를 흉내 낸 수십 단계 | 근거 자료 없이 그럴듯한 순서를 만드는 것은 사실처럼 보이는 허구다. 단순화하고 그 사실을 명시하는 편이 정직하다 |

## Trade-off

- **Positive:** 단계 × 장비 × 시간 단위로 원인 후보를 분석할 수 있다. 결정적 재생성이 가능하고, v1과 비교할 수 있다.
- **Negative / accepted risk:**
  - 단계 처리 시간과 Route는 설계 가정이다.
  - 배정이 FIFO 단순 스케줄러라 실제 디스패칭(우선순위, 배치 처리)을 반영하지 않는다.
- **Follow-up:** ADR-015(Synthetic 수율 영향), 센서 v2(단계 기반 생성).

## 재검토 시점

- 실제 공정 구조(공개 자료)를 근거로 Route를 바꿀 때.
- 배치 장비(Furnace)나 반복 단계를 넣을 때(새 Route 버전).
- 가동률이나 대기 시간을 분석 결론으로 쓰고 싶어질 때(스케줄러 현실성 재검토).
