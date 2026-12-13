#!/usr/bin/env python3
"""
Automated GFS + ECMWF ingestion for ForecastFusion.

This is the production counterpart of the manual download/preprocess commands
in the README. On every run it:

  1. works out the newest cycle that should be available for each model
  2. downloads it (GFS byte-range files, ECMWF Open Data GRIB)
  3. preprocesses into a staging directory
  4. publishes the run with an atomic rename so the tile server never sees
     half-written arrays
  5. prunes old runs and raw GRIB files

It is safe to run repeatedly: completed runs are detected by a `.complete`
marker inside the preprocessed run directory and are skipped. A file lock
prevents two ingestion processes from running at the same time.

Examples:
    python ingest.py                       # one pass, both models
    python ingest.py --model gfs           # only GFS
    python ingest.py --date 20260720 --cycle 18
    python ingest.py --loop --interval 1800
    python ingest.py --dry-run             # show what would run
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PREPROCESSED_DIR = DATA_DIR / "preprocessed"
STAGING_DIR = DATA_DIR / "staging"
LOCK_PATH = DATA_DIR / ".ingest.lock"

PYTHON = sys.executable
GFS_DOWNLOAD = PROJECT_ROOT / "download_gfs.py"
GFS_PREPROCESS = PROJECT_ROOT / "scripts" / "preprocess_gfs.py"
ECMWF_DOWNLOAD = PROJECT_ROOT / "scripts" / "download_ecmwf.py"
ECMWF_PREPROCESS = PROJECT_ROOT / "data_handlers" / "preprocess_ecmwf.py"

CYCLE_HOURS = [0, 6, 12, 18]
GFS_PUBLISH_LAG = timedelta(hours=5)
ECMWF_PUBLISH_LAG = timedelta(hours=7)
RUN_TAG_RE = re.compile(r"^\d{10}$")
DATE_RE = re.compile(r"^\d{8}$")

DEFAULT_GFS_HOURS = [0, 3, 6, 9, 12, 24]
DEFAULT_GFS_SURFACE_VARS = ["APCP", "TMP", "DPT", "RH", "UGRD", "VGRD", "PRMSL"]
DEFAULT_GFS_PROFILE_VARS = ["TMP", "RH", "UGRD", "VGRD", "HGT"]
DEFAULT_GFS_LEVELS = [1000, 925, 850, 700, 500, 300, 250, 200]
DEFAULT_ECMWF_STEPS = [3, 6, 9, 12, 24]

REQUIRED_FIELDS = {
    "gfs": (
        "APCP_surface",
        "TMP_2m",
        "DPT_2m",
        "RH_2m",
        "WIND_10m_speed",
        "PRMSL_meanSea",
    ),
    "ecmwf": (
        "tp_surface",
        "t2m",
        "d2m",
        "wind10m_speed",
        "prmsl",
    ),
}

MODEL_DIRS = {"gfs": "GFS", "ecmwf": "ecmwf-hres"}
MODEL_LAGS = {"gfs": GFS_PUBLISH_LAG, "ecmwf": ECMWF_PUBLISH_LAG}

log = logging.getLogger("ingest")


def setup_logging(verbose: bool = False) -> None:
    logging.Formatter.converter = time.gmtime
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
    )


@contextmanager
def ingest_lock(path: Path) -> Iterator[bool]:
    """Non-blocking cross-platform advisory lock; yields True if acquired."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    acquired = False
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write("lock\n")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                acquired = True
            except OSError:
                acquired = False
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                acquired = False
        yield acquired
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def floor_to_cycle(moment: datetime, cycle_hours: list[int]) -> datetime:
    eligible = [hour for hour in cycle_hours if hour <= moment.hour]
    if eligible:
        return moment.replace(hour=max(eligible), minute=0, second=0, microsecond=0)
    previous = moment - timedelta(days=1)
    return previous.replace(hour=max(cycle_hours), minute=0, second=0, microsecond=0)


def candidate_cycles(
    now: datetime, lag: timedelta, cycle_hours: list[int], lookback_hours: int
) -> list[datetime]:
    cursor = floor_to_cycle(now - lag, cycle_hours)
    earliest = now - timedelta(hours=lookback_hours)
    candidates: list[datetime] = []
    while cursor >= earliest:
        candidates.append(cursor)
        earlier = [hour for hour in cycle_hours if hour < cursor.hour]
        if earlier:
            cursor = cursor.replace(hour=max(earlier))
        else:
            cursor = (cursor - timedelta(days=1)).replace(hour=max(cycle_hours))
    return candidates


def model_dir(model: str) -> Path:
    return PREPROCESSED_DIR / MODEL_DIRS[model]


def run_dir(model: str, run_tag: str) -> Path:
    return model_dir(model) / run_tag


def is_published(model: str, run_tag: str) -> bool:
    return (run_dir(model, run_tag) / ".complete").exists()


def has_published_run(model: str) -> bool:
    directory = model_dir(model)
    if not directory.exists():
        return False
    return any(
        (child / ".complete").exists()
        for child in directory.iterdir()
        if child.is_dir() and RUN_TAG_RE.match(child.name)
    )


def raw_run_dir(model: str, date: str, cycle: str) -> Path:
    if model == "gfs":
        return RAW_DIR / date / cycle
    return RAW_DIR / "ecmwf-hres" / date / cycle


def staging_run_dir(model: str, run_tag: str) -> Path:
    return STAGING_DIR / model / run_tag


def run_step(label: str, cmd: list[str | Path], dry_run: bool) -> int:
    printable = " ".join(shlex.quote(str(part)) for part in cmd)
    log.info("%s: %s", label, printable)
    if dry_run:
        return 0
    proc = subprocess.run(
        [str(part) for part in cmd],
        cwd=str(PROJECT_ROOT),
        text=True,
        capture_output=True,
    )
    for line in (proc.stdout or "").splitlines():
        log.info("  | %s", line)
    for line in (proc.stderr or "").splitlines():
        log.warning("  | %s", line)
    if proc.returncode != 0:
        log.warning("%s exited with code %s", label, proc.returncode)
    return proc.returncode


def discard_staging(model: str, run_tag: str, keep: bool) -> None:
    staging = staging_run_dir(model, run_tag)
    if not staging.exists():
        return
    if keep:
        log.warning("keeping staging directory: %s", staging)
        return
    shutil.rmtree(staging, ignore_errors=True)


def validate_staging(
    model: str,
    staging: Path,
    steps: list[int],
    required_fields: list[str] | None = None,
) -> None:
    """Refuse to publish a run that is missing core fields for a requested step."""
    required = required_fields or REQUIRED_FIELDS.get(model)
    if required is None:
        raise ValueError(f"No completeness rules for model: {model}")
    missing: list[str] = []
    for step in steps:
        for field in required:
            match = next(
                (
                    path
                    for path in staging.glob(f"{field}_*f{step:03d}.npy")
                    if path.with_suffix(".json").exists()
                ),
                None,
            )
            if match is None:
                missing.append(f"{field}/f{step:03d}")
    if missing:
        preview = ", ".join(missing[:6])
        suffix = "" if len(missing) <= 6 else f" (+{len(missing) - 6} more)"
        raise RuntimeError(
            f"{model.upper()} staging is incomplete for {len(missing)} field/step "
            f"combination(s): {preview}{suffix}"
        )


def write_marker(staging: Path, model: str, run_tag: str, steps: list[int]) -> None:
    payload = {
        "model": model,
        "run": run_tag,
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "steps": steps,
    }
    (staging / ".complete").write_text(json.dumps(payload, indent=2))


def rename_with_retries(source: Path, target: Path, attempts: int = 5) -> None:
    for attempt in range(attempts):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.5)


def publish_run(staging: Path, final: Path) -> None:
    if not any(staging.glob("*.npy")):
        raise RuntimeError(f"refusing to publish empty staging run: {staging}")
    final.parent.mkdir(parents=True, exist_ok=True)
    trash: Path | None = None
    if final.exists():
        trash = final.with_name(f".replaced-{final.name}-{int(time.time())}")
        rename_with_retries(final, trash)
    try:
        rename_with_retries(staging, final)
    except Exception:
        if trash is not None and not final.exists():
            rename_with_retries(trash, final)
        raise
    if trash is not None:
        shutil.rmtree(trash, ignore_errors=True)


def remove_raw_run(model: str, date: str, cycle: str) -> None:
    path = raw_run_dir(model, date, cycle)
    if not path.exists():
        return
    shutil.rmtree(path, ignore_errors=True)
    log.info("removed raw GRIB directory %s", path)
    try:
        path.parent.rmdir()
    except OSError:
        pass


def prune_preprocessed(model: str, keep_runs: int) -> None:
    directory = model_dir(model)
    if keep_runs <= 0 or not directory.exists():
        return
    runs = sorted(
        (
            child
            for child in directory.iterdir()
            if child.is_dir() and RUN_TAG_RE.match(child.name)
        ),
        key=lambda path: path.name,
        reverse=True,
    )
    for old_run in runs[keep_runs:]:
        log.info("pruning old %s run %s", model.upper(), old_run.name)
        shutil.rmtree(old_run, ignore_errors=True)


def prune_staging(max_age_hours: int = 48) -> None:
    if not STAGING_DIR.exists():
        return
    cutoff = time.time() - max_age_hours * 3600
    for model_staging in STAGING_DIR.iterdir():
        if not model_staging.is_dir():
            continue
        for run_staging in model_staging.iterdir():
            try:
                if run_staging.is_dir() and run_staging.stat().st_mtime < cutoff:
                    log.info("removing stale staging directory %s", run_staging)
                    shutil.rmtree(run_staging, ignore_errors=True)
            except OSError:
                continue


def attempt_gfs(date: str, cycle: str, run_tag: str, args: argparse.Namespace) -> bool:
    hours = [str(hour) for hour in args.gfs_hours]
    levels = [str(level) for level in args.gfs_levels]

    download_cmd: list[str | Path] = [
        PYTHON,
        GFS_DOWNLOAD,
        "--date",
        date,
        "--cycle",
        cycle,
        "--hours",
        *hours,
        "--surface-defaults",
        "--vars",
        *DEFAULT_GFS_PROFILE_VARS,
        "--levels",
        *levels,
    ]
    if run_step("GFS download", download_cmd, args.dry_run) != 0:
        return False

    staging_root = STAGING_DIR / "gfs"
    surface_cmd: list[str | Path] = [
        PYTHON,
        GFS_PREPROCESS,
        "--date",
        date,
        "--cycle",
        cycle,
        "--hours",
        *hours,
        "--vars",
        *DEFAULT_GFS_SURFACE_VARS,
        "--out-dir",
        str(staging_root),
    ]
    profile_cmd: list[str | Path] = [
        PYTHON,
        GFS_PREPROCESS,
        "--date",
        date,
        "--cycle",
        cycle,
        "--hours",
        *hours,
        "--vars",
        *DEFAULT_GFS_PROFILE_VARS,
        "--levels",
        *levels,
        "--out-dir",
        str(staging_root),
    ]

    if args.dry_run:
        run_step("GFS surface preprocess", surface_cmd, True)
        run_step("GFS profile preprocess", profile_cmd, True)
        log.info("dry run: GFS %s would be published", run_tag)
        return True

    staging = staging_run_dir("gfs", run_tag)
    discard_staging("gfs", run_tag, False)
    staging_root.mkdir(parents=True, exist_ok=True)

    if run_step("GFS surface preprocess", surface_cmd, False) != 0:
        discard_staging("gfs", run_tag, args.keep_staging)
        return False
    if run_step("GFS profile preprocess", profile_cmd, False) != 0:
        discard_staging("gfs", run_tag, args.keep_staging)
        return False
    try:
        validate_staging("gfs", staging, args.gfs_hours)
        write_marker(staging, "gfs", run_tag, args.gfs_hours)
        publish_run(staging, run_dir("gfs", run_tag))
    except Exception:
        log.exception("GFS publish failed for %s", run_tag)
        discard_staging("gfs", run_tag, args.keep_staging)
        return False
    return True


def ecmwf_raw_files(date: str, cycle: str, steps: list[int]) -> list[Path]:
    base = raw_run_dir("ecmwf", date, cycle)
    cycle_number = int(cycle)
    files: list[Path] = []
    for step in steps:
        for kind in ("sfc", "pl"):
            files.append(
                base
                / f"ecmwf_hres_{date}_{cycle_number:02d}_f{step:03d}_{kind}.grib2"
            )
    return files


def attempt_ecmwf(date: str, cycle: str, run_tag: str, args: argparse.Namespace) -> bool:
    steps = [str(step) for step in args.ecmwf_steps]
    download_cmd: list[str | Path] = [
        PYTHON,
        ECMWF_DOWNLOAD,
        "--date",
        date,
        "--cycle",
        str(int(cycle)),
        "--steps",
        *steps,
    ]
    if run_step("ECMWF download", download_cmd, args.dry_run) != 0:
        return False

    staging_root = STAGING_DIR / "ecmwf"
    preprocess_cmd: list[str | Path] = [
        PYTHON,
        ECMWF_PREPROCESS,
        "--date",
        date,
        "--cycle",
        cycle,
        "--steps",
        *[str(step) for step in args.ecmwf_steps],
        "--out-dir",
        str(staging_root),
    ]

    if args.dry_run:
        run_step("ECMWF preprocess", preprocess_cmd, True)
        log.info("dry run: ECMWF %s would be published", run_tag)
        return True

    missing = [
        path.name
        for path in ecmwf_raw_files(date, cycle, args.ecmwf_steps)
        if not path.exists() or path.stat().st_size == 0
    ]
    if missing:
        log.warning(
            "ECMWF %s not fully published yet (%d missing file(s), e.g. %s)",
            run_tag,
            len(missing),
            missing[0],
        )
        return False

    staging = staging_run_dir("ecmwf", run_tag)
    discard_staging("ecmwf", run_tag, False)
    staging_root.mkdir(parents=True, exist_ok=True)

    if run_step("ECMWF preprocess", preprocess_cmd, False) != 0:
        discard_staging("ecmwf", run_tag, args.keep_staging)
        return False
    try:
        validate_staging("ecmwf", staging, args.ecmwf_steps)
        write_marker(staging, "ecmwf", run_tag, args.ecmwf_steps)
        publish_run(staging, run_dir("ecmwf", run_tag))
    except Exception:
        log.exception("ECMWF publish failed for %s", run_tag)
        discard_staging("ecmwf", run_tag, args.keep_staging)
        return False
    return True


def ingest_model(model: str, args: argparse.Namespace, now: datetime) -> bool:
    if args.date:
        moment = datetime.strptime(f"{args.date}{args.cycle}", "%Y%m%d%H").replace(
            tzinfo=timezone.utc
        )
        candidates = [moment]
    else:
        candidates = candidate_cycles(
            now,
            MODEL_LAGS[model],
            CYCLE_HOURS,
            args.lookback_hours,
        )

    if not candidates:
        log.warning("%s: no candidate cycles to try", model.upper())
        return False

    for moment in candidates:
        date = moment.strftime("%Y%m%d")
        cycle = f"{moment.hour:02d}"
        run_tag = f"{date}{cycle}"

        if is_published(model, run_tag) and not args.force:
            log.info("%s %s already published; nothing to do", model.upper(), run_tag)
            return True

        log.info("%s %s is not published; starting ingestion", model.upper(), run_tag)
        if model == "gfs":
            ok = attempt_gfs(date, cycle, run_tag, args)
        else:
            ok = attempt_ecmwf(date, cycle, run_tag, args)

        if ok:
            if args.dry_run:
                log.info("dry run complete for %s %s", model.upper(), run_tag)
            else:
                log.info("%s %s published", model.upper(), run_tag)
                if not args.keep_raw:
                    remove_raw_run(model, date, cycle)
            return True

        log.warning("%s %s ingest attempt failed; checking older cycles", model.upper(), run_tag)

    return False


def run_once(args: argparse.Namespace) -> int:
    if args.now:
        try:
            now = datetime.fromisoformat(args.now.replace("Z", "+00:00"))
        except ValueError:
            log.error("--now must be an ISO 8601 timestamp, e.g. 2026-07-20T18:30:00Z")
            return 2
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        now = now.astimezone(timezone.utc)
    else:
        now = datetime.now(timezone.utc)

    with ingest_lock(LOCK_PATH) as acquired:
        if not acquired:
            log.warning("another ingestion run holds the lock; skipping")
            return 0

        models = ["gfs", "ecmwf"] if args.model == "all" else [args.model]
        failures: list[str] = []

        for model in models:
            try:
                if not ingest_model(model, args, now):
                    failures.append(model)
            except Exception:
                log.exception("%s ingestion crashed", model.upper())
                failures.append(model)

        if not args.no_prune and not args.dry_run:
            for model in models:
                prune_preprocessed(model, args.keep_runs)
            if not args.keep_staging:
                prune_staging()

        if args.strict and failures:
            return 1
        if failures and not any(has_published_run(model) for model in failures):
            return 1
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--model", choices=["all", "gfs", "ecmwf"], default="all")
    parser.add_argument("--date", help="Force a run date (YYYYMMDD)")
    parser.add_argument("--cycle", help="Force a run cycle (00/06/12/18)")
    parser.add_argument(
        "--gfs-hours",
        nargs="+",
        type=int,
        default=DEFAULT_GFS_HOURS,
        help="GFS forecast hours to ingest",
    )
    parser.add_argument(
        "--gfs-levels",
        nargs="+",
        type=int,
        default=DEFAULT_GFS_LEVELS,
        help="GFS pressure levels (hPa) to ingest",
    )
    parser.add_argument(
        "--ecmwf-steps",
        nargs="+",
        type=int,
        default=DEFAULT_ECMWF_STEPS,
        help="ECMWF forecast steps to ingest",
    )
    parser.add_argument(
        "--lookback-hours",
        type=int,
        default=24,
        help="How far back to look for an unpublished cycle",
    )
    parser.add_argument(
        "--keep-runs",
        type=int,
        default=4,
        help="Number of preprocessed runs to keep per model",
    )
    parser.add_argument("--no-prune", action="store_true", help="Disable retention")
    parser.add_argument("--keep-raw", action="store_true", help="Keep raw GRIB files")
    parser.add_argument(
        "--keep-staging",
        action="store_true",
        help="Keep failed/stale staging directories for inspection",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-ingest a run even if it is already published",
    )
    parser.add_argument("--dry-run", action="store_true", help="Log commands only")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero whenever any model attempt fails",
    )
    parser.add_argument("--loop", action="store_true", help="Run forever")
    parser.add_argument(
        "--interval",
        type=int,
        default=1800,
        help="Seconds between loop iterations",
    )
    parser.add_argument(
        "--now",
        help="Override current UTC time (ISO 8601), useful for testing",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)

    if bool(args.date) != bool(args.cycle):
        parser.error("--date and --cycle must be used together")
    if args.date and not DATE_RE.match(args.date):
        parser.error("--date must be YYYYMMDD")
    if args.cycle:
        args.cycle = args.cycle.zfill(2)
        if args.cycle not in {"00", "06", "12", "18"}:
            parser.error("--cycle must be 00, 06, 12 or 18")
    if args.loop and args.now:
        parser.error("--now cannot be combined with --loop")
    if args.interval < 60:
        parser.error("--interval must be at least 60 seconds")

    if not args.loop:
        return run_once(args)

    log.info("ingestion loop started (interval %ss)", args.interval)
    while True:
        try:
            run_once(args)
        except Exception:
            log.exception("ingestion cycle crashed")
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            log.info("interrupted; exiting")
            return 0


if __name__ == "__main__":
    sys.exit(main())
