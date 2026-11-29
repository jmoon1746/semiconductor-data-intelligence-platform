# Local Development Environment

Status: **Phase 1 — 검증 완료.** 이 문서는 실제로 실행하고 확인한 결과를 기준으로 작성했습니다 (파일만 만들고 끝낸 게 아니라 `docker compose up` → Health Check → Connection Test → Persistence Test까지 직접 실행). PostgreSQL과 ClickHouse만 다룹니다 — Kafka, Grafana, Python Pipeline은 이후 Phase에서 추가됩니다.

## 왜 Host의 기존 PostgreSQL/TimescaleDB를 쓰지 않는가

이 Mac에는 이미 Homebrew로 설치된 `postgresql@17`(포트 5432)과 `timescaledb` Extension이 있습니다. 이 프로젝트는 그걸 **재사용하지 않고**, Docker 안에 완전히 새로운 PostgreSQL/ClickHouse 환경을 만듭니다. Host 환경은 삭제·설정 변경·데이터 접근·계정/Extension/Port 변경 없이 그대로 둡니다. 이 결정의 배경은 [ADR-007](decisions/007-docker-isolated-db-not-host-reuse.md)을 참고하세요 — 목표가 "내 Mac에서만 도는 환경"이 아니라 "Repository를 Clone한 다른 환경에서도 동일하게 재현 가능한 환경"이기 때문입니다.

## 사전 요구사항

- macOS (Apple Silicon 기준으로 검증함; Intel Mac도 Docker Desktop이 지원하지만 별도 검증은 안 함)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) — Docker Engine + Compose v2 CLI Plugin이 함께 설치됨
- Homebrew(선택) — `brew install --cask docker`로 설치 가능

## Docker 설치 확인

```bash
docker --version          # Docker version 29.6.2, build dfc4efb (검증 시점 기준)
docker compose version    # Docker Compose version v5.3.1
docker info                # Server 섹션이 나오면 Daemon이 켜진 것 — 에러가 나오면 Docker Desktop 앱을 먼저 실행
```

Docker Desktop은 설치 후 **앱을 최소 한 번 직접 실행**해야 합니다 (메뉴바 Whale 아이콘이 "Engine running" 상태가 될 때까지). 이 단계는 라이선스 동의와 시스템 권한(관리자 암호) 승인이 필요해서 자동화할 수 없습니다 — Troubleshooting 참고.

## 서비스 구성

| 서비스 | 역할 | Image | 실제 확인된 버전 |
|---|---|---|---|
| `postgres` | Metadata / Master Data Store (Equipment, Product, Recipe, Lot, Configuration, AI Insight Metadata) | `postgres:17` | PostgreSQL 17.10 (Debian, aarch64 네이티브) |
| `clickhouse` | Analytics Data Store (Sensor Event, Wafer/Defect Analytics, Aggregation) | `clickhouse/clickhouse-server:24.8` | 24.8.14.39 |

### 버전을 이렇게 고른 이유

- `latest` Tag는 쓰지 않음 — 재현성이 이 프로젝트의 핵심 목표이기 때문에, 언제 Pull하든 같은 버전이 나와야 함.
- **PostgreSQL 17**: 이 프로젝트의 Database Engineering 배경(PostgreSQL/EDB 운영 경험)과 맞는 최신 안정 Major 버전. 공식 이미지가 arm64를 Native 지원하며(`platform: linux/amd64` 강제 없이 그대로 aarch64 바이너리로 기동됨을 실제 확인), Host의 `postgresql@17`과 Major 버전이 같아 SQL 문법/기능 차이로 인한 혼란이 없음(단, 인스턴스 자체는 완전히 분리됨 — 위 ADR-007 참고).
- **ClickHouse 24.8**: Stable 계열의 최신에 가까운 버전. 별도 Extension 없이 공식 이미지 그대로 arm64 Native 지원.
- 두 이미지 모두 `docker compose up` 시 정상 Pull 및 aarch64로 기동되는 것을 실제로 확인했고(에뮬레이션 경고 없음), 별도 Platform 강제가 필요 없었습니다.

## Port

| 서비스 | Container 내부 Port | Host Port | 이유 |
|---|---|---|---|
| PostgreSQL | 5432 (기본값 유지) | **15432** | Host에 Homebrew `postgresql@17`이 이미 5432를 점유 중이라 충돌 회피. Container 내부는 표준 5432 그대로. |
| ClickHouse HTTP | 8123 (기본값 유지) | **8123** | Host에서 사용 중인 프로세스가 없어 충돌 없음 — 기본값 그대로 사용. |
| ClickHouse Native TCP | 9000 (기본값 유지) | **9000** | 위와 동일. |

Port 번호는 `.env`의 `POSTGRES_HOST_PORT` / `CLICKHOUSE_HTTP_PORT` / `CLICKHOUSE_NATIVE_PORT`로 조정 가능합니다.

## Volume

Named Volume 두 개를 사용합니다 — `postgres_data`, `clickhouse_data` (실제 이름은 `data-intelligence-platform_postgres_data` / `..._clickhouse_data`, Compose Project 이름이 접두어로 붙음). Container를 지우고 다시 만들어도 데이터가 남는 이유가 이 Volume입니다.

## Network

Compose가 만드는 프로젝트 전용 단일 Network(`data-intelligence-platform`) 하나만 사용합니다. Container끼리는 Host Port가 아니라 **Service 이름**으로 통신합니다 — 예를 들어 나중에 추가될 Kafka Consumer는 `localhost:15432`가 아니라 `postgres:5432`, `clickhouse:9000`으로 접속합니다. Kafka/Grafana가 추가돼도 지금은 이 Network 하나로 충분하며, 미리 여러 Network로 나누지 않았습니다.

## 시작 방법

```bash
cp .env.example .env    # 값을 채운다 (POSTGRES_PASSWORD 등 실제 값 입력)
docker compose config    # 설정이 의도대로 resolve되는지 확인 (선택이지만 권장)
docker compose up -d
docker compose ps         # 두 서비스 모두 STATUS가 "healthy"인지 확인
```

## 종료 방법

```bash
docker compose down       # Container/Network만 제거, Volume(데이터)은 남음
docker compose down -v    # Volume까지 삭제 — 데이터가 전부 사라짐, 되돌릴 수 없음
```

**`down -v`는 비가역적이라 자동으로 실행하지 않습니다.** 개발 중 데이터를 완전히 초기화하고 싶을 때만 직접 실행하세요.

## 접속 방법

```bash
# PostgreSQL — Container 안에서
docker exec -it dip-postgres psql -U <POSTGRES_USER> -d <POSTGRES_DB>

# PostgreSQL — Host에서 (psql 클라이언트가 있다면)
psql -h localhost -p 15432 -U <POSTGRES_USER> -d <POSTGRES_DB>

# ClickHouse — Container 안에서
docker exec -it dip-clickhouse clickhouse-client --user <CLICKHOUSE_USER> --password <CLICKHOUSE_PASSWORD>

# ClickHouse — Host에서 HTTP Interface
curl "http://localhost:8123/?query=SELECT+1"
```

## Health Check

| 서비스 | 방식 | 왜 이렇게 했는가 |
|---|---|---|
| PostgreSQL | `pg_isready -U <user> -d <db>` | Container Process가 떠 있는지가 아니라, 실제로 그 User/DB로 연결 요청을 받을 준비가 됐는지 확인. Process는 떠 있지만 아직 초기화 중이라 연결을 못 받는 구간을 "healthy"로 오판하지 않기 위함. |
| ClickHouse | `wget --spider http://localhost:8123/ping` | ClickHouse의 `/ping` HTTP Endpoint는 Query Engine이 실제로 요청을 처리할 수 있을 때만 응답함. 단순히 Port가 열려 있는지가 아니라 실제 서비스 가능 상태를 확인. |

두 Health Check 모두 `docker compose ps`에서 `(healthy)`로 실제 확인했습니다.

## Persistence — 실제 검증 결과

다음 시나리오를 직접 실행해서 확인했습니다.

1. 각 DB에 Test Data 삽입 (`_bootstrap_check` 테이블에 marker row 추가)
2. `docker compose down` (Container 제거, Volume은 유지)
3. `docker volume ls`로 Volume이 실제로 남아있는지 확인
4. `docker compose up -d`로 재기동
5. Marker row가 그대로 남아있는지 확인 → **PostgreSQL, ClickHouse 모두 데이터 유지 확인**

한 가지 확인된 세부 사항: 재기동 시 `postgres/init/`, `clickhouse/init/`의 초기화 스크립트는 **다시 실행되지 않았습니다** (row 개수가 중복되지 않음). 이는 두 이미지 모두 `docker-entrypoint-initdb.d`를 **Data Directory가 비어 있을 때(최초 초기화 시)만** 실행하기 때문입니다 — Volume에 이미 데이터가 있으면 초기화 스크립트는 건너뜁니다. 나중에 초기화 스크립트를 스키마 Migration 용도로 오해하지 않도록 기록해둡니다.

## 기본 Troubleshooting

### 증상: `clickhouse-client`로 만든 테이블이 안 보이거나(`Unknown table`) 데이터가 안 보임
- **원인**: `clickhouse-client`를 `--database` 옵션 없이 실행하면 `.env`의 `CLICKHOUSE_DB`(예: `dip`)가 아니라 ClickHouse의 **`default` DB**로 접속된다. 이 상태로 Migration/Insert를 하면 의도한 DB가 아니라 `default`에 테이블/데이터가 쌓인다 — 실제로 `scripts/migrate.sh`에 이 버그가 있었고 Historical Loader 검증 중 발견되어 수정됨.
- **진단**: `docker exec dip-clickhouse clickhouse-client --user ... --password ... -q "SHOW TABLES FROM default"`로 `default` DB에 테이블이 있는지 확인.
- **최종 해결 방법**: `clickhouse-client` 실행 시 항상 `--database "$CLICKHOUSE_DB"`를 명시(`scripts/migrate.sh` 수정 완료). `docker-entrypoint-initdb.d`로 실행되는 `clickhouse/init/*.sql`은 최상단에 `USE dip;`을 명시(entrypoint가 `--database`를 자동으로 넘겨주지 않기 때문).

### 증상: `brew install --cask docker` 도중 실패, Docker.app이 설치되지 않음
- **원인**: Cask 설치 마지막 단계(`/usr/local/bin` 생성 등)가 `sudo` 권한을 요구하는데, 비대화형(non-interactive) 환경에서는 암호를 입력할 방법이 없어 실패하고 자동으로 롤백됨.
- **시도한 해결 방법**: 자동화된 환경에서 재시도 — 동일하게 실패.
- **최종 해결 방법**: 사용자가 실제 터미널(암호 입력 가능한 환경)에서 `brew install --cask docker`를 직접 실행. 이후 정상 설치됨.

### 증상: `docker compose` 명령이 `unknown command`로 실패
- **원인**: Docker CLI(`docker`)는 설치됐지만 Docker Desktop 앱을 아직 한 번도 실행하지 않아 Compose v2 Plugin(`~/.docker/cli-plugins/docker-compose`)이 아직 설정되지 않음.
- **최종 해결 방법**: Docker Desktop 앱을 직접 실행해서 최초 설정(라이선스 동의, 권한 승인)을 완료 — 이후 `docker compose version`이 정상 동작함.

### 증상: `docker info`에서 `failed to connect to the docker API` 에러
- **원인**: Docker Desktop 앱(실제 Daemon을 띄우는 VM)이 실행되지 않은 상태.
- **최종 해결 방법**: Docker Desktop 앱을 열어 메뉴바 아이콘이 "Engine running" 상태가 될 때까지 대기.

### Port 충돌이 의심될 때
```bash
lsof -iTCP -sTCP:LISTEN -P | grep -E ":15432|:8123|:9000"
```
이미 다른 프로세스가 쓰고 있다면 `.env`의 `*_HOST_PORT` 값을 바꾸고 `docker compose up -d`로 재기동하세요.
