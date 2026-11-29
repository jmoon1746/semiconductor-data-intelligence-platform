"""Etcher Sensor Generator Prototype — 검증 스크립트 (pytest 미사용, 이 저장소의
기존 관례대로 순수 Python assert + 결과 출력 방식).

실행: python3 streaming/test_sensor_generator_prototype.py

PostgreSQL을 읽기 전용으로만 조회한다. PostgreSQL/ClickHouse에 쓰지 않는다.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from datetime import timedelta

from sensor_generator_prototype import (
    DRIFT_MAX_DEVIATION,
    DRIFT_SENSOR,
    EQUIPMENT_CODE,
    EVENT_INTERVAL_SECONDS,
    N_LOTS,
    PROCESS_TARGETS,
    SENSOR_LIST,
    SENSOR_PARAMS,
    SETTLE_TOLERANCE_FRACTION,
    TIMEPOINTS_PER_LOT,
    NoiseEvaluator,
    build_drift_scenario,
    compute_boundary_states,
    fetch_etch01_lots,
    generate_all,
    generate_lot_events,
    lot_baseline_value,
    noise_naive_no_memo,
    required_K,
)

PASS = []
FAIL = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASS.append(name)
        print(f"  [PASS] {name}" + (f" — {detail}" if detail else ""))
    else:
        FAIL.append(name)
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))


def main() -> None:
    print("=" * 70)
    print("1. 데이터 준비 — PostgreSQL ETCH-01 Lot 10개 조회 (읽기 전용)")
    print("=" * 70)
    lots = fetch_etch01_lots(N_LOTS)
    check("Lot 10개 조회됨", len(lots) == N_LOTS, f"실제 {len(lots)}개")
    check("Lot 사이 Idle Gap 0 (기존 Equipment Queue 그대로)",
          all(lots[i].start_time == lots[i - 1].end_time for i in range(1, len(lots))))

    drift = build_drift_scenario(lots)
    all_rows, elapsed, peak_rss_mb = generate_all(lots, drift)

    print()
    print("=" * 70)
    print("2. 이벤트 수 검증 — 총 28,800건 / 센서별 7,200건 / 상태별 개수")
    print("=" * 70)
    check("총 이벤트 수 == 28,800", len(all_rows) == 28_800, f"실제 {len(all_rows):,}")

    by_sensor = Counter(r.sensor_name for r in all_rows)
    for s in SENSOR_LIST:
        check(f"센서별 이벤트 수({s}) == 7,200", by_sensor[s] == 7_200, f"실제 {by_sensor[s]:,}")

    by_state = Counter(r.process_state for r in all_rows)
    expected_stab = N_LOTS * len(SENSOR_LIST) * 60   # 10분=60틱
    expected_proc = N_LOTS * len(SENSOR_LIST) * 600  # 100분=600틱
    expected_shut = N_LOTS * len(SENSOR_LIST) * 60
    check("stabilization 이벤트 수", by_state["stabilization"] == expected_stab,
          f"기대 {expected_stab}, 실제 {by_state['stabilization']}")
    check("processing 이벤트 수", by_state["processing"] == expected_proc,
          f"기대 {expected_proc}, 실제 {by_state['processing']}")
    check("shutdown 이벤트 수", by_state["shutdown"] == expected_shut,
          f"기대 {expected_shut}, 실제 {by_state['shutdown']}")
    check("Timepoint/Lot == 720", TIMEPOINTS_PER_LOT == 720, f"실제 {TIMEPOINTS_PER_LOT}")

    print()
    print("=" * 70)
    print("3. Pressure 목표값 수렴 — '목표 대비 허용오차' 기준 (스윙 대비 아님)")
    print("=" * 70)
    target = PROCESS_TARGETS["chamber_pressure"]
    tol_abs = SETTLE_TOLERANCE_FRACTION * target  # 2.25 mTorr
    # Lot 1(최초, Cold-start 제외)부터는 Processing 구간 값이 전부 허용오차 이내여야 함.
    pressure_processing = [r.value for r in all_rows if r.sensor_name == "chamber_pressure"
                            and r.process_state == "processing"]
    max_dev_processing = max(abs(v - target) for v in pressure_processing)
    # Drift가 주입된 구간(Processing 중 Drift 포함)은 별도로 제외하고 "정상" 구간만 본다.
    normal_pressure_processing = [
        r.value for r in all_rows
        if r.sensor_name == "chamber_pressure" and r.process_state == "processing"
        and not (drift.start_time <= r.event_time < drift.recovery_end_time)
    ]
    max_dev_normal = max(abs(v - target) for v in normal_pressure_processing)
    # Noise(sigma=0.6) 때문에 baseline 자체의 수렴(<=2.25) 위에 noise가 더해지므로,
    # 허용 범위는 tol_abs + noise 허용폭(4-sigma)으로 넉넉히 둔다.
    noise_margin = 4 * SENSOR_PARAMS["chamber_pressure"]["noise_sigma"]
    check(
        "Processing 중 Pressure가 목표값 45±(2.25+noise 4σ) 이내(Drift 구간 제외)",
        max_dev_normal <= tol_abs + noise_margin,
        f"최대 편차 {max_dev_normal:.3f} (기준 {tol_abs + noise_margin:.3f}), "
        f"tol_abs(목표 대비)={tol_abs:.3f}",
    )
    # Cold-start Lot(lot[0])만 떼서 Stabilization 종료 시점 baseline이 허용오차 이내인지 직접 검증.
    states0 = compute_boundary_states(N_LOTS, "chamber_pressure")
    stab_end_val, _ = lot_baseline_value(600.0, states0[0], "chamber_pressure")  # 10분=600초
    check(
        "Cold-start Lot도 Stabilization 종료(600s) 시점 |value-target|<=tol_abs",
        abs(stab_end_val - target) <= tol_abs + 1e-6,
        f"stab_end_val={stab_end_val:.4f}, target={target}, tol_abs={tol_abs:.4f}",
    )

    print()
    print("=" * 70)
    print("4. Lot 경계 Baseline 연속성 — '경계 시각에서 수식값 일치' (표본 비교 아님)")
    print("=" * 70)
    for sensor in SENSOR_LIST:
        states = compute_boundary_states(N_LOTS, sensor)
        max_gap = 0.0
        for i in range(1, N_LOTS):
            # i-1번째 Lot의 Shutdown 종료(t_rel=7200s)에서의 해석적 값
            v_prev_exit, _ = lot_baseline_value(7200.0, states[i - 1], sensor)
            # i번째 Lot의 Stabilization 시작(t_rel=0)에서의 해석적 값
            v_next_enter, _ = lot_baseline_value(0.0, states[i], sensor)
            max_gap = max(max_gap, abs(v_prev_exit - v_next_enter))
        check(f"{sensor}: Lot 경계 Baseline 함수값 일치(최대 오차)", max_gap < 1e-6,
              f"max |prev_exit - next_enter| = {max_gap:.3e}")
        # Stabilization->Processing, Processing->Shutdown 내부 경계도 같은 방식으로 확인(Lot 0 기준)
        v_a, _ = lot_baseline_value(600.0 - 1e-9, states[0], sensor)   # stab 끝 직전
        v_b, _ = lot_baseline_value(600.0, states[0], sensor)          # processing 시작
        v_c, _ = lot_baseline_value(6600.0 - 1e-9, states[0], sensor)  # processing 끝 직전
        v_d, _ = lot_baseline_value(6600.0, states[0], sensor)         # shutdown 시작
        check(f"{sensor}: stabilization->processing 경계 연속", abs(v_a - v_b) < 1e-4)
        check(f"{sensor}: processing->shutdown 경계 연속", abs(v_c - v_d) < 1e-4)

    print()
    print("=" * 70)
    print("5. 결정적 재현성 — 전체 생성 vs 부분 Lot 재생성")
    print("=" * 70)
    boundary_states_all = {s: compute_boundary_states(N_LOTS, s) for s in SENSOR_LIST}
    target_lot_index = 6
    partial_rows = generate_lot_events(lots[target_lot_index], target_lot_index, boundary_states_all, drift)
    full_rows_for_lot6 = [r for r in all_rows if r.lot_id == lots[target_lot_index].lot_id]
    check("부분 Lot(index=6) 재생성 건수 일치", len(partial_rows) == len(full_rows_for_lot6),
          f"부분 {len(partial_rows)}, 전체에서 추출 {len(full_rows_for_lot6)}")
    full_values = {(r.sensor_name, r.event_time): r.value for r in full_rows_for_lot6}
    max_diff = max(abs(r.value - full_values[(r.sensor_name, r.event_time)]) for r in partial_rows)
    check("부분 Lot 재생성 값이 전체 생성과 완전히 일치", max_diff < 1e-9, f"최대 차이 {max_diff:.3e}")

    print()
    print("=" * 70)
    print("6. 결정적 재현성 — 생성 순서 변경 / 배치 크기 변경")
    print("=" * 70)
    # (a) 역순으로 각 Lot을 독립 호출(각자 새 NoiseEvaluator) -> 순서와 무관해야 함
    reversed_rows = []
    for i in reversed(range(N_LOTS)):
        reversed_rows.extend(generate_lot_events(lots[i], i, boundary_states_all, drift))
    reversed_map = {(r.lot_id, r.sensor_name, r.event_time): r.value for r in reversed_rows}
    full_map = {(r.lot_id, r.sensor_name, r.event_time): r.value for r in all_rows}
    max_diff_order = max(abs(v - full_map[k]) for k, v in reversed_map.items())
    check("역순 생성 결과가 정순 생성과 완전히 일치", max_diff_order < 1e-9, f"최대 차이 {max_diff_order:.3e}")

    # (b) 배치 크기 변경: 2개씩 묶어서 생성(같은 NoiseEvaluator를 2-Lot 배치 단위로 새로 만듦) vs 1개씩
    batched_rows = []
    for start in range(0, N_LOTS, 2):
        batch_lots_idx = [start, start + 1]
        evaluators = {s: NoiseEvaluator(EQUIPMENT_CODE, s, SENSOR_PARAMS[s]["phi"],
                                         SENSOR_PARAMS[s]["noise_sigma"], required_K(SENSOR_PARAMS[s]["phi"]))
                      for s in SENSOR_LIST}
        for idx in batch_lots_idx:
            batched_rows.extend(generate_lot_events(lots[idx], idx, boundary_states_all, drift, evaluators))
    batched_map = {(r.lot_id, r.sensor_name, r.event_time): r.value for r in batched_rows}
    max_diff_batch = max(abs(v - full_map[k]) for k, v in batched_map.items())
    check("2-Lot 배치 생성 결과가 전체 생성과 완전히 일치", max_diff_batch < 1e-9, f"최대 차이 {max_diff_batch:.3e}")

    print()
    print("=" * 70)
    print("7. Noise 결정적 재현성 — 최적화(메모) vs 참조(캐시 없음) 교차검증 + Benchmark")
    print("=" * 70)
    sensor = "chamber_pressure"
    params = SENSOR_PARAMS[sensor]
    k = required_K(params["phi"])
    sample_timestamps = [lots[2].start_time + timedelta(seconds=10 * i) for i in range(200)]

    evaluator = NoiseEvaluator("ETCH-01", sensor, params["phi"], params["noise_sigma"], k)
    optimized_values = [evaluator.noise_at(t) for t in sample_timestamps]
    naive_values = [noise_naive_no_memo("ETCH-01", sensor, t, params["phi"], params["noise_sigma"], k) for t in sample_timestamps]
    max_noise_diff = max(abs(a - b) for a, b in zip(optimized_values, naive_values))
    check("최적화(메모) Noise == 참조(캐시 없음) Noise", max_noise_diff < 1e-9, f"최대 차이 {max_noise_diff:.3e}, K={k}")

    # Benchmark: 7,200 timepoint(=1개 센서, 10 Lot 전체)에 대해 naive vs memo 속도 비교
    bench_timestamps = [lots[0].start_time + timedelta(seconds=10 * i) for i in range(10 * TIMEPOINTS_PER_LOT)]

    t0 = time.perf_counter()
    for t in bench_timestamps:
        noise_naive_no_memo("ETCH-01", sensor, t, params["phi"], params["noise_sigma"], k)
    naive_elapsed = time.perf_counter() - t0

    fresh_evaluator = NoiseEvaluator("ETCH-01", sensor, params["phi"], params["noise_sigma"], k)
    t0 = time.perf_counter()
    for t in bench_timestamps:
        fresh_evaluator.noise_at(t)
    optimized_elapsed = time.perf_counter() - t0

    print(f"  7,200 timepoint 기준 (K={k}):")
    print(f"    naive(캐시 없음, 매번 K개 hash)      : {naive_elapsed:.4f}s, hash 호출 {7200*k:,}회(이론)")
    print(f"    optimized(메모, 신규 hash만)         : {optimized_elapsed:.4f}s, hash 호출 {fresh_evaluator.hash_calls:,}회(실측)")
    speedup = naive_elapsed / optimized_elapsed if optimized_elapsed > 0 else float("inf")
    check("최적화 경로가 참조 경로보다 빠름", optimized_elapsed < naive_elapsed,
          f"{speedup:.1f}배 — naive {naive_elapsed:.4f}s vs optimized {optimized_elapsed:.4f}s")
    check("최적화 경로의 실제 hash 호출 수가 timepoint 수와 같은 수준(O(N), O(N*K) 아님)",
          fresh_evaluator.hash_calls <= len(bench_timestamps) + k,
          f"실측 {fresh_evaluator.hash_calls:,} (timepoint {len(bench_timestamps):,}, K={k})")

    print()
    print("=" * 70)
    print("8. Ground Truth 예상 샘플 수 vs 실제 생성 샘플 수")
    print("=" * 70)
    expected_ramp = round((drift.ramp_end_time - drift.start_time).total_seconds() / EVENT_INTERVAL_SECONDS)
    expected_hold = round((drift.hold_end_time - drift.ramp_end_time).total_seconds() / EVENT_INTERVAL_SECONDS)
    expected_recovery = round((drift.recovery_end_time - drift.hold_end_time).total_seconds() / EVENT_INTERVAL_SECONDS)
    observed_ramp = sum(1 for r in all_rows if r.sensor_name == DRIFT_SENSOR and drift.start_time <= r.event_time < drift.ramp_end_time)
    observed_hold = sum(1 for r in all_rows if r.sensor_name == DRIFT_SENSOR and drift.ramp_end_time <= r.event_time < drift.hold_end_time)
    observed_recovery = sum(1 for r in all_rows if r.sensor_name == DRIFT_SENSOR and drift.hold_end_time <= r.event_time < drift.recovery_end_time)
    check("Ramp 예상==관측", expected_ramp == observed_ramp, f"예상 {expected_ramp}, 관측 {observed_ramp}")
    check("Hold 예상==관측", expected_hold == observed_hold, f"예상 {expected_hold}, 관측 {observed_hold}")
    check("Recovery 예상==관측", expected_recovery == observed_recovery, f"예상 {expected_recovery}, 관측 {observed_recovery}")

    print()
    print("=" * 70)
    print("9. Drift 이전/진행/복구 구간의 센서값 변화")
    print("=" * 70)
    def avg_pressure_processing(lo, hi):
        vals = [r.value for r in all_rows if r.sensor_name == DRIFT_SENSOR and r.process_state == "processing"
                and lo <= r.event_time < hi]
        return sum(vals) / len(vals) if vals else None

    before = avg_pressure_processing(lots[0].start_time + timedelta(minutes=20), drift.start_time)
    during_hold = avg_pressure_processing(drift.ramp_end_time, drift.hold_end_time)
    after = avg_pressure_processing(drift.recovery_end_time, lots[9].end_time)
    print(f"  Drift 이전 평균(Processing, Pressure): {before:.3f} mTorr")
    print(f"  Drift Hold 구간 평균(Processing, Pressure): {during_hold:.3f} mTorr")
    print(f"  Drift 이후(Recovery 종료 후) 평균(Processing, Pressure): {after:.3f} mTorr")
    check("Drift Hold 구간 평균이 Drift 이전보다 유의하게 높음(주입된 +15mTorr 방향)",
          during_hold - before > DRIFT_MAX_DEVIATION * 0.5,
          f"차이 {during_hold - before:.3f} (주입 max_deviation={DRIFT_MAX_DEVIATION})")
    check("Drift 이후 평균이 Drift 이전 수준으로 복귀(허용오차 내)",
          abs(after - before) < 2.0, f"이전 {before:.3f} vs 이후 {after:.3f}, 차이 {abs(after-before):.3f}")

    print()
    print("=" * 70)
    print("10. Generator 처리량 / Peak RSS (전체 10 Lot, 28,800 이벤트 기준)")
    print("=" * 70)
    print(f"  총 소요 시간: {elapsed:.3f}s")
    print(f"  처리량: {len(all_rows) / elapsed:,.0f} rows/sec")
    print(f"  Peak RSS: {peak_rss_mb:.1f} MB")
    check("전체 생성이 10초 이내", elapsed < 10.0, f"실제 {elapsed:.3f}s")

    print()
    print("=" * 70)
    print(f"결과: PASS {len(PASS)} / FAIL {len(FAIL)}")
    if FAIL:
        print("실패 항목:", FAIL)
    print("=" * 70)


if __name__ == "__main__":
    main()
