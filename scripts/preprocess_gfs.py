"""
NOTE FOR YOU

Preprocess downloaded GFS GRIB2 field files into Nigeria-cropped arrays.

This script matches the downloader in the repo: `download_gfs.py` fetches one
GFS field per file using NOAA byte ranges. The preprocessor scans those files,
decodes each available field, and writes standardized `.npy` + `.json` files
for the FastAPI tile server.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from data_handlers.nigeria_bbox import NIGERIA

RAW_DIR = PROJECT_ROOT / "data" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "preprocessed" / "GFS"
MISSING = -9999.0


@dataclass(frozen=True)
class FieldSpec:
    key: str
    raw_var: str
    raw_level: str
    output_name: str
    description: str
    level_type: str
    level_value: int | None = None

    @property
    def level_tag(self) -> str:
        return self.raw_level.replace(" ", "_")


SURFACE_FIELDS: dict[str, FieldSpec] = {
    "APCP": FieldSpec("APCP", "APCP", "surface", "APCP_surface", "Total precipitation", "surface"),
    "TMP": FieldSpec("TMP", "TMP", "2 m above ground", "TMP_2m", "2m temperature", "heightAboveGround", 2),
    "DPT": FieldSpec("DPT", "DPT", "2 m above ground", "DPT_2m", "2m dew point", "heightAboveGround", 2),
    "RH": FieldSpec("RH", "RH", "2 m above ground", "RH_2m", "2m relative humidity", "heightAboveGround", 2),
    "PRMSL": FieldSpec("PRMSL", "PRMSL", "mean sea level", "PRMSL_meanSea", "Mean sea level pressure", "meanSea"),
    "UGRD": FieldSpec("UGRD", "UGRD", "10 m above ground", "UGRD_10m", "10m U wind", "heightAboveGround", 10),
    "VGRD": FieldSpec("VGRD", "VGRD", "10 m above ground", "VGRD_10m", "10m V wind", "heightAboveGround", 10),
    "CAPE": FieldSpec("CAPE", "CAPE", "surface", "CAPE_surface", "CAPE", "surface"),
    "CIN": FieldSpec("CIN", "CIN", "surface", "CIN_surface", "CIN", "surface"),
}

PRESSURE_FIELD_KEYS = {"TMP", "DPT", "RH", "HGT", "UGRD", "VGRD"}
DEFAULT_PRESSURE_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]


def pressure_field_spec(var_key: str, level: int) -> FieldSpec:
    return FieldSpec(
        key=f"{var_key}_{level}",
        raw_var=var_key,
        raw_level=f"{level} mb",
        output_name=f"{var_key}_{level}",
        description=f"{var_key} at {level} hPa",
        level_type="isobaricInhPa",
        level_value=level,
    )


def remove_stale_cfgrib_cache(grib_path: Path) -> None:
    for cache_path in grib_path.parent.glob(f"{grib_path.name}.*.idx"):
        if cache_path.name.endswith(".noaa.idx"):
            continue
        try:
            cache_path.unlink()
        except OSError:
            pass


def raw_directories(date: str, cycle: str) -> list[Path]:
    return [
        RAW_DIR / "gfs" / date / cycle,
        RAW_DIR / date / cycle,
    ]


def find_raw_file(raw_base: Path, spec: FieldSpec, fhour: int) -> Path | None:
    exact = raw_base / f"{spec.raw_var}_{spec.level_tag}_f{fhour:03d}.grib2"
    if exact.exists():
        return exact

    candidates = sorted(raw_base.glob(f"{spec.raw_var}_*f{fhour:03d}.grib2"))
    if not candidates:
        candidates = sorted(raw_base.glob(f"{spec.output_name}_*f{fhour:03d}.grib2"))
    if len(candidates) == 1:
        return candidates[0]

    level_token = spec.level_tag.lower()
    for candidate in candidates:
        if level_token in candidate.name.lower():
            return candidate
    return None


def open_first_dataset(grib_path: Path):
    try:
        # Prefer the eccodes DLL bundled with ecmwflibs; without this, the
        # library finder may pick a system/conda eccodes.dll that fails to load.
        import ecmwflibs  # noqa: F401
    except ImportError:
        pass
    try:
        import cfgrib
    except Exception as exc:
        raise RuntimeError(
            "cfgrib/ecCodes is not ready. On Windows, install it with "
            "`pip install ecmwflibs cfgrib`, use conda-forge ecCodes, or run "
            "preprocessing in WSL2, then rerun this script."
        ) from exc

    remove_stale_cfgrib_cache(grib_path)
    datasets = cfgrib.open_datasets(str(grib_path), indexpath="")
    for ds in datasets:
        if ds.data_vars:
            return ds
    return None


def extract_data_array(grib_path: Path):
    ds = open_first_dataset(grib_path)
    if ds is None:
        raise ValueError(f"cfgrib found no data variables in {grib_path}")
    var_name = next(iter(ds.data_vars))
    da = ds[var_name]
    data = np.asarray(da.values, dtype=np.float32)
    lats = np.asarray(da.latitude.values, dtype=np.float32)
    lons = np.asarray(da.longitude.values, dtype=np.float32)
    attrs = dict(da.attrs)
    valid = str(da.valid_time.values) if "valid_time" in da.coords else None
    step_hours = (float(da.step.values) / 3.6e12) if "step" in da.coords else None
    ds.close()
    return data, lats, lons, attrs, valid, step_hours


def grib_accumulation_window(grib_path: Path) -> tuple[int, int] | None:
    """Return the GRIB start/end step for an accumulated field, if available."""
    try:
        import eccodes

        with grib_path.open("rb") as handle:
            grib_id = eccodes.codes_grib_new_from_file(handle)
            if grib_id is None:
                return None
            try:
                step_type = str(eccodes.codes_get(grib_id, "stepType"))
                start = int(eccodes.codes_get(grib_id, "startStep"))
                end = int(eccodes.codes_get(grib_id, "endStep"))
            finally:
                eccodes.codes_release(grib_id)
        if step_type != "accum":
            return None
        return start, end
    except Exception:
        return None


def crop_to_nigeria(data: np.ndarray, lats: np.ndarray, lons: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if data.ndim > 2:
        data = np.squeeze(data)
    if data.ndim != 2:
        raise ValueError(f"Expected a 2D grid after squeezing, got shape {data.shape}")

    lons_norm = np.where(lons > 180, lons - 360, lons)
    lat_mask = (lats >= NIGERIA.lat_min) & (lats <= NIGERIA.lat_max)
    lon_mask = (lons_norm >= NIGERIA.lon_min) & (lons_norm <= NIGERIA.lon_max)
    if not lat_mask.any() or not lon_mask.any():
        raise ValueError("Nigeria crop produced no grid cells; check input coordinates")

    lat_idx = np.where(lat_mask)[0]
    lon_idx = np.where(lon_mask)[0]
    cropped = data[np.ix_(lat_idx, lon_idx)]
    return lats[lat_idx], lons_norm[lon_idx], cropped.astype(np.float32)


def convert_units(data: np.ndarray, spec: FieldSpec, source_units: str) -> tuple[np.ndarray, str]:
    units = source_units or "unknown"
    if units == "K" or spec.output_name.startswith(("TMP", "DPT")):
        return data - 273.15, "degC"
    if units == "Pa" or spec.output_name.startswith("PRMSL"):
        return data / 100.0, "hPa"
    if spec.output_name.startswith("APCP"):
        return data, "mm"
    return data, units


def preprocess_field(grib_path: Path, spec: FieldSpec, date: str, cycle: str, fhour: int) -> dict:
    data, lats, lons, attrs, valid, step_hours = extract_data_array(grib_path)
    lat_c, lon_c, data_c = crop_to_nigeria(data, lats, lons)
    source_units = str(attrs.get("units", "unknown"))
    data_c, units = convert_units(data_c, spec, source_units)
    data_c = np.nan_to_num(data_c.astype(np.float32), nan=MISSING)

    meta = {
        "source_file": grib_path.name,
        "source": "NOAA/NCEP GFS 0.25 deg",
        "attribution": "NOAA/NCEP GFS (public domain)",
        "variable": spec.output_name,
        "description": spec.description,
        "units": units,
        "source_units": source_units,
        "grib_name": str(attrs.get("GRIB_name", "")),
        "level_type": spec.level_type,
        "level_value": spec.level_value,
        "date": date,
        "cycle": cycle,
        "run": f"{date}{cycle}",
        "init_time": f"{date[:4]}-{date[4:6]}-{date[6:]}T{cycle}:00:00",
        "forecast_hour": fhour,
        "step_hours": step_hours if step_hours is not None else fhour,
        "valid_time": valid,
        "lat_min": float(lat_c.min()),
        "lat_max": float(lat_c.max()),
        "lon_min": float(lon_c.min()),
        "lon_max": float(lon_c.max()),
        "shape": list(data_c.shape),
        "dtype": "float32",
        "missing_value": MISSING,
        "data_min": float(np.nanmin(data_c)),
        "data_max": float(np.nanmax(data_c)),
        "data_mean": float(np.nanmean(data_c)),
    }

    if spec.output_name.startswith("APCP"):
        window = grib_accumulation_window(grib_path)
        if window is None:
            meta.update({
                "accumulation_start_hour": None,
                "accumulation_end_hour": None,
                "accumulation_hours": None,
                "accumulation_type": "unknown",
            })
        else:
            start, end = window
            meta.update({
                "accumulation_start_hour": start,
                "accumulation_end_hour": end,
                "accumulation_hours": end - start,
                "accumulation_type": (
                    "accumulated since init" if start == 0 else "window accumulation"
                ),
            })

    return {"data": data_c, "meta": meta}


def combine_wind_components(results: dict[str, dict], fhour: int) -> dict[str, dict]:
    combined: dict[str, dict] = {}
    pairs = [("UGRD_10m", "VGRD_10m", "WIND_10m")]
    pairs.extend((f"UGRD_{level}", f"VGRD_{level}", f"WIND_{level}") for level in DEFAULT_PRESSURE_LEVELS)

    for u_key, v_key, out_prefix in pairs:
        if u_key not in results or v_key not in results:
            continue
        u = results[u_key]["data"]
        v = results[v_key]["data"]
        speed = np.sqrt(u**2 + v**2).astype(np.float32)
        direction = (270 - np.degrees(np.arctan2(v, u))) % 360
        base_meta = dict(results[u_key]["meta"])
        combined[f"{out_prefix}_speed"] = {
            "data": speed,
            "meta": {**base_meta, "variable": f"{out_prefix}_speed", "description": f"{out_prefix} wind speed", "units": "m/s"},
        }
        combined[f"{out_prefix}_dir"] = {
            "data": direction.astype(np.float32),
            "meta": {**base_meta, "variable": f"{out_prefix}_dir", "description": f"{out_prefix} wind direction", "units": "degrees"},
        }
    return combined


def save_results(results: dict[str, dict], out_dir: Path, run_tag: str, fhour: int) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for var_name, entry in sorted(results.items()):
        npy_path = out_dir / f"{var_name}_{run_tag}_f{fhour:03d}.npy"
        json_path = npy_path.with_suffix(".json")
        np.save(npy_path, entry["data"])
        json_path.write_text(json.dumps(entry["meta"], indent=2))
        meta = entry["meta"]
        print(
            f"    saved {npy_path.name}: {entry['data'].shape}, "
            f"range [{meta['data_min']:.2f}, {meta['data_max']:.2f}] {meta['units']}"
        )


def build_specs(var_keys: list[str], levels: list[int]) -> list[FieldSpec]:
    specs: list[FieldSpec] = []
    for key in var_keys:
        key = key.upper()
        if key in SURFACE_FIELDS:
            specs.append(SURFACE_FIELDS[key])
        if key in PRESSURE_FIELD_KEYS:
            specs.extend(pressure_field_spec(key, level) for level in levels)
    return specs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", required=True, help="YYYYMMDD")
    ap.add_argument("--cycle", required=True, help="00/06/12/18")
    ap.add_argument("--hours", nargs="+", type=int, required=True, help="Forecast hours to process")
    ap.add_argument("--vars", nargs="+", default=["APCP"], help="GFS variables to process, e.g. APCP TMP RH UGRD VGRD")
    ap.add_argument("--levels", nargs="+", type=int, default=[], help="Pressure levels to process for pressure-level variables")
    ap.add_argument("--out-dir", help="Override output root (default: data/preprocessed/GFS)")
    args = ap.parse_args()

    date = args.date
    cycle = args.cycle.zfill(2)
    run_tag = f"{date}{cycle}"
    raw_base = next((path for path in raw_directories(date, cycle) if path.exists()), None)
    if raw_base is None:
        print("ERROR: Raw data directory not found. Checked:")
        for path in raw_directories(date, cycle):
            print(f"  - {path}")
        print("Run download_gfs.py first.")
        return 1

    specs = build_specs(args.vars, args.levels)
    if not specs:
        print("ERROR: No valid variables requested.")
        print(f"Surface variables: {', '.join(sorted(SURFACE_FIELDS))}")
        print(f"Pressure variables: {', '.join(sorted(PRESSURE_FIELD_KEYS))}")
        return 1

    out_root = Path(args.out_dir).resolve() if args.out_dir else OUT_DIR
    out_dir = out_root / run_tag
    print(f"Processing GFS {date} {cycle}Z from {raw_base} -> {out_dir}")

    any_saved = False
    for fhour in sorted(args.hours):
        print(f"  [f{fhour:03d}]")
        results: dict[str, dict] = {}
        for spec in specs:
            grib_path = find_raw_file(raw_base, spec, fhour)
            if grib_path is None:
                print(f"    missing {spec.raw_var}/{spec.raw_level}")
                continue
            try:
                entry = preprocess_field(grib_path, spec, date, cycle, fhour)
                results[spec.output_name] = entry
            except Exception as exc:
                print(f"    failed {grib_path.name}: {exc}")

        results.update(combine_wind_components(results, fhour))
        if results:
            save_results(results, out_dir, run_tag, fhour)
            any_saved = True

    if not any_saved:
        print("Nothing preprocessed successfully.")
        return 1
    print(f"Done. Output in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())


