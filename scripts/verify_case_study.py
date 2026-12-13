#!/usr/bin/env python3
"""Verify 24-48 hour forecast rainfall against CHIRPS for a case study.

The forecast total for 09 Sep 2025 00-24 UTC is f048 - f024 from the previous
day's 00Z run. CHIRPS v3 daily final `rnl` is a gridded reference, not a
station observation.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import tile_server  # noqa: E402
from data_handlers.case_study import (  # noqa: E402
    MISSING,
    contingency_scores,
    continuous_scores,
    subtract_accumulations,
)
from data_handlers.nigeria_bbox import KOGI_TOWNS  # noqa: E402


def load_observed(path: Path) -> tuple[np.ndarray, dict]:
    if not path.exists():
        raise SystemExit(f"CHIRPS array not found: {path}\nRun scripts/download_chirps.py first.")
    meta_path = path.with_suffix(".json")
    if not meta_path.exists():
        raise SystemExit(f"CHIRPS metadata not found: {meta_path}")
    return np.load(path), json.loads(meta_path.read_text())


def scalar(model: str, variable: str, step: int, lat: float, lon: float) -> float | None:
    loaded = tile_server.load_step_data(model, variable, step)
    if loaded is None:
        return None
    data, meta = loaded
    return tile_server.sample_grid(data, meta, lat, lon)


def field(model: str, variable: str, step: int) -> tuple[np.ndarray, dict] | None:
    files = tile_server.find_files(model, variable, step)
    if not files:
        return None
    return tile_server.load_file(files[0])


def forecast_total(model: str, lat: float, lon: float) -> float | None:
    newer = scalar(model, "precip", 48, lat, lon)
    older = scalar(model, "precip", 24, lat, lon)
    if newer is None or older is None:
        return None
    return float(newer - older)


def grid_total(model: str) -> tuple[np.ndarray, dict] | None:
    newer = field(model, "precip", 48)
    older = field(model, "precip", 24)
    if newer is None or older is None:
        return None
    newer_data, meta = newer
    older_data, older_meta = older
    if newer_data.shape != older_data.shape:
        raise RuntimeError(f"{model.upper()} f024/f048 shapes differ")
    if meta.get("lat_min") != older_meta.get("lat_min"):
        raise RuntimeError(f"{model.upper()} f024/f048 grids differ")
    return subtract_accumulations(newer_data, older_data), meta


def finite_values(values: np.ndarray) -> np.ndarray:
    return values[np.isfinite(values) & (values != MISSING)]


def summary_stats(values: np.ndarray) -> dict:
    valid = finite_values(values)
    if not valid.size:
        return {"n": 0, "mean": None, "max": None, "min": None}
    return {
        "n": int(valid.size),
        "mean": float(valid.mean()),
        "max": float(valid.max()),
        "min": float(valid.min()),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case-dir", required=True, type=Path)
    ap.add_argument("--event", required=True, help="YYYYMMDD")
    ap.add_argument("--init", required=True, help="YYYYMMDDHH")
    ap.add_argument("--obs", type=Path, help="CHIRPS Nigeria .npy (default: reference/*.npy)")
    ap.add_argument("--out", type=Path, help="Output JSON (default: verification/verification.json)")
    args = ap.parse_args()

    case_dir = args.case_dir.resolve()
    preprocessed = case_dir / "preprocessed"
    run_tag = args.init
    if len(run_tag) != 10:
        raise SystemExit("--init must look like 2025090800")
    if not (preprocessed / "GFS" / run_tag).exists():
        raise SystemExit(f"GFS run not found: {preprocessed / 'GFS' / run_tag}")
    if not (preprocessed / "ecmwf-hres" / run_tag).exists():
        raise SystemExit(f"ECMWF run not found: {preprocessed / 'ecmwf-hres' / run_tag}")

    observed_path = args.obs
    if observed_path is None:
        candidates = sorted((case_dir / "reference").glob("*.nigeria.npy"))
        if not candidates:
            raise SystemExit("No CHIRPS .nigeria.npy found; pass --obs or run download_chirps.py")
        observed_path = candidates[-1]
    observed, observed_meta = load_observed(observed_path)

    tile_server.DATA_DIR = preprocessed

    rows = []
    for key, town in KOGI_TOWNS.items():
        lat, lon = float(town["lat"]), float(town["lon"])
        observed_value = tile_server.sample_grid(observed, observed_meta, lat, lon)
        rows.append(
            {
                "town": town["name"],
                "lat": lat,
                "lon": lon,
                "observed_mm": observed_value,
                "gfs_mm": forecast_total("gfs", lat, lon),
                "ecmwf_mm": forecast_total("ecmwf", lat, lon),
            }
        )

    metrics: dict[str, dict] = {}
    for model in ("gfs", "ecmwf"):
        pairs = [
            (row[f"{model}_mm"], row["observed_mm"])
            for row in rows
            if row[f"{model}_mm"] is not None and row["observed_mm"] is not None
        ]
        forecast_values = np.array([pair[0] for pair in pairs], dtype=np.float64)
        observed_values = np.array([pair[1] for pair in pairs], dtype=np.float64)
        metrics[model] = {
            "continuous": continuous_scores(forecast_values, observed_values),
            "thresholds": contingency_scores(forecast_values, observed_values),
        }

    gfs_grid = grid_total("gfs")
    ecmwf_grid = grid_total("ecmwf")
    observed_kogi = finite_values(
        tile_server.kogi_mask(observed, observed_meta)
    )
    grid_summary = {
        "observed_chirps": summary_stats(observed_kogi),
        "gfs_24_48h": summary_stats(
            tile_server.kogi_mask(*gfs_grid) if gfs_grid else np.array([], dtype=np.float32)
        ),
        "ecmwf_24_48h": summary_stats(
            tile_server.kogi_mask(*ecmwf_grid) if ecmwf_grid else np.array([], dtype=np.float32)
        ),
    }

    manifest_path = case_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    output = {
        "case_study": args.event,
        "init": args.init,
        "lead_window_hours": [24, 48],
        "forecast_definition": "f048 - f024 (24-48 hour accumulation)",
        "observed_dataset": "CHIRPS v3.0 daily final rnl",
        "observed_file": str(observed_path),
        "observed_meta": observed_meta,
        "manifest": manifest,
        "points": rows,
        "metrics": metrics,
        "kogi_grid": grid_summary,
        "caveats": [
            "CHIRPS daily rnl is a disaggregated gridded reference, not a station observation.",
            "Five towns are a small verification sample; interpret contingency scores cautiously.",
            "The comparison is against 24-hour totals, not sub-daily rainfall timing.",
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    out_path = (args.out or (case_dir / "verification" / "verification.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, indent=2))

    csv_path = out_path.with_name("points.csv")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["town", "lat", "lon", "observed_mm", "gfs_mm", "ecmwf_mm"],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"CHIRPS: {observed_path}")
    print(f"{'Town':<10} {'Obs':>8} {'GFS':>8} {'ECMWF':>8}")
    for row in rows:
        print(
            f"{row['town']:<10} "
            f"{row['observed_mm'] if row['observed_mm'] is not None else float('nan'):8.2f} "
            f"{row['gfs_mm'] if row['gfs_mm'] is not None else float('nan'):8.2f} "
            f"{row['ecmwf_mm'] if row['ecmwf_mm'] is not None else float('nan'):8.2f}"
        )
    for model in ("gfs", "ecmwf"):
        values = metrics[model]["continuous"]
        print(
            f"{model.upper()}: n={values['n']} MAE={values['mae']} "
            f"RMSE={values['rmse']} bias={values['bias']} r={values['correlation']}"
        )
    print(f"Kogi grid: {json.dumps(grid_summary, indent=2)}")
    print(f"Saved {out_path}")
    print(f"Saved {csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
