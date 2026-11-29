"""AI Insight 입력 Context 생성 (ai-insight.md §2) — 사전 집계된 Analytics만 읽는다(읽기 전용).

Context는 근거 항목(evidence) 목록이다. 각 항목은 고유한 evidence_id와 metric / equipment / window / value를 갖는다.
Provider(규칙 기반이든 LLM이든)는 evidence_id만 참조할 수 있고, 값은 코드가 Context에서 그대로 붙인다(§4).

근거 종류
- sensor_anomaly : sensor_hourly_stats MV의 이상 구간(analytics/sensor_analysis.py와 같은 탐지 규칙). 정답 파일은 읽지 않는다.
- yield_fleet_adjusted : 장비별 Die Yield 변화(분석 구간 vs 직전 같은 길이 구간)에서 같은 기간 전체 장비 변화를 뺀 값.
  Synthetic Lot 날짜에는 lot_code 순서 효과가 섞여 있으므로(phase5_sensor_analysis_report.md) 단순 변화 대신 이 값을 쓴다.
- defect_pareto : 분석 구간의 결함 Pattern 상위 3개(라벨된 웨이퍼, 'none'·무라벨 제외).
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analytics"))
from sensor_analysis import detect  # noqa: E402
from yield_analysis import get_readonly_client  # noqa: E402

UTC = timezone.utc


def fmt_window(start: datetime, end: datetime) -> str:
    return f"{start:%Y-%m-%dT%H:%M}Z..{end:%Y-%m-%dT%H:%M}Z"


def build_context(window_start: datetime, window_end: datetime, client=None) -> Dict:
    client = client or get_readonly_client()
    evidence: List[Dict] = []

    windows, _, _ = detect(client)
    for i, w in enumerate(sorted(windows, key=lambda x: (x.start, x.equipment_code, x.sensor_name)), 1):
        if not (w.start < window_end and w.end > window_start):
            continue
        detail = f"peak |z|={w.peak_score:.1f} ({w.direction})" if w.kind == "mean_shift" \
            else f"peak sd_ratio={w.peak_score:.1f}"
        evidence.append({
            "evidence_id": f"E-SA-{i:03d}", "type": "sensor_anomaly", "metric": f"sensor_trend.{w.sensor_name}",
            "equipment": w.equipment_code, "window": fmt_window(w.start, w.end),
            "value": f"{w.kind}, {w.flagged_hours} flagged hours, {detail} vs trailing 7-day baseline",
        })

    span = window_end - window_start
    prev_start = window_start - span
    rows = client.query(
        """SELECT dictGet('equipment_dict', 'equipment_code', equipment_id) AS eq,
                  sumIf(pass_dies, date >= %(ws)s AND date < %(we)s) AS p_in,
                  sumIf(pass_dies + fail_dies, date >= %(ws)s AND date < %(we)s) AS d_in,
                  sumIf(pass_dies, date >= %(ps)s AND date < %(ws)s) AS p_prev,
                  sumIf(pass_dies + fail_dies, date >= %(ps)s AND date < %(ws)s) AS d_prev
           FROM yield_daily WHERE date >= %(ps)s AND date < %(we)s GROUP BY eq ORDER BY eq""",
        parameters={"ws": window_start.date(), "we": window_end.date(), "ps": prev_start.date()}).result_rows
    fleet_in = sum(r[1] for r in rows) / max(sum(r[2] for r in rows), 1)
    fleet_prev = sum(r[3] for r in rows) / max(sum(r[4] for r in rows), 1)
    for eq, p_in, d_in, p_prev, d_prev in rows:
        if not d_in or not d_prev:
            continue
        y_in, y_prev = p_in / d_in, p_prev / d_prev
        adjusted = (y_in - y_prev) - (fleet_in - fleet_prev)
        evidence.append({
            "evidence_id": f"E-YF-{eq}", "type": "yield_fleet_adjusted", "metric": "yield_daily.die_yield",
            "equipment": eq, "window": fmt_window(window_start, window_end),
            "value": f"{y_prev * 100:.2f}% -> {y_in * 100:.2f}%, fleet-adjusted {adjusted * 100:+.2f}%p",
            "fleet_adjusted_pp": round(adjusted * 100, 2),
        })

    top = client.query(
        """SELECT failure_pattern, sum(wafers) AS w, sum(fail_dies) AS f FROM defect_pareto_daily
           WHERE date >= %(ws)s AND date < %(we)s AND failure_pattern NOT IN ('none', '(unlabeled)')
           GROUP BY failure_pattern ORDER BY f DESC LIMIT 3""",
        parameters={"ws": window_start.date(), "we": window_end.date()}).result_rows
    for rank, (pattern, wafers, fail) in enumerate(top, 1):
        evidence.append({
            "evidence_id": f"E-DP-{rank}", "type": "defect_pareto", "metric": "defect_pareto_daily.fail_dies",
            "equipment": "ALL", "window": fmt_window(window_start, window_end),
            "value": f"rank {rank}: {pattern}, {wafers} labeled wafers, {fail} fail dies",
        })

    return {
        "scope": "equipment_health_review",
        "window_start": window_start.isoformat(), "window_end": window_end.isoformat(),
        "notes": [
            "Sensor telemetry is synthetic; wafer yields are real WM-811K data assigned to synthetic lots (ADR-010, ADR-011 D-1).",
            "Yield changes by synthetic date are confounded by lot_code order; use fleet-adjusted values.",
        ],
        "evidence": evidence,
    }
