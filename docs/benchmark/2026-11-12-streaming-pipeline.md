### Streaming Pipeline (Generator → Kafka → ClickHouse) — 2026-11-12

**질문:** Phase 3 경로(ADR-011, ADR-013)는 2025-01 한 달치 센서 이벤트를 유실·중복 없이 옮기는가? End-to-end 지연은 얼마인가? Consumer 정지, Broker 재시작, 깨진 메시지에서 어떻게 동작하는가?

**환경:**
- MacBook (Apple Silicon, arm64), Docker Desktop.
- Kafka `apache/kafka:3.8.0`(KRaft 단일 노드, Topic `sensor-events` 3 Partition, 보관 7일), ClickHouse 24.8.14.39.
- Generator `streaming/sensor_generator.py`(sensor-gen-v3), Python 3.9.6.
- Producer는 `kafka-console-producer.sh`를 **별도 임시 컨테이너**에서 실행했다(acks=all, lz4). 이유는 ADR-011 D-2와 아래 장애 2 참고.
- Consumer는 ClickHouse Kafka 엔진(`sensor_events_kafka`) → MV → `sensor_events`(At-least-once).

**방법:**
- 백필: `--start 2025-01-01 --end 2025-02-01 --interval 60 --scenarios streaming/scenarios/phase3_2025_01.json --sink kafka`.
- 검증: `python3 streaming/pipeline_check.py --expect N`
  - 도착 건수, `count() − uniqExact(event_id)`(중복), Dead-letter 건수
  - `ingested_at − produced_at` 분위수, Consumer Group Lag
- 장애: `scripts/streaming_failure_drill.sh`. 각 실험은 2025-02의 하루치(장비 21대, Lot 252개, 95,040건)를 새로 보낸다.

**결과 — 백필:**

| 지표 | 값 |
|---|---|
| Lot / 장비 | 7,812 / 21 |
| 생성·전송 이벤트 | 2,946,240 |
| 생성기 시간 / 처리량 | 58.38s / 50,464 events/s |
| 생성기 Peak RSS | 37 MB |
| ClickHouse 도착 | 2,946,240 (유실 0) |
| 중복(`count − uniqExact(event_id)`) | 0 |
| Dead-letter | 0 |
| End-to-end 지연 p50 / p95 / p99 / max | 1.02s / 1.85s / 1.96s / 2.50s |
| Consumer Lag(완료 후) | 0 / 0 / 0 |
| 주입 이벤트(정답) | S1 5,039 · S2 2,219 · S3 1,800 |

**결과 — 장애 실측:**

| # | 상황 | 결과 |
|---|---|---|
| 1 | Consumer 정지(`DETACH TABLE sensor_events_kafka`) 중 95,040건 생산 → 재개 | 정지 중 0건 반영. 재개 후 **11초 이내 전량** 반영, 중복 0 |
| 2a | 생산 도중 Broker 재시작 — Producer가 **Broker 컨테이너 안**(`docker exec`)에서 실행되던 구성 | **Producer도 함께 종료(BrokenPipe) → 미전송 68,054건 원천 유실.** Kafka 안의 유실은 아니며, 전송된 26,986건은 중복 없이 도착. 2025-02-04 데이터는 이 상태로 남겼다(재전송하면 중복이 영구히 남으므로) |
| 2b | 같은 상황, **Producer를 별도 컨테이너로 분리**한 뒤(수정 후) | Producer가 재연결 경고 5회 후 이어서 전송. **95,040건 전량, 유실·중복 0** |
| 3 | 소비 도중 ClickHouse 재시작 | **재현 실패(미검증).** 하루치가 1초 안에 소비돼, 0.7초 뒤 재시작해도 이미 전량 반영된 뒤였다. 소비 도중 재시작 시 At-least-once 중복이 실제로 생기는지는 측정하지 못했다 |
| 4 | 깨진 메시지 1건 | `sensor_events_dlq`에 원문·위치(partition 0, offset 1,100,160)·파싱 오류로 기록. Consumer는 멈추지 않음(Lag 0) |

- 실험 후 누적 `sensor_events` 3,448,426건, 중복 0.
- End-to-end 최대 지연은 Broker 재시작 실험 구간에서 8.5초였다.

**해석:**
- 정상 경로와 Consumer 정지·재개, Broker 재시작(Producer 분리 후)에서 유실과 중복이 모두 0이었다.
- 처음 구성(Producer를 Broker 컨테이너 안에서 실행)은 Broker 재시작에 취약했다. 실측으로 발견해 고쳤다.
- At-least-once의 중복 발생 조건(소비 도중 Sink 재시작)은 아직 측정하지 못했다.

**Follow-up:**
- 장애 3을 재현하려면 더 큰 백로그(예: 1주 = 약 67만 건)를 쌓은 뒤 소비 도중 재시작해야 한다. 데이터가 늘어나므로 별도로 결정한다.
- Python Kafka 클라이언트(승인 시)로 바꾼 뒤 같은 실험을 반복한다.
