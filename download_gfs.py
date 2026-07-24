#!/usr/bin/env python3
"""
Download GRIB2 fields from NOAA GFS (0.25-degree) using byte-range
requests, so we never pull the full ~500MB forecast file.

How this works
---------------
Each GFS output file on AWS has a companion ".idx" text file listing every
message inside it, one per line, with its byte offset:

    12:12345678:d=2025072000:APCP:surface:0-3 hour acc fcst:

To fetch a variable, we:
  1. download the small .idx file
  2. find the line matching our variable + level
  3. compute the byte range [offset_of_that_line, offset_of_next_line)
  4. issue an HTTP Range request for just those bytes

This is the standard trick used by tools like Herbie
(https://herbie.readthedocs.io/) - it is NOT something invented here,
just implemented directly so you understand every step of it.

NOTE FOR THE STUDENT:
This script could not be tested end-to-end in the environment that wrote
it (no outbound access to NOAA/AWS from that sandbox). The .idx parsing
logic and URL pattern are confirmed against current NOAA/AWS documentation,
but you are the first person running this against a live file. Read the
error messages if it breaks - they're written to tell you what to check.

Usage:
  python download_gfs.py --hours 0 3 6 9 12 --var APCP --level surface
  python download_gfs.py --hours 3 6 9 12 --surface-defaults
  python download_gfs.py --hours 3 6 9 12 --profile-basic
  python download_gfs.py --hours 3 6 9 12 --vars TMP RH UGRD VGRD HGT --levels 850 700 500
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"

AWS_BASE = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"

# GFS publishes at these UTC cycle hours, each with a data-availability lag
CYCLE_HOURS = [0, 6, 12, 18]
PUBLISH_LAG_HOURS = 5  # be conservative; GFS 0.25 usually lands ~3-4h after cycle

SURFACE_DEFAULTS = {
    "APCP": "surface",
    "TMP": "2 m above ground",
    "DPT": "2 m above ground",
    "RH": "2 m above ground",
    "UGRD": "10 m above ground",
    "VGRD": "10 m above ground",
    "PRMSL": "mean sea level",
}

PROFILE_BASIC_VARS = ["TMP", "RH", "UGRD", "VGRD", "HGT"]
PROFILE_BASIC_LEVELS = [850, 700, 500]


def safe_level_tag(level: str) -> str:
    return level.replace(" ", "_").replace("/", "_")


def resolve_download_targets(args: argparse.Namespace) -> list[tuple[str, str]]:
    """Resolve CLI options into unique (var, level) requests."""
    targets: list[tuple[str, str]] = []

    if args.surface_defaults:
        targets.extend(SURFACE_DEFAULTS.items())

    if args.profile_basic:
        targets.extend(
            (var, f"{level} mb")
            for var in PROFILE_BASIC_VARS
            for level in PROFILE_BASIC_LEVELS
        )

    batch_vars = [var.upper() for var in (args.vars or [])]
    batch_levels = [f"{level} mb" for level in (args.levels or [])]
    if batch_vars and batch_levels:
        targets.extend((var, level) for var in batch_vars for level in batch_levels)
    elif batch_vars:
        for var in batch_vars:
            targets.append((var, SURFACE_DEFAULTS.get(var, args.level or "surface")))

    if args.var:
        targets.append((args.var.upper(), args.level or "surface"))

    if not targets:
        targets.append(("APCP", "surface"))

    deduped: list[tuple[str, str]] = []
    seen = set()
    for var, level in targets:
        key = (var.upper(), level)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(key)
    return deduped


def latest_available_cycle(now: datetime | None = None) -> tuple[str, str]:
    """Return (yyyymmdd, hh) for the most recent GFS cycle likely to be published."""
    now = now or datetime.now(timezone.utc)
    candidate = now - timedelta(hours=PUBLISH_LAG_HOURS)
    hh = max(h for h in CYCLE_HOURS if h <= candidate.hour)
    cycle_dt = candidate.replace(hour=hh, minute=0, second=0, microsecond=0)
    return cycle_dt.strftime("%Y%m%d"), f"{hh:02d}"


def gfs_file_url(date: str, cycle: str, fhour: int) -> str:
    return (
        f"{AWS_BASE}/gfs.{date}/{cycle}/atmos/"
        f"gfs.t{cycle}z.pgrb2.0p25.f{fhour:03d}"
    )


def fetch_idx(url: str) -> list[str]:
    resp = requests.get(url + ".idx", timeout=30)
    resp.raise_for_status()
    return resp.text.splitlines()


def save_idx_text(out_path: Path, idx_lines: list[str]) -> Path:
    idx_path = out_path.with_name(out_path.name + ".noaa.idx")
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    idx_path.write_text("\n".join(idx_lines) + "\n")
    return idx_path


def find_message_byte_range(
    idx_lines: list[str], var: str, level: str
) -> tuple[int, int | None]:
    """
    Search the .idx lines for a message matching `var` and `level`
    (both matched as substrings, case-sensitive - GFS idx entries are
    upper-case for the variable, lower-case-ish for the level string).

    Returns (start_byte, end_byte_or_None). end=None means "to end of file".
    """
    pattern = re.compile(r"^(\d+):(\d+):")
    matches = []
    for i, line in enumerate(idx_lines):
        m = pattern.match(line)
        if not m:
            continue
        offset = int(m.group(2))
        matches.append((i, offset, line))

    target_idx = None
    for i, offset, line in matches:
        fields = line.split(":")
        # idx format: num:offset:d=...:VAR:LEVEL:FCST_DESC:...
        if len(fields) < 5:
            continue
        line_var, line_level = fields[3], fields[4]
        if line_var == var and level in line_level:
            target_idx = i
            break

    if target_idx is None:
        available = sorted({f"{m[2].split(':')[3]}/{m[2].split(':')[4]}" for m in matches})
        raise ValueError(
            f"Could not find {var}/{level} in .idx. "
            f"First 20 available var/level pairs: {available[:20]}"
        )

    start = matches[target_idx][1]
    end = matches[target_idx + 1][1] - 1 if target_idx + 1 < len(matches) else None
    return start, end


def download_range(url: str, start: int, end: int | None, out_path: Path) -> None:
    range_header = f"bytes={start}-{end if end is not None else ''}"
    resp = requests.get(url, headers={"Range": range_header}, timeout=60)
    resp.raise_for_status()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(resp.content)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="YYYYMMDD, defaults to latest available cycle")
    ap.add_argument("--cycle", help="00/06/12/18, defaults to latest available cycle")
    ap.add_argument("--hours", nargs="+", type=int, default=[0, 3, 6, 9, 12, 24, 48, 72],
                    help="Forecast hours to fetch")
    ap.add_argument("--var", help="Single GRIB shortName as it appears in .idx (e.g. APCP, TMP)")
    ap.add_argument("--level", help="Level string substring for --var or --vars without --levels")
    ap.add_argument("--vars", nargs="+", help="Batch GRIB shortNames, e.g. TMP RH UGRD VGRD HGT")
    ap.add_argument("--levels", nargs="+", type=int, help="Pressure levels in hPa, e.g. 850 700 500")
    ap.add_argument("--surface-defaults", action="store_true",
                    help="Download common Nigeria surface fields: APCP, TMP, DPT, RH, UGRD, VGRD, PRMSL")
    ap.add_argument("--profile-basic", action="store_true",
                    help="Download TMP, RH, UGRD, VGRD, and HGT at 850/700/500 hPa")
    args = ap.parse_args()

    if args.date and args.cycle:
        date, cycle = args.date, args.cycle.zfill(2)
    else:
        date, cycle = latest_available_cycle()
        print(f"No --date/--cycle given, using latest likely cycle: {date} {cycle}Z")

    targets = resolve_download_targets(args)
    print("Download targets:")
    for var, level in targets:
        print(f"  - {var}/{level}")

    successes = 0
    misses = 0
    failures = 0
    for fhour in args.hours:
        url = gfs_file_url(date, cycle, fhour)
        print(f"[f{fhour:03d}] fetching index: {url}.idx")
        try:
            idx_lines = fetch_idx(url)
        except requests.HTTPError as e:
            print(f"[f{fhour:03d}] HTTP error: {e}. This forecast hour may not be published yet.")
            failures += len(targets)
            continue

        for var, level in targets:
            out_path = RAW_DIR / date / cycle / f"{var}_{safe_level_tag(level)}_f{fhour:03d}.grib2"
            try:
                idx_path = save_idx_text(out_path, idx_lines)
                start, end = find_message_byte_range(idx_lines, var, level)
                print(f"[f{fhour:03d}] saved index -> {idx_path}")
                print(f"[f{fhour:03d}] downloading {var}/{level} bytes {start}-{end} -> {out_path}")
                download_range(url, start, end, out_path)
                successes += 1
            except ValueError as e:
                print(f"[f{fhour:03d}] {e}")
                misses += 1
            except requests.HTTPError as e:
                print(f"[f{fhour:03d}] HTTP error while downloading {var}/{level}: {e}")
                failures += 1

    print(f"Done. Downloaded {successes} field(s), missed {misses}, failed {failures}.")
    print("Run scripts/preprocess_gfs.py next.")
    return 0 if successes > 0 and failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())