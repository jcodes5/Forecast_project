"""
Note for you

Download ECMWF HRES fields from ECMWF Open Data.

The downloader writes separate surface and pressure-level GRIB files per step:

  data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_sfc.grib2
  data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_pl.grib2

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

CYCLE_STREAM = {0: "oper", 6: "oper", 12: "oper", 18: "oper"}
PUBLISH_LAG_HOURS = {"oper": 7, "scda": 9}


SURFACE_PARAMS = ["2t", "2d", "tp", "msl", "10u", "10v", "mucape"]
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


def surface_request(
    date: str,
    cycle: int,
    step: int,
    stream: str,
    params: list[str] | None = None,
) -> dict:
    request = base_request(date, cycle, step, stream)
    request.update({"levtype": "sfc", "param": params or SURFACE_PARAMS})
    return request


def pressure_request(date: str, cycle: int, step: int, stream: str) -> dict:
    request = base_request(date, cycle, step, stream)
    request.update({"levtype": "pl", "levelist": PRESSURE_LEVELS, "param": PRESSURE_PARAMS})
    return request


def stream_candidates(cycle: int, forced_stream: str | None = None) -> list[str]:
    if forced_stream:
        return [forced_stream]

    default_stream = CYCLE_STREAM[cycle]
    alternate_stream = "oper" if default_stream == "scda" else "scda"
    return [default_stream, alternate_stream]


def is_valid_step(step: int, stream: str) -> bool:
    if stream == "scda":
        return 0 <= step <= 90 and step % 3 == 0

    # oper
    if 0 <= step <= 144:
        return step % 3 == 0

    if 150 <= step <= 240:
        return step % 6 == 0

    return False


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
    ap.add_argument(
        "--cycle",
        type=int,
        choices=[0, 6, 12, 18],
        help="Cycle hour",
    )
    ap.add_argument(
        "--steps",
        nargs="+",
        type=int,
        default=[3, 6, 9, 12],
        help="Forecast hours",
    )
    ap.add_argument(
        "--latest",
        action="store_true",
        help="Use latest likely available cycle",
    )
    ap.add_argument(
        "--stream",
        choices=["oper", "scda"],
        help="Force stream",
    )
    ap.add_argument(
        "--surface-only",
        action="store_true",
        help="Download only surface fields",
    )
    ap.add_argument(
        "--pressure-only",
        action="store_true",
        help="Download only pressure-level fields",
    )
    ap.add_argument(
        "--source",
        default="ecmwf",
        choices=["ecmwf", "aws", "azure", "google"],
        help="ECMWF Open Data source; use aws for archives older than ~4 days",
    )
    ap.add_argument(
        "--precip-only",
        action="store_true",
        help="Download only total precipitation (implies --surface-only)",
    )

    args = ap.parse_args()

    if args.precip_only:
        args.surface_only = True

    if args.surface_only and args.pressure_only:
        ap.error("Choose at most one of --surface-only or --pressure-only")

    if args.latest or (not args.date and args.cycle is None):
        date, cycle = latest_available_cycle()
        print(f"Auto-detected latest cycle: {date} {cycle:02d}Z")
    else:
        if not args.date or args.cycle is None:
            ap.error("--date and --cycle are required unless --latest is used")

        date, cycle = args.date, args.cycle

    out_dir = RAW_DIR / date / f"{cycle:02d}"
    out_dir.mkdir(parents=True, exist_ok=True)

    client = Client(args.source)
    surface_params = ["tp"] if args.precip_only else SURFACE_PARAMS

    success = 0
    expected = 0
    chosen_stream = None
    valid_steps: list[int] = []
    skipped: list[int] = []

    # Find a working ECMWF stream
    for candidate_stream in stream_candidates(cycle, args.stream):

        candidate_steps = [
            step
            for step in args.steps
            if is_valid_step(step, candidate_stream)
        ]

        if not candidate_steps:
            continue

        if args.stream:
            chosen_stream = candidate_stream
            valid_steps = candidate_steps
            skipped = sorted(set(args.steps) - set(candidate_steps))
            break

        probe_step = candidate_steps[0]
        probe_path = (
            out_dir
            / f".stream_probe_{candidate_stream}.grib2"
        )

        try:
            client.retrieve(
                surface_request(
                    date,
                    cycle,
                    probe_step,
                    candidate_stream,
                    surface_params,
                ),
                str(probe_path),
            )

            chosen_stream = candidate_stream
            valid_steps = candidate_steps

            skipped = sorted(
                set(args.steps) - set(candidate_steps)
            )

            break

        except Exception as exc:
            print(
                f"WARNING: stream {candidate_stream} probe failed "
                f"for f{probe_step:03d}: {exc}"
            )

        finally:
            if probe_path.exists():
                probe_path.unlink(missing_ok=True)

    if chosen_stream is None:
        print(
            "ERROR: unable to find a working ECMWF "
            "stream for this cycle/date"
        )
        return 1

    if skipped:
        print(
            f"WARNING: skipping invalid steps for "
            f"{chosen_stream}: {skipped}"
        )

    print(
        f"Downloading ECMWF HRES {chosen_stream} "
        f"{date} {cycle:02d}Z -> {out_dir}"
    )

    print(f"Steps: {valid_steps}")

    for step in valid_steps:
        print(f"  [f{step:03d}]")

        if not args.pressure_only:
            expected += 1

            if retrieve_one(
                client,
                surface_request(
                    date,
                    cycle,
                    step,
                    chosen_stream,
                    surface_params,
                ),
                out_dir
                / (
                    f"ecmwf_hres_{date}_{cycle:02d}"
                    f"_f{step:03d}_sfc.grib2"
                ),
            ):
                success += 1

        if not args.surface_only:
            expected += 1

            if retrieve_one(
                client,
                pressure_request(
                    date,
                    cycle,
                    step,
                    chosen_stream,
                ),
                out_dir
                / (
                    f"ecmwf_hres_{date}_{cycle:02d}"
                    f"_f{step:03d}_pl.grib2"
                ),
            ):
                success += 1

    print(f"\nDone. {success}/{expected} files downloaded.")

    print(
        "Next: python data_handlers/preprocess_ecmwf.py "
        f"--date {date} "
        f"--cycle {cycle:02d} "
        f"--steps {' '.join(map(str, valid_steps))}"
    )

    return 0 if success else 1



if __name__ == "__main__":
    sys.exit(main())