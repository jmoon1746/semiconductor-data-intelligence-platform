"""Synthetic Equipment Sensor Generator (Phase 3, ADR-011 v3).

PostgreSQL의 실제 Equipment / EquipmentConfiguration / Lot Timeline(읽기 전용)을 기준으로,
장비가 Lot을 처리하는 동안(lot.start_time ~ end_time)의 센서 이벤트를 만든다. 이벤트는 Kafka
`sensor-events`(key=equipment_code)로 보내고, ClickHouse Kafka 엔진이 소비한다(ADR-013).

- 값 모델: 목표값으로의 지수 접근(tolerance 역산 τ, 프로토타입 v2와 같음) + AR(1) 잡음(목표값 대비 상대 크기).
- 결정성: 난수 시드는 (equipment, sensor, lot_code). 같은 Lot은 언제 몇 번 만들어도 같은 이벤트가 나온다.
- 이상 징후: streaming/scenarios/*.json(정답)만 더한다. Failure Pattern·Yield는 입력이 아니다(ADR-010).

실행:
    python3 streaming/sensor_generator.py --start 2025-01-01 --end 2025-02-01 \
        --scenarios streaming/scenarios/phase3_2025_01.json --sink kafka
    python3 streaming/sensor_generator.py ... --sink file --out /tmp/events.jsonl   # Kafka 없이
테스트(DB 불필요): python3 -B -m unittest discover -s streaming -p "test_sensor_generator.py" -v
"""
import argparse
import hashlib
import json
import math
import random
import re
import resource
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, TextIO, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_DIR = REPO_ROOT / "analysis" / "sensor_scenarios"
GENERATOR_VERSION = "sensor-gen-v3"

STAB_MINUTES = 10
PROC_MINUTES = 100
SHUTDOWN_MINUTES = 10
LOT_MINUTES = STAB_MINUTES + PROC_MINUTES + SHUTDOWN_MINUTES   # = lot.end_time - start_time (120분, 실측)
SETTLE_TOLERANCE_FRACTION = 0.05
MIN_SETTLE_N = 1.0
AMBIENT_C = 22.0

KEY_SEPARATOR = "\t"


# --------------------------------------------------------------------------
# Sensor 사양 (ADR-011 §결정 1)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class SensorSpec:
    name: str
    unit: str
    target: float
    idle: float                 # Lot 사이 대기 상태 값 — Stabilization 시작값, Shutdown 수렴값
    rel_noise: float            # 잡음 표준편차 = rel_noise × |target|
    phi: float                  # AR(1) 계수
    source: str                 # 'equipment_configuration.<key>' 또는 'design_assumption'
    clamp_min: float = 0.0


# Type 고유 센서 — 목표값은 설계 가정(실제 공정 사양 아님). (name, unit, target, idle, rel_noise, phi)
TYPE_SPECIFIC_SENSORS: Dict[str, List[Tuple[str, str, float, float, float, float]]] = {
    "Etcher":           [("rf_power", "W", 800.0, 0.0, 0.006, 0.6), ("gas_flow", "sccm", 150.0, 20.0, 0.013, 0.6)],
    "Deposition":       [("rf_power", "W", 1200.0, 0.0, 0.006, 0.6), ("gas_flow", "sccm", 300.0, 30.0, 0.010, 0.6)],
    "CMP":              [("spindle_torque", "N*m", 12.0, 0.0, 0.020, 0.5), ("slurry_flow", "mL/min", 200.0, 0.0, 0.015, 0.6)],
    "Furnace":          [("gas_flow", "sccm", 5000.0, 500.0, 0.008, 0.7)],
    "Ion Implanter":    [("beam_current", "mA", 5.0, 0.0, 0.015, 0.6)],
    "Photolithography": [("exposure_dose", "mJ/cm2", 30.0, 0.0, 0.004, 0.4)],
    "Wafer Handler":    [("robot_vibration", "g", 0.2, 0.05, 0.10, 0.3)],
}

_QUANTITY_RE = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([A-Za-z]+)?\s*$")


def parse_quantity(text: Optional[str]) -> Optional[Tuple[float, Optional[str]]]:
    """'45 mTorr' -> (45.0, 'mTorr'), '1e-6 Torr' -> (1e-06, 'Torr'), '60' -> (60.0, None), 'N/A' -> None."""
    if text is None:
        return None
    m = _QUANTITY_RE.match(text)
    if not m:
        return None
    return float(m.group(1)), m.group(2)


def build_sensor_specs(equipment_type: str, config: Dict[str, str]) -> List[SensorSpec]:
    """Equipment Type과 그 장비의 Configuration(실데이터)으로 센서 목록을 만든다."""
    specs: List[SensorSpec] = []
    pressure = parse_quantity(config.get("chamber_pressure_target"))
    if pressure is not None and pressure[0] > 0:
        value, unit = pressure
        # 진공 장비는 Lot 사이에 압력이 목표보다 높은 상태(펌프다운 전)에서 시작한다고 가정.
        specs.append(SensorSpec("chamber_pressure", unit or "", value, value * 3.0, 0.013, 0.7,
                                "equipment_configuration.chamber_pressure_target"))
    temperature = parse_quantity(config.get("process_temp_c"))
    if temperature is not None:
        value = temperature[0]
        specs.append(SensorSpec("chamber_temperature", "C", value, AMBIENT_C, 0.007, 0.8,
                                "equipment_configuration.process_temp_c", clamp_min=-273.0))
    for name, unit, target, idle, rel_noise, phi in TYPE_SPECIFIC_SENSORS.get(equipment_type, []):
        specs.append(SensorSpec(name, unit, target, idle, rel_noise, phi, "design_assumption"))
    return specs


# --------------------------------------------------------------------------
# Baseline (프로토타입 v2의 수렴 규칙 그대로)
# --------------------------------------------------------------------------

def derive_tau_minutes(v_enter: float, v_target: float, state_length_minutes: float,
                       tol_fraction: float = SETTLE_TOLERANCE_FRACTION, min_n: float = MIN_SETTLE_N) -> float:
    """상태 종료 시점에 |value - target| <= tol_fraction × |target| 이 되도록 τ를 역산한다."""
    swing = abs(v_enter - v_target)
    tol_abs = tol_fraction * abs(v_target) if v_target != 0 else tol_fraction * max(swing, 1e-12)
    n = min_n if swing <= tol_abs else max(math.log(swing / tol_abs), min_n)
    return state_length_minutes / n


def exp_approach(t_rel_seconds: float, v_enter: float, v_target: float, tau_minutes: float) -> float:
    tau_seconds = tau_minutes * 60.0
    if tau_seconds <= 1e-9:
        return v_target
    return v_target + (v_enter - v_target) * math.exp(-t_rel_seconds / tau_seconds)


def baseline_at(t_rel_seconds: float, spec: SensorSpec) -> Tuple[float, str]:
    """Lot 시작 기준 상대 초에서의 Baseline 값과 process_state."""
    stab_tau = derive_tau_minutes(spec.idle, spec.target, STAB_MINUTES)
    stab_end = STAB_MINUTES * 60.0
    proc_end = (STAB_MINUTES + PROC_MINUTES) * 60.0
    if t_rel_seconds < stab_end:
        return exp_approach(t_rel_seconds, spec.idle, spec.target, stab_tau), "stabilization"
    if t_rel_seconds < proc_end:
        return exp_approach(t_rel_seconds, spec.idle, spec.target, stab_tau), "processing"
    v_shutdown_start = exp_approach(proc_end, spec.idle, spec.target, stab_tau)
    shutdown_tau = SHUTDOWN_MINUTES / 3.0
    return exp_approach(t_rel_seconds - proc_end, v_shutdown_start, spec.idle, shutdown_tau), "shutdown"


# --------------------------------------------------------------------------
# 이상 징후 시나리오 (ADR-011 §결정 4)
# --------------------------------------------------------------------------

ANOMALY_TYPES = ("gradual_drift", "step_shift", "variance_increase")
_FORBIDDEN_SCENARIO_KEYS = {"failure_pattern", "failureType", "yield", "lot_yield", "wafer_yield"}


def parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    equipment_code: str
    sensor_name: str
    anomaly_type: str
    start_time: datetime
    ramp_hours: float
    hold_hours: float
    recovery_hours: float
    magnitude_rel: float

    @property
    def ramp_end(self) -> datetime:
        return self.start_time + timedelta(hours=self.ramp_hours)

    @property
    def hold_end(self) -> datetime:
        return self.ramp_end + timedelta(hours=self.hold_hours)

    @property
    def end_time(self) -> datetime:
        return self.hold_end + timedelta(hours=self.recovery_hours)

    def intensity(self, t: datetime) -> float:
        """0~1. Ramp 동안 선형 증가, Hold 동안 1, Recovery 동안 선형 감소."""
        if t < self.start_time or t >= self.end_time:
            return 0.0
        if t < self.ramp_end:
            span = (self.ramp_end - self.start_time).total_seconds()
            return (t - self.start_time).total_seconds() / span if span > 0 else 1.0
        if t < self.hold_end:
            return 1.0
        span = (self.end_time - self.hold_end).total_seconds()
        return (self.end_time - t).total_seconds() / span if span > 0 else 0.0


def load_scenarios(path: Optional[Path]) -> List[Scenario]:
    if path is None:
        return []
    data = json.loads(Path(path).read_text())
    scenarios = []
    for raw in data.get("scenarios", []):
        leaked = _FORBIDDEN_SCENARIO_KEYS & set(raw)
        if leaked:
            raise ValueError(f"scenario {raw.get('scenario_id')} uses outcome fields {sorted(leaked)} (ADR-010)")
        if raw["anomaly_type"] not in ANOMALY_TYPES:
            raise ValueError(f"unknown anomaly_type {raw['anomaly_type']!r}")
        scenarios.append(Scenario(
            scenario_id=raw["scenario_id"], equipment_code=raw["equipment_code"], sensor_name=raw["sensor_name"],
            anomaly_type=raw["anomaly_type"], start_time=parse_ts(raw["start_time"]),
            ramp_hours=float(raw["ramp_hours"]), hold_hours=float(raw["hold_hours"]),
            recovery_hours=float(raw["recovery_hours"]), magnitude_rel=float(raw["magnitude_rel"]),
        ))
    return scenarios


# --------------------------------------------------------------------------
# 이벤트 생성
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Equipment:
    equipment_id: int
    equipment_code: str
    equipment_type: str
    sensors: Tuple[SensorSpec, ...]


@dataclass(frozen=True)
class Lot:
    lot_id: int
    lot_code: str
    equipment_id: int
    start_time: datetime
    end_time: datetime


@dataclass(frozen=True)
class SensorEvent:
    event_id: int
    event_time: datetime
    equipment_id: int
    equipment_code: str
    lot_id: int
    sensor_name: str
    process_state: str
    value: float
    scenario_id: Optional[str] = None     # 정답 집계용, Kafka 메시지에는 넣지 않는다


def stable_u64(*parts) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def lot_events(lot: Lot, equipment: Equipment, interval_seconds: int,
               scenarios: Sequence[Scenario] = ()) -> List[SensorEvent]:
    """Lot 하나의 모든 센서 이벤트. 다른 Lot을 참조하지 않으므로 순서·배치와 무관하게 같은 결과를 낸다."""
    n_points = (LOT_MINUTES * 60) // interval_seconds
    events: List[SensorEvent] = []
    for spec in equipment.sensors:
        rng = random.Random(stable_u64("noise", equipment.equipment_code, spec.name, lot.lot_code))
        sigma = spec.rel_noise * abs(spec.target)
        relevant = [s for s in scenarios
                    if s.equipment_code == equipment.equipment_code and s.sensor_name == spec.name]
        ar = 0.0
        innovation_scale = math.sqrt(1.0 - spec.phi ** 2)
        for i in range(n_points):
            t = lot.start_time + timedelta(seconds=i * interval_seconds)
            base, state = baseline_at(i * interval_seconds, spec)
            eps = rng.gauss(0.0, 1.0)
            ar = spec.phi * ar + innovation_scale * eps          # 정상 분산 1인 AR(1)
            noise_mult, shift, scenario_id = 1.0, 0.0, None
            for s in relevant:
                k = s.intensity(t)
                if k <= 0:
                    continue
                scenario_id = s.scenario_id
                if s.anomaly_type == "variance_increase":
                    noise_mult *= 1.0 + (s.magnitude_rel - 1.0) * k
                else:
                    shift += s.magnitude_rel * spec.target * k
            value = max(base + shift + ar * sigma * noise_mult, spec.clamp_min)
            events.append(SensorEvent(
                event_id=stable_u64("event", equipment.equipment_code, spec.name, t.isoformat()),
                event_time=t, equipment_id=equipment.equipment_id, equipment_code=equipment.equipment_code,
                lot_id=lot.lot_id, sensor_name=spec.name, process_state=state, value=value,
                scenario_id=scenario_id,
            ))
    return events


def format_ts(t: datetime) -> str:
    """ClickHouse DateTime64(3)가 기본 입력 형식으로 읽는 'YYYY-MM-DD hh:mm:ss.mmm' (UTC)."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.") + f"{t.microsecond // 1000:03d}"


def to_message(event: SensorEvent, produced_at: datetime) -> str:
    """Kafka 콘솔 Producer 입력 한 줄: '<key>\\t<json>'."""
    payload = {
        "event_id": event.event_id,
        "event_time": format_ts(event.event_time),
        "equipment_id": event.equipment_id,
        "lot_id": event.lot_id,
        "sensor_name": event.sensor_name,
        "process_state": event.process_state,
        "value": round(event.value, 9),
        "produced_at": format_ts(produced_at),
    }
    return event.equipment_code + KEY_SEPARATOR + json.dumps(payload, separators=(",", ":")) + "\n"


# --------------------------------------------------------------------------
# Sink (ADR-011 D-2: Python Kafka 클라이언트 승인 전까지 콘솔 Producer 사용)
# --------------------------------------------------------------------------

class FileSink:
    def __init__(self, path: Path):
        self._f: TextIO = open(path, "w", encoding="utf-8")

    def write(self, line: str) -> None:
        self._f.write(line)

    def close(self) -> int:
        self._f.close()
        return 0


class SinkError(RuntimeError):
    """Sink가 더 이상 받지 못한다(예: Producer 프로세스 종료). 몇 건까지 넘겼는지 함께 보고한다."""


class KafkaConsoleSink:
    """kafka-console-producer.sh에 표준입력으로 흘려보낸다(acks=all, 재시도는 Producer 기본값).

    Producer는 Broker 컨테이너가 아니라 **별도의 임시 컨테이너**(같은 이미지, 같은 Docker 네트워크)에서
    실행한다. 2026-11-12 장애 실측에서 Broker 컨테이너 안(docker exec)에서 돌리면 Broker 재시작 때
    Producer도 함께 종료돼 미전송분 68,054건이 원천에서 유실된 것을 확인했기 때문이다.
    """

    def __init__(self, topic: str = "sensor-events", image: str = "apache/kafka:3.8.0",
                 network: str = "data-intelligence-platform"):
        cmd = [
            "docker", "run", "--rm", "-i", "--network", network, image,
            "/opt/kafka/bin/kafka-console-producer.sh",
            "--bootstrap-server", "kafka:9092", "--topic", topic,
            "--property", "parse.key=true", "--property", f"key.separator={KEY_SEPARATOR}",
            "--producer-property", "acks=all",
            "--producer-property", "linger.ms=20",
            "--producer-property", "batch.size=262144",
            "--producer-property", "compression.type=lz4",
        ]
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, text=True, bufsize=1 << 20)

    def write(self, line: str) -> None:
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.write(line)
        except BrokenPipeError as exc:
            raise SinkError("kafka console producer exited") from exc

    def close(self) -> int:
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.close()
        except BrokenPipeError:
            pass
        return self._proc.wait()


# --------------------------------------------------------------------------
# PostgreSQL (읽기 전용)
# --------------------------------------------------------------------------

def load_env() -> Dict[str, str]:
    env = {}
    for line in (REPO_ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def fetch_metadata(start: datetime, end: datetime) -> Tuple[Dict[int, Equipment], List[Lot]]:
    import psycopg2
    env = load_env()
    conn = psycopg2.connect(host="localhost", port=int(env.get("POSTGRES_HOST_PORT", 15432)),
                            dbname=env["POSTGRES_DB"], user=env["POSTGRES_USER"], password=env["POSTGRES_PASSWORD"])
    try:
        conn.set_session(readonly=True)
        cur = conn.cursor()
        cur.execute("SELECT equipment_id, equipment_code, equipment_type FROM equipment ORDER BY equipment_id")
        equipment_rows = cur.fetchall()
        # 생성 창 시작 시점에 유효한 Configuration (effective_to IS NULL 또는 이후)
        cur.execute(
            """SELECT equipment_id, config_key, config_value FROM equipment_configuration
               WHERE effective_from <= %s AND (effective_to IS NULL OR effective_to > %s)""", (start, start))
        configs: Dict[int, Dict[str, str]] = {}
        for eid, key, value in cur.fetchall():
            configs.setdefault(eid, {})[key] = value
        cur.execute(
            """SELECT lot_id, lot_code, equipment_id, start_time, end_time FROM lot
               WHERE start_time >= %s AND start_time < %s ORDER BY equipment_id, start_time""", (start, end))
        lots = [Lot(r[0], r[1], r[2], r[3].astimezone(timezone.utc), r[4].astimezone(timezone.utc))
                for r in cur.fetchall()]
    finally:
        conn.close()
    equipment = {
        eid: Equipment(eid, code, etype, tuple(build_sensor_specs(etype, configs.get(eid, {}))))
        for eid, code, etype in equipment_rows
    }
    return equipment, lots


# --------------------------------------------------------------------------
# 실행
# --------------------------------------------------------------------------

@dataclass
class RunStats:
    events: int = 0
    lots: int = 0
    scenario_events: Dict[str, int] = field(default_factory=dict)
    scenario_lots: Dict[str, List[str]] = field(default_factory=dict)


def generate(equipment: Dict[int, Equipment], lots: Iterable[Lot], interval_seconds: int,
             scenarios: Sequence[Scenario], sink, rate: Optional[float] = None) -> RunStats:
    stats = RunStats()
    started = time.monotonic()
    for lot in lots:
        eq = equipment[lot.equipment_id]
        stats.lots += 1
        for ev in lot_events(lot, eq, interval_seconds, scenarios):
            try:
                sink.write(to_message(ev, datetime.now(timezone.utc)))
            except SinkError as exc:
                exc.events_written = stats.events
                raise
            stats.events += 1
            if ev.scenario_id:
                stats.scenario_events[ev.scenario_id] = stats.scenario_events.get(ev.scenario_id, 0) + 1
                lots_hit = stats.scenario_lots.setdefault(ev.scenario_id, [])
                if not lots_hit or lots_hit[-1] != lot.lot_code:
                    lots_hit.append(lot.lot_code)
            if rate:
                behind = stats.events / rate - (time.monotonic() - started)
                if behind > 0:
                    time.sleep(behind)
    return stats


def write_ground_truth(scenario_file: Path, scenarios: Sequence[Scenario], stats: RunStats,
                       start: datetime, end: datetime, interval_seconds: int) -> Path:
    data = json.loads(Path(scenario_file).read_text())
    out = {
        "scenario_set": data.get("scenario_set"),
        "generator_version": GENERATOR_VERSION,
        "window": {"start": start.isoformat(), "end": end.isoformat(), "interval_seconds": interval_seconds},
        "scenarios": [
            {
                "scenario_id": s.scenario_id, "equipment_code": s.equipment_code, "sensor_name": s.sensor_name,
                "anomaly_type": s.anomaly_type, "start_time": s.start_time.isoformat(),
                "ramp_end": s.ramp_end.isoformat(), "hold_end": s.hold_end.isoformat(),
                "end_time": s.end_time.isoformat(), "magnitude_rel": s.magnitude_rel,
                "affected_events": stats.scenario_events.get(s.scenario_id, 0),
                "affected_lots": stats.scenario_lots.get(s.scenario_id, []),
            }
            for s in scenarios
        ],
    }
    GROUND_TRUTH_DIR.mkdir(parents=True, exist_ok=True)
    path = GROUND_TRUTH_DIR / f"{data.get('scenario_set')}_ground_truth.json"
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--start", required=True, help="UTC 날짜, 예: 2025-01-01")
    p.add_argument("--end", required=True, help="UTC 날짜(미포함), 예: 2025-02-01")
    p.add_argument("--interval", type=int, default=60, help="이벤트 간격(초), 7200의 약수")
    p.add_argument("--scenarios", type=Path, default=None)
    p.add_argument("--sink", choices=("kafka", "file"), default="kafka")
    p.add_argument("--out", type=Path, default=None, help="--sink file 출력 경로")
    p.add_argument("--rate", type=float, default=None, help="초당 이벤트 상한(실시간 흉내). 생략하면 최대 속도")
    args = p.parse_args(argv)
    if (LOT_MINUTES * 60) % args.interval:
        p.error("--interval must divide 7200")

    start, end = parse_ts(args.start + "T00:00:00Z"), parse_ts(args.end + "T00:00:00Z")
    scenarios = load_scenarios(args.scenarios)
    equipment, lots = fetch_metadata(start, end)
    for s in scenarios:
        eq = next((e for e in equipment.values() if e.equipment_code == s.equipment_code), None)
        if eq is None or s.sensor_name not in {sp.name for sp in eq.sensors}:
            p.error(f"scenario {s.scenario_id}: {s.equipment_code}/{s.sensor_name} does not exist")

    sink = KafkaConsoleSink() if args.sink == "kafka" else FileSink(args.out or Path("sensor_events.jsonl"))
    t0 = time.perf_counter()
    stats, sink_failed = RunStats(), False
    try:
        stats = generate(equipment, lots, args.interval, scenarios, sink, args.rate)
    except SinkError as exc:
        # 어디까지 넘겼는지 알려야 같은 창을 다시 보낼지(중복 감수) 판단할 수 있다 — ADR-013.
        sink_failed = True
        print(json.dumps({"sink_error": str(exc), "events_written_before_failure": exc.events_written}),
              file=sys.stderr)
    rc = sink.close()
    seconds = time.perf_counter() - t0
    summary = {
        "generator_version": GENERATOR_VERSION, "window": [args.start, args.end], "interval_seconds": args.interval,
        "equipment": len(equipment), "lots": stats.lots, "events": stats.events,
        "seconds": round(seconds, 2), "events_per_sec": round(stats.events / seconds) if seconds else None,
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024), 1),
        "sink": args.sink, "sink_exit_code": rc, "sink_failed": sink_failed,
        "scenario_events": stats.scenario_events,
    }
    if args.scenarios and not sink_failed:
        summary["ground_truth"] = str(write_ground_truth(args.scenarios, scenarios, stats, start, end, args.interval))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if rc == 0 and not sink_failed else 1


if __name__ == "__main__":
    sys.exit(main())
