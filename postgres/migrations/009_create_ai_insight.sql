-- Phase 5 AI Insight 저장소 (docs/ai-insight.md, ADR-004, ADR-006, docs/data-model.md 초안 확정).
-- AI Insight Generator(insight/)만 쓰고, Grafana는 읽기만 한다. Grafana는 LLM을 호출하지 않는다(ADR-006).
--
-- data-model.md 초안 대비 추가: input_context — ai-insight.md §5 "모든 실행은 정확한 입력 Context와 함께 저장".
-- 규칙을 문서뿐 아니라 제약으로 강제한다:
--   - candidates가 비어 있으면 insufficient_data = true, 아니면 false (§3)
--   - outcome은 사람만 입력: NULL | confirmed | refuted | unverified (§6)
CREATE TABLE IF NOT EXISTS ai_insight (
    insight_id          BIGSERIAL PRIMARY KEY,
    generated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    scope               TEXT NOT NULL,
    window_start        TIMESTAMPTZ NOT NULL,
    window_end          TIMESTAMPTZ NOT NULL,
    summary_text        TEXT NOT NULL,
    insufficient_data   BOOLEAN NOT NULL DEFAULT false,
    candidates          JSONB NOT NULL,
    input_context       JSONB NOT NULL,
    model_id            TEXT NOT NULL,
    prompt_version      TEXT NOT NULL,
    rejected_candidates INTEGER NOT NULL DEFAULT 0,
    outcome             TEXT,
    CONSTRAINT ai_insight_window_order CHECK (window_end > window_start),
    CONSTRAINT ai_insight_candidates_is_array CHECK (jsonb_typeof(candidates) = 'array'),
    CONSTRAINT ai_insight_insufficient_matches_candidates
        CHECK (insufficient_data = (jsonb_array_length(candidates) = 0)),
    CONSTRAINT ai_insight_outcome_values
        CHECK (outcome IS NULL OR outcome IN ('confirmed', 'refuted', 'unverified'))
);

CREATE INDEX IF NOT EXISTS idx_ai_insight_scope_time ON ai_insight (scope, generated_at DESC);

COMMENT ON TABLE ai_insight IS 'AI Decision Support 출력(Candidate Cause + 근거). 원인 확정이 아니다 — outcome은 사람만 입력(ai-insight.md §6).';
COMMENT ON COLUMN ai_insight.rejected_candidates IS '근거 검증·용어 Lint에서 저장 전에 폐기된 Candidate 수(ai-insight.md §4·§5).';
