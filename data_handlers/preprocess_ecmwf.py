#!/usr/bin/env python3
"""
Preprocess ECMWF HRES GRIB2 files into Nigeria-cropped float32 numpy arrays + JSON metadata.

Output structure:
  data/preprocessed/ecmwf-hres/YYYYMMDDHH/
    ├── t2m.npy + t2m.json
    ├── d2m.npy + d2m.json
    ├── tp.npy  + tp.json
    ├── prmsl.npy + prmsl.json
    ├── wind10m.npy + wind10m.json   # 2-component (u,v)
    ├── t850.npy + t850.json
    ├── t700.npy + t700.json
    ├── t500.npy + t500.json
    ├── t300.npy + t300.json
    ├── t200.npy + t200.json
    ├── q850.npy + q850.json         # specific humidity
    ├── q700.npy + q700.json
    ├── q500.npy + q500.json
    ├── rh850.npy + rh850.json       # relative humidity
    ├── rh700.npy + rh700.json
    ├── rh500.npy + rh500.json
    ├── u850.npy + u850.json         # wind components
    ├── v850.npy + v850.json
    ├── u700.npy + u700.json
    ├── v700.npy + v700.json
    ├── u500.npy + u500.json
    ├── v500.npy + v500.json
    ├── u300.npy + u300.json
    ├── v300.npy + v300.json
    ├── u200.npy + u200.json
    ├── v200.npy + v200.json
    ├── z850.npy + z850.json         # geopotential height
    ├── z700.npy + z700.json
    ├── z500.npy + z500.json
    ├── z300.npy + z300.json
    ├── z200.npy + z200.json
    └── cape.npy + cape.json

Usage:
  python data_handlers/preprocess_ecmwf.py --date 20260720 --cycle 00 --steps 0 240
  python data_handlers/preprocess_ecmwf.py --date 20260720 --cycle 00 --steps 0 3 6 9 12 24 48 72
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import cfgrib
import numpy as np
import xarray as xr

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "ecmwf-hres"
OUT_DIR = PROJECT_ROOT / "data" / "preprocessed" / "ecmwf-hres"

# Import shared Nigeria bbox
sys.path.insert(0, str(PROJECT_ROOT / "data_handlers"))
from nigeria_bbox import NIGERIA, nigeria_grid_indices  # noqa: E402

MISSING = -9999.0

# Variable mapping: ECMWF GRIB shortName -> our output name + metadata
VARIABLES = {
    # Surface (single level)
    "2t":     {"out": "t2m",     "desc": "2m Temperature",         "units": "K",      "level": "surface"},
    "2d":     {"out": "d2m",     "desc": "2m Dewpoint",            "units": "K",      "level": "surface"},
    "tp":     {"out": "tp",      "desc": "Total Precipitation",    "units": "m",      "level": "surface"},
    "msl":    {"out": "prmsl",   "desc": "Mean Sea Level Pressure","units": "Pa",     "level": "surface"},
    "10u":    {"out": "u10",     "desc": "10m U Wind",             "units": "m/s",    "level": "surface", "wind": "u"},
    "10v":    {"out": "v10",     "desc": "10m V Wind",             "units": "m/s",    "level": "surface", "wind": "v"},
    "cape":   {"out": "cape",    "desc": "CAPE",                   "units": "J/kg",   "level": "surface"},

    # Pressure levels (isobaricInhPa)
    "t":      {"out": "t",       "desc": "Temperature",            "units": "K",      "level": "pl"},
    "q":      {"out": "q",       "desc": "Specific Humidity",      "units": "kg/kg",  "level": "pl"},
    "r":      {"out": "rh",      "desc": "Relative Humidity",      "units": "%",      "level": "pl"},
    "u":      {"out": "u",       "desc": "U Wind",                 "units": "m/s",    "level": "pl", "wind": "u"},
    "v":      {"out": "v",       "desc": "V Wind",                 "units": "m/s",    "level": "pl", "wind": "v"},
    "z":      {"out": "z",       "desc": "Geopotential",           "units": "m^2/s^2","level": "pl"},
}

# Levels we want for each pressure-level variable
PRESSURE_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]

# Output variable names for pressure levels (e.g., t850, rh700, u500)
PL_OUTPUT_NAMES = {
    "t":   lambda lev: f"t{lev}",
    "q":   lambda lev: f"q{lev}",
    "rh":  lambda lev: f"rh{lev}",
    "u":   lambda lev: f"u{lev}",
    "v":   lambda lev: f"v{lev}",
    "z":   lambda lev: f"z{lev}",
}


def crop_to_nigeria(da: xr.DataArray) -> xr.DataArray:
    """Crop DataArray to Nigeria bounding box using grid indices."""
    lat_slice, lon_slice = nigeria_grid_indices(0.25)

    # Handle both (lat, lon) and (time, lat, lon) etc.
    dims = da.dims
    if "latitude" in dims and "longitude" in dims:
        return da.isel(latitude=lat_slice, longitude=lon_slice)
    elif "lat" in dims and "lon" in dims:
        return da.isel(lat=lat_slice, lon=lon_slice)
    else:
        # Try to find lat/lon dims
        lat_dim = next((d for d in dims if "lat" in d.lower()), None)
        lon_dim = next((d for d in dims if "lon" in d.lower()), None)
        if lat_dim and lon_dim:
            return da.isel(**{lat_dim: lat_slice, lon_dim: lon_slice})
        raise ValueError(f"Cannot find lat/lon dims in {dims}")


def kelvin_to_celsius(k: float | np.ndarray) -> float | np.ndarray:
    return k - 273.15


def pa_to_hpa(pa: float | np.ndarray) -> float | np.ndarray:
    return pa / 100.0


def geopotential_to_gpm(z: float | np.ndarray) -> float | np.ndarray:
    """Convert geopotential (m^2/s^2) to geopotential meters (gpm)."""
    return z / 9.80665


def specific_humidity_to_rh(q: np.ndarray, t: np.ndarray, p: float) -> np.ndarray:
    """
    Convert specific humidity (kg/kg) + temperature (K) + pressure (hPa)
    to relative humidity (%).
    """
    # Saturation vapor pressure over water (Teten's formula)
    t_c = t - 273.15
    es = 6.112 * np.exp(17.67 * t_c / (t_c + 243.5))  # hPa
    # Actual vapor pressure from specific humidity
    # q = 0.622 * e / (p - 0.378 * e)  =>  e = q * p / (0.622 + 0.378 * q)
    e = q * p / (0.622 + 0.378 * q)
    rh = 100.0 * e / es
    return np.clip(rh, 0, 100)


def open_grib_dataset(grib_path: Path, filter_keys: dict) -> Optional[xr.Dataset]:
    """Open GRIB file with cfgrib, return None if not found."""
    try:
        return cfgrib.open_dataset(str(grib_path), filter_by_keys=filter_keys)
    except Exception:
        return None


def process_surface_file(grib_path: Path, date: str, cycle: str, step: int) -> dict:
    """Process surface-level variables from a single GRIB file."""
    results = {}

    for grib_name, meta in VARIABLES.items():
        if meta["level"] != "surface":
            continue

        ds = open_grib_dataset(grib_path, {"shortName": grib_name, "typeOfLevel": "surface"})
        if ds is None or grib_name not in ds:
            print(f"  [step {step:03d}] WARNING: {grib_name} not found in {grib_path.name}")
            continue

        da = ds[grib_name]
        da_cropped = crop_to_nigeria(da)

        # Convert units
        out_name = meta["out"]
        if meta["units"] == "K":
            data = kelvin_to_celsius(da_cropped.values).astype(np.float32)
            units = "°C"
        elif meta["units"] == "Pa":
            data = pa_to_hpa(da_cropped.values).astype(np.float32)
            units = "hPa"
        elif meta["units"] == "m":
            # Accumulated precipitation in meters -> mm
            data = (da_cropped.values * 1000).astype(np.float32)
            units = "mm"
        else:
            data = da_cropped.values.astype(np.float32)
            units = meta["units"]

        # Replace NaN with missing value
        data = np.nan_to_num(data, nan=MISSING)

        results[out_name] = {
            "data": data,
            "meta": {
                "variable": out_name,
                "description": meta["desc"],
                "units": units,
                "level": "surface",
                "step_hours": step,
                "valid_time": str(da_cropped.valid_time.values) if "valid_time" in da_cropped.coords else None,
            }
        }

        # Handle wind components - combine into single wind variable later
        if "wind" in meta:
            results[out_name]["meta"]["wind_component"] = meta["wind"]

    return results


def process_pressure_level_file(grib_path: Path, date: str, cycle: str, step: int) -> dict:
    """Process pressure-level variables from a single GRIB file."""
    results = {}

    for grib_name, meta in VARIABLES.items():
        if meta["level"] != "pl":
            continue

        ds = open_grib_dataset(grib_path, {"shortName": grib_name, "typeOfLevel": "isobaricInhPa"})
        if ds is None or grib_name not in ds:
            continue

        da = ds[grib_name]  # dims: (time, level, latitude, longitude)

        # Iterate over pressure levels
        for lev in PRESSURE_LEVELS:
            if lev not in da.level.values:
                continue

            da_lev = da.sel(level=lev)
            da_cropped = crop_to_nigeria(da_lev)

            out_name = PL_OUTPUT_NAMES[meta["out"]](lev)

            # Unit conversions
            if meta["units"] == "K":
                data = kelvin_to_celsius(da_cropped.values).astype(np.float32)
                units = "°C"
            elif meta["units"] == "kg/kg":
                data = da_cropped.values.astype(np.float32)
                units = "kg/kg"
            elif meta["units"] == "%":
                data = da_cropped.values.astype(np.float32)
                units = "%"
            elif meta["units"] == "m/s":
                data = da_cropped.values.astype(np.float32)
                units = "m/s"
            elif meta["units"] == "m^2/s^2":
                data = geopotential_to_gpm(da_cropped.values).astype(np.float32)
                units = "gpm"
            else:
                data = da_cropped.values.astype(np.float32)
                units = meta["units"]

            data = np.nan_to_num(data, nan=MISSING)

            results[out_name] = {
                "data": data,
                "meta": {
                    "variable": out_name,
                    "description": f"{meta['desc']} at {lev} hPa",
                    "units": units,
                    "level": f"{lev} hPa",
                    "step_hours": step,
                    "valid_time": str(da_cropped.valid_time.values) if "valid_time" in da_cropped.coords else None,
                }
            }

    return results


def combine_wind_components(results: dict) -> dict:
    """Combine u/v wind components into single wind variables with magnitude/direction."""
    combined = {}

    # Surface wind
    if "u10" in results and "v10" in results:
        u = results["u10"]["data"]
        v = results["v10"]["data"]
        speed = np.sqrt(u**2 + v**2)
        direction = (270 - np.degrees(np.arctan2(v, u))) % 360  # meteorological convention
        combined["wind10m"] = {
            "data": np.stack([u, v], axis=0).astype(np.float32),  # (2, lat, lon)
            "meta": {
                "variable": "wind10m",
                "description": "10m Wind (U, V components)",
                "units": "m/s",
                "level": "surface",
                "components": ["u", "v"],
                "step_hours": results["u10"]["meta"]["step_hours"],
                "valid_time": results["u10"]["meta"]["valid_time"],
            }
        }
        combined["wind10m_speed"] = {
            "data": speed.astype(np.float32),
            "meta": {
                "variable": "wind10m_speed",
                "description": "10m Wind Speed",
                "units": "m/s",
                "level": "surface",
                "step_hours": results["u10"]["meta"]["step_hours"],
                "valid_time": results["u10"]["meta"]["valid_time"],
            }
        }

    # Pressure level winds
    for lev in PRESSURE_LEVELS:
        u_key = f"u{lev}"
        v_key = f"v{lev}"
        if u_key in results and v_key in results:
            u = results[u_key]["data"]
            v = results[v_key]["data"]
            speed = np.sqrt(u**2 + v**2)
            direction = (270 - np.degrees(np.arctan2(v, u))) % 360
            combined[f"wind{lev}"] = {
                "data": np.stack([u, v], axis=0).astype(np.float32),
                "meta": {
                    "variable": f"wind{lev}",
                    "description": f"{lev} hPa Wind (U, V)",
                    "units": "m/s",
                    "level": f"{lev} hPa",
                    "components": ["u", "v"],
                    "step_hours": results[u_key]["meta"]["step_hours"],
                    "valid_time": results[u_key]["meta"]["valid_time"],
                }
            }
            combined[f"wind{lev}_speed"] = {
                "data": speed.astype(np.float32),
                "meta": {
                    "variable": f"wind{lev}_speed",
                    "description": f"{lev} hPa Wind Speed",
                    "units": "m/s",
                    "level": f"{lev} hPa",
                    "step_hours": results[u_key]["meta"]["step_hours"],
                    "valid_time": results[u_key]["meta"]["valid_time"],
                }
            }

    return combined


def save_step_results(results: dict, out_dir: Path, date: str, cycle: str, step: int):
    """Save all variables for a single forecast step."""
    out_dir.mkdir(parents=True, exist_ok=True)

    for var_name, var_data in results.items():
        npy_path = out_dir / f"{var_name}_f{step:03d}.npy"
        json_path = out_dir / f"{var_name}_f{step:03d}.json"

        np.save(npy_path, var_data["data"])

        meta = var_data["meta"]
        meta.update({
            "source_file": f"ecmwf_hres_{date}_{cycle}_{step:03d}.grib2",
            "date": date,
            "cycle": cycle,
            "forecast_hour": step,
            "nlat": var_data["data"].shape[-2] if var_data["data"].ndim >= 2 else 1,
            "nlon": var_data["data"].shape[-1] if var_data["data"].ndim >= 1 else 1,
            "lat_min": float(NIGERIA.lat_min),
            "lat_max": float(NIGERIA.lat_max),
            "lon_min": float(NIGERIA.lon_min),
            "lon_max": float(NIGERIA.lon_max),
            "missing_value": MISSING,
        })
        json_path.write_text(json.dumps(meta, indent=2))

        print(f"  [f{step:03d}] {var_name}: {var_data['data'].shape} -> {npy_path.name}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", required=True, help="YYYYMMDD")
    ap.add_argument("--cycle", required=True, help="00/06/12/18")
    ap.add_argument("--steps", nargs="+", type=int, required=True,
                    help="Forecast hours to process (e.g., 0 3 6 9 12 24 48 72)")
    args = ap.parse_args()

    date = args.date
    cycle = args.cycle
    steps = sorted(args.steps)

    raw_dir = RAW_DIR / date / cycle
    out_dir = OUT_DIR / f"{date}{cycle}"

    if not raw_dir.exists():
        print(f"ERROR: Raw data directory not found: {raw_dir}")
        print("Run scripts/download_ecmwf.py first.")
        return 1

    print(f"Processing ECMWF HRES {date} {cycle}Z -> {out_dir}")
    print(f"Steps: {steps}")

    for step in steps:
        grib_file = raw_dir / f"ecmwf_hres_{date}_{cycle}_{step:03d}.grib2"
        if not grib_file.exists():
            print(f"  [f{step:03d}] SKIP: {grib_file.name} not found")
            continue

        print(f"  [f{step:03d}] Processing {grib_file.name}...")

        # Process surface variables
        surface_results = process_surface_file(grib_file, date, cycle, step)

        # Process pressure level variables
        pl_results = process_pressure_level_file(grib_file, date, cycle, step)

        # Combine all
        all_results = {**surface_results, **pl_results}

        # Combine wind components
        wind_results = combine_wind_components(all_results)
        all_results.update(wind_results)

        # Save
        save_step_results(all_results, out_dir, date, cycle, step)

    print(f"\nDone. Output in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())