"""Synthetic Wafer Sample Generator — data/sample/wafer_sample.json 생성.

WM-811K 실제 데이터를 전혀 읽지 않는다 — data/raw/ 없이도 실행 가능하다.
목적은 두 가지:
  1. License 리스크 제거: 실제 WM-811K Wafer를 Repository에 노출하지 않음.
  2. 재현성: 이 Repository를 Clone한 누구나(원본 데이터셋을 받지 않은 사람도)
     즉시 실행해서 동일한 샘플을 재생성할 수 있음(고정 Seed).

Grid 크기/Die 개수 범위 등 "그럴듯한" 값의 기준은 실측 통계
(docs/domain-model.md, analysis/dataset_summary.csv)를 참고하되,
실제 Wafer 값을 복사하지 않고 절차적으로 새로 생성한다.

실행:
    python3 ingestion/generate_synthetic_sample.py
"""
import json
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = REPO_ROOT / "data" / "sample"
SEED = 42
N_SAMPLES = 10

# 실측 통계(analysis/dataset_summary.csv) 기준 "그럴듯한" 값의 범위 — 실제 값 복사 아님.
GRID_SIZE_RANGE = (20, 55)
DIE_COUNT_RANGE = (300, 2500)


def make_circular_mask(rows: int, cols: int) -> np.ndarray:
    """실제 Wafer가 원형이라는 특성을 반영한 타원형 마스크. True = Die 존재."""
    cy, cx = rows / 2, cols / 2
    ry, rx = rows / 2 * 0.95, cols / 2 * 0.95
    yy, xx = np.ogrid[:rows, :cols]
    return ((yy - cy) ** 2 / ry ** 2 + (xx - cx) ** 2 / rx ** 2) <= 1.0


def generate_wafer(rng: np.random.Generator, pattern: str, rows: int, cols: int) -> np.ndarray:
    """0=Die 없음, 1=Pass, 2=Fail (실측 확인된 원본 인코딩과 동일한 규약)."""
    mask = make_circular_mask(rows, cols)
    grid = np.zeros((rows, cols), dtype=np.uint8)
    grid[mask] = 1  # 기본은 전부 Pass

    die_idx = np.argwhere(mask)
    if pattern == "none":
        pass  # Fail 없음
    elif pattern == "Random":
        fail_n = max(1, int(len(die_idx) * 0.03))
        pick = rng.choice(len(die_idx), size=fail_n, replace=False)
        for i in pick:
            r, c = die_idx[i]
            grid[r, c] = 2
    elif pattern == "Center":
        cy, cx = rows / 2, cols / 2
        for r, c in die_idx:
            if (r - cy) ** 2 + (c - cx) ** 2 <= (min(rows, cols) * 0.15) ** 2:
                grid[r, c] = 2
    elif pattern == "Edge-Ring":
        cy, cx = rows / 2, cols / 2
        ry, rx = rows / 2 * 0.95, cols / 2 * 0.95
        for r, c in die_idx:
            d = (r - cy) ** 2 / ry ** 2 + (c - cx) ** 2 / rx ** 2
            if d >= 0.75:
                grid[r, c] = 2
    elif pattern == "Scratch":
        length = min(rows, cols) - 4
        r0, c0 = rng.integers(2, rows - 2), rng.integers(2, cols - 2)
        for k in range(length):
            r, c = r0 + k // 2, c0 + k
            if 0 <= r < rows and 0 <= c < cols and mask[r, c]:
                grid[r, c] = 2
    else:
        raise ValueError(f"unknown pattern: {pattern}")

    return grid


def main():
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)

    patterns = ["none", "none", "none", "Random", "Random", "Center", "Center", "Edge-Ring", "Scratch", "none"]
    records = []
    for i, pattern in enumerate(patterns, start=1):
        rows = int(rng.integers(*GRID_SIZE_RANGE))
        cols = int(rng.integers(*GRID_SIZE_RANGE))
        grid = generate_wafer(rng, pattern, rows, cols)
        die_count = int((grid > 0).sum())
        records.append({
            "lot_code": f"SYN-LOT-{i:04d}",
            "wafer_index": int(rng.integers(1, 26)),
            "die_count": die_count,
            "failure_pattern": pattern,
            "die_grid_shape": [rows, cols],
            "die_grid": grid.tolist(),
        })

    payload = {
        "_synthetic": True,
        "_comment": (
            "이 파일은 WM-811K 실제 데이터가 아니라 절차적으로 생성한 Synthetic Sample입니다. "
            "License 리스크 최소화 및 재현성(원본 다운로드 없이 재생성 가능)을 위해 실제 데이터 대신 사용합니다."
        ),
        "_generator": "ingestion/generate_synthetic_sample.py",
        "_seed": SEED,
        "_encoding": "die_grid: 0=Die 없음, 1=Pass, 2=Fail (WM-811K 실측 인코딩과 동일한 규약을 따름 — docs/domain-model.md 참고)",
        "wafers": records,
    }

    out_path = SAMPLE_DIR / "wafer_sample.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"{out_path} 생성 완료 — {len(records)}건 (Synthetic, Seed={SEED})")


if __name__ == "__main__":
    main()
