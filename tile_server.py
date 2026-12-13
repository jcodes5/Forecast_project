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
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image

from data_handlers.nigeria_bbox import KOGI, KOGI_TOWNS, NIGERIA, NIGERIA_CITIES, BBox

PROJECT_ROOT = Path(__file__).resolve().parent


def _data_dir_from_env() -> Path:
    configured = os.environ.get("FORECAST_DATA_DIR")
    if not configured:
        return PROJECT_ROOT / "data" / "preprocessed"
    path = Path(configured).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


DATA_DIR = _data_dir_from_env()
STATIC_DIR = PROJECT_ROOT / "static"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
INDEX_HTML = PROJECT_ROOT / "index.html"

TILE_SIZE = 256
MISSING = -9999.0

KOGI_RISK_THRESHOLDS = [
    {"risk": "minimal", "label": "Minimal", "min_mm": 0.0, "max_mm": 1.0},
    {"risk": "low", "label": "Low", "min_mm": 1.0, "max_mm": 10.0},
    {"risk": "moderate", "label": "Moderate", "min_mm": 10.0, "max_mm": 25.0},
    {"risk": "high", "label": "High", "min_mm": 25.0, "max_mm": 60.0},
    {"risk": "extreme", "label": "Extreme", "min_mm": 60.0, "max_mm": None},
]
KOGI_RISK_RANK = {"minimal": 0, "low": 1, "moderate": 2, "high": 3, "extreme": 4}


@dataclass(frozen=True)
class ModelConfig:
    key: str
    name: str
    dirs: tuple[str, ...]


MODELS: dict[str, ModelConfig] = {
    "gfs": ModelConfig("gfs", "GFS 0.25 deg", ("GFS", "gfs")),
    "ecmwf": ModelConfig("ecmwf", "ECMWF HRES", ("ECMWF", "ecmwf-hres", "ecmwf")),
}

MODEL_ATTRIBUTION = {
    "gfs": "NOAA/NCEP GFS 0.25 deg (public domain)",
    "ecmwf": "ECMWF HRES Open Data (CC BY 4.0)",
}

RUN_TAG_RE = re.compile(r"^\d{10}$")

PRESETS: dict[str, dict[str, Any]] = {
    "precip": {"vmin": 0, "vmax": 50, "cmap": "precip", "units": "mm", "label": "Accumulated precipitation"},
    "temp_2m": {"vmin": 18, "vmax": 42, "cmap": "temp", "units": "degC", "label": "2m Temperature"},
    "dewpt_2m": {"vmin": 8, "vmax": 28, "cmap": "dewpoint", "units": "degC", "label": "2m Dew Point"},
    "rh_2m": {"vmin": 20, "vmax": 100, "cmap": "humidity", "units": "%", "label": "2m Relative Humidity"},
    "mslp": {"vmin": 996, "vmax": 1020, "cmap": "pressure", "units": "hPa", "label": "Mean Sea Level Pressure"},
    "wind_10m": {"vmin": 0, "vmax": 20, "cmap": "wind", "units": "m/s", "label": "10m Wind Speed"},
    "temp_850": {"vmin": 8, "vmax": 30, "cmap": "temp", "units": "degC", "label": "850 hPa Temperature"},
    "rh_850": {"vmin": 10, "vmax": 100, "cmap": "humidity", "units": "%", "label": "850 hPa Relative Humidity"},
    "hgt_500": {"vmin": 5700, "vmax": 5920, "cmap": "height", "units": "gpm", "label": "500 hPa Height"},
    "cape": {"vmin": 0, "vmax": 3000, "cmap": "cape", "units": "J/kg", "label": "CAPE"},
}

CONTOUR_STYLES: dict[str, dict[str, Any]] = {
    "precip": {"color": "#1e88e5", "label_stride": 12, "stroke_width": 1.25},
    "mslp": {"color": "#111111", "label_stride": 3, "stroke_width": 1.45},
    "temp_2m": {"color": "#e53935", "label_stride": 5, "stroke_width": 1.25},
    "dewpt_2m": {"color": "#2e8b57", "label_stride": 5, "stroke_width": 1.25},
    "temp_850": {"color": "#ef6c00", "label_stride": 5, "stroke_width": 1.25},
    "rh_2m": {"color": "#00897b", "label_stride": 6, "stroke_width": 1.2},
    "rh_850": {"color": "#00897b", "label_stride": 6, "stroke_width": 1.2},
    "hgt_500": {"color": "#5e35b1", "label_stride": 3, "stroke_width": 1.35},
    "wind_10m": {"color": "#546e7a", "label_stride": 6, "stroke_width": 1.2},
    "cape": {"color": "#f9a825", "label_stride": 6, "stroke_width": 1.2},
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
    1000: {"temp": ("TMP_1000", "t1000"), "rh": ("RH_1000", "rh1000"), "u": ("UGRD_1000", "u1000"), "v": ("VGRD_1000", "v1000"), "hgt": ("HGT_1000", "z1000")},
    925: {"temp": ("TMP_925", "t925"), "rh": ("RH_925", "rh925"), "u": ("UGRD_925", "u925"), "v": ("VGRD_925", "v925"), "hgt": ("HGT_925", "z925")},
    850: {"temp": ("TMP_850", "t850"), "rh": ("RH_850", "rh850"), "u": ("UGRD_850", "u850"), "v": ("VGRD_850", "v850"), "hgt": ("HGT_850", "z850")},
    700: {"temp": ("TMP_700", "t700"), "rh": ("RH_700", "rh700"), "u": ("UGRD_700", "u700"), "v": ("VGRD_700", "v700"), "hgt": ("HGT_700", "z700")},
    500: {"temp": ("TMP_500", "t500"), "rh": ("RH_500", "rh500"), "u": ("UGRD_500", "u500"), "v": ("VGRD_500", "v500"), "hgt": ("HGT_500", "z500")},
    300: {"temp": ("TMP_300", "t300"), "rh": ("RH_300", "rh300"), "u": ("UGRD_300", "u300"), "v": ("VGRD_300", "v300"), "hgt": ("HGT_300", "z300")},
    250: {"temp": ("TMP_250", "t250"), "rh": ("RH_250", "rh250"), "u": ("UGRD_250", "u250"), "v": ("VGRD_250", "v250"), "hgt": ("HGT_250", "z250")},
    200: {"temp": ("TMP_200", "t200"), "rh": ("RH_200", "rh200"), "u": ("UGRD_200", "u200"), "v": ("VGRD_200", "v200"), "hgt": ("HGT_200", "z200")},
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


RAMP_STOPS: dict[str, list[tuple[float, tuple[int, int, int, int]]]] = {
    "precip": [
        (0.00, (255, 255, 255, 0)),
        (0.06, (198, 232, 246, 95)),
        (0.18, (78, 168, 222, 175)),
        (0.38, (25, 92, 190, 220)),
        (0.62, (73, 42, 150, 235)),
        (0.82, (187, 55, 140, 245)),
        (1.00, (255, 238, 110, 255)),
    ],
    "temp": [
        (0.00, (38, 70, 160, 210)),
        (0.25, (54, 160, 205, 220)),
        (0.50, (241, 224, 95, 225)),
        (0.75, (236, 120, 55, 235)),
        (1.00, (142, 35, 65, 245)),
    ],
    "dewpoint": [
        (0.00, (90, 65, 150, 210)),
        (0.35, (50, 135, 180, 220)),
        (0.70, (57, 166, 100, 230)),
        (1.00, (235, 214, 92, 245)),
    ],
    "humidity": [
        (0.00, (177, 116, 66, 205)),
        (0.35, (225, 205, 102, 215)),
        (0.70, (74, 163, 111, 230)),
        (1.00, (42, 93, 166, 245)),
    ],
    "pressure": [
        (0.00, (70, 102, 190, 210)),
        (0.50, (244, 244, 230, 220)),
        (1.00, (187, 70, 76, 235)),
    ],
    "wind": [
        (0.00, (230, 238, 221, 150)),
        (0.35, (84, 174, 144, 205)),
        (0.70, (39, 103, 178, 230)),
        (1.00, (99, 50, 138, 245)),
    ],
    "height": [
        (0.00, (77, 105, 170, 210)),
        (0.50, (95, 175, 136, 220)),
        (1.00, (236, 192, 82, 235)),
    ],
    "cape": [
        (0.00, (255, 255, 255, 0)),
        (0.22, (239, 213, 85, 185)),
        (0.48, (233, 124, 55, 220)),
        (0.74, (173, 55, 105, 235)),
        (1.00, (72, 38, 130, 245)),
    ],
}

LUTS = {name: ramp(stops) for name, stops in RAMP_STOPS.items()}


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


def model_run_dirs(model: str) -> list[Path]:
    runs: list[Path] = []
    for model_dir in candidate_model_dirs(model):
        runs.extend(
            child
            for child in model_dir.iterdir()
            if child.is_dir() and RUN_TAG_RE.match(child.name)
        )
    return sorted(runs, key=lambda path: path.name, reverse=True)


def latest_run_dir(model: str) -> Path | None:
    """Return one published run; every request is pinned to this run."""
    runs = model_run_dirs(model)
    complete = [run for run in runs if (run / ".complete").exists()]
    if complete:
        return complete[0]
    if not runs:
        return None
    # Legacy/manual runs have no .complete marker. Prefer the run with the
    # widest field coverage so a partial newer directory cannot break the app.
    return max(runs, key=lambda run: (len(list(run.glob("*.npy"))), run.name))


def run_search_dirs(model: str) -> tuple[Path | None, list[Path]]:
    run_dir = latest_run_dir(model)
    if run_dir is not None:
        return run_dir, [run_dir]
    if model == "gfs" and DATA_DIR.exists():
        return None, [DATA_DIR]
    return None, []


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


def nearest_grid_cell(
    meta: dict[str, Any], lat: float, lon: float, shape: tuple[int, int]
) -> tuple[int, int, float, float]:
    bounds = data_bounds(meta)
    nrows, ncols = shape
    lats = np.linspace(bounds.lat_max, bounds.lat_min, nrows)
    lons = np.linspace(bounds.lon_min, bounds.lon_max, ncols)
    row = int(np.abs(lats - lat).argmin())
    col = int(np.abs(lons - lon).argmin())
    return row, col, float(lats[row]), float(lons[col])


def sample_grid(data: np.ndarray, meta: dict[str, Any], lat: float, lon: float) -> float | None:
    if data.ndim == 3:
        data = data[0]
    bounds = data_bounds(meta)
    if not bounds.contains(lat, lon):
        return None
    row, col, _, _ = nearest_grid_cell(meta, lat, lon, data.shape)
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


def run_init_time(meta: dict[str, Any]) -> str | None:
    raw = meta.get("init_time")
    if raw:
        return str(raw)
    date = str(meta.get("date", ""))
    cycle = str(meta.get("cycle", "00")).zfill(2)
    if len(date) == 8:
        try:
            return datetime.strptime(f"{date}{cycle}", "%Y%m%d%H").isoformat(
                timespec="minutes"
            )
        except ValueError:
            return None
    return None


def run_tag_init_time(run_tag: str) -> str | None:
    if not RUN_TAG_RE.match(run_tag):
        return None
    try:
        return datetime.strptime(run_tag, "%Y%m%d%H").isoformat(timespec="minutes")
    except ValueError:
        return None


def accumulation_info(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "start_hour": meta.get("accumulation_start_hour"),
        "end_hour": meta.get("accumulation_end_hour"),
        "hours": meta.get("accumulation_hours"),
        "type": meta.get("accumulation_type"),
    }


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


def kogi_risk_for_mm(value_mm: float | None) -> str:
    if value_mm is None or not math.isfinite(value_mm):
        return "minimal"
    if value_mm >= 60:
        return "extreme"
    if value_mm >= 25:
        return "high"
    if value_mm >= 10:
        return "moderate"
    if value_mm >= 1:
        return "low"
    return "minimal"


def kogi_town_values(data: np.ndarray, meta: dict[str, Any]) -> list[dict[str, Any]]:
    towns = []
    for key, town in KOGI_TOWNS.items():
        value = sample_grid(data, meta, town["lat"], town["lon"])
        towns.append({
            "key": key,
            "name": town["name"],
            "lat": town["lat"],
            "lon": town["lon"],
            "rain_mm": value,
            "risk": kogi_risk_for_mm(value),
        })
    return towns

def grid_lat_lons(meta: dict[str, Any], shape: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    bounds = data_bounds(meta)
    nrows, ncols = shape
    return (
        np.linspace(bounds.lat_max, bounds.lat_min, nrows),
        np.linspace(bounds.lon_min, bounds.lon_max, ncols),
    )


def contour_levels_for(var: str, data: np.ndarray) -> list[float]:
    valid = data[np.isfinite(data) & (data != MISSING)]
    if not valid.size:
        return []

    data_min = float(np.nanmin(valid))
    data_max = float(np.nanmax(valid))
    if data_max <= data_min:
        return []

    fixed_levels = {
        "precip": [5, 10, 25, 50],
        "cape": [250, 500, 1000, 1500, 2000, 3000],
    }
    if var in fixed_levels:
        return [float(level) for level in fixed_levels[var] if data_min <= level <= data_max]

    intervals = {
        "temp_2m": 2,
        "dewpt_2m": 2,
        "temp_850": 2,
        "mslp": 2,
        "hgt_500": 60,
        "rh_2m": 10,
        "rh_850": 10,
        "wind_10m": 5,
    }
    interval = intervals.get(var)
    if interval is None:
        preset = PRESETS.get(var, {})
        vmin = float(preset.get("vmin", np.nanpercentile(valid, 10)))
        vmax = float(preset.get("vmax", np.nanpercentile(valid, 90)))
        if vmax <= vmin:
            return []
        return [round(float(x), 2) for x in np.linspace(vmin, vmax, 7)[1:-1]]

    first = math.ceil(data_min / interval) * interval
    last = math.floor(data_max / interval) * interval
    if last < first:
        return []
    levels = list(np.arange(first, last + interval * 0.5, interval, dtype=float))
    if len(levels) > 14:
        step = math.ceil(len(levels) / 14)
        levels = levels[::step]
    return [round(float(level), 2) for level in levels]


def edge_crossing(level: float, a: float, b: float, pa: tuple[float, float], pb: tuple[float, float]) -> tuple[float, float] | None:
    if not (math.isfinite(a) and math.isfinite(b)) or a == MISSING or b == MISSING or a == b:
        return None
    if not ((a < level <= b) or (b < level <= a)):
        return None
    t = (level - a) / (b - a)
    return (pa[0] + t * (pb[0] - pa[0]), pa[1] + t * (pb[1] - pa[1]))


def make_contour_segments(data: np.ndarray, meta: dict[str, Any], levels: list[float]) -> list[dict[str, Any]]:
    if data.ndim == 3:
        data = data[0]
    nrows, ncols = data.shape
    lats, lons = grid_lat_lons(meta, (nrows, ncols))
    contours: list[dict[str, Any]] = []
    for level in levels:
        segments: list[list[list[float]]] = []
        for r in range(nrows - 1):
            lat0, lat1 = float(lats[r]), float(lats[r + 1])
            for c in range(ncols - 1):
                lon0, lon1 = float(lons[c]), float(lons[c + 1])
                v00 = float(data[r, c])
                v01 = float(data[r, c + 1])
                v11 = float(data[r + 1, c + 1])
                v10 = float(data[r + 1, c])
                p00 = (lon0, lat0)
                p01 = (lon1, lat0)
                p11 = (lon1, lat1)
                p10 = (lon0, lat1)
                points = [
                    edge_crossing(level, v00, v01, p00, p01),
                    edge_crossing(level, v01, v11, p01, p11),
                    edge_crossing(level, v11, v10, p11, p10),
                    edge_crossing(level, v10, v00, p10, p00),
                ]
                hits = [point for point in points if point is not None]
                if len(hits) == 2:
                    segments.append([[hits[0][0], hits[0][1]], [hits[1][0], hits[1][1]]])
                elif len(hits) == 4:
                    segments.append([[hits[0][0], hits[0][1]], [hits[1][0], hits[1][1]]])
                    segments.append([[hits[2][0], hits[2][1]], [hits[3][0], hits[3][1]]])
        contours.append({"level": level, "segments": segments})
    return contours


def wind_component_names(model: str, level: str) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    level = str(level or "10m").lower()
    if level in {"10", "10m", "surface"}:
        if model == "gfs":
            return ("UGRD_10m",), ("VGRD_10m",), "10m"
        return ("u10", "10u", "u10m"), ("v10", "10v", "v10m"), "10m"

    try:
        pressure = int(level.replace("hpa", ""))
    except ValueError as exc:
        raise ValueError(f"Unsupported wind level: {level}") from exc
    if pressure not in PROFILE_VARS:
        raise ValueError(f"Unsupported wind level: {level}")
    if model == "gfs":
        return (f"UGRD_{pressure}",), (f"VGRD_{pressure}",), f"{pressure} hPa"
    return (f"u{pressure}", f"u_isobaricInhPa_{pressure}"), (f"v{pressure}", f"v_isobaricInhPa_{pressure}"), f"{pressure} hPa"


def load_wind_components(model: str, step: int, level: str = "10m") -> tuple[np.ndarray, np.ndarray, dict[str, Any], str] | None:
    try:
        u_names, v_names, label = wind_component_names(model, level)
    except ValueError:
        return None
    u_path = find_var_file_by_names(model, u_names, step)
    v_path = find_var_file_by_names(model, v_names, step)
    if u_path and v_path:
        u, meta = load_file(u_path)
        v, _ = load_file(v_path)
        return u, v, meta, label
    return None

def sample_wind_points(u: np.ndarray, v: np.ndarray, meta: dict[str, Any], density: int) -> list[dict[str, float]]:
    if u.ndim == 3:
        u = u[0]
    if v.ndim == 3:
        v = v[0]
    nrows, ncols = u.shape
    lats, lons = grid_lat_lons(meta, (nrows, ncols))
    row_step = max(1, math.ceil(nrows / density))
    col_step = max(1, math.ceil(ncols / density))
    points: list[dict[str, float]] = []
    for r in range(0, nrows, row_step):
        for c in range(0, ncols, col_step):
            uu = float(u[r, c])
            vv = float(v[r, c])
            if not (math.isfinite(uu) and math.isfinite(vv)) or uu == MISSING or vv == MISSING:
                continue
            speed = math.sqrt(uu * uu + vv * vv)
            direction = (270 - math.degrees(math.atan2(vv, uu))) % 360
            points.append({"lat": float(lats[r]), "lon": float(lons[c]), "u": uu, "v": vv, "speed": speed, "direction": direction})
    return points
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
            run_name = run.name if run else "legacy-flat"
            result[key] = {
                "name": info.name,
                "run": run_name,
                "init_time": run_tag_init_time(run_name),
                "attribution": MODEL_ATTRIBUTION[key],
                "pinned": run is not None,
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
    if model not in MODELS:
        raise HTTPException(404, f"Unknown model: {model}")
    steps = available_steps(model, var)
    if not steps:
        raise HTTPException(404, f"No steps found for {model}/{var}")
    step_rows = []
    first_meta: dict[str, Any] = {}
    for step in steps:
        loaded = load_step_data(model, var, step)
        meta = loaded[1] if loaded else {}
        if not first_meta:
            first_meta = meta
        step_rows.append({
            "step": step,
            "label": f"+{step}h",
            "valid_time": valid_time(meta, step),
            "accumulation": accumulation_info(meta),
        })
    return {
        "model": model,
        "variable": var,
        "run": first_meta.get("run"),
        "init_time": run_init_time(first_meta),
        "attribution": MODEL_ATTRIBUTION[model],
        "sampling": "nearest_grid_cell",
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
    stops = RAMP_STOPS.get(preset["cmap"], RAMP_STOPS["humidity"])
    return {
        "model": model,
        "variable": var,
        "vmin": preset["vmin"],
        "vmax": preset["vmax"],
        "units": preset["units"],
        "cmap": preset["cmap"],
        "label": preset["label"],
        "stops": [{"t": t, "rgba": list(rgba)} for t, rgba in stops],
    }



@app.get("/api/contours/{model}/{var}/{step}")
def api_contours(
    model: str,
    var: str,
    step: int,
    levels: str | None = Query(None, description="Comma-separated contour levels"),
):
    loaded = load_step_data(model, var, step)
    if loaded is None:
        raise HTTPException(404, f"No data for {model}/{var}/f{step:03d}")
    data, meta = loaded
    if data.ndim == 3:
        data = data[0]
    if levels:
        try:
            contour_levels = [float(part.strip()) for part in levels.split(",") if part.strip()]
        except ValueError as exc:
            raise HTTPException(400, "levels must be comma-separated numbers") from exc
    else:
        contour_levels = contour_levels_for(var, data)
    if not contour_levels:
        raise HTTPException(404, "No contour levels available for this field")
    return {
        "model": model,
        "variable": var,
        "step": step,
        "units": PRESETS.get(var, {}).get("units", meta.get("units", "")),
        "style": CONTOUR_STYLES.get(var, {"color": "#eef4f8", "label_stride": 5, "stroke_width": 1.25}),
        "contours": make_contour_segments(data, meta, contour_levels),
    }


@app.get("/api/wind-barbs/{model}/{step}")
def api_wind_barbs(model: str, step: int, density: int = Query(18, ge=6, le=36), level: str = Query("10m")):
    loaded = load_wind_components(model, step, level)
    if loaded is None:
        raise HTTPException(404, f"No wind components found for {model}/f{step:03d} at {level}")
    u, v, meta, label = loaded
    return {
        "model": model,
        "step": step,
        "level": level,
        "label": label,
        "units": "m/s",
        "points": sample_wind_points(u, v, meta, density),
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
        row_idx = np.abs(source_lats[:, None] - tile_lats[None, :]).argmin(axis=0)
        col_idx = np.abs(source_lons[:, None] - tile_lons[None, :]).argmin(axis=0)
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
    shape = data.shape[-2:]
    _, _, grid_lat, grid_lon = nearest_grid_cell(meta, lat, lon, shape)
    return {
        "model": model,
        "variable": var,
        "step": step,
        "lat": lat,
        "lon": lon,
        "grid_lat": grid_lat,
        "grid_lon": grid_lon,
        "sampling": "nearest_grid_cell",
        "value": value,
        "units": preset.get("units", meta.get("units", "")),
        "run": meta.get("run"),
        "init_time": run_init_time(meta),
        "valid_time": valid_time(meta, step),
        "accumulation": accumulation_info(meta),
        "attribution": MODEL_ATTRIBUTION.get(model),
    }


@app.get("/api/meteogram")
def api_meteogram(model: str = Query("gfs"), lat: float = Query(...), lon: float = Query(...)):
    if model not in MODELS:
        raise HTTPException(404, f"Unknown model: {model}")
    series = []
    first_meta: dict[str, Any] | None = None
    grid_cell: dict[str, float] | None = None
    variables = ["precip", "temp_2m", "dewpt_2m", "rh_2m", "wind_10m"]
    all_steps = sorted({s for var in variables for s in available_steps(model, var)})
    if not all_steps:
        raise HTTPException(404, f"No meteogram data found for {model}")
    for step in all_steps:
        row: dict[str, Any] = {"step": step, "precip_accumulation": None}
        for var in variables:
            loaded = load_step_data(model, var, step)
            if loaded is None:
                row[var] = None
                continue
            data, meta = loaded
            if first_meta is None:
                first_meta = meta
            if grid_cell is None:
                _, _, grid_lat, grid_lon = nearest_grid_cell(
                    meta, lat, lon, data.shape[-2:]
                )
                grid_cell = {
                    "lat": grid_lat,
                    "lon": grid_lon,
                    "method": "nearest_grid_cell",
                }
            row[var] = sample_grid(data, meta, lat, lon)
            row["valid_time"] = valid_time(meta, step)
            if var == "precip":
                row["precip_accumulation"] = accumulation_info(meta)
        series.append(row)
    return {
        "model": model,
        "lat": lat,
        "lon": lon,
        "grid_cell": grid_cell,
        "run": first_meta.get("run") if first_meta else None,
        "date": first_meta.get("date") if first_meta else None,
        "cycle": first_meta.get("cycle") if first_meta else None,
        "init_time": run_init_time(first_meta or {}),
        "attribution": MODEL_ATTRIBUTION.get(model),
        "series": series,
    }


COMPARE_VARIABLES = ("precip", "temp_2m", "wind_10m")


def compare_model_payload(
    model: str, steps: list[int], lat: float, lon: float
) -> dict[str, Any]:
    run_dir = latest_run_dir(model)
    first_meta: dict[str, Any] | None = None
    grid_cell: dict[str, Any] | None = None
    series: dict[int, dict[str, Any]] = {}

    for step in steps:
        row: dict[str, Any] = {"step": step}
        for variable in COMPARE_VARIABLES:
            loaded = load_step_data(model, variable, step)
            if loaded is None:
                row[variable] = None
                continue
            data, meta = loaded
            if first_meta is None:
                first_meta = meta
            if grid_cell is None:
                _, _, grid_lat, grid_lon = nearest_grid_cell(
                    meta, lat, lon, data.shape[-2:]
                )
                grid_cell = {
                    "lat": grid_lat,
                    "lon": grid_lon,
                    "method": "nearest_grid_cell",
                }
            row[variable] = sample_grid(data, meta, lat, lon)
            row["valid_time"] = valid_time(meta, step)
            if variable == "precip":
                row["precip_accumulation"] = accumulation_info(meta)
        series[step] = row

    run_name = run_dir.name if run_dir else (first_meta or {}).get("run")
    return {
        "run": run_name,
        "init_time": run_tag_init_time(str(run_name)) if run_name else run_init_time(first_meta or {}),
        "grid_cell": grid_cell,
        "attribution": MODEL_ATTRIBUTION.get(model),
        "series": series,
    }


@app.get("/api/compare")
def api_compare(lat: float = Query(...), lon: float = Query(...)):
    if not NIGERIA.contains(lat, lon):
        raise HTTPException(400, "Point outside Nigeria data bounds")

    gfs_steps = set(available_steps("gfs", "precip"))
    ecmwf_steps = set(available_steps("ecmwf", "precip"))
    steps = sorted((gfs_steps | ecmwf_steps) - {0})
    if not steps:
        raise HTTPException(404, "No precipitation data found for comparison")

    gfs = compare_model_payload("gfs", steps, lat, lon)
    ecmwf = compare_model_payload("ecmwf", steps, lat, lon)
    missing_models = [
        model
        for model, payload in (("gfs", gfs), ("ecmwf", ecmwf))
        if payload["run"] is None
    ]

    rows = []
    for step in steps:
        gfs_row = gfs["series"].get(step, {})
        ecmwf_row = ecmwf["series"].get(step, {})
        difference: dict[str, float | None] = {}
        for variable in COMPARE_VARIABLES:
            gfs_value = gfs_row.get(variable)
            ecmwf_value = ecmwf_row.get(variable)
            if (
                gfs_value is not None
                and ecmwf_value is not None
                and math.isfinite(gfs_value)
                and math.isfinite(ecmwf_value)
            ):
                difference[variable] = float(gfs_value - ecmwf_value)
            else:
                difference[variable] = None
        rows.append(
            {
                "step": step,
                "gfs": gfs_row,
                "ecmwf": ecmwf_row,
                "difference": difference,
            }
        )

    return {
        "lat": lat,
        "lon": lon,
        "aligned_by": "lead_hour",
        "missing_models": missing_models,
        "models": {
            "gfs": {
                "run": gfs["run"],
                "init_time": gfs["init_time"],
                "grid_cell": gfs["grid_cell"],
                "attribution": gfs["attribution"],
            },
            "ecmwf": {
                "run": ecmwf["run"],
                "init_time": ecmwf["init_time"],
                "grid_cell": ecmwf["grid_cell"],
                "attribution": ecmwf["attribution"],
            },
        },
        "steps": steps,
        "series": rows,
    }


@app.get("/api/profile")
def api_profile(model: str = Query("gfs"), step: int = Query(0), lat: float = Query(...), lon: float = Query(...)):
    if model not in MODELS:
        raise HTTPException(404, f"Unknown model: {model}")
    levels = []
    first_meta: dict[str, Any] | None = None
    grid_cell: dict[str, float] | None = None
    for pressure, fields in PROFILE_VARS.items():
        row: dict[str, Any] = {"pressure": pressure}
        found = False
        for field, names in fields.items():
            path = find_var_file_by_names(model, names, step)
            if not path:
                row[field] = None
                continue
            data, meta = load_file(path)
            if first_meta is None:
                first_meta = meta
            if grid_cell is None:
                _, _, grid_lat, grid_lon = nearest_grid_cell(
                    meta, lat, lon, data.shape[-2:]
                )
                grid_cell = {
                    "lat": grid_lat,
                    "lon": grid_lon,
                    "method": "nearest_grid_cell",
                }
            row[field] = sample_grid(data, meta, lat, lon)
            found = found or row[field] is not None
        if found:
            levels.append(row)
    if not levels:
        raise HTTPException(404, f"No profile data found for {model}/f{step:03d}")
    return {
        "model": model,
        "step": step,
        "lat": lat,
        "lon": lon,
        "grid_cell": grid_cell,
        "run": first_meta.get("run") if first_meta else None,
        "date": first_meta.get("date") if first_meta else None,
        "cycle": first_meta.get("cycle") if first_meta else None,
        "init_time": run_init_time(first_meta or {}),
        "valid_time": valid_time(first_meta or {}, step),
        "attribution": MODEL_ATTRIBUTION.get(model),
        "levels": levels,
    }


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
    first_meta: dict[str, Any] = {}
    peak_row: dict[str, Any] | None = None
    wettest_town: dict[str, Any] | None = None
    for step in steps:
        loaded = load_step_data(model, "precip", step)
        if loaded is None:
            continue
        data, meta = loaded
        if not first_meta:
            first_meta = meta
        if data.ndim == 3:
            data = data[0]
        values = kogi_mask(data, meta)
        if values.size == 0:
            continue

        mean = float(np.nanmean(values))
        max_value = float(np.nanmax(values))
        towns = kogi_town_values(data, meta)
        town_peak = max(
            (town for town in towns if town["rain_mm"] is not None),
            key=lambda town: town["rain_mm"],
            default=None,
        )
        risk = kogi_risk_for_mm(max_value)
        row = {
            "step": step,
            "valid_time": valid_time(meta, step),
            "accumulation": accumulation_info(meta),
            "mean_mm": mean,
            "max_mm": max_value,
            "risk": risk,
            "towns": towns,
        }
        outlook.append(row)
        if peak_row is None or max_value > peak_row["max_mm"]:
            peak_row = row
        if town_peak and (wettest_town is None or town_peak["rain_mm"] > wettest_town["rain_mm"]):
            wettest_town = {**town_peak, "step": step, "valid_time": row["valid_time"]}

    if not outlook:
        raise HTTPException(404, f"No Kogi precipitation values found for {model}")

    highest_risk = max((row["risk"] for row in outlook), key=lambda risk: KOGI_RISK_RANK[risk])
    summary = {
        "highest_risk": highest_risk,
        "peak_step": peak_row["step"] if peak_row else None,
        "peak_valid_time": peak_row["valid_time"] if peak_row else None,
        "peak_max_mm": peak_row["max_mm"] if peak_row else None,
        "wettest_town": wettest_town,
    }
    return {
        "model": model,
        "region": "Kogi State",
        "bbox": KOGI.to_dict(),
        "bbox_note": "Rectangular screening box; not a state-boundary mask.",
        "caveat": (
            "Threshold classes are screening categories for cumulative rainfall "
            "since model initialization, not validated impact risk."
        ),
        "run": first_meta.get("run"),
        "init_time": run_init_time(first_meta),
        "attribution": MODEL_ATTRIBUTION.get(model),
        "sampling": "nearest_grid_cell",
        "thresholds": KOGI_RISK_THRESHOLDS,
        "summary": summary,
        "towns": list(KOGI_TOWNS.values()),
        "outlook": outlook,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("tile_server:app", host="0.0.0.0", port=8000, reload=True)


