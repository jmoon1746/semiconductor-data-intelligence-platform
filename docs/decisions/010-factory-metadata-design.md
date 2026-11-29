# ADR-010: Factory Metadata 설계 — Label-Independent Lot ↔ Product/Recipe/Equipment 매핑

- **Status:** Accepted
- **Date:** 2026-08-30 (v1) → v2(Equipment Leakage 제거) → v3(stable hash, Recipe valid_from/to, Synthetic Timeline 표시) → **v4**(Timeline·Equipment 용량 정합성, Recipe 시간 체계 분리)
- **Deciders:** Project author (AI 제안, 4차례 리뷰를 거쳐 확정)

## 핵심 원칙 (전체를 지배)

**Failure Pattern은 Product/Recipe/Equipment 배정 로직의 입력으로 사용하지 않는다.** 결함과 공정 조건의 상관관계가 필요하면 Synthetic Sensor/Configuration 단계에서 원인을 먼저 주입하고 결과가 거기서 나오게 한다(순서를 바꾸지 않는다).

## v4에서 고친 것 — 물리적 정합성 문제 2건

### 문제 1: Lot Timeline과 Equipment 용량이 애초에 안 맞았음

46,293 Lot × 4시간 처리, 21대 Equipment, 2025년 한 해(8,760시간)라는 원래 가정을 실측 검증하니:

```
21대 × 8,760시간 / 4시간 = 45,990 Lot  <  46,293 Lot
```

100% 가동을 가정해도 물리적으로 다 처리할 수 없었다. 게다가 원래 설계(v3)는 Lot의 `start_time`을 "`lot_code` 정렬 순서를 연도 전체에 균등 분산"으로 정한 뒤 Equipment를 **별도로**(Recipe 경유) 배정했기 때문에, 같은 Equipment에 배정된 두 Lot의 처리 시간이 겹칠 수 있었다.

**추가로 확인한 것**: v3의 Equipment Type 배정(`stable_hash(recipe_id) % 7`)을 실제로 계산해보니, Product가 11개뿐이라 **MISC Product(26,873개 Lot, 전체의 58%)가 통째로 Type 하나에 쏠렸다** — 그 Type의 한 대당 약 8,958개 Lot을 감당해야 해서 문제가 더 심각해졌다(1시간 미만으로 줄여도 빠듯함).

### 문제 2: Recipe `valid_from DEFAULT now()`가 Synthetic Timeline과 실제 시각을 섞음

`valid_from TIMESTAMPTZ NOT NULL DEFAULT now()`는 Migration을 적용하는 **실제 현재 시각**을 기본값으로 쓴다 — 2025년 Synthetic Timeline과 무관한 값이 끼어들 위험이 있었다.

## 결정 (v4)

### A. Equipment 배정을 `lot_code` 직접 해시로 단순화 (Recipe/Product 경유 제거)

실측 확인: `stable_hash(lot_code) % 21`을 46,293개 실제 `lot_code` 전체에 적용하면 —

```
21개 버킷 lot 수: 최소 2,146 / 최대 2,329 / 평균 2,204.4  (편차 ±4% 이내, 매우 균등)
```

Product/Recipe(11개, 카디널리티 낮음)를 거치는 대신, **카디널리티가 훨씬 높은(46,293개) `lot_code`를 직접 해시**하면 자연스럽게 균등 분산된다. 따라서:

- **`equipment_index = stable_hash(lot_code) % 21`**
- `equipment_type = equipment_index // 3` (7종 중 하나), `equipment_instance = equipment_index % 3` (그 Type 안 3대 중 하나)
- Recipe/Product는 더 이상 Equipment 배정에 관여하지 않는다 — Equipment Type 7종(Etcher/Furnace/CMP/Photolithography/Wafer Handler/Ion Implanter/Deposition) 이름은 그대로 유지하되, 순수하게 "표준 공정 단계 이름표"일 뿐이라는 성격이 더 명확해졌다.
- 여전히 `failure_pattern`은 입력으로 쓰지 않는다.

### B. Equipment별 Queue 기반 순차 스케줄링 (겹침 없음, 최소 구현)

전체 Lot을 날짜 범위에 균등 배치하는 대신, **21개 Equipment 각각을 독립된 Queue로 취급**한다:

1. 각 Equipment(21대)에 배정된 Lot들을 모은다(위 A의 결과).
2. 같은 Equipment 안에서는 `lot_code` 오름차순으로 정렬한다(결정적 순서).
3. 각 Equipment Queue는 `2025-01-01T00:00:00Z`부터 시작해서, Lot을 순서대로 하나씩 **뒤이어(앞 Lot의 `end_time` = 다음 Lot의 `start_time`)** 배치한다. 처리 시간 T는 아래 C에서 정한 고정값.

이러면 **같은 Equipment에서 두 Lot의 시간이 겹치는 경우가 구조적으로 없다** — 실제 MES Scheduler처럼 우선순위/셋업시간/유지보수 Gap을 모델링하지는 않는다(과설계 방지, "최소한의 deterministic scheduling" 기준). 여러 Equipment는 서로 독립된 병렬 자원이므로 같은 시각에 서로 다른 Equipment가 서로 다른 Lot을 처리하는 것은 정상이며 겹침이 아니다.

### C. Lot 처리 시간을 4시간 → **2시간**으로 조정

가장 부하가 큰 Equipment Instance(2,329개 Lot, 위 A 실측)를 기준으로:

```
2,329 Lot × 2시간 = 4,658시간  /  8,760시간(1년) = 53.2% 가동률
```

100% 가동을 가정하지 않고도(현실적인 여유 포함) 1년 안에 여유 있게 들어간다. Equipment 수(21대)나 Synthetic Timeline 범위(2025년)는 바꾸지 않고 처리 시간만 조정하는 것으로 충분했다 — 가장 단순한 해결책을 우선한다는 기준에 맞음.

**결과적으로 `lot.end_time = lot.start_time + 2h`로 확정.** (기존 4h에서 변경)

### D. Recipe `valid_from`/`valid_to`: `DEFAULT now()` 제거, Synthetic Timeline 값으로 명시적 생성

```sql
ALTER TABLE recipe ADD COLUMN valid_from TIMESTAMPTZ NOT NULL;  -- DEFAULT 없음 — Generator가 명시적으로 채움
ALTER TABLE recipe ADD COLUMN valid_to   TIMESTAMPTZ;           -- NULL = 현재 유효
```

값은 Factory Metadata Generator가 **위 B의 스케줄링 결과(각 Lot의 실제 `start_time`)로부터 사후 계산**한다(아래 §E-4 참고) — Migration은 값을 미리 정하지 않고 컬럼만 만든다. 같은 이유로 `equipment_configuration.effective_from`도 `DEFAULT now()`를 제거하고 Generator가 명시적으로 채운다(Equipment `install_date`와 같은 2024년 Synthetic 시점 — Recipe와 동일한 문제였음, 함께 수정).

`recipe.created_at`/`product.created_at`/`equipment_configuration`의 감사용 타임스탬프는 **DB에 실제로 적재된 시각**을 의미하므로 그대로 `DEFAULT now()`를 유지한다 — Synthetic Timeline(`valid_from`/`effective_from`, 공정상 유효 시작)과는 다른 개념이라는 걸 컬럼 설명에 명시한다(`data-dictionary.md`에 이미 반영).

## E. Lot 매핑 — 최종 알고리즘 (v4, 순서가 중요 — 순환 의존성 제거됨)

각 실제 `lot_code`(46,293개)에 대해, **이 순서로만** 계산 가능하다(Equipment가 더 이상 Recipe에 의존하지 않아 순환이 사라짐):

1. `dominant_die_count` = Lot 내 최빈 die_count → **Product** (die_count 상위 10개 중 하나, 또는 `PRD-MISC`)
2. `wafer_count` = ClickHouse `wafer_map`에서 `lot_code`로 실측 집계
3. **Equipment**: `equipment_index = stable_hash(lot_code) % 21` → Type(`// 3`) + Instance(`% 3`) (§A)
4. **Scheduling**: 21개 Equipment Queue 각각에서 `lot_code` 오름차순으로 순차 배치, `start_time`/`end_time = start_time + 2h` (§B, §C)
5. **Recipe**: 3에서 Equipment와 무관하게 이미 정해진 Product별로, 그 Product에 속한 모든 Lot을 4에서 나온 `start_time` 순으로 정렬해 앞쪽 절반=v1, 뒤쪽 절반=v2 결정. `v1.valid_from` = 그 Product 최초 Lot `start_time`, `v1.valid_to = v2.valid_from` = 전환 Lot의 `start_time`, `v2.valid_to = NULL`.

`failure_pattern`은 1~5 어디에도 입력되지 않는다.

## Synthetic Timeline 표시 (v3에서 확정, 변경 없음)

`is_synthetic_timeline` Boolean 컬럼은 추가하지 않는다. 대신 `COMMENT ON TABLE`/`COMMENT ON COLUMN`(PostgreSQL) + `docs/domain-model.md` + `docs/data-dictionary.md`에 명시한다(구체적 문구는 v3 § 및 각 문서에 이미 반영됨). 처리 시간이 4h→2h로 바뀐 점만 갱신한다.

## 대안 (v4 추가분)

| 옵션 | 기각 이유 |
|---|---|
| Equipment 수를 늘려서 용량 문제 해결 (예: 21 → 30대) | 임의로 숫자를 키우는 것보다, 실제 계산으로 처리 시간 하나만 조정해도 충분히 여유(53%)가 생기므로 더 단순한 해결책을 우선함 |
| Synthetic Timeline 범위를 2025년보다 늘림(예: 2년) | 같은 이유로 불필요 — 처리 시간 조정만으로 충분 |
| Equipment Type을 Product 기반으로 유지하되 MISC를 여러 Type에 나눠 분산 | 가능하지만 "MISC를 어떻게 나눌지"에 대한 새로운 임의 규칙이 또 필요해짐 — `lot_code` 직접 해시가 규칙 하나로 균등 분산을 자연스럽게 달성하므로 더 단순함 |
| 실제 MES Scheduler 수준의 우선순위/셋업시간/교대조 모델링 | 명시적으로 과설계 — 이번 요구사항은 "겹치지 않는 최소한의 결정적 스케줄링"이지 실제 생산 스케줄러가 아님 |

## Trade-off (v4 추가분)

- **Positive:** 용량이 실측으로 검증됨(최대 53.2% 가동률, 여유 있음) — "그럴듯해 보이지만 실제로는 불가능한" 설계를 피함.
- **Positive:** Equipment 배정이 `lot_code` 하나의 고카디널리티 키로만 결정되어 쏠림이 사실상 사라짐(±4%).
- **Negative / accepted trade-off:** Equipment가 더 이상 Product/Recipe와 직접 연결되지 않아 "이 Recipe는 이 장비군에서만 돈다"는 이야기는 약해졌다 — 대신 "같은 Equipment가 같은 시간대에 겹쳐서 두 Lot을 동시에 처리하지 않는다"는, Sensor Streaming과 실제로 연결될 때 더 중요한 정합성을 확보했다. 이번 단계의 우선순위(요청사항)에 맞춰 후자를 선택.
- **Negative / accepted trade-off:** 각 Equipment Queue가 처리 시간 합만큼만 채워지고(최대 53%), 나머지 기간은 그 Equipment에 배정된 Lot이 없다 — 실제 Fab처럼 연중 고르게 가동되는 그림은 아니다. 이번 Phase에서는 "겹치지 않음"이 "연중 고른 가동률"보다 우선순위가 높다고 판단(사용자 요청 기준).

## 재검토 시점

- Streaming Pipeline(Phase 3)에서 Synthetic Sensor Generator가 이 Equipment Queue/Timeline과 실제로 맞물릴 때, Queue 사이 유휴 시간(idle time) 동안의 Sensor 데이터를 어떻게 다룰지 재검토.
- 여러 Recipe 버전(3개 이상)이 필요해지면 별도 이력 테이블 재검토(v3과 동일).
- Phase 5(AI Insight)에서 Configuration 이상 구간 주입 설계 시점.
