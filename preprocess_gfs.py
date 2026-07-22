#!/usr/bin/env python3
"""
Preprocess raw GFS GRIB2 messages (one variable, one forecast step, one file)
into a cropped float32 numpy array + JSON metadata sidecar.

Splitting "decode GRIB" from "serve tiles" like this means the tile server
never needs cfgrib/eccodes at request time - it just reads plain arrays.
That matters in practice: eccodes is a heavy native dependency you do NOT
want anywhere near your request-handling path if you can avoid it.

CAVEAT ON PRECIPITATION ACCUMULATION (read before you trust the numbers):
GFS APCP (total precipitation) fields are accumulated over a *window*, and
which window depends on the forecast hour - GFS 0.25 output is NOT always
a clean "3-hour bucket" the whole way through. The .idx description string
for the message (e.g. "3-6 hour acc fcst") tells you the true window - this
script prints it. Verify it yourself before you put a number in your report;
do not assume every step is a uniform 3-hour accumulation.

Usage:
  python scripts/preprocess_gfs.py --date 20250720 --cycle 00 --hours 0 3 6 --var APCP --level surface
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cfgrib
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "preprocessed"

# Nigeria-focused bounding box (generous margin around Kogi State / the
# Niger-Benue confluence). Widen this if your report needs a wider view.
BBOX = {"lat_min": 3.0, "lat_max": 15.0, "lon_min": 1.0, "lon_max": 16.0}


def crop_to_bbox(lats: np.ndarray, lons: np.ndarray, data: np.ndarray, bbox: dict):
    # GFS longitudes come as 0-360; normalize to -180..180 to match bbox convention
    lons_norm = np.where(lons > 180, lons - 360, lons)

    lat_mask = (lats >= bbox["lat_min"]) & (lats <= bbox["lat_max"])
    lon_mask = (lons_norm >= bbox["lon_min"]) & (lons_norm <= bbox["lon_max"])

    lat_idx = np.where(lat_mask)[0]
    lon_idx = np.where(lon_mask)[0]
    if lat_idx.size == 0 or lon_idx.size == 0:
        raise ValueError("Bounding box crop produced an empty array - check grid orientation/units.")

    cropped = data[np.ix_(lat_idx, lon_idx)]
    return lats[lat_idx], lons_norm[lon_idx], cropped


def remove_stale_cfgrib_cache(grib_path: Path) -> None:
    cache_prefix = grib_path.name + "."
    for cache_path in grib_path.parent.glob(f"{grib_path.name}.*.idx"):
        if not cache_path.name.startswith(cache_prefix):
            continue
        if cache_path.name.endswith(".noaa.idx"):
            continue
        try:
            cache_path.unlink()
        except OSError:
            pass


def preprocess_one(grib_path: Path, out_stem: str) -> dict:
    remove_stale_cfgrib_cache(grib_path)
    datasets = cfgrib.open_datasets(str(grib_path))
    if not datasets:
        raise ValueError(f"cfgrib found no readable messages in {grib_path}")
    ds = datasets[0]

    var_names = list(ds.data_vars)
    if not var_names:
        raise ValueError(f"No data variables found in {grib_path}")
    var_name = var_names[0]
    da = ds[var_name]

    lats = da.latitude.values
    lons = da.longitude.values
    data = np.asarray(da.values, dtype=np.float32)

    lat_desc = lats[0] > lats[-1]  # GFS lat is typically descending (north to south)
    lat_c, lon_c, data_c = crop_to_bbox(lats, lons, data, BBOX)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    npy_path = OUT_DIR / f"{out_stem}.npy"
    json_path = OUT_DIR / f"{out_stem}.json"

    np.save(npy_path, data_c)

    meta = {
        "source_file": str(grib_path.name),
        "variable": var_name,
        "units": str(da.attrs.get("units", "unknown")),
        "grib_description": str(da.attrs.get("GRIB_name", "")),
        "valid_time": str(da.valid_time.values) if "valid_time" in da.coords else None,
        "step_hours": (float(da.step.values) / 3.6e12) if "step" in da.coords else None,
        "lat_descending": bool(lat_desc),
        "lat_min": float(lat_c.min()),
        "lat_max": float(lat_c.max()),
        "lon_min": float(lon_c.min()),
        "lon_max": float(lon_c.max()),
        "shape": list(data_c.shape),
        "data_min": float(np.nanmin(data_c)),
        "data_max": float(np.nanmax(data_c)),
    }
    json_path.write_text(json.dumps(meta, indent=2))
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", required=True)
    ap.add_argument("--cycle", required=True)
    ap.add_argument("--hours", nargs="+", type=int, required=True)
    ap.add_argument("--var", default="APCP")
    ap.add_argument("--level", default="surface")
    args = ap.parse_args()

    level_tag = args.level.replace(" ", "_")
    any_ok = False
    for fhour in args.hours:
        grib_path = RAW_DIR / args.date / args.cycle / f"{args.var}_{level_tag}_f{fhour:03d}.grib2"
        if not grib_path.exists():
            print(f"[f{fhour:03d}] missing {grib_path}, skipping (did download_gfs.py run first?)")
            continue
        out_stem = f"{args.var}_{level_tag}_{args.date}_{args.cycle}_f{fhour:03d}"
        try:
            meta = preprocess_one(grib_path, out_stem)
            print(f"[f{fhour:03d}] OK - {meta['grib_description']} "
                  f"range [{meta['data_min']:.3f}, {meta['data_max']:.3f}] {meta['units']}")
            any_ok = True
        except Exception as e:
            print(f"[f{fhour:03d}] FAILED: {e}")

    if not any_ok:
        print("Nothing preprocessed successfully.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
