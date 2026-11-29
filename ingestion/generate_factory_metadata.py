"""Factory Metadata Generator — ADR-010 (v4).

WM-811K의 실제 lot_code(46,293개)를 기반으로 PostgreSQL Product/Recipe/
Equipment/EquipmentConfiguration/Lot을 결정적으로 생성한다.

핵심 원칙(ADR-010): failure_pattern은 이 로직 어디에도 입력되지 않는다.

실행:
    python3 ingestion/generate_factory_metadata.py
"""
import hashlib
import os
import platform
import resource
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import clickhouse_connect
import psycopg2
import psycopg2.extras

REPO_ROOT = Path(__file__).resolve().parent.parent
ANALYSIS_DIR = REPO_ROOT / "analysis"

TOP10_DIE_COUNTS = [710, 515, 712, 1513, 776, 533, 846, 741, 516, 2393]
EQUIPMENT_TYPES = [
    ("Etcher", "ETCH"), ("Furnace", "FURN"), ("CMP", "CMP"),
    ("Photolithography", "PHOTO"), ("Wafer Handler", "HNDL"),
    ("Ion Implanter", "IMPL"), ("Deposition", "DEPO"),
]
INSTANCES_PER_TYPE = 3
TOTAL_EQUIPMENT = len(EQUIPMENT_TYPES) * INSTANCES_PER_TYPE  # 21

LOT_PROCESS_HOURS = 2  # ADR-010 §C
TIMELINE_START = datetime(2025, 1, 1, tzinfo=timezone.utc)
EQUIPMENT_INSTALL_DATE = datetime(2024, 1, 1, tzinfo=timezone.utc)

# 대표 Config Key — Type별로 그럴듯한 값만 채움 (이상 구간 주입 없음, ADR-010 §4)
CONFIG_TEMPLATE = {
    "Etcher": {"chamber_pressure_target": "45 mTorr", "process_temp_c": "60"},
    "Furnace": {"chamber_pressure_target": "760 Torr", "process_temp_c": "950"},
    "CMP": {"chamber_pressure_target": "5 psi", "process_temp_c": "25"},
    "Photolithography": {"chamber_pressure_target": "N/A", "process_temp_c": "23"},
    "Wafer Handler": {"chamber_pressure_target": "N/A", "process_temp_c": "22"},
    "Ion Implanter": {"chamber_pressure_target": "1e-6 Torr", "process_temp_c": "30"},
    "Deposition": {"chamber_pressure_target": "2 Torr", "process_temp_c": "400"},
}


def stable_hash(value) -> int:
    """환경/런타임(OS, Python 버전, PYTHONHASHSEED)과 무관하게 항상 같은 값을 내는 결정적 해시.
    Python 내장 hash()는 문자열에 대해 프로세스마다 랜덤 Salt가 적용되어 쓰지 않는다 (ADR-010 §3)."""
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
    return int(digest, 16)


def load_env():
    env = {}
    for line in (REPO_ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def main():
    env = load_env()
    t_start = time.perf_counter()

    ch = clickhouse_connect.get_client(
        host="localhost", port=int(env.get("CLICKHOUSE_HTTP_PORT", 8123)),
        username=env["CLICKHOUSE_USER"], password=env["CLICKHOUSE_PASSWORD"],
        database=env["CLICKHOUSE_DB"],
    )
    pg = psycopg2.connect(
        host="localhost", port=int(env.get("POSTGRES_HOST_PORT", 15432)),
        user=env["POSTGRES_USER"], password=env["POSTGRES_PASSWORD"], dbname=env["POSTGRES_DB"],
    )
    pg.autocommit = False
    cur = pg.cursor()

    # ---- 1. Product 11개 upsert ----
    print("Step 1: Product upsert...")
    product_rows = [(f"PRD-{dc}", f"Product (die_count={dc})", "die_count_cluster") for dc in TOP10_DIE_COUNTS]
    product_rows.append(("PRD-MISC", "Product (Misc die_count long-tail)", "die_count_misc"))
    psycopg2.extras.execute_values(
        cur,
        "INSERT INTO product (product_code, name, category) VALUES %s ON CONFLICT (product_code) DO NOTHING",
        product_rows,
    )
    cur.execute("SELECT product_code, product_id FROM product")
    product_id_by_code = dict(cur.fetchall())
    pg.commit()
    print(f"  products: {len(product_id_by_code)}")

    # ---- 2. Equipment 21대 upsert ----
    print("Step 2: Equipment upsert...")
    equipment_rows = []
    equipment_code_by_index = {}
    idx = 0
    for type_name, abbr in EQUIPMENT_TYPES:
        for i in range(INSTANCES_PER_TYPE):
            code = f"{abbr}-{i + 1:02d}"
            equipment_code_by_index[idx] = code
            equipment_rows.append((code, type_name, "MAIN", EQUIPMENT_INSTALL_DATE.date(), "active"))
            idx += 1
    psycopg2.extras.execute_values(
        cur,
        "INSERT INTO equipment (equipment_code, equipment_type, line_id, install_date, status) VALUES %s "
        "ON CONFLICT (equipment_code) DO NOTHING",
        equipment_rows,
    )
    cur.execute("SELECT equipment_code, equipment_id FROM equipment")
    equipment_id_by_code = dict(cur.fetchall())
    pg.commit()
    print(f"  equipment: {len(equipment_id_by_code)}")

    # ---- 3. EquipmentConfiguration 초기 1건씩 (자연키: equipment_id 존재 여부로 idempotent) ----
    print("Step 3: EquipmentConfiguration upsert...")
    cur.execute("SELECT DISTINCT equipment_id FROM equipment_configuration")
    existing_config_equipment = {r[0] for r in cur.fetchall()}
    config_rows = []
    for type_name, abbr in EQUIPMENT_TYPES:
        for i in range(INSTANCES_PER_TYPE):
            code = f"{abbr}-{i + 1:02d}"
            eq_id = equipment_id_by_code[code]
            if eq_id in existing_config_equipment:
                continue
            for key, value in CONFIG_TEMPLATE[type_name].items():
                config_rows.append((eq_id, key, value, EQUIPMENT_INSTALL_DATE, None))
    if config_rows:
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO equipment_configuration (equipment_id, config_key, config_value, effective_from, effective_to) VALUES %s",
            config_rows,
        )
    pg.commit()
    print(f"  configuration rows inserted: {len(config_rows)}")

    # ---- 4. ClickHouse에서 Lot별 dominant_die_count / wafer_count 실측 ----
    print("Step 4: Fetching per-lot stats from ClickHouse...")
    t_ch = time.perf_counter()
    result = ch.query("""
        WITH per_lot_die AS (
            SELECT lot_code, die_count, count() AS c,
                   row_number() OVER (PARTITION BY lot_code ORDER BY count() DESC, die_count ASC) AS rn
            FROM wafer_map GROUP BY lot_code, die_count
        ),
        dominant AS (SELECT lot_code, die_count AS dominant_die_count FROM per_lot_die WHERE rn = 1),
        counts AS (SELECT lot_code, count() AS wafer_count FROM wafer_map GROUP BY lot_code)
        SELECT d.lot_code, d.dominant_die_count, c.wafer_count
        FROM dominant d JOIN counts c ON d.lot_code = c.lot_code
    """)
    lots = result.result_rows  # [(lot_code, dominant_die_count, wafer_count), ...]
    ch_seconds = time.perf_counter() - t_ch
    print(f"  lots fetched: {len(lots):,} ({ch_seconds:.2f}s)")

    top10_set = set(TOP10_DIE_COUNTS)

    # ---- 5. Equipment 배정 (lot_code 직접 해시, ADR-010 §A) ----
    print("Step 5: Equipment assignment (stable_hash)...")
    lot_equipment_index = {}
    for lot_code, _, _ in lots:
        lot_equipment_index[lot_code] = stable_hash(lot_code) % TOTAL_EQUIPMENT

    # ---- 6. Equipment별 Queue 스케줄링 (ADR-010 §B~§C) ----
    print("Step 6: Per-equipment queue scheduling...")
    queues = {i: [] for i in range(TOTAL_EQUIPMENT)}
    for lot_code, dom_die, wafer_count in lots:
        queues[lot_equipment_index[lot_code]].append(lot_code)

    lot_schedule = {}  # lot_code -> (start_time, end_time)
    for eq_idx, lot_codes in queues.items():
        lot_codes_sorted = sorted(lot_codes)
        cursor = TIMELINE_START
        for lot_code in lot_codes_sorted:
            start = cursor
            end = start + timedelta(hours=LOT_PROCESS_HOURS)
            lot_schedule[lot_code] = (start, end)
            cursor = end

    busiest = max(len(v) for v in queues.values())
    print(f"  busiest equipment queue: {busiest:,} lots ({busiest * LOT_PROCESS_HOURS} hours, "
          f"{100 * busiest * LOT_PROCESS_HOURS / (365 * 24):.1f}% of year)")

    # ---- 7. Product 배정 + Recipe v1/v2 split (스케줄링 이후 확정된 start_time 기준, ADR-010 §E-5) ----
    print("Step 7: Product assignment + Recipe version split...")
    lot_product_code = {}
    product_lots = {}  # product_code -> [lot_code, ...]
    for lot_code, dom_die, wafer_count in lots:
        pcode = f"PRD-{dom_die}" if dom_die in top10_set else "PRD-MISC"
        lot_product_code[lot_code] = pcode
        product_lots.setdefault(pcode, []).append(lot_code)

    recipe_rows = []  # (recipe_code, version, product_id, valid_from, valid_to)
    lot_recipe_version = {}  # lot_code -> version (1 or 2)
    recipe_valid_windows = {}  # (product_code, version) -> (valid_from, valid_to)

    for pcode, lot_codes in product_lots.items():
        lot_codes_sorted = sorted(lot_codes, key=lambda lc: lot_schedule[lc][0])
        half = len(lot_codes_sorted) // 2
        v1_lots, v2_lots = lot_codes_sorted[:half], lot_codes_sorted[half:]
        for lc in v1_lots:
            lot_recipe_version[lc] = 1
        for lc in v2_lots:
            lot_recipe_version[lc] = 2

        v1_from = lot_schedule[v1_lots[0]][0] if v1_lots else lot_schedule[lot_codes_sorted[0]][0]
        v2_from = lot_schedule[v2_lots[0]][0] if v2_lots else v1_from
        recipe_valid_windows[(pcode, 1)] = (v1_from, v2_from)
        recipe_valid_windows[(pcode, 2)] = (v2_from, None)

        recipe_rows.append((f"{pcode}-RCP", 1, product_id_by_code[pcode], v1_from, v2_from))
        recipe_rows.append((f"{pcode}-RCP", 2, product_id_by_code[pcode], v2_from, None))

    print("Step 7b: Recipe upsert...")
    psycopg2.extras.execute_values(
        cur,
        "INSERT INTO recipe (recipe_code, version, product_id, valid_from, valid_to) VALUES %s "
        "ON CONFLICT (recipe_code, version) DO NOTHING",
        recipe_rows,
    )
    cur.execute("SELECT recipe_code, version, recipe_id FROM recipe")
    recipe_id_by_code_version = {(code, ver): rid for code, ver, rid in cur.fetchall()}
    pg.commit()
    print(f"  recipes: {len(recipe_id_by_code_version)}")

    # ---- 8. Lot 배치 Insert (ON CONFLICT DO NOTHING — PostgreSQL 고유 제약 활용, ADR-009와 대비되는 단순함) ----
    print("Step 8: Lot batch insert...")
    lot_tuples = []
    for lot_code, dom_die, wafer_count in lots:
        pcode = lot_product_code[lot_code]
        version = lot_recipe_version[lot_code]
        recipe_id = recipe_id_by_code_version[(f"{pcode}-RCP", version)]
        eq_idx = lot_equipment_index[lot_code]
        equipment_id = equipment_id_by_code[equipment_code_by_index[eq_idx]]
        start, end = lot_schedule[lot_code]
        lot_tuples.append((lot_code, product_id_by_code[pcode], recipe_id, equipment_id, wafer_count, start, end, "completed"))

    batch_size = 5000
    inserted = 0
    for i in range(0, len(lot_tuples), batch_size):
        batch = lot_tuples[i:i + batch_size]
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO lot (lot_code, product_id, recipe_id, equipment_id, wafer_count, start_time, end_time, status) "
            "VALUES %s ON CONFLICT (lot_code) DO NOTHING",
            batch,
        )
        inserted += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        pg.commit()
        if (i // batch_size) % 5 == 0:
            print(f"  ... {i + len(batch):,}/{len(lot_tuples):,} processed, {time.perf_counter() - t_start:.1f}s elapsed")

    total_seconds = time.perf_counter() - t_start
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)

    cur.execute("SELECT count(*) FROM lot")
    final_lot_count = cur.fetchone()[0]

    print("\n=== Factory Metadata Generator 결과 ===")
    print(f"Source Lot 수: {len(lots):,}")
    print(f"PostgreSQL lot 총 Row 수: {final_lot_count:,}")
    print(f"Product: {len(product_id_by_code)}, Recipe: {len(recipe_id_by_code_version)}, Equipment: {len(equipment_id_by_code)}")
    print(f"가장 부하 큰 Equipment Queue: {busiest:,} lots ({100 * busiest * LOT_PROCESS_HOURS / (365*24):.1f}% 가동률)")
    print(f"총 소요 시간: {total_seconds:.2f}s")
    print(f"Peak Memory (RSS): {peak_rss_mb:.0f} MB")

    ANALYSIS_DIR.mkdir(exist_ok=True)
    report = f"""# Factory Metadata Generation Report

자동 생성 — `python3 ingestion/generate_factory_metadata.py` (ADR-010 v4)

## 실행 환경
- Python {platform.python_version()}, Platform: {platform.platform()}

## 결과

| 항목 | 값 |
|---|---|
| Source Lot 수 (ClickHouse 실측) | {len(lots):,} |
| PostgreSQL `lot` 총 Row 수 | {final_lot_count:,} |
| Product | {len(product_id_by_code)} |
| Recipe | {len(recipe_id_by_code_version)} |
| Equipment | {len(equipment_id_by_code)} |
| 가장 부하 큰 Equipment Queue | {busiest:,} lots ({100 * busiest * LOT_PROCESS_HOURS / (365*24):.1f}% 가동률, 상한 100%) |

## Benchmark

| 지표 | 값 |
|---|---|
| ClickHouse 조회 시간 | {ch_seconds:.2f}s |
| 총 소요 시간 | {total_seconds:.2f}s |
| 처리량 | {len(lots) / total_seconds:,.0f} lots/sec |
| Peak Memory (RSS) | {peak_rss_mb:.0f} MB |
| Batch Size | {batch_size} |
"""
    (ANALYSIS_DIR / "factory_metadata_report.md").write_text(report)
    print(f"\nReport: {ANALYSIS_DIR / 'factory_metadata_report.md'}")

    cur.close()
    pg.close()


if __name__ == "__main__":
    main()
