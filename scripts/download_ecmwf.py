#!/usr/bin/env python3
"""
Download ECMWF HRES GRIB2 files from ECMWF Open Data.

Uses the official `ecmwf-opendata` Python client.
HRES 0.25° (~25km) data is available for cycles 00, 06, 12, 18 UTC.
- 00/12 cycles: "oper" stream (full 10-day forecast)
- 06/18 cycles: "scda" stream (shorter range, but still useful)

Variables targeted (matching our preprocessing needs):
- Surface: 2t, 2d, tp, msl, 10u, 10v, cape, tcwv
- Pressure levels: t, q, r, u, v, z, w at 1000/925/850/700/500/300/250/200 hPa

Usage:
    python scripts/download_ecmwf.py --date 20250721 --cycle 00 --steps 0 240
    python scripts/download_ecmwf.py --latest --steps 0 3 6 9 12 24 48 72
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from ecmwf.opendata import Client
except ImportError:
    print("ERROR: ecmwf-opendata not installed. Run: pip install ecmwf-opendata")
    sys.exit(1)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "ecmwf-hres"

# HRES cycles and their streams
CYCLE_STREAM = {
    0: "oper",
    6: "scda",
    12: "oper",
    18: "scda",
}

# Typical publish lag: oper ~6-7h after cycle, scda ~8-9h
PUBLISH_LAG_HOURS = {
    "oper": 7,
    "scda": 9,
}

# Variables we need (MARS param names)
# Surface
SURFACE_PARAMS = [
    "2t",   # 2m temperature (K)
    "2d",   # 2m dewpoint (K)
    "tp",   # Total precipitation (m)
    "msl",  # Mean sea level pressure (Pa)
    "10u",  # 10m U wind (m/s)
    "10v",  # 10m V wind (m/s)
    "cape", # CAPE (J/kg)
    "tcwv", # Total column water vapour (kg/m2)
]

# Pressure level params (will request at specific levels)
PRESSURE_PARAMS = [
    "t",    # Temperature (K)
    "q",    # Specific humidity (kg/kg)
    "r",    # Relative humidity (%)
    "u",    # U wind (m/s)
    "v",    # V wind (m/s),
    "z",    # Geopotential (m2/s2)
    "w",    # Vertical velocity (Pa/s) - optional, may not be in HRES
]

PRESSURE_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]

# Maximum forecast step for each stream
MAX_STEP = {
    "oper": 240,  # 10 days
    "scda": 90,   # ~3.75 days
}

# Forecast steps available (3-hourly)
ALL_STEPS = list(range(0, 241, 3))


def latest_available_cycle(now: datetime | None = None) -> tuple[str, int]:
    """Return (YYYYMMDD, cycle_hour) for most recent likely-available cycle."""
    now = now or datetime.now(timezone.utc)
    # Check cycles in reverse order (most recent first)
    for cycle_hour in [18, 12, 6, 0]:
        stream = CYCLE_STREAM[cycle_hour]
        lag = PUBLISH_LAG_HOURS[stream]
        cycle_dt = now - timedelta(hours=lag)
        if cycle_dt.hour >= cycle_hour:
            # This cycle should be published
            candidate = cycle_dt.replace(hour=cycle_hour, minute=0, second=0, microsecond=0)
            return candidate.strftime("%Y%m%d"), cycle_hour
    # Fallback: yesterday 18Z
    yesterday = now - timedelta(days=1)
    return yesterday.replace(hour=18, minute=0, second=0, microsecond=0).strftime("%Y%m%d"), 18


def build_request(date: str, cycle: int, step: int, stream: str) -> dict:
    """Build ECMWF Open Data request dictionary."""
    return {
        "date": date,
        "time": f"{cycle:02d}00",
        "step": str(step),
        "stream": stream,
        "type": "fc",
        "param": ",".join(SURFACE_PARAMS + PRESSURE_PARAMS),
        "levelist": "/".join(str(l) for l in PRESSURE_LEVELS),
        "levtype": "pl",  # pressure levels + surface (surface is included via param)
    }


def download_step(client: Client, date: str, cycle: int, step: int, stream: str,
                  out_dir: Path) -> Path | None:
    """Download a single forecast step."""
    request = build_request(date, cycle, step, stream)
    filename = f"ecmwf_hres_{date}_{cycle:02d}_{step:03d}.grib2"
    out_path = out_dir / filename

    if out_path.exists():
        print(f"  [f{step:03d}] already exists: {out_path}")
        return out_path

    print(f"  [f{step:03d}] requesting...")
    try:
        client.retrieve(request, str(out_path))
        print(f"  [f{step:03d}] saved -> {out_path} ({out_path.stat().st_size / 1e6:.1f} MB)")
        return out_path
    except Exception as e:
        print(f"  [f{step:03d}] FAILED: {e}")
        if out_path.exists():
            out_path.unlink(missing_ok=True)
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="YYYYMMDD (defaults to latest available cycle)")
    ap.add_argument("--cycle", type=int, choices=[0, 6, 12, 18],
                    help="Cycle hour (defaults to latest available)")
    ap.add_argument("--steps", nargs="+", type=int, default=[0, 3, 6, 9, 12, 15, 18, 21, 24, 30, 36, 42, 48, 60, 72],
                    help="Forecast steps to download (hours)")
    ap.add_argument("--latest", action="store_true",
                    help="Auto-detect latest available cycle (ignores --date/--cycle)")
    ap.add_argument("--stream", choices=["oper", "scda"],
                    help="Force stream (normally auto from cycle)")
    args = ap.parse_args()

    if args.latest or (not args.date and not args.cycle):
        date, cycle = latest_available_cycle()
        print(f"Auto-detected latest cycle: {date} {cycle:02d}Z")
    else:
        if not args.date or args.cycle is None:
            ap.error("--date and --cycle required unless --latest is used")
        date, cycle = args.date, args.cycle

    stream = args.stream or CYCLE_STREAM[cycle]
    max_step = MAX_STEP[stream]

    # Validate steps
    valid_steps = [s for s in args.steps if 0 <= s <= max_step and s % 3 == 0]
    if len(valid_steps) != len(args.steps):
        invalid = set(args.steps) - set(valid_steps)
        print(f"WARNING: Skipping invalid steps for {stream} (max {max_step}h, 3-hourly): {sorted(invalid)}")

    out_dir = RAW_DIR / date / f"{cycle:02d}"
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Downloading ECMWF HRES {stream} {date} {cycle:02d}Z -> {out_dir}")
    print(f"Steps: {valid_steps}")

    client = Client("ecmwf")  # Uses ~/.ecmwfapirc or ECMWF_API_KEY/ECMWF_API_EMAIL env vars

    success = 0
    for step in valid_steps:
        if download_step(client, date, cycle, step, stream, out_dir):
            success += 1

    print(f"\nDone. {success}/{len(valid_steps)} steps downloaded.")
    print(f"Next: python data_handlers/preprocess_ecmwf.py --date {date} --cycle {cycle:02d} --steps {' '.join(map(str, valid_steps))}")
    return 0 if success > 0 else 1


if __name__ == "__main__":
    sys.exit(main())