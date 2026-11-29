"""저장 전 검증 (ai-insight.md §4·§5·§6·§7) — Prompt만으로 신뢰하지 않는다.

Provider 초안 형식: {"summary_text": str, "candidates": [{"candidate_cause": str, "evidence_ids": [str], "suggested_check": str}]}

1. 근거 검증: 모든 evidence_id가 입력 Context에 있어야 한다. 없는 id가 하나라도 있으면 그 Candidate는 폐기한다.
   저장되는 evidence 값은 Provider가 아니라 Context에서 복사한다 — 모델이 숫자를 바꿔 쓸 수 없다.
2. 용어 Lint: 확정적 원인 표현("root cause", "caused by", "because", "원인입니다", "때문에" 등)이 있는 Candidate는 폐기한다.
   요약문에 있으면 요약 전체를 고정 문구로 바꾼다.
3. confidence는 코드가 근거 종류로 정한다(모델 자기평가 아님):
   high   = 서로 독립인 신호 2종 이상 — sensor_anomaly와, 같은 장비의 fleet-adjusted Yield 하락(≤ −2.0%p)
   medium = 단일 신호 (sensor_anomaly만, 또는 Yield 하락만)
   low    = 그 밖(예: 전사 Defect Pareto만, Yield 변화가 기준 미만)
4. verification_needed는 항상 true. Candidate가 0개면 insufficient_data = true.
"""
import re
from typing import Dict, List, Tuple

YIELD_DROP_PP = -2.0

_FORBIDDEN = [
    re.compile(r"\broot[\s-]?cause", re.I),
    re.compile(r"\bcaused\s+by\b", re.I),
    re.compile(r"\bbecause\b", re.I),
    re.compile(r"\bdue\s+to\b", re.I),
    re.compile(r"(?<!candidate )(?<!possible )\bcause[sd]?\b(?!\s+candidate)", re.I),
    re.compile(r"원인(입니다|이다|임|으로 확인|으로 판명)"),
    re.compile(r"때문(에|이다|입니다)"),
    re.compile(r"이유는"),
]
SAFE_SUMMARY = "근거 검증을 통과하지 못한 표현이 있어 요약을 표시하지 않습니다. Candidate와 근거 표를 확인하세요."


def lint(text: str) -> List[str]:
    return [p.pattern for p in _FORBIDDEN if p.search(text or "")]


def confidence_for(evidence: List[Dict]) -> str:
    kinds = {e["type"] for e in evidence}
    sensor_eq = {e["equipment"] for e in evidence if e["type"] == "sensor_anomaly"}
    yield_drop_eq = {e["equipment"] for e in evidence if e["type"] == "yield_fleet_adjusted"
                     and e.get("fleet_adjusted_pp", 0) <= YIELD_DROP_PP}
    if sensor_eq & yield_drop_eq:
        return "high"
    if "sensor_anomaly" in kinds or yield_drop_eq:
        return "medium"
    return "low"


def finalize(draft: Dict, context: Dict) -> Tuple[Dict, int]:
    """검증을 통과한 저장용 레코드와 폐기된 Candidate 수."""
    by_id = {e["evidence_id"]: e for e in context["evidence"]}
    kept, rejected = [], 0
    for c in draft.get("candidates", []):
        ids = c.get("evidence_ids") or []
        texts = [c.get("candidate_cause", ""), c.get("suggested_check", "")]
        if not ids or any(i not in by_id for i in ids) or any(lint(t) for t in texts) \
                or not c.get("candidate_cause", "").strip():
            rejected += 1
            continue
        evidence = [dict(by_id[i]) for i in dict.fromkeys(ids)]
        kept.append({
            "candidate_cause": c["candidate_cause"].strip(),
            "evidence": evidence,
            "confidence": confidence_for(evidence),
            "verification_needed": True,
            "suggested_check": c.get("suggested_check", "").strip(),
        })
    order = {"high": 0, "medium": 1, "low": 2}
    kept.sort(key=lambda c: order[c["confidence"]])
    for rank, c in enumerate(kept, 1):
        c["rank"] = rank
    summary = draft.get("summary_text", "").strip()
    if not summary or lint(summary):
        summary = SAFE_SUMMARY
    return {"summary_text": summary, "candidates": kept, "insufficient_data": not kept}, rejected
