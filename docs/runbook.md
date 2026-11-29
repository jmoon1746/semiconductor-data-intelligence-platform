# Runbook

Status: **템플릿 — 아직 Production 배포 없음.** 각 컴포넌트가 실제로 동작하기 시작하면서(Phase 0의 로컬 docker-compose부터) 채워지며, 이론적으로 서술만 하는 게 아니라 실제로 장애를 재현·해결해본 뒤에 검증됩니다. 테스트되지 않은 Runbook 항목은 절차가 아니라 추측입니다.

## 이 문서를 쓰는 방법

각 항목: 증상 → 유력한 원인 → 진단 절차 → 해결 → 예방. 항목은 장애를 실제로 재현하고 최소 한 번 처리해본 뒤에만 추가합니다(초기에는 로컬 재현으로 충분) — 이렇게 해야 추측성 서술이 되지 않고 정직하게 유지됩니다.

**스코프에 대한 참고:** 이 문서는 플랫폼 자체를 운영하는 것(Kafka/ClickHouse/PostgreSQL을 건강하게 유지하는 것)을 다루며, 제품의 Alert/Notification 시스템(스코프에서 명시적으로 제외 — → [ADR-003](decisions/003-analytics-platform-scope.md))이 아닙니다. 아래 "장애가 되기 전에 무엇이 알려주는가"는 운영자(프로젝트 작성자 본인)가 스택을 운영하기 위해 쓰는 로컬 모니터링을 가리키는 것이지, 플랫폼이 제공하는 기능이 아닙니다.

## 로컬 환경

### 스택 기동 (2026-11-12 기준 5개 서비스)
```
docker compose up -d                       # postgres, clickhouse, kafka, grafana (모두 healthy 확인: docker compose ps)
scripts/migrate.sh postgres apply && scripts/migrate.sh clickhouse apply
scripts/kafka_topics.sh apply              # sensor-events (자동 생성 꺼짐)
python3 streaming/sensor_generator.py --start 2025-01-01 --end 2025-02-01 \
    --scenarios streaming/scenarios/phase3_2025_01.json --sink kafka
python3 streaming/pipeline_check.py --expect <보낸 건수>   # 유실·중복·DLQ·지연·Lag
python3 insight/generate_insight.py --start 2025-01-08 --end 2025-02-01 --provider offline
```
### Process Route · 센서 v2 · Synthetic 수율 (Phase 5b, ADR-014/015)
```
python3 -m process.generate_route plan | apply | verify     # Route 이력(데이터셋 이미 있으면 apply 거부)
python3 -m process.generate_route register-v1              # 센서 v1 등록 + 데이터 품질 이슈(멱등)
python3 streaming/sensor_v2.py generate --route-dataset 1 --start 2025-01-01 --end 2025-02-01 \
    --scenarios streaming/scenarios/v2_route_2025_01.json --sink kafka
python3 streaming/sensor_v2.py check --v1-baseline <v1 체크섬 파일> --mark-complete   # 기준선 파일 필수(생성 전에 v1 count/uniq/checksum 저장). 없으면 ok=false
python3 -m process.synthetic_yield apply | verify          # 시나리오는 불변(같은 ID 재생성 거부)
python3 analytics/route_scenario_analysis.py               # analysis/phase5b_*
```
- 롤백 SQL(파괴적, 사용자 승인 후에만): `process/sql/rollback_011_*.sql` → `rollback_010_*.sql`(PostgreSQL), `rollback_005_*`, `rollback_006_*`(ClickHouse, 006 → 005 순서).
- `docker exec -i ... clickhouse-client -q "INSERT ..."`를 표준입력이 열린 채 실행하면 데이터를 기다리며 멈춘다(2026-11-12 실측). `</dev/null`을 붙인다.

Grafana: http://127.0.0.1:3000 (익명 Viewer, 로컬 바인딩 전용). 대시보드 쿼리 검증: `python3 grafana/build_dashboard.py --verify`.

### 중지 / 초기화
TBD — Reset이 ClickHouse/PostgreSQL Volume을 지울지 보존할지 명시적으로 결정해야 합니다. 개발 중 실수로 데이터를 잃는 것도 실제로 발생하면 기록할 가치가 있는 교훈입니다.

## 문서화할 계획인 장애 시나리오 (roadmap Phase 3 & 6 기준)

- [x] **Kafka Broker 장애** (2026-11-12 재현, `scripts/streaming_failure_drill.sh broker_restart`)
  - 증상: Generator 출력에 Producer 재연결 경고가 나온다.
  - 처음 구성(Producer를 Broker 컨테이너 안에서 `docker exec`로 실행)에서는 Broker 재시작 때 Producer가 함께 종료됐다(BrokenPipe). 미전송 68,054건이 원천에서 유실됐다.
  - 해결: Producer를 별도 임시 컨테이너에서 실행(`KafkaConsoleSink`). 이후 같은 장애에서 유실·중복 0.
  - 예방: Generator는 Sink가 실패하면 `events_written_before_failure`를 출력하고 실패 코드로 끝난다. 같은 창을 다시 보내면 이미 보낸 부분은 중복된다. `event_id`로 측정한다(ADR-013).
- [x] **Consumer 정지·Lag** (2026-11-12 재현, `consumer_stop`)
  - 관찰: `python3 streaming/pipeline_check.py`의 `kafka_lag`(kafka-consumer-groups).
  - Consumer 정지: `DETACH TABLE sensor_events_kafka`. 재개: `ATTACH TABLE sensor_events_kafka`. 하루치 95,040건을 11초 안에 따라잡았고, 유실·중복 0.
- [x] **깨진 메시지** (2026-11-12 재현, `malformed`)
  - Consumer는 멈추지 않는다. `sensor_events_dlq`에서 원문·offset·오류를 확인한다.
- [ ] **소비 도중 ClickHouse 재시작** — 재현 실패(하루치가 1초 안에 소비됨). At-least-once 중복이 실제로 생기는지 미검증.
- [ ] **ClickHouse Disk 압박** — Disk가 부족할 때 MergeTree Part Merge 동작, 장애가 되기 전에 무엇이 알려주는가
- [ ] **PostgreSQL Connection 고갈** — Grafana + Consumer + Loader가 Pooling 없이 PostgreSQL을 직접 두드리면 현실적으로 발생 가능
- [ ] **Sensor Event 중복/순서 뒤바뀜**
  - 중복은 `count() − uniqExact(event_id)`로 측정한다.
  - 중복은 `sensor_hourly_stats`(MV)에 그대로 들어가 평균·표준편차를 조금 치우치게 한다(ADR-013). 정리 절차는 아직 실제로 처리해 본 적이 없다.
- [ ] **Metadata 변경 후 비정규화 재계산**
  - `wafer_yield_enriched`·`yield_daily`·`defect_pareto_daily`의 제품·장비·날짜는 쓰는 시점의 `lot_dict` 값으로 고정된다.
  - Lot 배정이 바뀌면 다시 계산해야 한다: 세 테이블을 TRUNCATE한 뒤 `wafer_yield`에서 `INSERT … SELECT`로 MV 연쇄를 재실행한다.
  - TRUNCATE는 데이터 삭제라서 승인 대상이다. 아직 실행해 본 적 없음.
- [ ] **운영 중인 ClickHouse MergeTree 테이블의 Schema 변경** — 현실적인 데이터 규모에서 `ALTER`의 비용과 안전한 절차

## Escalation / 소유권

1인 프로젝트 — On-call Rotation 없음. 이 섹션은 마치 다른 사람에게 인계하듯 Runbook을 쓰는 습관을 강제하기 위해 존재하며, 이는 "면접에서 설명 가능함"이 요구하는 것과 같습니다.
