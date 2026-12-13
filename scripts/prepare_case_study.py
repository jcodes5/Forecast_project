#!/usr/bin/env python3
"""Download and preprocess a historical GFS/ECMWF case-study run.

The default event is the 9 September 2025 Kogi/north-central Nigeria rainfall
case. Forecasts are taken from the 00Z run on the previous day so that the
09 Sep 00-24 UTC window is the 24-48 hour lead range.

Example:
    python scripts/prepare_case_study.py --init 2025090800 --event 20250909
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
PYTHON = sys.executable

from ingest import validate_staging  # noqa: E402

STEPS = [24, 48]
GFS_SURFACE_VARS = ["APCP", "TMP", "DPT", "RH", "UGRD", "VGRD", "PRMSL"]
GFS_PROFILE_VARS = ["TMP", "RH", "UGRD", "VGRD", "HGT"]
GFS_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]
ECMWF_SOURCE = "aws"


def parse_init(value: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y%m%d%H")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("init must look like 2025090800") from exc


def parse_event(value: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y%m%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("event must look like 20250909") from exc


def run_command(cmd: list[str | Path], dry_run: bool = False) -> None:
    printable = " ".join(str(part) for part in cmd)
    print(f"\n$ {printable}")
    if dry_run:
        return
    result = subprocess.run(
        [str(part) for part in cmd],
        cwd=str(PROJECT_ROOT),
    )
    if result.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {printable}")


def write_marker(run_dir: Path, model: str, run_tag: str, event_date: str) -> None:
    if not run_dir.exists():
        raise RuntimeError(f"Expected preprocessed run directory was not created: {run_dir}")
    payload = {
        "model": model,
        "run": run_tag,
        "case_study": event_date,
        "lead_window_hours": [24, 48],
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (run_dir / ".complete").write_text(json.dumps(payload, indent=2))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--init", required=True, type=parse_init, help="Initialisation time, YYYYMMDDHH")
    ap.add_argument("--event", required=True, type=parse_event, help="Case-study day, YYYYMMDD")
    ap.add_argument(
        "--out",
        type=Path,
        help="Case-study output directory (default: data/case_studies/YYYYMMDD)",
    )
    ap.add_argument(
        "--source",
        default=ECMWF_SOURCE,
        choices=["aws", "azure", "google"],
        help="ECMWF Open Data archive source",
    )
    ap.add_argument("--skip-download", action="store_true", help="Reuse existing raw GRIB files")
    ap.add_argument(
        "--precip-only",
        action="store_true",
        help="Download/process only APCP (GFS) and tp (ECMWF); sufficient for verification",
    )
    ap.add_argument("--dry-run", action="store_true", help="Print commands without running them")
    args = ap.parse_args()

    if args.event.date() != (args.init + timedelta(days=1)).date():
        ap.error("--event must be the day after --init for the approved 24-48 hour case study")

    init_date = args.init.strftime("%Y%m%d")
    cycle = f"{args.init.hour:02d}"
    run_tag = f"{init_date}{cycle}"
    event_date = args.event.strftime("%Y%m%d")
    out_dir = (args.out or (PROJECT_ROOT / "data" / "case_studies" / event_date)).resolve()
    preprocessed = out_dir / "preprocessed"
    gfs_out = preprocessed / "GFS"
    ecmwf_out = preprocessed / "ecmwf-hres"
    gfs_run = gfs_out / run_tag
    ecmwf_run = ecmwf_out / run_tag

    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)

    gfs_download = PROJECT_ROOT / "download_gfs.py"
    gfs_preprocess = PROJECT_ROOT / "scripts" / "preprocess_gfs.py"
    ecmwf_download = PROJECT_ROOT / "scripts" / "download_ecmwf.py"
    ecmwf_preprocess = PROJECT_ROOT / "data_handlers" / "preprocess_ecmwf.py"

    gfs_download_args = [
        PYTHON,
        gfs_download,
        "--date",
        init_date,
        "--cycle",
        cycle,
        "--hours",
        *[str(step) for step in STEPS],
    ]
    if args.precip_only:
        gfs_download_args.extend(["--vars", "APCP"])
    else:
        gfs_download_args.extend(
            [
                "--surface-defaults",
                "--vars",
                *GFS_PROFILE_VARS,
                "--levels",
                *[str(level) for level in GFS_LEVELS],
            ]
        )

    ecmwf_download_args = [
        PYTHON,
        ecmwf_download,
        "--date",
        init_date,
        "--cycle",
        str(args.init.hour),
        "--steps",
        *[str(step) for step in STEPS],
        "--source",
        args.source,
        "--stream",
        "oper",
    ]
    if args.precip_only:
        ecmwf_download_args.append("--precip-only")

    gfs_surface_vars = ["APCP"] if args.precip_only else GFS_SURFACE_VARS

    if not args.skip_download:
        run_command(gfs_download_args, args.dry_run)
        run_command(ecmwf_download_args, args.dry_run)

    run_command(
        [
            PYTHON,
            gfs_preprocess,
            "--date",
            init_date,
            "--cycle",
            cycle,
            "--hours",
            *[str(step) for step in STEPS],
            "--vars",
            *gfs_surface_vars,
            "--out-dir",
            gfs_out,
        ],
        args.dry_run,
    )
    if not args.precip_only:
        run_command(
            [
                PYTHON,
                gfs_preprocess,
                "--date",
                init_date,
                "--cycle",
                cycle,
                "--hours",
                *[str(step) for step in STEPS],
                "--vars",
                *GFS_PROFILE_VARS,
                "--levels",
                *[str(level) for level in GFS_LEVELS],
                "--out-dir",
                gfs_out,
            ],
            args.dry_run,
        )
    run_command(
        [
            PYTHON,
            ecmwf_preprocess,
            "--date",
            init_date,
            "--cycle",
            cycle,
            "--steps",
            *[str(step) for step in STEPS],
            "--out-dir",
            ecmwf_out,
        ],
        args.dry_run,
    )

    if args.dry_run:
        print(f"\nDry run complete. Output would be {out_dir}")
        return 0

    if args.precip_only:
        validate_staging("gfs", gfs_run, STEPS, ["APCP_surface"])
        validate_staging("ecmwf", ecmwf_run, STEPS, ["tp"])
    else:
        validate_staging("gfs", gfs_run, STEPS)
        validate_staging("ecmwf", ecmwf_run, STEPS)
    write_marker(gfs_run, "gfs", run_tag, event_date)
    write_marker(ecmwf_run, "ecmwf", run_tag, event_date)

    window_start = args.event
    window_end = window_start + timedelta(days=1)
    manifest = {
        "case_study": event_date,
        "event": f"{event_date} 24-hour rainfall case study",
        "init": f"{init_date}{cycle}",
        "run": run_tag,
        "cycle": cycle,
        "steps": STEPS,
        "precip_only": args.precip_only,
        "lead_window_hours": [24, 48],
        "window": (
            f"valid {window_start:%Y-%m-%d} 00:00 to "
            f"{window_end:%Y-%m-%d} 00:00 UTC"
        ),
        "ecmwf_source": args.source,
        "gfs_dir": str(gfs_run.relative_to(PROJECT_ROOT)),
        "ecmwf_dir": str(ecmwf_run.relative_to(PROJECT_ROOT)),
        "chirps_url": (
            "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/rnl/"
            f"{event_date[:4]}/chirps-v3.0.rnl.{event_date[:4]}."
            f"{event_date[4:6]}.{event_date[6:]}.tif"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"\nCase-study archive ready: {out_dir}")
    print(f"Manifest: {out_dir / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
