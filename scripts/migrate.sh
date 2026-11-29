#!/usr/bin/env bash
# ADR-008: 순수 SQL 파일 + 경량 추적 테이블(schema_migrations) 기반 Migration 실행기.
# Flyway/Liquibase를 쓰지 않는 대신, PostgreSQL과 ClickHouse에 동일한 방식을 적용한다.
#
# 사용법:
#   scripts/migrate.sh postgres apply     # postgres/migrations/*.sql 중 미적용 파일을 순서대로 적용
#   scripts/migrate.sh postgres status    # 적용/미적용 목록 확인
#   scripts/migrate.sh clickhouse apply
#   scripts/migrate.sh clickhouse status
#
# 전제: docker compose up -d 로 dip-postgres / dip-clickhouse 가 떠 있고, .env가 로드 가능해야 한다.

set -euo pipefail

TARGET="${1:-}"
ACTION="${2:-}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -z "$TARGET" || -z "$ACTION" ]]; then
    echo "사용법: $0 <postgres|clickhouse> <apply|status>" >&2
    exit 1
fi

# shellcheck disable=SC1091
set -a; source "$REPO_ROOT/.env"; set +a

MIGRATIONS_DIR="$REPO_ROOT/$TARGET/migrations"
if [[ ! -d "$MIGRATIONS_DIR" ]]; then
    echo "Migration 디렉터리가 없습니다: $MIGRATIONS_DIR" >&2
    exit 1
fi

pg_exec() {
    docker exec -i dip-postgres psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"
}

ch_exec() {
    # --database 없이 clickhouse-client를 실행하면 CLICKHOUSE_DB(dip)가 아니라 "default" DB로 붙는다.
    # 이 버그로 인해 기존 Migration이 default에 적용된 적이 있었음 -> 반드시 명시한다.
    docker exec -i dip-clickhouse clickhouse-client --database "$CLICKHOUSE_DB" --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" "$@"
}

case "$TARGET" in
    postgres)
        pg_exec -c "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now());" >/dev/null
        applied() { pg_exec -tA -c "SELECT version FROM schema_migrations WHERE version = '$1';"; }
        record() { pg_exec -c "INSERT INTO schema_migrations (version) VALUES ('$1');" >/dev/null; }
        # -f는 Container 내부 경로를 찾으므로 쓸 수 없다 — Host의 파일 내용을 stdin으로 흘려보낸다.
        run_file() { pg_exec < "$1"; }
        ;;
    clickhouse)
        ch_exec -q "CREATE TABLE IF NOT EXISTS schema_migrations (version String, applied_at DateTime DEFAULT now()) ENGINE = MergeTree ORDER BY version;" >/dev/null
        applied() { ch_exec -q "SELECT version FROM schema_migrations WHERE version = '$1';"; }
        record() { ch_exec -q "INSERT INTO schema_migrations (version) VALUES ('$1');" >/dev/null; }
        run_file() { ch_exec --multiquery < "$1"; }
        ;;
    *)
        echo "지원하지 않는 대상: $TARGET (postgres|clickhouse만 가능)" >&2
        exit 1
        ;;
esac

shopt -s nullglob
FILES=("$MIGRATIONS_DIR"/*.sql)
shopt -u nullglob

if [[ ${#FILES[@]} -eq 0 ]]; then
    echo "$MIGRATIONS_DIR 안에 .sql 파일이 없습니다."
    exit 0
fi

for f in $(printf '%s\n' "${FILES[@]}" | sort); do
    version="$(basename "$f" .sql)"
    is_applied="$(applied "$version" | tr -d '[:space:]')"

    case "$ACTION" in
        status)
            if [[ -n "$is_applied" ]]; then
                echo "[applied]  $version"
            else
                echo "[pending]  $version"
            fi
            ;;
        apply)
            if [[ -n "$is_applied" ]]; then
                echo "[skip]     $version (이미 적용됨)"
            else
                echo "[applying] $version"
                run_file "$f"
                record "$version"
                echo "[done]     $version"
            fi
            ;;
        *)
            echo "지원하지 않는 동작: $ACTION (apply|status만 가능)" >&2
            exit 1
            ;;
    esac
done
