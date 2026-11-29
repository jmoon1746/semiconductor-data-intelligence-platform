"""Insight 초안 Provider. 둘 다 같은 초안 형식을 내고, 저장 전 검증(validate.py)은 Provider와 무관하게 같다.

- OfflineRuleProvider("offline-rule-v1"): LLM이 아니다. sensor_anomaly 근거 하나당 Candidate 하나를 결정적으로 만든다.
  파이프라인(Context → 검증 → 저장 → Grafana) 전체를 비용 없이 검증하고, LLM 결과의 비교 기준선으로 쓴다.
- ClaudeProvider: Claude Messages API(claude-opus-5-5, 구조화 출력). **유료 API 호출**이라 다음이 모두 있어야 실행된다:
  `allow_paid_api=True` + 공식 `anthropic` SDK 설치(승인 대상) + 자격증명(ANTHROPIC_API_KEY 등).
  ai-insight.md §10의 "Sonnet-first" 문구는 2026-11-12 사용자 결정(Opus 5.5 단일 사용)에 따라 claude-opus-5-5로 바꿨다.
"""
import json
from typing import Dict, Optional

PROMPT_VERSION = "v1"

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary_text": {"type": "string"},
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "candidate_cause": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    "suggested_check": {"type": "string"},
                },
                "required": ["candidate_cause", "evidence_ids", "suggested_check"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary_text", "candidates"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You write decision-support notes for semiconductor equipment engineers.
You receive pre-aggregated analytics as a list of evidence items, each with an evidence_id.
Rules:
- Propose a candidate only if it is directly supported by evidence items in the input. Reference them only by evidence_id.
- Never state a confirmed cause. Use the field candidate_cause and phrases like "possible contributing factor" or
  "candidate". Never write "root cause", "caused by", "because", or "due to".
- If no candidate is supported, return an empty candidates array. That is a correct answer, not a failure.
- Do not invent numbers. Do not restate values; the system attaches evidence values itself.
- suggested_check: one concrete thing an engineer can verify (logs, recipe spec, maintenance records).
- Read the notes field: sensor data is synthetic, and yield by synthetic date is confounded; prefer fleet-adjusted values.
- summary_text: 2-3 sentences, plain language, no conclusions about causes."""


class OfflineRuleProvider:
    model_id = "offline-rule-v1"

    def draft(self, context: Dict) -> Dict:
        yields = {e["equipment"]: e for e in context["evidence"] if e["type"] == "yield_fleet_adjusted"}
        candidates = []
        for e in context["evidence"]:
            if e["type"] != "sensor_anomaly":
                continue
            sensor = e["metric"].split(".", 1)[1]
            kind = e["value"].split(",", 1)[0]
            ids = [e["evidence_id"]]
            if e["equipment"] in yields:
                ids.append(yields[e["equipment"]]["evidence_id"])
            candidates.append({
                "candidate_cause": f"Possible contributing factor: {sensor} {kind.replace('_', ' ')} on "
                                   f"{e['equipment']} during {e['window']}",
                "evidence_ids": ids,
                "suggested_check": f"Compare {e['equipment']} {sensor} logs in {e['window']} with the recipe target "
                                   f"and check maintenance/PM records for the same window.",
            })
        drops = [y for y in yields.values() if y.get("fleet_adjusted_pp", 0) <= -2.0]
        summary = (f"{len(candidates)} sensor deviation window(s) and {len(drops)} equipment with a fleet-adjusted "
                   f"yield drop of 2%p or more in this window. Each item is a candidate that needs engineering "
                   f"verification.")
        return {"summary_text": summary, "candidates": candidates}


class PaidApiNotAllowed(RuntimeError):
    pass


class ClaudeProvider:
    """공식 Anthropic Python SDK 사용. SDK는 설치 승인 전까지 없으므로 실제 호출 시점에만 import한다."""

    def __init__(self, allow_paid_api: bool = False, model: str = "claude-opus-5-5", effort: str = "high",
                 client=None):
        self.allow_paid_api = allow_paid_api
        self.model_id = model
        self.effort = effort
        self._client = client          # 테스트에서 가짜 클라이언트를 주입한다

    def _get_client(self):
        if self._client is None:
            import anthropic                       # 설치 승인 후에만 사용 가능
            self._client = anthropic.Anthropic()   # ANTHROPIC_API_KEY / auth token / ant 프로필에서 자격증명 해석
        return self._client

    def draft(self, context: Dict) -> Dict:
        if not self.allow_paid_api:
            raise PaidApiNotAllowed("Claude API call is paid; pass --allow-paid-api after user approval")
        client = self._get_client()
        # Opus 5.5: thinking은 항상 켜져 있다(effort로 깊이 조절, 기본 medium). 서버측 refusal fallback을 기본으로 켠다.
        response = client.beta.messages.create(
            model=self.model_id,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": DRAFT_SCHEMA}},
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        )
        if response.stop_reason == "refusal":
            category: Optional[str] = getattr(response.stop_details, "category", None) if response.stop_details else None
            raise RuntimeError(f"model refused (category={category})")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("output truncated at max_tokens")
        self.model_id = response.model          # fallback이 처리했다면 실제 응답 모델을 기록한다
        text = next(b.text for b in response.content if b.type == "text")
        return json.loads(text)
