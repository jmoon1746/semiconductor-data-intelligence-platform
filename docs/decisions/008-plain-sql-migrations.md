# ADR-008: 순수 SQL 파일 + 경량 추적 테이블로 Migration 관리 (Flyway/Liquibase 대신)

- **Status:** Accepted
- **Date:** 2026-08-09 (제안), 2026-08-17 (Accepted — `scripts/migrate.sh` 실제 구현, PostgreSQL/ClickHouse 양쪽 적용 및 재실행 Idempotency까지 검증 완료)
- **Deciders:** AI-assisted proposal (Claude Code); 사용자가 Data Dictionary 확정 후 실제 구현을 지시해 승인으로 처리

## 배경

Phase 2에서 PostgreSQL(Product/Recipe/Equipment/Configuration/Lot)과 ClickHouse(sensor_events/wafer_map/yield_daily) 양쪽에 실제 스키마를 만들어야 한다. 두 Database에 걸쳐 스키마 변경을 추적·재현 가능하게 관리할 방법이 필요하다.

## 결정

**Flyway/Liquibase 같은 전용 Migration Tool을 도입하지 않고, 번호가 매겨진 순수 SQL 파일 + 최소한의 자체 추적 테이블(`schema_migrations`)로 관리한다.** PostgreSQL과 ClickHouse 양쪽에 동일한 방식(파일명 규칙 + 적용 여부 추적 테이블)을 적용해서, 하나의 접근 방식으로 두 Database를 다 다룬다.

```
postgres/migrations/001_create_product.sql
postgres/migrations/002_create_recipe.sql
...
clickhouse/migrations/001_create_sensor_events.sql
...
```

각 SQL 파일 적용 시 `schema_migrations(version, applied_at)`에 기록 — 이미 적용된 파일은 재실행하지 않는 것만 보장하는 수십 줄짜리 스크립트(`scripts/migrate.sh` 또는 유사)로 충분하다.

## 대안

| 옵션 | 기각 이유 |
|---|---|
| **Flyway** | 업계 표준이고 Migration 파일 자체는 순수 SQL이라 "설명 가능한 설계"라는 프로젝트 가치와는 맞는다. 하지만 ① PostgreSQL과 ClickHouse에 동일하게 적용하려면 ClickHouse 지원 여부/설정 방식이 갈리고, ② 이 프로젝트는 팀 협업/여러 환경 간 조율 같은, Flyway가 실제로 풀어주는 문제가 아직 없는 1인 포트폴리오 프로젝트다. `flyway_schema_history` 테이블, Baseline/Repair 같은 개념을 배우는 비용이, 지금 얻는 이득보다 크다고 판단. |
| **Liquibase** | Rollback/Diff 등 더 강력한 기능을 제공하지만 Changeset을 XML/YAML/JSON으로 추상화한다 — 이 프로젝트가 일관되게 지켜온 "실제로 실행되는 SQL을 그대로 보여준다"는 설명 가능성 원칙과 어긋난다. Multi-DB 지원은 넓지만, 이 프로젝트 규모에는 과한 학습 곡선. |
| **순수 SQL, 추적 테이블도 없이 수동 실행** | 어떤 Migration이 이미 적용됐는지 알 방법이 없어 재실행 실수(중복 CREATE, 중복 INSERT) 위험이 실제로 있음 — Phase 1의 `_bootstrap_check`에서 이미 "Data Directory가 비어있을 때만 init 스크립트가 실행된다"는 걸 확인했는데, 그건 Container 최초 기동 한정이고 이후의 스키마 변경(예: 새 컬럼 추가)에는 적용되지 않는 별개 문제라 최소한의 추적은 필요. |

## Trade-off

- **Positive:** Migration 파일이 곧 실행되는 SQL 그 자체 — 별도 도구 없이 누구나 읽고 검증 가능. PostgreSQL/ClickHouse에 동일한 개념(번호 매긴 파일 + 추적 테이블)을 적용해서 배워야 할 개념이 하나로 줄어듦.
- **Negative / accepted trade-off:** Flyway/Liquibase가 기본 제공하는 Rollback, Checksum 검증, Baseline 같은 기능을 직접 만들어야 한다 — 이번 Phase에서는 "적용 여부 추적"까지만 구현하고, Rollback은 필요해지면 그때 추가한다. 실제 Data Engineer 채용 공고에 Flyway/Liquibase가 명시되는 경우가 있어, 이 프로젝트가 그 툴 자체의 실사용 경험을 보여주지는 못한다는 점은 [ADR-002](002-historical-data-load-not-recurring-batch.md)가 Airflow에 대해 취한 것과 같은 종류의 의도적 Trade-off다.
- **Follow-up:** `scripts/migrate.sh`(또는 Python 스크립트) 구현은 실제 Metadata Layer 구현 시작 시점에 함께 만든다 — 지금은 방향만 정한다.

## 재검토 시점

- 여러 사람이 이 프로젝트에 기여하게 되거나, 여러 환경(Local/CI/Staging)에 대한 조율이 실제로 필요해지는 경우 — 이때 Flyway 도입을 재검토.
- 자체 추적 스크립트가 감당 못 할 정도로 복잡한 Migration(예: 대규모 Backfill, 조건부 Migration)이 실제로 필요해지는 경우.
