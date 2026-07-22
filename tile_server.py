#!/usr/bin/env python3
"""
Nigeria Weather Platform API.

Serves Nigeria-scoped weather tiles, point forecasts, vertical profiles, and a
Kogi precipitation outlook from preprocessed numpy arrays.
"""

from __future__ import annotations

import io
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image

from data_handlers.nigeria_bbox import KOGI, NIGERIA, NIGERIA_CITIES, BBox

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data" / "preprocessed"
STATIC_DIR = PROJECT_ROOT / "static"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
INDEX_HTML = PROJECT_ROOT / "index.html"

TILE_SIZE = 256
MISSING = -9999.0


@dataclass(frozen=True)
class ModelConfig:
    key: str
    name: str
    dirs: tuple[str, ...]


MODELS: dict[str, ModelConfig] = {
    "gfs": ModelConfig("gfs", "GFS 0.25°", ("GFS", "gfs")),
    "ecmwf": ModelConfig("ecmwf", "ECMWF HRES", ("ECMWF", "ecmwf-hres", "ecmwf")),
}

PRESETS: dict[str, dict[str, Any]] = {
    "precip": {"vmin": 0, "vmax": 50, "cmap": "precip", "units": "mm", "label": "Precipitation"},
    "temp_2m": {"vmin": 18, "vmax": 42, "cmap": "temp", "units": "°C", "label": "2m Temperature"},
    "dewpt_2m": {"vmin": 8, "vmax": 28, "cmap": "dewpoint", "units": "°C", "label": "2m Dew Point"},
    "rh_2m": {"vmin": 20, "vmax": 100, "cmap": "humidity", "units": "%", "label": "2m Relative Humidity"},
    "mslp": {"vmin": 996, "vmax": 1020, "cmap": "pressure", "units": "hPa", "label": "Mean Sea Level Pressure"},
    "wind_10m": {"vmin": 0, "vmax": 20, "cmap": "wind", "units": "m/s", "label": "10m Wind Speed"},
    "temp_850": {"vmin": 8, "vmax": 30, "cmap": "temp", "units": "°C", "label": "850 hPa Temperature"},
    "rh_850": {"vmin": 10, "vmax": 100, "cmap": "humidity", "units": "%", "label": "850 hPa Relative Humidity"},
    "hgt_500": {"vmin": 5700, "vmax": 5920, "cmap": "height", "units": "gpm", "label": "500 hPa Height"},
    "cape": {"vmin": 0, "vmax": 3000, "cmap": "cape", "units": "J/kg", "label": "CAPE"},
}

VAR_PATTERNS: dict[str, dict[str, tuple[str, ...]]] = {
    "gfs": {
        "precip": ("APCP_surface", "APCP"),
        "temp_2m": ("TMP_2m",),
        "dewpt_2m": ("DPT_2m",),
        "rh_2m": ("RH_2m",),
        "mslp": ("PRMSL_meanSea", "PRMSL"),
        "wind_10m": ("WIND_10m_speed",),
        "temp_850": ("TMP_850",),
        "rh_850": ("RH_850",),
        "hgt_500": ("HGT_500",),
        "cape": ("CAPE_surface", "CAPE"),
    },
    "ecmwf": {
        "precip": ("tp_surface", "tp"),
        "temp_2m": ("t2m_heightAboveGround_2", "t2m"),
        "dewpt_2m": ("d2m_heightAboveGround_2", "d2m"),
        "rh_2m": ("r2m_heightAboveGround_2", "r2m"),
        "mslp": ("msl_meanSea", "prmsl", "msl"),
        "wind_10m": ("WIND_10m_speed", "wind10m_speed"),
        "temp_850": ("t_isobaricInhPa_850", "t850"),
        "rh_850": ("r_isobaricInhPa_850", "rh850"),
        "hgt_500": ("z_isobaricInhPa_500", "z500"),
        "cape": ("cape_surface", "cape"),
    },
}

PROFILE_VARS = {
    1000: {"temp": ("TMP_1000", "t1000"), "rh": ("RH_1000", "rh1000"), "u": ("UGRD_1000", "u1000"), "v": ("VGRD_1000", "v1000")},
    925: {"temp": ("TMP_925", "t925"), "rh": ("RH_925", "rh925"), "u": ("UGRD_925", "u925"), "v": ("VGRD_925", "v925")},
    850: {"temp": ("TMP_850", "t850"), "rh": ("RH_850", "rh850"), "u": ("UGRD_850", "u850"), "v": ("VGRD_850", "v850")},
    700: {"temp": ("TMP_700", "t700"), "rh": ("RH_700", "rh700"), "u": ("UGRD_700", "u700"), "v": ("VGRD_700", "v700")},
    500: {"temp": ("TMP_500", "t500"), "rh": ("RH_500", "rh500"), "u": ("UGRD_500", "u500"), "v": ("VGRD_500", "v500")},
    300: {"temp": ("TMP_300", "t300"), "rh": ("RH_300", "rh300"), "u": ("UGRD_300", "u300"), "v": ("VGRD_300", "v300")},
    250: {"temp": ("TMP_250", "t250"), "rh": ("RH_250", "rh250"), "u": ("UGRD_250", "u250"), "v": ("VGRD_250", "v250")},
    200: {"temp": ("TMP_200", "t200"), "rh": ("RH_200", "rh200"), "u": ("UGRD_200", "u200"), "v": ("VGRD_200", "v200")},
}


def ramp(stops: list[tuple[float, tuple[int, int, int, int]]]) -> np.ndarray:
    lut = np.zeros((256, 4), dtype=np.uint8)
    for i in range(256):
        t = i / 255
        left = stops[0]
        right = stops[-1]
        for a, b in zip(stops, stops[1:]):
            if a[0] <= t <= b[0]:
                left, right = a, b
                break
        span = right[0] - left[0] or 1
        mix = (t - left[0]) / span
        lut[i] = [round(left[1][j] + (right[1][j] - left[1][j]) * mix) for j in range(4)]
    return lut


LUTS = {
    "precip": ramp([
        (0.00, (255, 255, 255, 0)),
        (0.06, (198, 232, 246, 95)),
        (0.18, (78, 168, 222, 175)),
        (0.38, (25, 92, 190, 220)),
        (0.62, (73, 42, 150, 235)),
        (0.82, (187, 55, 140, 245)),
        (1.00, (255, 238, 110, 255)),
    ]),
    "temp": ramp([
        (0.00, (38, 70, 160, 210)),
        (0.25, (54, 160, 205, 220)),
        (0.50, (241, 224, 95, 225)),
        (0.75, (236, 120, 55, 235)),
        (1.00, (142, 35, 65, 245)),
    ]),
    "dewpoint": ramp([
        (0.00, (90, 65, 150, 210)),
        (0.35, (50, 135, 180, 220)),
        (0.70, (57, 166, 100, 230)),
        (1.00, (235, 214, 92, 245)),
    ]),
    "humidity": ramp([
        (0.00, (177, 116, 66, 205)),
        (0.35, (225, 205, 102, 215)),
        (0.70, (74, 163, 111, 230)),
        (1.00, (42, 93, 166, 245)),
    ]),
    "pressure": ramp([
        (0.00, (70, 102, 190, 210)),
        (0.50, (244, 244, 230, 220)),
        (1.00, (187, 70, 76, 235)),
    ]),
    "wind": ramp([
        (0.00, (230, 238, 221, 150)),
        (0.35, (84, 174, 144, 205)),
        (0.70, (39, 103, 178, 230)),
        (1.00, (99, 50, 138, 245)),
    ]),
    "height": ramp([
        (0.00, (77, 105, 170, 210)),
        (0.50, (95, 175, 136, 220)),
        (1.00, (236, 192, 82, 235)),
    ]),
    "cape": ramp([
        (0.00, (255, 255, 255, 0)),
        (0.22, (239, 213, 85, 185)),
        (0.48, (233, 124, 55, 220)),
        (0.74, (173, 55, 105, 235)),
        (1.00, (72, 38, 130, 245)),
    ]),
}


def tile_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    n = 2**z

    def tile2lon(xt: int) -> float:
        return xt / n * 360.0 - 180.0

    def tile2lat(yt: int) -> float:
        rad = math.atan(math.sinh(math.pi * (1 - 2 * yt / n)))
        return math.degrees(rad)

    lon_min, lon_max = tile2lon(x), tile2lon(x + 1)
    lat_max, lat_min = tile2lat(y), tile2lat(y + 1)
    return lat_min, lat_max, lon_min, lon_max


def parse_step(path: Path) -> int | None:
    for part in path.stem.split("_"):
        if part.startswith("f") and part[1:].isdigit():
            return int(part[1:])
    return None


def candidate_model_dirs(model: str) -> list[Path]:
    return [DATA_DIR / d for d in MODELS[model].dirs if (DATA_DIR / d).exists()]


def latest_run_dir(model: str) -> Path | None:
    runs: list[Path] = []
    for model_dir in candidate_model_dirs(model):
        runs.extend([d for d in model_dir.iterdir() if d.is_dir()])
    return sorted(runs, reverse=True)[0] if runs else None


def run_search_dirs(model: str) -> tuple[Path | None, list[Path]]:
    run_dir = latest_run_dir(model)
    dirs: list[Path] = []
    if run_dir:
        dirs.append(run_dir)
    if model == "gfs":
        dirs.append(DATA_DIR)
    return run_dir, dirs


def find_files(model: str, var: str, step: int | None = None) -> list[Path]:
    if model not in MODELS:
        raise HTTPException(404, f"Unknown model: {model}")
    patterns = VAR_PATTERNS[model].get(var)
    if not patterns:
        return []

    _, dirs = run_search_dirs(model)
    files: list[Path] = []
    for directory in dirs:
        if not directory.exists():
            continue
        for pattern in patterns:
            glob_pattern = f"{pattern}_*f{step:03d}.npy" if step is not None else f"{pattern}_*.npy"
            files.extend(directory.glob(glob_pattern))
            if step is not None:
                direct = directory / f"{pattern}_f{step:03d}.npy"
                if direct.exists():
                    files.append(direct)
    return sorted(set(files), reverse=True)


def find_var_file_by_names(model: str, names: tuple[str, ...], step: int) -> Path | None:
    run_dir, dirs = run_search_dirs(model)
    for directory in dirs:
        if not directory.exists():
            continue
        for name in names:
            candidates = [
                directory / f"{name}_{run_dir.name}_f{step:03d}.npy" if run_dir else None,
                directory / f"{name}_f{step:03d}.npy",
            ]
            candidates.extend(directory.glob(f"{name}_*f{step:03d}.npy"))
            for path in candidates:
                if path and path.exists():
                    return path
    return None


def load_file(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    data = np.load(path)
    meta_path = path.with_suffix(".json")
    meta: dict[str, Any] = {}
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
    return np.asarray(data, dtype=np.float32), meta


def load_step_data(model: str, var: str, step: int) -> tuple[np.ndarray, dict[str, Any]] | None:
    files = find_files(model, var, step)
    if not files:
        return None
    return load_file(files[0])


def data_bounds(meta: dict[str, Any]) -> BBox:
    return BBox(
        float(meta.get("lat_min", NIGERIA.lat_min)),
        float(meta.get("lat_max", NIGERIA.lat_max)),
        float(meta.get("lon_min", NIGERIA.lon_min)),
        float(meta.get("lon_max", NIGERIA.lon_max)),
    )


def apply_colormap(data: np.ndarray, vmin: float, vmax: float, cmap: str) -> np.ndarray:
    rgba = np.zeros((*data.shape, 4), dtype=np.uint8)
    valid = np.isfinite(data) & (data != MISSING)
    if not valid.any():
        return rgba
    denom = vmax - vmin or 1
    idx = (np.clip((data - vmin) / denom, 0, 1) * 255).astype(np.uint8)
    rgba[valid] = LUTS.get(cmap, LUTS["humidity"])[idx[valid]]
    return rgba


def sample_grid(data: np.ndarray, meta: dict[str, Any], lat: float, lon: float) -> float | None:
    if data.ndim == 3:
        data = data[0]
    bounds = data_bounds(meta)
    if not bounds.contains(lat, lon):
        return None
    nrows, ncols = data.shape[-2:]
    lats = np.linspace(bounds.lat_max, bounds.lat_min, nrows)
    lons = np.linspace(bounds.lon_min, bounds.lon_max, ncols)
    row = int(np.clip(np.searchsorted(lats[::-1], lat), 0, nrows - 1))
    row = nrows - row - 1
    col = int(np.clip(np.searchsorted(lons, lon), 0, ncols - 1))
    value = float(data[row, col])
    if value == MISSING or not math.isfinite(value):
        return None
    return value


def valid_time(meta: dict[str, Any], step: int) -> str:
    raw = meta.get("valid_time")
    if raw:
        return str(raw)
    date = str(meta.get("date", ""))
    cycle = str(meta.get("cycle", "00")).zfill(2)
    if len(date) == 8:
        try:
            run = datetime.strptime(f"{date}{cycle}", "%Y%m%d%H")
            return (run + timedelta(hours=step)).isoformat(timespec="hours")
        except ValueError:
            pass
    return f"+{step}h"


def available_steps(model: str, var: str) -> list[int]:
    steps = {step for f in find_files(model, var) if (step := parse_step(f)) is not None}
    return sorted(steps)


def available_variables(model: str) -> dict[str, dict[str, Any]]:
    variables: dict[str, dict[str, Any]] = {}
    for var in VAR_PATTERNS[model]:
        files = find_files(model, var)
        if not files:
            continue
        _, meta = load_file(files[0])
        preset = PRESETS.get(var, {})
        units = preset.get("units", meta.get("units", ""))
        variables[var] = {
            "label": preset.get("label", var),
            "units": units,
            "steps": available_steps(model, var),
            "preset": preset,
        }
    return variables


def kogi_mask(data: np.ndarray, meta: dict[str, Any]) -> np.ndarray:
    bounds = data_bounds(meta)
    nrows, ncols = data.shape[-2:]
    lats = np.linspace(bounds.lat_max, bounds.lat_min, nrows)
    lons = np.linspace(bounds.lon_min, bounds.lon_max, ncols)
    lat_mask = (lats >= KOGI.lat_min) & (lats <= KOGI.lat_max)
    lon_mask = (lons >= KOGI.lon_min) & (lons <= KOGI.lon_max)
    if not lat_mask.any() or not lon_mask.any():
        return np.array([], dtype=np.float32)
    region = data[np.ix_(lat_mask, lon_mask)]
    return region[np.isfinite(region) & (region != MISSING)]


def response_index() -> FileResponse | dict[str, str]:
    if (TEMPLATES_DIR / "index.html").exists():
        return FileResponse(TEMPLATES_DIR / "index.html")
    if INDEX_HTML.exists():
        return FileResponse(INDEX_HTML)
    return {"message": "Nigeria Weather Platform API", "docs": "/docs"}


app = FastAPI(title="Nigeria Weather Platform")

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
@app.get("/weather-maps")
@app.get("/point-forecast")
@app.get("/kogi-outlook")
def index():
    return response_index()


@app.get("/api/health")
def api_health():
    return {"ok": True, "region": NIGERIA.to_dict(), "kogi": KOGI.to_dict()}


@app.get("/api/models")
def api_models():
    result = {}
    for key, info in MODELS.items():
        run, _ = run_search_dirs(key)
        variables = available_variables(key)
        if variables:
            result[key] = {
                "name": info.name,
                "run": run.name if run else "legacy-flat",
                "variables": sorted(variables),
            }
    return result


@app.get("/api/variables")
def api_variables(model: str = Query("gfs")):
    if model not in MODELS:
        raise HTTPException(404, f"Unknown model: {model}")
    variables = available_variables(model)
    if not variables:
        raise HTTPException(404, f"No preprocessed data found for {model}")
    return {"model": model, "variables": variables}


@app.get("/api/steps")
def api_steps(model: str = Query("gfs"), var: str = Query("precip")):
    steps = available_steps(model, var)
    if not steps:
        raise HTTPException(404, f"No steps found for {model}/{var}")
    step_rows = []
    for step in steps:
        loaded = load_step_data(model, var, step)
        meta = loaded[1] if loaded else {}
        step_rows.append({"step": step, "label": f"+{step}h", "valid_time": valid_time(meta, step)})
    return {
        "model": model,
        "variable": var,
        "steps": step_rows,
    }


@app.get("/api/cities")
def api_cities():
    return {
        key: {"name": key.replace("_", " ").title(), "lat": lat, "lon": lon}
        for key, (lat, lon) in NIGERIA_CITIES.items()
    }


@app.get("/api/scale")
def api_scale(model: str = Query("gfs"), var: str = Query("precip")):
    preset = PRESETS.get(var, PRESETS["precip"])
    return {
        "model": model,
        "variable": var,
        "vmin": preset["vmin"],
        "vmax": preset["vmax"],
        "units": preset["units"],
        "cmap": preset["cmap"],
        "label": preset["label"],
    }


@app.get("/tiles/{model}/{var}/{step}/{z}/{x}/{y}.png")
def get_tile(
    model: str,
    var: str,
    step: int,
    z: int,
    x: int,
    y: int,
    vmin: float | None = None,
    vmax: float | None = None,
    cmap: str | None = None,
):
    loaded = load_step_data(model, var, step)
    if loaded is None:
        raise HTTPException(404, f"No data for {model}/{var}/f{step:03d}")
    data, meta = loaded
    if data.ndim == 3:
        data = data[0]

    preset = PRESETS.get(var, PRESETS["precip"])
    _vmin = float(vmin if vmin is not None else preset["vmin"])
    _vmax = float(vmax if vmax is not None else preset["vmax"])
    _cmap = cmap or preset["cmap"]

    lat_min, lat_max, lon_min, lon_max = tile_bounds(z, x, y)
    bounds = data_bounds(meta)
    if lat_max < bounds.lat_min or lat_min > bounds.lat_max or lon_max < bounds.lon_min or lon_min > bounds.lon_max:
        img = Image.new("RGBA", (TILE_SIZE, TILE_SIZE), (0, 0, 0, 0))
    else:
        nrows, ncols = data.shape
        source_lats = np.linspace(bounds.lat_max, bounds.lat_min, nrows)
        source_lons = np.linspace(bounds.lon_min, bounds.lon_max, ncols)
        tile_lats = np.linspace(lat_max, lat_min, TILE_SIZE)
        tile_lons = np.linspace(lon_min, lon_max, TILE_SIZE)
        row_idx = nrows - np.searchsorted(source_lats[::-1], tile_lats) - 1
        col_idx = np.searchsorted(source_lons, tile_lons)
        row_idx = np.clip(row_idx, 0, nrows - 1)
        col_idx = np.clip(col_idx, 0, ncols - 1)
        tile_data = data[np.ix_(row_idx, col_idx)]
        img = Image.fromarray(apply_colormap(tile_data, _vmin, _vmax, _cmap), "RGBA")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@app.get("/api/inspect/{model}/{var}/{step}")
def api_inspect(model: str, var: str, step: int, lat: float = Query(...), lon: float = Query(...)):
    loaded = load_step_data(model, var, step)
    if loaded is None:
        raise HTTPException(404, f"No data for {model}/{var}/f{step:03d}")
    data, meta = loaded
    value = sample_grid(data, meta, lat, lon)
    if value is None:
        raise HTTPException(400, "Point outside data bounds or missing")
    preset = PRESETS.get(var, {})
    return {
        "model": model,
        "variable": var,
        "step": step,
        "lat": lat,
        "lon": lon,
        "value": value,
        "units": preset.get("units", meta.get("units", "")),
        "valid_time": valid_time(meta, step),
    }


@app.get("/api/meteogram")
def api_meteogram(model: str = Query("gfs"), lat: float = Query(...), lon: float = Query(...)):
    series = []
    variables = ["precip", "temp_2m", "dewpt_2m", "rh_2m", "wind_10m"]
    all_steps = sorted({s for var in variables for s in available_steps(model, var)})
    if not all_steps:
        raise HTTPException(404, f"No meteogram data found for {model}")
    for step in all_steps:
        row: dict[str, Any] = {"step": step}
        for var in variables:
            loaded = load_step_data(model, var, step)
            if loaded is None:
                row[var] = None
                continue
            data, meta = loaded
            row[var] = sample_grid(data, meta, lat, lon)
            row["valid_time"] = valid_time(meta, step)
        series.append(row)
    return {"model": model, "lat": lat, "lon": lon, "series": series}


@app.get("/api/profile")
def api_profile(model: str = Query("gfs"), step: int = Query(0), lat: float = Query(...), lon: float = Query(...)):
    levels = []
    for pressure, fields in PROFILE_VARS.items():
        row: dict[str, Any] = {"pressure": pressure}
        found = False
        for field, names in fields.items():
            path = find_var_file_by_names(model, names, step)
            if not path:
                row[field] = None
                continue
            data, meta = load_file(path)
            row[field] = sample_grid(data, meta, lat, lon)
            found = found or row[field] is not None
        if found:
            levels.append(row)
    if not levels:
        raise HTTPException(404, f"No profile data found for {model}/f{step:03d}")
    return {"model": model, "step": step, "lat": lat, "lon": lon, "levels": levels}


@app.get("/api/skewt")
def api_skewt(model: str = Query("gfs"), step: int = Query(0), lat: float = Query(...), lon: float = Query(...)):
    profile = api_profile(model=model, step=step, lat=lat, lon=lon)
    for level in profile["levels"]:
        temp = level.get("temp")
        rh = level.get("rh")
        if temp is None or rh is None or rh <= 0:
            level["dewpoint"] = None
            continue
        # Magnus approximation from temperature and relative humidity.
        a, b = 17.625, 243.04
        gamma = math.log(max(rh, 1) / 100) + (a * temp) / (b + temp)
        level["dewpoint"] = (b * gamma) / (a - gamma)
    return profile


@app.get("/api/kogi-outlook")
def api_kogi_outlook(model: str = Query("gfs")):
    steps = available_steps(model, "precip")
    if not steps:
        raise HTTPException(404, f"No precipitation data found for {model}")
    outlook = []
    for step in steps:
        loaded = load_step_data(model, "precip", step)
        if loaded is None:
            continue
        data, meta = loaded
        if data.ndim == 3:
            data = data[0]
        values = kogi_mask(data, meta)
        if values.size == 0:
            continue
        mean = float(np.nanmean(values))
        max_value = float(np.nanmax(values))
        if max_value >= 50:
            risk = "extreme"
        elif max_value >= 25:
            risk = "high"
        elif max_value >= 10:
            risk = "moderate"
        elif max_value >= 1:
            risk = "low"
        else:
            risk = "minimal"
        outlook.append({
            "step": step,
            "valid_time": valid_time(meta, step),
            "mean_mm": mean,
            "max_mm": max_value,
            "risk": risk,
        })
    return {"model": model, "region": "Kogi State", "bbox": KOGI.to_dict(), "outlook": outlook}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("tile_server:app", host="0.0.0.0", port=8000, reload=True)
