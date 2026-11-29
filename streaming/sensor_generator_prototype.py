"""Etcher Sensor Generator — Prototype v1 (ADR-011 검증용 최소 구현, Proposed 단계).

범위: Etcher 1대(ETCH-01)의 실제 PostgreSQL Lot 10개(읽기 전용 조회)를 기반으로
Pressure/RF Power/Gas Flow/Temperature 4개 센서의 Synthetic Sensor Event를
생성한다. PostgreSQL/ClickHouse에는 어떤 것도 쓰지 않는다 — 출력은 로컬 파일
(data/sample/, analysis/sensor_scenarios/)에만 기록한다.

설계 근거: ADR-011 v2(Proposed, docs/decisions/ 아직 파일로는 없음 — 설계 보고서
단계). 이 파일은 Factory Metadata Generator(ingestion/generate_factory_metadata.py)
를 import하거나 수정하지 않는다 — stable_hash 등 필요한 유틸은 이 파일 안에
독립적으로 둔다.

핵심 설계 포인트(보완 보고서 v2 반영):
  1. Stabilization의 시간상수(tau)는 "목표값(target) 대비 허용오차"로부터
     역산한다 — "스윙(swing)의 5%가 남는다"는 것과 "목표값 대비 5% 이내로
     수렴한다"는 것은 다른 기준이므로, 후자를 명시적으로 강제한다.
  2. Lot 경계 연속성은 "표본값 비교"가 아니라 "경계 시각에서 두 구간의
     Baseline 수식이 수학적으로 같은 값을 내는가"로 검증한다.
  3. Lot 경계 상태 전달(이전 Lot 종료값 -> 다음 Lot 시작값)은 Equipment
     전체 Lot 목록에 대한 "싼 값(O(lots), timepoint 아님) 선행 계산"으로
     분리한다 — 이벤트 단위 생성(비싼 부분)은 이 선행 계산 결과만 갖고
     Lot별로 독립적으로(어떤 순서/배치로 묶어도 무관하게) 실행된다.
  4. Noise는 (equipment, sensor, 절대 timestamp)의 순수 함수인 독립 ε에
     대한 유한 가중합(AR(1)의 MA(∞) 표현을 K항에서 절단)이며, ε는
     "메모이즈 딕셔너리"로 캐시한다 — 캐시는 순서/배치와 무관하게 항상
     같은 결과를 내고(정확성은 캐시 유무와 무관), 반복 SHA-256 호출만
     줄인다(속도 최적화).
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import resource
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import psycopg2

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_SAMPLE_DIR = REPO_ROOT / "data" / "sample"
SCENARIO_DIR = REPO_ROOT / "analysis" / "sensor_scenarios"

GENERATOR_VERSION = "sensor-gen-prototype-v1"

EQUIPMENT_CODE = "ETCH-01"
N_LOTS = 10
EVENT_INTERVAL_SECONDS = 10
STAB_MINUTES = 10
PROC_MINUTES = 100
SHUTDOWN_MINUTES = 10
LOT_MINUTES = STAB_MINUTES + PROC_MINUTES + SHUTDOWN_MINUTES  # 120
TIMEPOINTS_PER_LOT = (LOT_MINUTES * 60) // EVENT_INTERVAL_SECONDS  # 720

# "Processing 진입 시점"에 목표값(target) 대비 허용하는 상대 오차.
# 주의: 이것은 "지수 접근식의 스윙(swing) 대비 잔차 비율"이 아니라
# "|baseline - target| <= tol_fraction * |target|"이라는 목표값-상대 기준이다.
SETTLE_TOLERANCE_FRACTION = 0.05
MIN_SETTLE_N = 1.0  # 스윙이 이미 허용오차 이하일 때 tau가 비정상적으로 작아지는 것을 막는 하한

SENSOR_LIST = ["chamber_pressure", "rf_power", "gas_flow", "chamber_temperature"]

# Processing 목표값. chamber_pressure/chamber_temperature는 실제 PostgreSQL
# equipment_configuration(ETCH-01: chamber_pressure_target="45 mTorr",
# process_temp_c="60")에서 가져온 값이고, rf_power/gas_flow는 DB에 해당 Key가
# 전혀 없음을 실측 확인했으므로 "설계 가정"으로 명시한다(ADR-011 §7).
PROCESS_TARGETS = {
    "chamber_pressure": 45.0,      # DB: equipment_configuration.chamber_pressure_target
    "chamber_temperature": 60.0,   # DB: equipment_configuration.process_temp_c
    "rf_power": 800.0,             # 설계 가정 — DB 근거 없음
    "gas_flow": 150.0,             # 설계 가정 — DB 근거 없음
}

# cold_start: 해당 Equipment의 맨 첫 Lot에서만 쓰는 1회성 초기값.
# transfer_baseline: Lot과 Lot 사이(Shutdown이 relax해 가는 방향, 다음
#   Stabilization이 그 지점에서 이어받는 값)의 "대기 상태" 설계 가정.
# shutdown_tau_min: Shutdown은 "목표 수렴"을 강제하지 않는 구간이라
#   tolerance 역산이 아니라 고정값으로 둔다(명시적 설계 선택, 센서별로 다름).
SENSOR_PARAMS = {
    "chamber_pressure": dict(
        unit="mTorr", cold_start=760_000.0, transfer_baseline=500.0,
        shutdown_tau_min=SHUTDOWN_MINUTES / 3.0, noise_sigma=0.6, phi=0.7, clamp_min=0.0,
    ),
    "rf_power": dict(
        unit="W", cold_start=0.0, transfer_baseline=0.0,
        shutdown_tau_min=SHUTDOWN_MINUTES / 3.0, noise_sigma=5.0, phi=0.6, clamp_min=0.0,
    ),
    "gas_flow": dict(
        unit="sccm", cold_start=20.0, transfer_baseline=20.0,
        shutdown_tau_min=SHUTDOWN_MINUTES / 3.0, noise_sigma=2.0, phi=0.6, clamp_min=0.0,
    ),
    "chamber_temperature": dict(
        unit="C", cold_start=22.0, transfer_baseline=40.0,
        # 열용량(Thermal Mass) 때문에 Shutdown 10분 안에 상온까지 못 돌아간다는
        # 설계 의도를 반영 — 일부러 더 느린(=state 전체 길이와 같은) tau.
        shutdown_tau_min=float(SHUTDOWN_MINUTES), noise_sigma=0.4, phi=0.8, clamp_min=-273.0,
    ),
}

DRIFT_SENSOR = "chamber_pressure"
DRIFT_MAX_DEVIATION = 15.0  # mTorr — 설계 가정(검증된 공정 사양 아님)


# --------------------------------------------------------------------------
# 결정적 해시 / 독립 잡음(epsilon)
# --------------------------------------------------------------------------

def stable_hash(value) -> int:
    """ADR-010과 동일한 SHA-256 기반 결정적 해시. Python 기본 hash() 사용 안 함."""
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
    return int(digest, 16)


def _uniform01(key: str) -> float:
    h = stable_hash(key)
    # 하위 53비트만 써서 double precision에 맞는 [0,1) 균등분포로 변환.
    return (h % (1 << 53)) / float(1 << 53)


def independent_epsilon(equipment_code: str, sensor_name: str, t: datetime, sigma: float) -> float:
    """(equipment, sensor, 절대 timestamp)의 순수 함수인 독립 정규분포 잡음.

    Box-Muller 변환에 쓰는 두 개의 독립 균등분포를 서로 다른 salt("u1"/"u2")로
    분리해서 얻는다 — 생성 순서/배치 크기/부분 재생성과 전혀 무관하다.
    """
    key_base = f"{equipment_code}:{sensor_name}:{t.isoformat()}"
    u1 = _uniform01(key_base + ":u1")
    u2 = _uniform01(key_base + ":u2")
    u1 = min(max(u1, 1e-12), 1.0 - 1e-12)
    z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    return z * sigma


def required_K(phi: float, tail_fraction: float = 0.01) -> int:
    """AR(1)의 MA(∞) 표현을 몇 항에서 절단해야 꼬리가 tail_fraction 이하가 되는지."""
    if phi <= 0:
        return 1
    k = math.log(tail_fraction) / math.log(phi)
    return max(1, math.ceil(k))


class NoiseEvaluator:
    """메모이즈 기반 Noise 평가기.

    메모 캐시는 "정확성"에는 전혀 영향을 주지 않는다(캐시가 없어도 noise_at(t)는
    항상 같은 값을 낸다) — 오직 같은 (sensor, t)에 대해 반복 SHA-256 호출을
    피하는 속도 최적화일 뿐이다. 따라서 평가기를 매 Lot마다 새로 만들든(메모 빈 채로
    시작), 전체 구간에서 하나만 재사용하든, 특정 timepoint의 결과는 항상 동일하다
    — 이게 "부분 Lot 재생성/순서 변경/배치 크기 변경에도 동일 결과"를 보장하는
    핵심 장치다.
    """

    def __init__(self, equipment_code: str, sensor_name: str, phi: float, sigma: float, k: int):
        self.equipment_code = equipment_code
        self.sensor_name = sensor_name
        self.phi = phi
        self.sigma = sigma
        self.k = k
        self._memo: Dict[datetime, float] = {}
        self.hash_calls = 0  # Benchmark용 — 실제 independent_epsilon 호출 횟수 집계

    def _eps_at(self, t: datetime) -> float:
        cached = self._memo.get(t)
        if cached is not None:
            return cached
        val = independent_epsilon(self.equipment_code, self.sensor_name, t, self.sigma)
        self.hash_calls += 1
        self._memo[t] = val
        return val

    def noise_at(self, t: datetime) -> float:
        total = 0.0
        weight = 1.0
        for i in range(self.k):
            tk = t - timedelta(seconds=EVENT_INTERVAL_SECONDS * i)
            total += weight * self._eps_at(tk)
            weight *= self.phi
        return total


def noise_naive_no_memo(equipment_code: str, sensor_name: str, t: datetime, phi: float, sigma: float, k: int) -> float:
    """참조용(Reference) 구현 — 캐시 없이 매번 K개 항을 전부 새로 계산.
    NoiseEvaluator와 같은 값을 내는지 교차검증하고, Benchmark 비교의 기준선으로 쓴다."""
    total = 0.0
    weight = 1.0
    for i in range(k):
        tk = t - timedelta(seconds=EVENT_INTERVAL_SECONDS * i)
        total += weight * independent_epsilon(equipment_code, sensor_name, tk, sigma)
        weight *= phi
    return total


# --------------------------------------------------------------------------
# Baseline — 지수 접근 모델 (목표값-상대 허용오차로 tau 역산)
# --------------------------------------------------------------------------

def derive_tau_minutes(v_enter: float, v_target: float, state_length_minutes: float,
                        tol_fraction: float = SETTLE_TOLERANCE_FRACTION, min_n: float = MIN_SETTLE_N) -> float:
    """상태 종료 시점에 |value - target| <= tol_fraction * |target| 을 만족하도록 tau를 역산.

    주의(보완 사항 1): 이것은 "스윙의 몇 %가 남는가"가 아니라 "목표값 대비 몇 %
    이내로 수렴하는가"를 직접 강제하는 기준이다. tau=L/3 같은 고정 분수는 쓰지
    않는다 — swing/target 비율에 따라 tau가 달라져야 하기 때문이다.
    """
    swing = abs(v_enter - v_target)
    tol_abs = tol_fraction * abs(v_target) if v_target != 0 else tol_fraction * max(swing, 1e-9)
    if swing <= tol_abs:
        n = min_n
    else:
        n = max(math.log(swing / tol_abs), min_n)
    return state_length_minutes / n


def exp_approach(t_rel_seconds: float, v_enter: float, v_target: float, tau_minutes: float) -> float:
    tau_seconds = tau_minutes * 60.0
    if tau_seconds <= 1e-9:
        return v_target
    return v_target + (v_enter - v_target) * math.exp(-t_rel_seconds / tau_seconds)


@dataclass
class LotBoundaryState:
    """Lot 하나, 센서 하나에 대한 '싼 값'(O(lot 수), timepoint 단위 아님) 선행 계산 결과."""
    stab_v_enter: float
    stab_tau_min: float
    shutdown_v_enter: float  # Processing/Shutdown 경계에서의 값 (~= target, Stabilization 수식의 연속)
    shutdown_tau_min: float
    shutdown_v_exit: float   # 이 Lot의 Shutdown 종료값 — 다음 Lot의 stab_v_enter가 됨


def compute_boundary_states(n_lots: int, sensor_key: str) -> List[LotBoundaryState]:
    """Equipment의 Lot 순서 전체에 대해 경계 상태를 한 번에(싸게) 선형으로 계산.

    설계 포인트(보완 사항 3): 이 함수는 항상 "처음부터 끝까지 전부" 다시 계산한다
    — 일부 Lot만 재생성하려 해도 먼저 이 함수를 (다시, 매번 싸게) 호출해서
    boundary_states 전체를 구하고, 그다음에야 원하는 Lot 인덱스의 이벤트를
    생성한다. 이렇게 분리하면 "비싼 timepoint 단위 생성"은 Lot별로 완전히
    독립적(순서/배치 무관)이면서도, Lot 간 상태 전달(연속성)은 그대로 보존된다.
    """
    params = SENSOR_PARAMS[sensor_key]
    target = PROCESS_TARGETS[sensor_key]
    cold_start = params["cold_start"]
    transfer = params["transfer_baseline"]
    shutdown_tau = params["shutdown_tau_min"]

    t_shutdown_start_rel = (STAB_MINUTES + PROC_MINUTES) * 60.0  # Processing 끝 = Shutdown 시작 (초)
    t_shutdown_end_rel = SHUTDOWN_MINUTES * 60.0

    states: List[LotBoundaryState] = []
    prev_exit = cold_start
    for i in range(n_lots):
        v_enter = cold_start if i == 0 else prev_exit
        stab_tau = derive_tau_minutes(v_enter, target, STAB_MINUTES)
        # Processing은 Stabilization 수식을 그대로 연장한 것 — Shutdown 시작 시점 값도 같은 수식으로.
        v_at_shutdown_start = exp_approach(t_shutdown_start_rel, v_enter, target, stab_tau)
        v_exit = exp_approach(t_shutdown_end_rel, v_at_shutdown_start, transfer, shutdown_tau)
        states.append(LotBoundaryState(
            stab_v_enter=v_enter, stab_tau_min=stab_tau,
            shutdown_v_enter=v_at_shutdown_start, shutdown_tau_min=shutdown_tau,
            shutdown_v_exit=v_exit,
        ))
        prev_exit = v_exit
    return states


def lot_baseline_value(t_rel_seconds: float, state: LotBoundaryState, sensor_key: str) -> Tuple[float, str]:
    """Lot 시작 기준 상대 초(t_rel_seconds)에서의 Baseline 값과 process_state 이름."""
    target = PROCESS_TARGETS[sensor_key]
    transfer = SENSOR_PARAMS[sensor_key]["transfer_baseline"]
    stab_end = STAB_MINUTES * 60.0
    proc_end = (STAB_MINUTES + PROC_MINUTES) * 60.0
    if t_rel_seconds < stab_end:
        return exp_approach(t_rel_seconds, state.stab_v_enter, target, state.stab_tau_min), "stabilization"
    if t_rel_seconds < proc_end:
        # Processing: Stabilization 수식을 그대로 연장(리셋하지 않음) -> 경계에서 자동 연속.
        return exp_approach(t_rel_seconds, state.stab_v_enter, target, state.stab_tau_min), "processing"
    t_rel_shutdown = t_rel_seconds - proc_end
    return exp_approach(t_rel_shutdown, state.shutdown_v_enter, transfer, state.shutdown_tau_min), "shutdown"


# --------------------------------------------------------------------------
# Drift (Equipment 시간축 Ramp -> Hold -> Recovery)
# --------------------------------------------------------------------------

@dataclass
class DriftScenario:
    scenario_id: str
    generator_version: str
    seed: str
    equipment_code: str
    sensor_name: str
    anomaly_type: str
    start_time: datetime
    ramp_end_time: datetime
    hold_end_time: datetime
    recovery_end_time: datetime
    max_deviation: float
    max_deviation_unit: str

    def value_at(self, t: datetime) -> float:
        if t < self.start_time or t >= self.recovery_end_time:
            return 0.0
        if t < self.ramp_end_time:
            frac = (t - self.start_time).total_seconds() / (self.ramp_end_time - self.start_time).total_seconds()
            return self.max_deviation * frac
        if t < self.hold_end_time:
            return self.max_deviation
        frac = (self.recovery_end_time - t).total_seconds() / (self.recovery_end_time - self.hold_end_time).total_seconds()
        return self.max_deviation * frac


def build_drift_scenario(lots: List["LotRecord"], seed: str = "prototype-seed-1") -> DriftScenario:
    """Lot[3] 시작 후 30분 지점부터 8시간(Ramp 3.2h/Hold 3.2h/Recovery 1.6h = 40/40/20)짜리
    gradual_drift. 모든 경계가 10초 그리드의 정확한 배수가 되도록 일부러 골랐다
    (expected vs observed 비교가 라운딩 오차 없이 정확히 맞는지 보기 위함)."""
    base = lots[3].start_time + timedelta(minutes=30)
    ramp_end = base + timedelta(hours=3.2)
    hold_end = ramp_end + timedelta(hours=3.2)
    recovery_end = hold_end + timedelta(hours=1.6)
    return DriftScenario(
        scenario_id="etch01_proto_0001", generator_version=GENERATOR_VERSION, seed=seed,
        equipment_code=EQUIPMENT_CODE, sensor_name=DRIFT_SENSOR, anomaly_type="gradual_drift",
        start_time=base, ramp_end_time=ramp_end, hold_end_time=hold_end, recovery_end_time=recovery_end,
        max_deviation=DRIFT_MAX_DEVIATION, max_deviation_unit=SENSOR_PARAMS[DRIFT_SENSOR]["unit"],
    )


# --------------------------------------------------------------------------
# PostgreSQL 읽기 전용 조회
# --------------------------------------------------------------------------

@dataclass
class LotRecord:
    lot_id: int
    lot_code: str
    start_time: datetime
    end_time: datetime


def load_env() -> Dict[str, str]:
    env = {}
    for line in (REPO_ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def fetch_etch01_lots(n_lots: int = N_LOTS) -> List[LotRecord]:
    env = load_env()
    conn = psycopg2.connect(
        host="localhost", port=int(env.get("POSTGRES_HOST_PORT", 15432)),
        user=env["POSTGRES_USER"], password=env["POSTGRES_PASSWORD"], dbname=env["POSTGRES_DB"],
    )
    try:
        conn.set_session(readonly=True)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT l.lot_id, l.lot_code, l.start_time, l.end_time
            FROM lot l JOIN equipment e ON e.equipment_id = l.equipment_id
            WHERE e.equipment_code = %s
            ORDER BY l.start_time
            LIMIT %s
            """,
            (EQUIPMENT_CODE, n_lots),
        )
        rows = cur.fetchall()
    finally:
        conn.close()
    return [LotRecord(lot_id=r[0], lot_code=r[1], start_time=r[2], end_time=r[3]) for r in rows]


# --------------------------------------------------------------------------
# 이벤트 생성 (Lot 단위 — 독립적으로 호출 가능)
# --------------------------------------------------------------------------

@dataclass
class SensorEventRow:
    event_time: datetime
    equipment_code: str
    lot_id: int
    lot_code: str
    sensor_name: str
    process_state: str
    value: float


def generate_lot_events(
    lot: LotRecord,
    lot_index: int,
    boundary_states_by_sensor: Dict[str, List[LotBoundaryState]],
    drift: Optional[DriftScenario] = None,
    noise_evaluators: Optional[Dict[str, NoiseEvaluator]] = None,
) -> List[SensorEventRow]:
    """한 Lot, 4개 센서에 대한 720*4=2,880개 이벤트 생성.

    이 함수는 다른 Lot을 전혀 참조하지 않는다 — boundary_states_by_sensor[sensor][lot_index]
    하나만 필요하므로, 어떤 순서로 호출하든/몇 개씩 묶어 호출하든 결과가 같다.
    noise_evaluators를 넘기지 않으면(기본값) 이 호출 안에서 새로 만든다 — "부분 Lot만
    독립적으로 재생성"하는 경로를 그대로 검증할 수 있게.
    """
    rows: List[SensorEventRow] = []
    own_evaluators = noise_evaluators is None
    if own_evaluators:
        noise_evaluators = {}
        for sensor in SENSOR_LIST:
            p = SENSOR_PARAMS[sensor]
            noise_evaluators[sensor] = NoiseEvaluator(EQUIPMENT_CODE, sensor, p["phi"], p["noise_sigma"], required_K(p["phi"]))

    for sensor in SENSOR_LIST:
        state = boundary_states_by_sensor[sensor][lot_index]
        evaluator = noise_evaluators[sensor]
        clamp_min = SENSOR_PARAMS[sensor]["clamp_min"]
        for idx in range(TIMEPOINTS_PER_LOT):
            t_rel = idx * EVENT_INTERVAL_SECONDS
            t_abs = lot.start_time + timedelta(seconds=t_rel)
            baseline, state_label = lot_baseline_value(t_rel, state, sensor)
            drift_val = drift.value_at(t_abs) if (drift and drift.sensor_name == sensor) else 0.0
            noise_val = evaluator.noise_at(t_abs)
            value = max(baseline + drift_val + noise_val, clamp_min)
            rows.append(SensorEventRow(t_abs, EQUIPMENT_CODE, lot.lot_id, lot.lot_code, sensor, state_label, value))
    return rows


def generate_all(lots: List[LotRecord], drift: Optional[DriftScenario]) -> Tuple[List[SensorEventRow], float, float]:
    boundary_states = {sensor: compute_boundary_states(len(lots), sensor) for sensor in SENSOR_LIST}
    # 센서별로 하나의 NoiseEvaluator를 전체 10 Lot에 걸쳐 재사용 — Lot 경계를 넘는 메모 재사용(속도),
    # 정확성 자체는 메모 유무와 무관(아래 테스트에서 확인).
    evaluators = {
        sensor: NoiseEvaluator(EQUIPMENT_CODE, sensor, SENSOR_PARAMS[sensor]["phi"],
                                SENSOR_PARAMS[sensor]["noise_sigma"], required_K(SENSOR_PARAMS[sensor]["phi"]))
        for sensor in SENSOR_LIST
    }
    t0 = time.perf_counter()
    all_rows: List[SensorEventRow] = []
    for i, lot in enumerate(lots):
        all_rows.extend(generate_lot_events(lot, i, boundary_states, drift, evaluators))
    elapsed = time.perf_counter() - t0
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
    return all_rows, elapsed, peak_rss_mb


# --------------------------------------------------------------------------
# 출력
# --------------------------------------------------------------------------

def write_events_csv(rows: List[SensorEventRow], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["event_time", "equipment_code", "lot_id", "lot_code", "sensor_name", "process_state", "value"])
        for r in rows:
            writer.writerow([r.event_time.isoformat(), r.equipment_code, r.lot_id, r.lot_code,
                              r.sensor_name, r.process_state, f"{r.value:.6f}"])


def write_ground_truth(drift: DriftScenario, rows: List[SensorEventRow], path_scenario: Path, path_eval: Path) -> dict:
    path_scenario.parent.mkdir(parents=True, exist_ok=True)
    scenario_dict = {
        "scenario_id": drift.scenario_id, "generator_version": drift.generator_version, "seed": drift.seed,
        "equipment_code": drift.equipment_code, "sensor_name": drift.sensor_name, "anomaly_type": drift.anomaly_type,
        "start_time": drift.start_time.isoformat(), "ramp_end_time": drift.ramp_end_time.isoformat(),
        "hold_end_time": drift.hold_end_time.isoformat(), "recovery_end_time": drift.recovery_end_time.isoformat(),
        "max_deviation": drift.max_deviation, "max_deviation_unit": drift.max_deviation_unit,
        "ramp_fraction": 0.4, "hold_fraction": 0.4, "recovery_fraction": 0.2,
    }
    with path_scenario.open("w") as f:
        f.write(json.dumps(scenario_dict) + "\n")

    def count_in(lo: datetime, hi: datetime) -> int:
        return sum(1 for r in rows if r.sensor_name == drift.sensor_name and lo <= r.event_time < hi)

    expected_ramp = round((drift.ramp_end_time - drift.start_time).total_seconds() / EVENT_INTERVAL_SECONDS)
    expected_hold = round((drift.hold_end_time - drift.ramp_end_time).total_seconds() / EVENT_INTERVAL_SECONDS)
    expected_recovery = round((drift.recovery_end_time - drift.hold_end_time).total_seconds() / EVENT_INTERVAL_SECONDS)

    observed_ramp = count_in(drift.start_time, drift.ramp_end_time)
    observed_hold = count_in(drift.ramp_end_time, drift.hold_end_time)
    observed_recovery = count_in(drift.hold_end_time, drift.recovery_end_time)

    eval_dict = {
        "scenario_id": drift.scenario_id,
        "expected_samples": {"ramp": expected_ramp, "hold": expected_hold, "recovery": expected_recovery,
                              "total": expected_ramp + expected_hold + expected_recovery},
        "observed_samples": {"ramp": observed_ramp, "hold": observed_hold, "recovery": observed_recovery,
                              "total": observed_ramp + observed_hold + observed_recovery},
    }
    with path_eval.open("w") as f:
        f.write(json.dumps(eval_dict, indent=2) + "\n")
    return eval_dict


def main() -> None:
    print(f"Etcher Sensor Generator Prototype — {EQUIPMENT_CODE}, {N_LOTS} Lots")
    lots = fetch_etch01_lots(N_LOTS)
    print(f"  PostgreSQL 조회 완료: {len(lots)}개 Lot (읽기 전용)")
    for lot in lots:
        print(f"    {lot.lot_code}: {lot.start_time} ~ {lot.end_time}")

    drift = build_drift_scenario(lots)
    print(f"  Drift Scenario: {drift.scenario_id} ({drift.sensor_name}, "
          f"{drift.start_time} ~ {drift.recovery_end_time})")

    rows, elapsed, peak_rss_mb = generate_all(lots, drift)
    print(f"  생성 완료: {len(rows):,}개 이벤트, {elapsed:.3f}s, Peak RSS {peak_rss_mb:.1f} MB")

    out_csv = DATA_SAMPLE_DIR / "sensor_events_etch01_prototype.csv"
    write_events_csv(rows, out_csv)
    print(f"  이벤트 CSV 기록: {out_csv}")

    eval_dict = write_ground_truth(
        drift, rows,
        SCENARIO_DIR / "etch01_prototype_scenario.jsonl",
        SCENARIO_DIR / "etch01_prototype_evaluation.json",
    )
    print(f"  Ground Truth 기록 완료: {SCENARIO_DIR}")
    print(f"  Drift 예상/관측 샘플 수: {eval_dict}")


if __name__ == "__main__":
    main()
