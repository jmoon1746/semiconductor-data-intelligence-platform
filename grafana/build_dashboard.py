"""Grafana 대시보드 JSON 생성기 (Phase 4·5). 쿼리를 이 파일 한 곳에서 관리하고 검증한다.

    python3 grafana/build_dashboard.py            # grafana/dashboards/manufacturing_analytics.json 생성
    python3 grafana/build_dashboard.py --verify   # Grafana API(/api/ds/query)로 모든 패널 쿼리를 실행해 행 수 확인

원칙(architecture.md §6·§9, ai-insight.md §4·§6·§9):
- 패널은 Analytics 계층(yield_daily, defect_pareto_daily, wafer_yield_enriched, sensor_hourly_stats)과
  ai_insight만 읽는다. Raw sensor_events는 읽지 않는다.
- AI 패널 제목은 "Candidate Causes — Requires Verification"이고, 검증 필요 배지는 끌 수 없다.
"""
import argparse
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "dashboards" / "manufacturing_analytics.json"
CH = {"type": "grafana-clickhouse-datasource", "uid": "dip-clickhouse"}
PG = {"type": "grafana-postgresql-datasource", "uid": "dip-postgres"}
EQ_CODE = "dictGet('equipment_dict', 'equipment_code', equipment_id)"
EQ_TYPE = "dictGet('equipment_dict', 'equipment_type', equipment_id)"
YIELD = "sum(pass_dies) / sum(pass_dies + fail_dies)"

PANELS = []   # (title, type, datasource, sql, grid(x,y,w,h), extra)


def panel(title, ptype, ds, sql, grid, **extra):
    PANELS.append((title, ptype, ds, sql, grid, extra))


panel("Die Yield (전체 기간, Die 가중)", "stat", CH,
      f"SELECT {YIELD} AS yield FROM yield_daily WHERE $__timeFilter(toDateTime(date))",
      (0, 0, 5, 4), unit="percentunit", decimals=2)
panel("웨이퍼 수", "stat", CH,
      "SELECT sum(wafers) AS wafers FROM yield_daily WHERE $__timeFilter(toDateTime(date))",
      (5, 0, 4, 4))
panel("최신 AI Insight 생성 시각", "stat", PG,
      "SELECT max(generated_at) AS generated_at FROM ai_insight",
      (9, 0, 5, 4), unit="dateTimeAsIso")
panel("Yield Trend — 장비 Type별 일별 (Synthetic Lot 날짜)", "timeseries", CH,
      f"SELECT toDateTime(date) AS time, {EQ_TYPE} AS equipment_type, {YIELD} AS yield "
      f"FROM yield_daily WHERE $__timeFilter(toDateTime(date)) GROUP BY time, equipment_type ORDER BY time",
      (0, 4, 14, 9), unit="percentunit", multi_series=True)
panel("Defect Pareto — 잃은 Fail Die 기준 ('none'·무라벨 제외)", "barchart", CH,
      "SELECT failure_pattern, sum(fail_dies) AS fail_dies, sum(wafers) AS wafers FROM defect_pareto_daily "
      "WHERE $__timeFilter(toDateTime(date)) AND failure_pattern NOT IN ('none', '(unlabeled)') "
      "GROUP BY failure_pattern ORDER BY fail_dies DESC",
      (14, 0, 10, 13))
panel("Top Defect Pattern Trend — 주별 웨이퍼 수", "timeseries", CH,
      "SELECT toDateTime(toStartOfWeek(date)) AS time, failure_pattern, sum(wafers) AS wafers "
      "FROM defect_pareto_daily WHERE $__timeFilter(toDateTime(date)) "
      "AND failure_pattern NOT IN ('none', '(unlabeled)') GROUP BY time, failure_pattern ORDER BY time",
      (0, 13, 12, 8), multi_series=True)
panel("Equipment Trend — 장비별 Yield", "table", CH,
      f"SELECT {EQ_CODE} AS equipment, {EQ_TYPE} AS equipment_type, sum(wafers) AS wafers, {YIELD} AS yield "
      f"FROM yield_daily WHERE $__timeFilter(toDateTime(date)) GROUP BY equipment, equipment_type ORDER BY yield",
      (12, 13, 12, 8))
panel("Sensor Trend — ${equipment} / ${sensor} (Processing, 시간 평균 ± 1σ)", "timeseries", CH,
      "SELECT hour AS time, sum(sum_value) / sum(n) AS mean, "
      "mean - sqrt(greatest(sum(sum_sq_value) / sum(n) - mean * mean, 0)) AS lower_1sigma, "
      "mean + sqrt(greatest(sum(sum_sq_value) / sum(n) - mean * mean, 0)) AS upper_1sigma "
      f"FROM sensor_hourly_stats WHERE $__timeFilter(hour) AND {EQ_CODE} = '${{equipment}}' "
      "AND sensor_name = '${sensor}' AND process_state = 'processing' GROUP BY time ORDER BY time",
      (0, 21, 24, 9), time_from="2025-01-01T00:00:00Z", time_to="2025-02-08T00:00:00Z")
panel("⚠ AI candidate — verification required", "text", None, None, (0, 30, 24, 2),
      content="모든 AI Candidate는 **검증이 필요한 후보**입니다. 원인 확정이 아닙니다. "
              "`verification_needed`는 항상 true이며 이 배지는 끌 수 없습니다(ai-insight.md §6·§7).")
panel("Candidate Causes — Requires Verification", "table", PG,
      "SELECT i.generated_at, i.scope, i.insufficient_data, c.value->>'rank' AS rank, "
      "c.value->>'candidate_cause' AS candidate_cause, c.value->>'confidence' AS confidence, "
      "c.value->>'suggested_check' AS suggested_check, i.model_id, i.prompt_version, i.outcome "
      "FROM ai_insight i LEFT JOIN LATERAL jsonb_array_elements(i.candidates) c ON true "
      "WHERE i.insight_id = (SELECT max(insight_id) FROM ai_insight) ORDER BY (c.value->>'rank')::int",
      (0, 32, 24, 8))
panel("AI Summary (최신 레코드)", "table", PG,
      "SELECT generated_at, scope, summary_text, insufficient_data, model_id FROM ai_insight "
      "ORDER BY generated_at DESC LIMIT 5",
      (0, 40, 24, 6))


def build() -> dict:
    panels = []
    for i, (title, ptype, ds, sql, (x, y, w, h), extra) in enumerate(PANELS, 1):
        p = {"id": i, "title": title, "type": ptype, "gridPos": {"x": x, "y": y, "w": w, "h": h}}
        if ptype == "text":
            p["options"] = {"mode": "markdown", "content": extra["content"]}
        else:
            p["datasource"] = ds
            target = {"refId": "A", "datasource": ds, "rawSql": sql, "format": 1}
            if ds is CH:
                target.update({"queryType": "sql", "editorType": "sql"})
            else:
                target.update({"editorMode": "code", "rawQuery": True, "format": "table"})
            p["targets"] = [target]
            defaults = {}
            if "unit" in extra:
                defaults["unit"] = extra["unit"]
            if "decimals" in extra:
                defaults["decimals"] = extra["decimals"]
            p["fieldConfig"] = {"defaults": defaults, "overrides": []}
            if extra.get("multi_series"):
                p["transformations"] = [{"id": "prepareTimeSeries", "options": {"format": "multi"}}]
            if "time_from" in extra:
                p["timeFrom"] = None
        panels.append(p)
    return {
        "uid": "dip-manufacturing",
        "title": "Manufacturing Analytics — Yield · Defect · Sensor · AI Candidates",
        "tags": ["data-intelligence-platform", "phase4", "phase5"],
        "timezone": "utc",
        "schemaVersion": 39,
        "time": {"from": "2025-01-01T00:00:00.000Z", "to": "2025-07-15T00:00:00.000Z"},
        "templating": {"list": [
            {"name": "equipment", "label": "Equipment", "type": "query", "datasource": CH,
             "query": f"SELECT DISTINCT {EQ_CODE} FROM sensor_hourly_stats ORDER BY 1",
             "definition": f"SELECT DISTINCT {EQ_CODE} FROM sensor_hourly_stats ORDER BY 1",
             "current": {"text": "ETCH-02", "value": "ETCH-02"}, "refresh": 1},
            {"name": "sensor", "label": "Sensor", "type": "query", "datasource": CH,
             "query": f"SELECT DISTINCT sensor_name FROM sensor_hourly_stats WHERE {EQ_CODE} = '${{equipment}}' ORDER BY 1",
             "definition": "sensor names for $equipment",
             "current": {"text": "chamber_pressure", "value": "chamber_pressure"}, "refresh": 2},
        ]},
        "panels": panels,
    }


def verify(base: str = "http://127.0.0.1:3000", auth=("admin", "admin")) -> int:
    import requests
    substitutions = {"${equipment}": "ETCH-02", "${sensor}": "chamber_pressure"}
    failures = 0
    for title, ptype, ds, sql, _, extra in PANELS:
        if sql is None:
            continue
        for k, v in substitutions.items():
            sql = sql.replace(k, v)
        frm, to = ("1735689600000", "1754006400000")
        if "time_from" in extra:
            frm, to = "1735689600000", "1738972800000"
        query = {"refId": "A", "datasource": {"uid": ds["uid"]}, "rawSql": sql, "format": 1 if ds is CH else "table"}
        if ds is CH:
            query.update({"queryType": "sql", "editorType": "sql"})
        r = requests.post(f"{base}/api/ds/query", auth=auth, json={"queries": [query], "from": frm, "to": to})
        res = r.json().get("results", {}).get("A", {})
        rows = sum(len(f["data"]["values"][0]) for f in res.get("frames", []) if f["data"]["values"])
        status = "ERROR " + str(res.get("error"))[:120] if res.get("error") else f"{rows} rows"
        failures += 1 if res.get("error") or rows == 0 else 0
        print(f"{'OK ' if not res.get('error') and rows else 'BAD'} {title[:60]:60} {status}")
    return failures


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    OUT.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {OUT}")
    return verify() if args.verify else 0


if __name__ == "__main__":
    sys.exit(main())
