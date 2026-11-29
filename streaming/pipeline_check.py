"""Streaming 경로 점검 (읽기 전용): 도착 건수, 중복(ADR-013 불변식), Dead-letter, End-to-end 지연, Kafka Lag.

    python3 streaming/pipeline_check.py [--expect N]

Kafka Lag은 dip-kafka 컨테이너의 kafka-consumer-groups.sh로 읽는다.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "analytics"))
from yield_analysis import get_readonly_client  # noqa: E402

CONSUMER_GROUP = "clickhouse-sensor-sink"


def kafka_lag() -> Optional[Dict[str, int]]:
    out = subprocess.run(
        ["docker", "exec", "dip-kafka", "/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server",
         "localhost:9092", "--describe", "--group", CONSUMER_GROUP],
        capture_output=True, text=True)
    if out.returncode != 0:
        return None
    lags: Dict[str, int] = {}
    for line in out.stdout.splitlines():
        cols = re.split(r"\s+", line.strip())
        if len(cols) >= 6 and cols[1] == "sensor-events" and cols[2].isdigit():
            lags[f"p{cols[2]}"] = int(cols[5]) if cols[5].isdigit() else -1
    return lags


def check(client) -> Dict:
    (row,) = client.query("""
        SELECT count() AS rows, uniqExact(event_id) AS unique_ids,
               min(event_time) AS first_event, max(event_time) AS last_event,
               uniqExact(equipment_id) AS equipment, uniqExact(lot_id) AS lots,
               quantiles(0.5, 0.95, 0.99)(dateDiff('millisecond', produced_at, ingested_at)) AS e2e_ms,
               max(dateDiff('millisecond', produced_at, ingested_at)) AS e2e_ms_max
        FROM sensor_events""").result_rows
    keys = ["rows", "unique_ids", "first_event", "last_event", "equipment", "lots", "e2e_ms_p50_p95_p99", "e2e_ms_max"]
    result = dict(zip(keys, row))
    result["duplicates"] = result["rows"] - result["unique_ids"]
    result["dlq_rows"] = client.query("SELECT count() FROM sensor_events_dlq").result_rows[0][0]
    result["kafka_lag"] = kafka_lag()
    return result


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--expect", type=int, default=None, help="생성기가 보낸 이벤트 수")
    args = p.parse_args()
    result = check(get_readonly_client())
    if args.expect is not None:
        result["missing"] = args.expect - result["unique_ids"]
    print(json.dumps(result, default=str, indent=2))
    ok = result["duplicates"] == 0 and result["dlq_rows"] == 0 and result.get("missing", 0) == 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
