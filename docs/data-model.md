# Data Model

Status: **Superseded — [`data-dictionary.md`](data-dictionary.md)가 이제 이 프로젝트의 Single Source of Truth다.** 실제 컬럼/타입/제약/Migration 상태는 항상 `data-dictionary.md`를 기준으로 확인할 것 — 이 문서와 다르면 `data-dictionary.md`가 맞다. 이 문서는 "왜 PostgreSQL/ClickHouse로 나눴는지", "왜 이런 타입을 골랐는지" 같은 설계 초기 추론을 남겨두는 용도로만 유지한다(아래 DDL은 실제 적용된 Migration과 세부적으로 다를 수 있음 — 예: `ai_insight`는 아직 Migration에 포함되지 않았고, ClickHouse의 `LowCardinality(Nullable(...))` 순서 같은 실제 제약은 `data-dictionary.md`에만 정정되어 있다).

## PostgreSQL — Master/Metadata 데이터

정규화된 OLTP 스키마. 아래 모든 엔티티는 저용량, 완만한 변경, 관계로 제약된 구조입니다.

```sql
-- 제조 대상 제품
CREATE TABLE product (
    product_id      BIGSERIAL PRIMARY KEY,
    product_code    TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    category        TEXT,               -- 예: logic, memory (WM-811K는 구분하지 않음; 일반화를 위한 placeholder)
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 제품에 적용되는 공정 레시피
CREATE TABLE recipe (
    recipe_id       BIGSERIAL PRIMARY KEY,
    product_id      BIGINT NOT NULL REFERENCES product(product_id),
    recipe_code     TEXT NOT NULL,
    version         INT NOT NULL DEFAULT 1,
    parameters      JSONB NOT NULL DEFAULT '{}',   -- 공정 파라미터; 공정 단계마다 형태가 달라 고정 컬럼 대신 JSONB 선택
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (recipe_code, version)
);

-- 물리적/논리적 장비
CREATE TABLE equipment (
    equipment_id    BIGSERIAL PRIMARY KEY,
    equipment_code  TEXT NOT NULL UNIQUE,
    equipment_type  TEXT NOT NULL,      -- 예: etcher, deposition, inspection
    line_id         TEXT,
    install_date    DATE,
    status          TEXT NOT NULL DEFAULT 'active'  -- active | maintenance | retired
);

-- 장비 설정, 시간 버전 관리 (SCD Type 2 방식)
CREATE TABLE equipment_configuration (
    config_id       BIGSERIAL PRIMARY KEY,
    equipment_id    BIGINT NOT NULL REFERENCES equipment(equipment_id),
    config_key      TEXT NOT NULL,
    config_value    TEXT NOT NULL,
    effective_from  TIMESTAMPTZ NOT NULL DEFAULT now(),
    effective_to    TIMESTAMPTZ         -- NULL이면 현재 유효
);

-- 생산 Lot: product/recipe/equipment를 하나의 시간 구간으로 연결하는 중심 Fact
CREATE TABLE lot (
    lot_id          BIGSERIAL PRIMARY KEY,
    lot_code        TEXT NOT NULL UNIQUE,
    product_id      BIGINT NOT NULL REFERENCES product(product_id),
    recipe_id       BIGINT NOT NULL REFERENCES recipe(recipe_id),
    equipment_id    BIGINT NOT NULL REFERENCES equipment(equipment_id),
    wafer_count     INT NOT NULL,
    start_time      TIMESTAMPTZ NOT NULL,
    end_time        TIMESTAMPTZ,
    status          TEXT NOT NULL DEFAULT 'in_progress'  -- in_progress | completed | scrapped
);

CREATE INDEX idx_lot_equipment_time ON lot (equipment_id, start_time);
CREATE INDEX idx_lot_product ON lot (product_id);
```

**ADR로 남길 열린 질문:** `recipe.parameters`를 JSONB로 두면 스키마 유연성을 얻는 대신 쿼리/제약 지원이 약해집니다. 실제 Recipe 파라미터 형태가 파악되면 재검토할 가치가 있습니다 — 실제로 조회되는 소수의 파라미터는 정규화하는 게 나을 수 있습니다.

```sql
-- AI Insight Layer 출력 — docs/ai-insight.md, ADR-004, ADR-006 참고.
-- 저용량, 구조화된 레코드(스케줄/On-demand 실행당 1건)이지 Event 데이터가 아님 — ClickHouse가 아니라 PostgreSQL에 속함.
-- AI Insight Generator(insight/)만 이 테이블에 씀; Grafana는 이 테이블을 읽기만 하고 LLM을 직접 호출하지 않음 (ADR-006).
CREATE TABLE ai_insight (
    insight_id          BIGSERIAL PRIMARY KEY,
    generated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    scope               TEXT NOT NULL,          -- 예: 'daily_yield_summary', 'defect_pattern_review'
    summary_text        TEXT NOT NULL,          -- 자연어 요약
    insufficient_data   BOOLEAN NOT NULL DEFAULT false,  -- 근거로 뒷받침되는 candidate가 없으면 true (정상적으로 기대되는 결과 — ai-insight.md §5)
    -- candidate_cause (절대 "cause"라고 쓰지 않음 — ai-insight.md §6), confidence: low|medium|high (§7, 모델 자기평가가 아니라 기준 기반),
    -- verification_needed는 구조적으로 항상 true이며(§7) candidate별로 저장하지 않음 — 시스템 전체에 고정된 계약이기 때문.
    candidates          JSONB NOT NULL,         -- [{rank, candidate_cause, evidence: [{metric, ref, window, value}], confidence, suggested_check}]
    model_id             TEXT NOT NULL,          -- 예: 'claude-sonnet-5' — 어떤 모델이 생성했는지
    prompt_version       TEXT NOT NULL,          -- Prompt Template 버전 추적 (→ ai-insight.md §5)
    outcome              TEXT                    -- 사람이 검토하기 전까지 NULL; 'confirmed' | 'refuted' | 'unverified' — 사후 정확도 추적(roadmap Phase 5+), 사람만 입력, AI가 쓰지 않음
);

CREATE INDEX idx_ai_insight_scope_time ON ai_insight (scope, generated_at DESC);
```

**이 테이블을 ClickHouse가 아니라 PostgreSQL에 두는 이유:** Insight 레코드는 저용량(Event당이 아니라 스케줄 실행당 1 row)이고, 대량 스캔보다는 Scope/최신순 조회에 유리하며, 그 가치가 분석적 집계가 아니라 구조적 추적성(주장을 근거에 연결하는 것)에 있습니다 — ClickHouse가 위한 OLAP 형태가 아니라, 나머지 Metadata 계층과 같은 OLTP 형태입니다.

## ClickHouse — Event/Analytics 데이터

MergeTree 계열 테이블, 비정규화, Time-range Scan과 집계에 최적화. Foreign Key(`lot_id`, `equipment_id`)는 PostgreSQL을 참조하지만 ClickHouse 계층에서는 **강제되지 않습니다** — 정합성은 Producer의 책임입니다 (Join 전략 논의는 `architecture.md` §8 참고).

```sql
-- Streaming: Raw 장비 Sensor Telemetry
CREATE TABLE sensor_events (
    event_time      DateTime64(3),
    equipment_id    UInt64,
    lot_id          Nullable(UInt64),
    sensor_name     LowCardinality(String),   -- 예: chamber_pressure, rf_power, temperature
    value            Float64
) ENGINE = MergeTree
PARTITION BY toYYYYMM(event_time)
ORDER BY (equipment_id, sensor_name, event_time);

-- Historical Seed 데이터 (1회성 적재): WM-811K Wafer 단위 Defect Map
-- WM-811K는 Wafer별로 Die Pass/Fail Grid와 (약 21.3%만) 라벨링된 Failure Pattern을 제공 — domain-model.md §1~2 참고
-- die_grid 인코딩은 원본 컬럼 그대로: 0=Die 없음(웨이퍼 원형 밖 여백), 1=Pass, 2=Fail (문헌 기준 — 실제 파일로 재확인 필요)
-- ⚠️ WM-811K 유래 부분(타입 폭, lot_code 형식 등)은 domain-model.md §9에 따라 실측 전까지 draft
CREATE TABLE wafer_map (
    wafer_id        String,                    -- 실측 대기: WM-811K에 명시적 wafer_id가 없어 (lot_code, wafer_index) 조합으로 생성할 가능성이 큼
    lot_code        String,                     -- 실제 WM-811K lotName — PostgreSQL lot.lot_code와 조인되는 자연키
    wafer_index     UInt8,                      -- 실제 WM-811K waferIndex (Lot 내 순번, 보통 1~25)
    die_grid        Array(Array(UInt8)),        -- 실제 waferMap 원본 그대로 (0/1/2 인코딩)
    failure_pattern Nullable(LowCardinality(String)),  -- 실제 failureType, 약 78.7%는 NULL(무라벨) — none과 NULL을 구분해서 저장
    die_count       UInt32,                     -- 실제 dieSize
    fail_count      UInt32,                     -- die_grid에서 계산(적재 시 파생), 원본 컬럼 아님
    loaded_at       DateTime DEFAULT now()
) ENGINE = MergeTree
ORDER BY (lot_code, wafer_index);
-- trainTestLabel 컬럼은 적재하지 않음 — ML Train/Test Split은 이 프로젝트의 Analytics/Insight 목적과 무관 (domain-model.md §4)

-- 집계: 일별 Yield Rollup (Materialized View의 대상이지, Raw Ingestion 대상이 아님)
CREATE TABLE yield_daily (
    date            Date,
    product_id      UInt64,
    equipment_id    UInt64,
    total_wafers    UInt32,
    good_wafers     UInt32,
    yield_pct       Float32
) ENGINE = SummingMergeTree
ORDER BY (date, product_id, equipment_id);
```

**해소된 열린 질문 (이전: `wafer_map.lot_id` 매핑 방식):** WM-811K의 `lotName`은 실제 Lot 그룹핑이 맞다(`domain-model.md` §1, §4) — 다만 그 Lot이 어떤 Product/Recipe/Equipment로 처리됐는지는 데이터에 없다. 따라서 PostgreSQL `lot` 테이블의 `lot_code`는 WM-811K의 실제 `lotName`을 그대로 쓰고, `product_id`/`recipe_id`/`equipment_id`는 Historical Loader가 적재 시점에 Synthetic하게(예: 결정적 Hash 기반 순환 배정) 채운다. 정확한 배정 알고리즘(순환 vs. 가중 랜덤 등)은 아직 미정 — Historical Loader 구현 Phase에서 결정.

## 두 저장소 사이의 관계

```
PostgreSQL (Metadata, identity의 Source of Truth)
    equipment.equipment_id  ─┐
    lot.lot_code              ├─→ 참조됨 (FK 강제 아님) ─→ ClickHouse (sensor_events.lot_id, wafer_map.lot_code)
    product.product_id      ─┘
```

이건 표준적인 "System of Record vs. System of Analysis" 분리입니다 — PostgreSQL이 Identity와 무결성을 소유하고, ClickHouse가 Volume과 조회 속도를 소유합니다. 리스크(비동기적 정합성 — ClickHouse가 PostgreSQL에서 이미 변경된 `equipment_id`를 참조할 수 있음)는 실재하며, 가정으로 넘기지 않고 Phase 4에서 명시적으로 테스트해야 합니다.
