#!/usr/bin/env bash
# Phase 3 장애 실측(ADR-013). 로컬 개발 환경 전용 — 컨테이너를 재시작하고 Kafka 엔진 테이블을 DETACH/ATTACH한다.
#
#   scripts/streaming_failure_drill.sh consumer_stop   2025-02-01   # Consumer 정지 중 생산 → 재개 후 따라잡기
#   scripts/streaming_failure_drill.sh broker_restart  2025-02-02   # 생산 도중 Kafka Broker 재시작
#   scripts/streaming_failure_drill.sh sink_restart    2025-02-03   # 소비 도중 ClickHouse 재시작(At-least-once 중복 관찰)
#   scripts/streaming_failure_drill.sh malformed                    # 깨진 메시지 1건 → Dead-letter
#
# 각 drill은 하루치(장비 21대, Lot 252개, 이벤트 약 95,040건, 시나리오 없음)를 새로 보낸다.
# 결과 확인: python3 streaming/pipeline_check.py --expect <누적 기대 건수>
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
set -a; source "$REPO_ROOT/.env"; set +a

ch() { docker exec -i dip-clickhouse clickhouse-client --database "$CLICKHOUSE_DB" --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" "$@"; }
next_day() { python3 -c "import datetime,sys; d=datetime.date.fromisoformat(sys.argv[1]); print(d+datetime.timedelta(days=1))" "$1"; }
produce() { local day="$1"; shift; python3 -B "$REPO_ROOT/streaming/sensor_generator.py" --start "$day" --end "$(next_day "$day")" --interval 60 --sink kafka "$@"; }
wait_healthy() { for _ in $(seq 1 30); do [ "$(docker inspect -f '{{.State.Health.Status}}' "$1")" = healthy ] && return 0; sleep 2; done; return 1; }
rows() { ch -q "SELECT count(), uniqExact(event_id) FROM sensor_events FORMAT TSV"; }
stamp() { date -u +%H:%M:%S; }

DRILL="${1:-}"
DAY="${2:-}"
echo "[$(stamp)] drill=$DRILL day=$DAY before: $(rows)"
case "$DRILL" in
    consumer_stop)
        ch -q "DETACH TABLE sensor_events_kafka"
        echo "[$(stamp)] consumer detached"
        produce "$DAY" | grep -E '"events"|sink_exit_code'
        sleep 5
        echo "[$(stamp)] while detached: $(rows)"
        t0=$(date +%s)
        ch -q "ATTACH TABLE sensor_events_kafka"
        echo "[$(stamp)] consumer attached"
        for _ in $(seq 1 60); do sleep 2; r=$(rows); echo "  $(stamp) $r"; done | awk 'NR%5==0'
        echo "catch-up observed over $(( $(date +%s) - t0 ))s window"
        ;;
    broker_restart)
        # 초당 1만 건으로 제한(약 9.5초) — 재시작이 반드시 생산 도중에 일어나게 한다.
        produce "$DAY" --rate 10000 > /tmp/dip_drill_producer.out 2>&1 &
        pid=$!
        sleep 3
        echo "[$(stamp)] restarting broker"
        docker restart dip-kafka >/dev/null
        wait_healthy dip-kafka && echo "[$(stamp)] broker healthy"
        wait "$pid"; echo "[$(stamp)] producer exit=$?"
        grep -E '"events"|sink_exit_code' /tmp/dip_drill_producer.out || tail -5 /tmp/dip_drill_producer.out
        sleep 20
        ;;
    sink_restart)
        ch -q "DETACH TABLE sensor_events_kafka"
        produce "$DAY" | grep -E '"events"|sink_exit_code'
        ch -q "ATTACH TABLE sensor_events_kafka"
        # 하루치(9.5만 건)는 3초 안에 소비가 끝난다(2026-11-12 실측) — 소비 도중에 재시작하려면 바로 끊어야 한다.
        sleep 0.7
        echo "[$(stamp)] restarting ClickHouse mid-consumption: $(rows)"
        docker restart dip-clickhouse >/dev/null
        wait_healthy dip-clickhouse && echo "[$(stamp)] clickhouse healthy"
        sleep 30
        ;;
    malformed)
        printf 'BAD-KEY\t{"event_id": "not-a-number", "event_time": 12\n' | docker exec -i dip-kafka \
            /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic sensor-events \
            --property parse.key=true --property "key.separator=$(printf '\t')"
        sleep 10
        ch -q "SELECT partition, offset, substring(raw_message, 1, 60), substring(error, 1, 80) FROM sensor_events_dlq ORDER BY received_at DESC LIMIT 3 FORMAT TSV"
        ;;
    *)
        echo "사용법: $0 <consumer_stop|broker_restart|sink_restart|malformed> [YYYY-MM-DD]" >&2
        exit 1
        ;;
esac
echo "[$(stamp)] after: $(rows)"
