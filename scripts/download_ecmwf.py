#!/usr/bin/env python3
"""
Download ECMWF HRES fields from ECMWF Open Data.

The downloader writes separate surface and pressure-level GRIB files per step:

  data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_sfc.grib2
  data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_pl.grib2

Examples:
  python scripts/download_ecmwf.py --latest --steps 3 6 9 12
  python scripts/download_ecmwf.py --date 20260720 --cycle 18 --steps 3 6 9 12
  python scripts/download_ecmwf.py --latest --steps 3 6 9 12 --surface-only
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

CYCLE_STREAM = {0: "oper", 6: "scda", 12: "oper", 18: "scda"}
PUBLISH_LAG_HOURS = {"oper": 7, "scda": 9}
MAX_STEP = {"oper": 240, "scda": 90}

SURFACE_PARAMS = ["2t", "2d", "tp", "msl", "10u", "10v", "cape"]
PRESSURE_PARAMS = ["t", "q", "r", "u", "v", "z"]
PRESSURE_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]


def latest_available_cycle(now: datetime | None = None) -> tuple[str, int]:
    now = now or datetime.now(timezone.utc)
    for cycle_hour in [18, 12, 6, 0]:
        stream = CYCLE_STREAM[cycle_hour]
        candidate_time = now - timedelta(hours=PUBLISH_LAG_HOURS[stream])
        if candidate_time.hour >= cycle_hour:
            candidate = candidate_time.replace(hour=cycle_hour, minute=0, second=0, microsecond=0)
            return candidate.strftime("%Y%m%d"), cycle_hour
    yesterday = now - timedelta(days=1)
    return yesterday.replace(hour=18, minute=0, second=0, microsecond=0).strftime("%Y%m%d"), 18


def base_request(date: str, cycle: int, step: int, stream: str) -> dict:
    return {
        "date": date,
        "time": f"{cycle:02d}00",
        "step": step,
        "stream": stream,
        "type": "fc",
    }


def surface_request(date: str, cycle: int, step: int, stream: str) -> dict:
    request = base_request(date, cycle, step, stream)
    request.update({"levtype": "sfc", "param": SURFACE_PARAMS})
    return request


def pressure_request(date: str, cycle: int, step: int, stream: str) -> dict:
    request = base_request(date, cycle, step, stream)
    request.update({"levtype": "pl", "levelist": PRESSURE_LEVELS, "param": PRESSURE_PARAMS})
    return request


def retrieve_one(client: Client, request: dict, out_path: Path) -> bool:
    if out_path.exists() and out_path.stat().st_size > 0:
        print(f"    exists: {out_path.name} ({out_path.stat().st_size / 1e6:.1f} MB)")
        return True
    try:
        client.retrieve(request, str(out_path))
        print(f"    saved: {out_path.name} ({out_path.stat().st_size / 1e6:.1f} MB)")
        return True
    except Exception as exc:
        print(f"    failed: {out_path.name}: {exc}")
        if out_path.exists():
            out_path.unlink(missing_ok=True)
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="YYYYMMDD")
    ap.add_argument("--cycle", type=int, choices=[0, 6, 12, 18], help="Cycle hour")
    ap.add_argument("--steps", nargs="+", type=int, default=[3, 6, 9, 12], help="Forecast hours")
    ap.add_argument("--latest", action="store_true", help="Use latest likely available cycle")
    ap.add_argument("--stream", choices=["oper", "scda"], help="Force stream")
    ap.add_argument("--surface-only", action="store_true", help="Download only surface fields")
    ap.add_argument("--pressure-only", action="store_true", help="Download only pressure-level fields")
    args = ap.parse_args()

    if args.surface_only and args.pressure_only:
        ap.error("Choose at most one of --surface-only or --pressure-only")

    if args.latest or (not args.date and args.cycle is None):
        date, cycle = latest_available_cycle()
        print(f"Auto-detected latest cycle: {date} {cycle:02d}Z")
    else:
        if not args.date or args.cycle is None:
            ap.error("--date and --cycle are required unless --latest is used")
        date, cycle = args.date, args.cycle

    stream = args.stream or CYCLE_STREAM[cycle]
    max_step = MAX_STEP[stream]
    valid_steps = [step for step in args.steps if 0 <= step <= max_step and step % 3 == 0]
    skipped = sorted(set(args.steps) - set(valid_steps))
    if skipped:
        print(f"WARNING: skipping invalid steps for {stream}: {skipped}")

    out_dir = RAW_DIR / date / f"{cycle:02d}"
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Downloading ECMWF HRES {stream} {date} {cycle:02d}Z -> {out_dir}")
    print(f"Steps: {valid_steps}")

    client = Client("ecmwf")
    success = 0
    expected = 0

    for step in valid_steps:
        print(f"  [f{step:03d}]")
        if not args.pressure_only:
            expected += 1
            if retrieve_one(client, surface_request(date, cycle, step, stream), out_dir / f"ecmwf_hres_{date}_{cycle:02d}_f{step:03d}_sfc.grib2"):
                success += 1
        if not args.surface_only:
            expected += 1
            if retrieve_one(client, pressure_request(date, cycle, step, stream), out_dir / f"ecmwf_hres_{date}_{cycle:02d}_f{step:03d}_pl.grib2"):
                success += 1

    print(f"\nDone. {success}/{expected} files downloaded.")
    print(f"Next: python data_handlers/preprocess_ecmwf.py --date {date} --cycle {cycle:02d} --steps {' '.join(map(str, valid_steps))}")
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())