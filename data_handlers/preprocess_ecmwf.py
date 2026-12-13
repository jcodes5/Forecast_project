"""
Note for you ->  Preprocess ECMWF HRES Open Data GRIB files into Nigeria-cropped arrays.

Reads files produced by scripts/download_ecmwf.py:

  data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_sfc.grib2
  data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_pl.grib2

Outputs server-readable arrays under:

  data/preprocessed/ecmwf-hres/YYYYMMDDHH/

"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from data_handlers.nigeria_bbox import NIGERIA  # noqa: E402

RAW_DIR = PROJECT_ROOT / "data" / "raw" / "ecmwf-hres"
OUT_DIR = PROJECT_ROOT / "data" / "preprocessed" / "ecmwf-hres"
MISSING = -9999.0


@dataclass(frozen=True)
class SurfaceSpec:
    short_names: tuple[str, ...]
    output_name: str
    description: str
    units: str
    type_of_level: str | None = None
    level: int | None = None


@dataclass(frozen=True)
class PressureSpec:
    short_names: tuple[str, ...]
    prefix: str
    description: str
    units: str


SURFACE_SPECS = [
    SurfaceSpec(("2t", "t2m"), "t2m", "2m temperature", "K", "heightAboveGround", 2),
    SurfaceSpec(("2d", "d2m"), "d2m", "2m dew point", "K", "heightAboveGround", 2),
    SurfaceSpec(("tp",), "tp", "Total precipitation", "m", "surface"),
    SurfaceSpec(("msl", "prmsl"), "prmsl", "Mean sea level pressure", "Pa", "meanSea"),
    SurfaceSpec(("10u", "u10"), "u10", "10m U wind", "m/s", "heightAboveGround", 10),
    SurfaceSpec(("10v", "v10"), "v10", "10m V wind", "m/s", "heightAboveGround", 10),
    SurfaceSpec(("mucape",), "mucape", "CAPE", "J/kg", "surface"),
]

PRESSURE_SPECS = [
    PressureSpec(("t",), "t", "Temperature", "K"),
    PressureSpec(("q",), "q", "Specific humidity", "kg/kg"),
    PressureSpec(("r",), "rh", "Relative humidity", "%"),
    PressureSpec(("u",), "u", "U wind", "m/s"),
    PressureSpec(("v",), "v", "V wind", "m/s"),
    PressureSpec(("z",), "z", "Geopotential", "m^2/s^2"),
]

PRESSURE_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]


def import_cfgrib():
    try:
        # Prefer the eccodes DLL bundled with ecmwflibs; without this, the
        # library finder may pick a system/conda eccodes.dll that fails to load.
        import ecmwflibs  # noqa: F401
    except ImportError:
        pass
    try:
        import cfgrib
        return cfgrib
    except Exception as exc:
        raise RuntimeError(
            "cfgrib/ecCodes is not ready. Install it with `pip install ecmwflibs cfgrib`, "
            "use conda-forge ecCodes, or run preprocessing in WSL2, then rerun this script."
        ) from exc


def remove_cfgrib_cache(grib_path: Path) -> None:
    for cache in grib_path.parent.glob(f"{grib_path.name}.*.idx"):
        try:
            cache.unlink()
        except OSError:
            pass


def first_data_array(dataset):
    if dataset is None or not dataset.data_vars:
        return None
    return dataset[next(iter(dataset.data_vars))]


def open_dataset(grib_path: Path, short_names: tuple[str, ...], type_of_level: str | None = None, level: int | None = None):
    cfgrib = import_cfgrib()
    remove_cfgrib_cache(grib_path)
    attempts: list[dict[str, Any]] = []
    for short_name in short_names:
        keys: dict[str, Any] = {"shortName": short_name}
        if type_of_level:
            keys["typeOfLevel"] = type_of_level
        if level is not None:
            keys["level"] = level
        attempts.append(keys)
        attempts.append({"shortName": short_name})

    for keys in attempts:
        try:
            ds = cfgrib.open_dataset(str(grib_path), filter_by_keys=keys, indexpath="")
            if ds.data_vars:
                return ds
            ds.close()
        except Exception:
            continue
    return None


def lat_lon_names(da) -> tuple[str, str]:
    lat_name = next((name for name in da.coords if "lat" in name.lower()), None)
    lon_name = next((name for name in da.coords if "lon" in name.lower()), None)
    if not lat_name or not lon_name:
        raise ValueError(f"Cannot find latitude/longitude coordinates in {list(da.coords)}")
    return lat_name, lon_name


def squeeze_to_grid(da) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lat_name, lon_name = lat_lon_names(da)
    lats = np.asarray(da[lat_name].values, dtype=np.float32)
    lons = np.asarray(da[lon_name].values, dtype=np.float32)
    data = np.asarray(da.values, dtype=np.float32)
    data = np.squeeze(data)
    if data.ndim != 2:
        raise ValueError(f"Expected 2D field after squeeze, got {data.shape}")
    return data, lats, lons


def crop_to_nigeria(data: np.ndarray, lats: np.ndarray, lons: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lons_norm = np.where(lons > 180, lons - 360, lons)
    lat_mask = (lats >= NIGERIA.lat_min) & (lats <= NIGERIA.lat_max)
    lon_mask = (lons_norm >= NIGERIA.lon_min) & (lons_norm <= NIGERIA.lon_max)
    if not lat_mask.any() or not lon_mask.any():
        raise ValueError("Nigeria crop produced no grid cells")
    lat_idx = np.where(lat_mask)[0]
    lon_idx = np.where(lon_mask)[0]
    return lats[lat_idx], lons_norm[lon_idx], data[np.ix_(lat_idx, lon_idx)].astype(np.float32)


def convert_units(data: np.ndarray, units: str) -> tuple[np.ndarray, str]:
    if units == "K":
        return data - 273.15, "degC"
    if units == "Pa":
        return data / 100.0, "hPa"
    if units == "m":
        return data * 1000.0, "mm"
    if units == "m^2/s^2":
        return data / 9.80665, "gpm"
    return data, units


def valid_time_for(da, step: int) -> str | None:
    if "valid_time" in da.coords:
        return str(da.valid_time.values)
    return None


def make_entry(data: np.ndarray, lats: np.ndarray, lons: np.ndarray, variable: str, description: str, units: str, date: str, cycle: str, step: int, valid_time: str | None, source_file: str, level: str) -> dict[str, Any]:
    data = np.nan_to_num(data.astype(np.float32), nan=MISSING)
    meta = {
        "source_file": source_file,
        "source": "ECMWF HRES Open Data",
        "attribution": "ECMWF HRES Open Data (CC BY 4.0)",
        "variable": variable,
        "description": description,
        "units": units,
        "level": level,
        "date": date,
        "cycle": cycle,
        "run": f"{date}{cycle}",
        "init_time": f"{date[:4]}-{date[4:6]}-{date[6:]}T{cycle}:00:00",
        "forecast_hour": step,
        "step_hours": step,
        "valid_time": valid_time,
        "lat_min": float(lats.min()),
        "lat_max": float(lats.max()),
        "lon_min": float(lons.min()),
        "lon_max": float(lons.max()),
        "shape": list(data.shape),
        "dtype": "float32",
        "missing_value": MISSING,
        "data_min": float(np.nanmin(data)),
        "data_max": float(np.nanmax(data)),
        "data_mean": float(np.nanmean(data)),
    }
    if variable == "tp":
        meta.update({
            "accumulation_start_hour": 0,
            "accumulation_end_hour": step,
            "accumulation_hours": step,
            "accumulation_type": "accumulated since init",
        })
    return {"data": data, "meta": meta}


def process_surface_file(grib_path: Path, date: str, cycle: str, step: int) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for spec in SURFACE_SPECS:
        ds = open_dataset(grib_path, spec.short_names, spec.type_of_level, spec.level)
        da = first_data_array(ds)
        if da is None:
            print(f"    missing surface {spec.output_name}")
            continue
        try:
            data, lats, lons = squeeze_to_grid(da)
            lats_c, lons_c, data_c = crop_to_nigeria(data, lats, lons)
            data_c, units = convert_units(data_c, spec.units)
            results[spec.output_name] = make_entry(data_c, lats_c, lons_c, spec.output_name, spec.description, units, date, cycle, step, valid_time_for(da, step), grib_path.name, "surface")
        finally:
            ds.close()
    return results


def level_coord_name(da) -> str | None:
    for name in ("isobaricInhPa", "level"):
        if name in da.coords or name in da.dims:
            return name
    return next((name for name in da.coords if "isobaric" in name.lower()), None)


def process_pressure_file(grib_path: Path, date: str, cycle: str, step: int) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for spec in PRESSURE_SPECS:
        ds = open_dataset(grib_path, spec.short_names, "isobaricInhPa")
        da = first_data_array(ds)
        if da is None:
            print(f"    missing pressure {spec.prefix}")
            continue
        try:
            level_name = level_coord_name(da)
            if not level_name:
                print(f"    no level coordinate for {spec.prefix}")
                continue
            available = set(int(v) for v in np.asarray(da[level_name].values).ravel())
            for level in PRESSURE_LEVELS:
                if level not in available:
                    continue
                da_level = da.sel({level_name: level})
                data, lats, lons = squeeze_to_grid(da_level)
                lats_c, lons_c, data_c = crop_to_nigeria(data, lats, lons)
                data_c, units = convert_units(data_c, spec.units)
                name = f"{spec.prefix}{level}"
                results[name] = make_entry(data_c, lats_c, lons_c, name, f"{spec.description} at {level} hPa", units, date, cycle, step, valid_time_for(da_level, step), grib_path.name, f"{level} hPa")
        finally:
            ds.close()
    return results


def combine_winds(results: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    combined: dict[str, dict[str, Any]] = {}
    pairs = [("u10", "v10", "wind10m")]
    pairs.extend((f"u{level}", f"v{level}", f"wind{level}") for level in PRESSURE_LEVELS)
    for u_name, v_name, out_name in pairs:
        if u_name not in results or v_name not in results:
            continue
        u = results[u_name]["data"]
        v = results[v_name]["data"]
        speed = np.sqrt(u * u + v * v).astype(np.float32)
        base = dict(results[u_name]["meta"])
        combined[out_name] = {
            "data": np.stack([u, v], axis=0).astype(np.float32),
            "meta": {**base, "variable": out_name, "description": f"{out_name} U/V wind components", "components": ["u", "v"]},
        }
        combined[f"{out_name}_speed"] = {
            "data": speed,
            "meta": {**base, "variable": f"{out_name}_speed", "description": f"{out_name} wind speed", "units": "m/s", "shape": list(speed.shape), "data_min": float(np.nanmin(speed)), "data_max": float(np.nanmax(speed)), "data_mean": float(np.nanmean(speed))},
        }
    return combined


def save_results(results: dict[str, dict[str, Any]], out_dir: Path, step: int) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, entry in sorted(results.items()):
        npy_path = out_dir / f"{name}_f{step:03d}.npy"
        json_path = npy_path.with_suffix(".json")
        np.save(npy_path, entry["data"])
        json_path.write_text(json.dumps(entry["meta"], indent=2))
        print(f"    saved {npy_path.name}: {entry['data'].shape}")


def step_files(raw_dir: Path, date: str, cycle: str, step: int) -> tuple[Path | None, Path | None, Path | None]:
    sfc = raw_dir / f"ecmwf_hres_{date}_{cycle}_f{step:03d}_sfc.grib2"
    pl = raw_dir / f"ecmwf_hres_{date}_{cycle}_f{step:03d}_pl.grib2"
    legacy = raw_dir / f"ecmwf_hres_{date}_{cycle}_{step:03d}.grib2"
    return (sfc if sfc.exists() else None, pl if pl.exists() else None, legacy if legacy.exists() else None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", required=True, help="YYYYMMDD")
    ap.add_argument("--cycle", required=True, help="00/06/12/18")
    ap.add_argument("--steps", nargs="+", type=int, required=True, help="Forecast hours")
    ap.add_argument("--out-dir", help="Override output root (default: data/preprocessed/ecmwf-hres)")
    args = ap.parse_args()

    date = args.date
    cycle = args.cycle.zfill(2)
    raw_dir = RAW_DIR / date / cycle
    out_root = Path(args.out_dir).resolve() if args.out_dir else OUT_DIR
    out_dir = out_root / f"{date}{cycle}"

    if not raw_dir.exists():
        print(f"ERROR: raw ECMWF directory not found: {raw_dir}")
        print("Run scripts/download_ecmwf.py first.")
        return 1

    print(f"Processing ECMWF HRES {date} {cycle}Z from {raw_dir} -> {out_dir}")
    any_saved = False

    for step in sorted(args.steps):
        print(f"  [f{step:03d}]")
        sfc_path, pl_path, legacy_path = step_files(raw_dir, date, cycle, step)
        if not sfc_path and not pl_path and not legacy_path:
            print("    no GRIB files found")
            continue

        results: dict[str, dict[str, Any]] = {}
        if sfc_path:
            results.update(process_surface_file(sfc_path, date, cycle, step))
        elif legacy_path:
            results.update(process_surface_file(legacy_path, date, cycle, step))

        if pl_path:
            results.update(process_pressure_file(pl_path, date, cycle, step))
        elif legacy_path:
            results.update(process_pressure_file(legacy_path, date, cycle, step))

        results.update(combine_winds(results))
        if results:
            save_results(results, out_dir, step)
            any_saved = True
        else:
            print("    no fields decoded")

    if not any_saved:
        print("Nothing preprocessed successfully.")
        return 1
    print(f"Done. Output in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())