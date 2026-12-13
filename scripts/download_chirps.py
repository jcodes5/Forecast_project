#!/usr/bin/env python3
"""Download CHIRPS v3 daily final rainfall and crop it to Nigeria.

CHIRPS v3 daily files are distributed as global GeoTIFFs (0.05 degree).
The `rnl` product uses ERA5 for temporal disaggregation, not IMERG, so it is
the preferred reference for the 24-hour rainfall case study.

Example:
    python scripts/download_chirps.py --date 20250909
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from data_handlers.nigeria_bbox import NIGERIA  # noqa: E402

CHIRPS_BASE = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/rnl"
MISSING = -9999.0


def chirps_url(date: str) -> str:
    year, month, day = date[:4], date[4:6], date[6:]
    return f"{CHIRPS_BASE}/{year}/chirps-v3.0.rnl.{year}.{month}.{day}.tif"


def download_file(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    offset = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    with requests.get(url, stream=True, headers=headers, timeout=(30, 120)) as response:
        if offset and response.status_code == 206:
            mode = "ab"
            total = offset
            content_range = response.headers.get("Content-Range", "")
            expected = int(content_range.rsplit("/", 1)[-1]) if "/" in content_range else 0
        else:
            response.raise_for_status()
            mode = "wb"
            total = 0
            expected = int(response.headers.get("Content-Length", "0"))
        response.raise_for_status()
        with part.open(mode) as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                handle.write(chunk)
                total += len(chunk)
                if total // (5 * 1024 * 1024) != (total - len(chunk)) // (5 * 1024 * 1024):
                    print(f"  downloaded {total / 1024 / 1024:.1f} MB", flush=True)
    if expected and total != expected:
        raise RuntimeError(
            f"Incomplete CHIRPS download: got {total} of {expected} bytes; rerun to resume"
        )
    if total < 1_000_000:
        raise RuntimeError(f"Downloaded CHIRPS file is unexpectedly small ({total} bytes)")
    part.replace(destination)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tag_value(tags, name: str, code: int):
    for key in (name, code):
        try:
            tag = tags.get(key)
        except AttributeError:
            tag = None
        if tag is not None:
            return tag.value
    return None


def read_geotiff(path: Path) -> tuple[np.ndarray, dict]:
    try:
        import tifffile
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("tifffile and pillow are required for CHIRPS") from exc

    with Image.open(path) as image:
        data = np.asarray(image, dtype=np.float32)
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        tags = page.tags
        scale = tag_value(tags, "ModelPixelScaleTag", 33550)
        tiepoint = tag_value(tags, "ModelTiepointTag", 33922)
        nodata = tag_value(tags, "GDAL_NODATA", 42113)

    if scale is None:
        scale = (0.05, 0.05, 0.0)
    sx, sy = float(scale[0]), float(scale[1])
    if tiepoint is None:
        x0, y0 = -180.0, 50.0
    else:
        i, j, _, x, y, _ = [float(value) for value in tiepoint]
        x0 = x - i * sx
        y0 = y + j * sy
    if nodata is None:
        nodata_value = MISSING
    else:
        try:
            nodata_value = float(str(nodata).strip())
        except ValueError:
            nodata_value = MISSING

    data = np.where((data == nodata_value) | ~np.isfinite(data), MISSING, data).astype(np.float32)
    meta = {
        "grid_resolution_degrees": sx,
        "x_origin_degrees": x0,
        "y_origin_degrees": y0,
        "nrows": int(data.shape[0]),
        "ncols": int(data.shape[1]),
        "nodata": nodata_value,
    }
    return data, meta


def crop_to_bbox(data: np.ndarray, grid: dict, bbox=NIGERIA) -> tuple[np.ndarray, dict]:
    rows, cols = data.shape
    sx = float(grid["grid_resolution_degrees"])
    sy = sx
    x0 = float(grid["x_origin_degrees"])
    y0 = float(grid["y_origin_degrees"])
    lats = y0 - (np.arange(rows) + 0.5) * sy
    lons = x0 + (np.arange(cols) + 0.5) * sx
    lat_mask = (lats >= bbox.lat_min) & (lats <= bbox.lat_max)
    lon_mask = (lons >= bbox.lon_min) & (lons <= bbox.lon_max)
    if not lat_mask.any() or not lon_mask.any():
        raise ValueError("CHIRPS crop produced no grid cells")
    lat_idx = np.where(lat_mask)[0]
    lon_idx = np.where(lon_mask)[0]
    crop = data[np.ix_(lat_idx, lon_idx)]
    crop_lats = lats[lat_idx]
    crop_lons = lons[lon_idx]
    meta = {
        "lat_min": float(crop_lats.min()),
        "lat_max": float(crop_lats.max()),
        "lon_min": float(crop_lons.min()),
        "lon_max": float(crop_lons.max()),
        "shape": list(crop.shape),
        "missing_value": MISSING,
    }
    return crop, meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", required=True, help="YYYYMMDD, e.g. 20250909")
    ap.add_argument("--out", type=Path, help="Output directory")
    ap.add_argument("--force", action="store_true", help="Redownload an existing raw GeoTIFF")
    args = ap.parse_args()

    datetime.strptime(args.date, "%Y%m%d")
    out_dir = (
        args.out
        or (PROJECT_ROOT / "data" / "case_studies" / args.date / "reference")
    ).resolve()
    raw_path = out_dir / "raw" / f"chirps-v3.0.rnl.{args.date[:4]}.{args.date[4:6]}.{args.date[6:]}.tif"
    cropped_path = out_dir / f"chirps-v3.0.rnl.{args.date}.nigeria.npy"
    meta_path = cropped_path.with_suffix(".json")
    url = chirps_url(args.date)

    if raw_path.exists() and not args.force:
        print(f"Using existing CHIRPS file: {raw_path}")
    else:
        print(f"Downloading CHIRPS v3 daily final rnl: {url}")
        download_file(url, raw_path)
    data, grid = read_geotiff(raw_path)
    cropped, meta = crop_to_bbox(data, grid)
    np.save(cropped_path, cropped)
    meta.update(
        {
            "source": "CHIRPS v3.0 daily final rnl",
            "attribution": "CHIRPS v3.0, University of California, Santa Barbara",
            "date": args.date,
            "units": "mm/day",
            "variable": "precipitation",
            "url": url,
            "raw_file": str(raw_path.relative_to(PROJECT_ROOT)),
            "sha256": sha256(raw_path),
            "grid_resolution_degrees": grid["grid_resolution_degrees"],
        }
    )
    meta_path.write_text(json.dumps(meta, indent=2))
    print(f"Saved {cropped_path} ({cropped.shape})")
    print(f"Metadata: {meta_path}")
    values = cropped[np.isfinite(cropped) & (cropped != MISSING)]
    if values.size:
        print(f"Nigeria range: {float(values.min()):.2f} to {float(values.max()):.2f} mm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
