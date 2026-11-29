### Factory Metadata Generator — 2026-08-30

**질문:** ADR-010(v4) 설계대로 Product/Recipe/Equipment/Lot을 생성했을 때, (1) 같은 Equipment에서 Lot 처리 시간이 실제로 겹치지 않는가, (2) 물리적 용량(21대×2025년, Lot당 2시간) 안에 46,293개 Lot이 실제로 들어가는가, (3) 재실행해도 안전한가를 실측으로 확인한다.

**환경:**
- MacBook (Apple Silicon, arm64), macOS, Docker Desktop
- PostgreSQL 17(Docker `dip-postgres`, psycopg2), ClickHouse 24.8(Docker `dip-clickhouse`, clickhouse-connect)
- 소스: ClickHouse `wafer_map`(811,457 rows, Historical Loader로 기적재)
- Generator: `ingestion/generate_factory_metadata.py`, Batch Size 5,000

**방법:** `python3 ingestion/generate_factory_metadata.py`를 연속 2회 실행. 1회차는 빈 테이블에 전체 생성, 2회차는 동일 명령 재실행으로 Idempotency 확인. 매 실행 후 PostgreSQL에 직접 SQL을 실행해서 정합성을 검증했다(겹침 검사, 합계 대조, 분포 확인).

**결과:**

| 지표 | 1회차 | 2회차(재실행) |
|---|---|---|
| Source Lot 수 (ClickHouse 실측) | 46,293 | 46,293 |
| PostgreSQL `lot` 총 Row 수 | 46,293 | 46,293 (변화 없음) |
| Product / Recipe / Equipment | 11 / 22 / 21 | 11 / 22 / 21 (변화 없음) |
| EquipmentConfiguration 신규 삽입 | 42 | 0 |
| 총 소요 시간 | 2.03s | 1.41s |
| Peak Memory (RSS) | 77 MB | 77 MB |

**적재 후 실제 데이터 검증(1회차 기준, SQL 직접 실행):**

| 검증 항목 | 결과 |
|---|---|
| 중복 `lot_code` | 0건 (46,293 총 Row == 46,293 고유값) |
| **같은 Equipment 안에서 Lot 시간 겹침** | **0건** (LAG Window Function으로 전수 검사) |
| Equipment당 Lot 수 분포 | 최소 2,146 / 최대 2,329 / 평균 2,204.4 (설계 시 예측과 정확히 일치) |
| Timeline 실제 범위 | 2025-01-01 ~ 2025-07-14 (2025-12-31 안에 여유 있게 수렴, 최대 가동률 53.2%) |
| `wafer_count` 합계 | 811,457 (ClickHouse `wafer_map` 총 Row 수와 정확히 일치) |
| Recipe `valid_from`/`valid_to` 연속성 | 11개 Product 전부 `v1.valid_to == v2.valid_from` |
| `failure_pattern` PostgreSQL 노출 여부 | 없음 (`information_schema.columns` 조회로 확인 — 설계 원칙이 스키마 수준에서도 지켜짐) |

**해석:**
- 애초에 물리적으로 불가능했던 원래 설계(4h 처리 × 21대 × 1년 < 46,293)를, 처리 시간을 2h로 조정하고 Equipment별 독립 Queue 스케줄링으로 바꾼 것만으로 실제 데이터에서 겹침 0건, 최대 가동률 53.2%로 여유 있게 해결됐다 — Equipment 수나 Timeline 범위를 건드리지 않고 가장 단순한 변경으로 충분했다는 사전 판단이 실측으로 확인됨.
- `stable_hash(lot_code) % 21` 기반 배정이 예측(min 2,146/max 2,329)과 실제 결과가 정확히 일치 — SHA-256 기반 해시가 46,293개의 높은 카디널리티에서 매우 균등하게 분산됨을 재확인.
- 2회차 실행이 1회차보다 오히려 빨랐다(1.41s vs 2.03s) — `ON CONFLICT DO NOTHING`이 이미 존재하는 22만~46만 건 규모에서도 재확인 비용이 크지 않음을 보여준다. ClickHouse Historical Loader(ADR-009)가 자연키를 애플리케이션 레벨에서 직접 확인해야 했던 것과 달리, PostgreSQL은 실제 Unique 제약을 걸 수 있어 Idempotency 구현이 더 단순했다 — Database 별 제약 지원 차이가 신뢰성 있는 Ingestion 설계에 미치는 영향을 보여주는 사례.

**Follow-up:** Streaming Pipeline(Phase 3) 구현 시 이 Equipment Queue/Timeline과 Synthetic Sensor Generator가 실제로 맞물리는지 별도 검증 필요 — 특히 Queue 사이 유휴 시간(현재 최대 47%)을 Sensor 데이터가 어떻게 채우거나 비워둘지가 다음 설계 과제.
