"""AI Insight Generator (Phase 5, ADR-004·ADR-006, ai-insight.md).

Analytics Context 생성(읽기 전용) → Provider 초안 → 저장 전 검증(근거·용어·confidence) → PostgreSQL ai_insight 저장.
Grafana는 저장된 레코드만 읽는다(LLM 직접 호출 없음).

    python3 insight/generate_insight.py --start 2025-01-06 --end 2025-02-03 --provider offline
    python3 insight/generate_insight.py ... --provider claude --allow-paid-api   # 유료 — 사용자 승인 후에만
    python3 insight/generate_insight.py ... --dry-run                            # 저장하지 않고 출력만
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from context import build_context  # noqa: E402
from providers import PROMPT_VERSION, ClaudeProvider, OfflineRuleProvider  # noqa: E402
from validate import finalize  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def store(record: dict) -> int:
    import psycopg2
    sys.path.insert(0, str(ROOT / "streaming"))
    from sensor_generator import load_env
    env = load_env()
    conn = psycopg2.connect(host="localhost", port=int(env.get("POSTGRES_HOST_PORT", 15432)),
                            dbname=env["POSTGRES_DB"], user=env["POSTGRES_USER"], password=env["POSTGRES_PASSWORD"])
    try:
        with conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO ai_insight (scope, window_start, window_end, summary_text, insufficient_data,
                       candidates, input_context, model_id, prompt_version, rejected_candidates)
                   VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s) RETURNING insight_id""",
                (record["scope"], record["window_start"], record["window_end"], record["summary_text"],
                 record["insufficient_data"], json.dumps(record["candidates"], ensure_ascii=False),
                 json.dumps(record["input_context"], ensure_ascii=False), record["model_id"],
                 record["prompt_version"], record["rejected_candidates"]))
            return cur.fetchone()[0]
    finally:
        conn.close()


def run(start: datetime, end: datetime, provider) -> dict:
    context = build_context(start, end)
    draft = provider.draft(context)
    final, rejected = finalize(draft, context)
    return {
        "scope": context["scope"], "window_start": context["window_start"], "window_end": context["window_end"],
        **final, "input_context": context, "model_id": provider.model_id, "prompt_version": PROMPT_VERSION,
        "rejected_candidates": rejected,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--provider", choices=("offline", "claude"), default="offline")
    p.add_argument("--allow-paid-api", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
    provider = OfflineRuleProvider() if args.provider == "offline" else ClaudeProvider(args.allow_paid_api)
    record = run(start, end, provider)
    if not args.dry_run:
        record["insight_id"] = store(record)
    shown = {k: v for k, v in record.items() if k != "input_context"}
    shown["input_evidence_items"] = len(record["input_context"]["evidence"])
    print(json.dumps(shown, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
