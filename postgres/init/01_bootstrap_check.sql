-- Phase 1: docker-entrypoint-initdb.d 초기화 메커니즘이 실제로 동작하는지 확인하기 위한 최소 스크립트.
-- 실제 Domain Schema(Equipment/Product/Recipe/Lot 등, docs/data-model.md 참고)는
-- Phase 1의 후속 작업(Metadata Layer)에서 별도 Migration으로 추가한다.

CREATE TABLE IF NOT EXISTS _bootstrap_check (
    checked_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    note        TEXT NOT NULL
);

INSERT INTO _bootstrap_check (note)
VALUES ('data-intelligence-platform: PostgreSQL init script executed');
