#!/usr/bin/env bash
# Kafka Topic 정의 (ADR-011, ADR-013). 자동 생성은 꺼져 있으므로 여기서만 만든다.
#
#   scripts/kafka_topics.sh apply     # 없으면 생성(멱등)
#   scripts/kafka_topics.sh describe
#
# sensor-events
#   - partitions 3: key=equipment_code → 같은 장비 이벤트는 한 Partition에서 순서 유지, 21대가 3개로 분산
#   - retention 7일: Analytics 로직을 바꾼 뒤 Replay할 수 있는 기간(architecture.md §5)
#   - replication 1: 단일 Broker 로컬 개발 환경
#
# sensor-events-v2 (Phase 5b, ADR-014 Route 단계 기반 센서 v2): 같은 설정. v1과 Topic·Consumer Group 분리.
set -euo pipefail

ACTION="${1:-}"
KT="/opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092"

case "$ACTION" in
    apply)
        docker exec dip-kafka $KT --create --if-not-exists --topic sensor-events \
            --partitions 3 --replication-factor 1 \
            --config retention.ms=604800000 --config cleanup.policy=delete
        docker exec dip-kafka $KT --create --if-not-exists --topic sensor-events-v2 \
            --partitions 3 --replication-factor 1 \
            --config retention.ms=604800000 --config cleanup.policy=delete
        ;;
    describe)
        docker exec dip-kafka $KT --describe --topic sensor-events
        docker exec dip-kafka $KT --describe --topic sensor-events-v2
        ;;
    *)
        echo "사용법: $0 <apply|describe>" >&2
        exit 1
        ;;
esac
