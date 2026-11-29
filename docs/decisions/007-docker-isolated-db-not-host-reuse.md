# ADR-007: Host의 기존 PostgreSQL/TimescaleDB를 재사용하지 않고 Docker에 격리된 환경 구성

- **Status:** Accepted
- **Date:** 2026-08-09
- **Deciders:** Project author

## 배경

개발 Mac에는 이미 Homebrew로 설치된 `postgresql@17`(포트 5432에서 실행 중)과 `timescaledb` Extension이 있습니다. 이론적으로는 이 기존 설치를 그대로 써서 이 프로젝트의 PostgreSQL로 삼을 수도 있었습니다 — 이미 설치돼 있고, TimescaleDB까지 갖춰져 있으니 당장은 더 빠르게 시작할 수 있어 보입니다.

하지만 이 프로젝트의 목표는 "내 Mac에서만 도는 환경"이 아니라 "Repository를 Clone한 다른 환경에서도 동일하게 재현 가능한 환경"입니다(Project Charter). Host의 PostgreSQL을 그대로 쓰면 이 프로젝트의 재현성이 "이 Mac에 어떤 Extension과 설정이 이미 깔려 있는가"라는, Repository 어디에도 기록되지 않는 상태에 암묵적으로 의존하게 됩니다.

## 결정

이 프로젝트의 PostgreSQL과 ClickHouse는 **Docker 안에 완전히 새로 구성**합니다(`docker-compose.yml`). Host의 기존 PostgreSQL/TimescaleDB는 삭제하지 않고, 설정을 바꾸지 않고, 데이터에 접근하지 않고, 계정/Extension/Port를 변경하지 않습니다 — 두 환경은 서로 완전히 독립적입니다. Host PostgreSQL이 5432를 이미 쓰고 있어서 Docker PostgreSQL은 Host 15432로 매핑합니다(→ [`environment.md`](../environment.md)).

## 대안

| 옵션 | 기각 이유 |
|---|---|
| Host의 기존 `postgresql@17`을 이 프로젝트의 PostgreSQL로 그대로 사용 | 재현성이 이 Mac의 로컬 설치 상태에 암묵적으로 의존하게 됨 — README/environment.md만 보고 다른 환경에서 그대로 재현할 수 없음. Host 설정을 실수로 건드릴 위험도 있고, Host의 다른 용도와 이 프로젝트의 DB 인스턴스가 뒤섞임. |
| Host의 `timescaledb` Extension을 이 프로젝트에도 사용 | 이미 설치돼 있다는 이유만으로 Extension을 채택하지 않는다는 원칙(Project Charter, "이미 Host에서 사용한 경험이 있다는 이유만으로 프로젝트 Docker 환경에 추가하지 않습니다")과 정면으로 충돌. 시계열 분석은 현재 ClickHouse가 담당하며, TimescaleDB vs. ClickHouse 비교가 실제로 필요해지면 별도 ADR/Benchmark로 다룬다. |
| Host DB를 Docker Container 안에서 Volume Mount로 재사용 (Host의 Data Directory를 Container에 연결) | Host PostgreSQL 프로세스와 Docker PostgreSQL 프로세스가 같은 Data Directory에 동시 접근하면 데이터 손상 위험이 있고, "Host 환경을 건드리지 않는다"는 원칙과도 어긋남. |

## Trade-off

- **Positive:** Repository만 Clone하면 (`docker compose up`) 다른 사람의 Mac이든, Linux든, CI 환경이든 동일한 PostgreSQL/ClickHouse가 그대로 재현됨 — 이 프로젝트가 Engineering Portfolio로서 증명하려는 것과 직접 일치.
- **Positive:** Host 환경과 완전히 분리되어 있어 이 프로젝트 작업 중 실수로 기존 Host DB(이 프로젝트와 무관한 다른 DB)에 영향을 줄 위험이 구조적으로 없음.
- **Negative / accepted cost:** 같은 종류의 DB를 두 벌(Host용, Docker용) 운영하게 되어 로컬 리소스(메모리/디스크)를 더 씀. 포트도 기본값(5432)을 그대로 못 쓰고 15432로 바꿔야 함. 개발자가 매번 "지금 어느 PostgreSQL에 접속하고 있는지" 헷갈릴 여지가 있음 — `environment.md`에 접속 방법을 명확히 문서화해 완화.

## 재검토 시점

이 프로젝트가 여러 사람이 함께 쓰는 공유 환경으로 확장되거나, Host 리소스 제약이 실제 문제가 되는 경우(예: 노트북에서 리소스가 부족해짐) — 그때도 Host DB를 재사용하는 방향이 아니라, Docker 리소스 제한 설정이나 Cloud 환경으로의 이전을 먼저 검토한다.
