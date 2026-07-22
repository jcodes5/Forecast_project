# Nigeria Precipitation Outlook â€” SIWES starter

A minimal GFS-based weather-map pipeline: download one field from NOAA's
public GFS feed â†’ decode it with cfgrib â†’ serve it as map tiles â†’ view it
on a Leaflet map. Scoped for one variable, one model, one region (Nigeria,
centered on the Kogi State / Niger-Benue confluence area) â€” see the
conversation that produced this for why that scope matters against a
3-4 month SIWES timeline.

## What's actually verified vs. what isn't

Be honest about this in your report â€” supervisors notice when students
pretend everything "just worked."

- **[Tested, working]** `scripts/preprocess_gfs.py` â€” verified against a
  synthetic GRIB2 message built with eccodes (same decode path cfgrib
  uses for real GFS files). Cropping, metadata extraction, and array
  export all confirmed correct.
- **[Tested, working]** `tile_server.py` â€” verified end-to-end with
  FastAPI's TestClient against synthetic preprocessed data: `/api/steps`,
  `/tiles/.../{z}/{x}/{y}.png` (both inside and outside the data bbox),
  `/api/inspect`, and the index page all returned correct responses.
- **[Untested against live data]** `download_gfs.py` â€” the URL
  pattern and `.idx` byte-range technique are correct per current NOAA/AWS
  documentation, but this was written from a sandbox with no outbound
  access to NOAA/AWS. **You will be the first person to run this against
  a real file.** If it breaks, the error messages are written to tell you
  what to check (wrong variable name, cycle not published yet, etc.) â€”
  read them, don't just rerun blindly.

## Setup

This project has been verified with Python 3.12/3.13. If you are on
Python 3.14, `pip` may fail to find compatible wheels for NumPy and the
other scientific packages in this stack yet, so create the virtual
environment with a supported interpreter first.

```bash
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If `py -3.13` is not available on your machine, install Python 3.13 or
3.12 and rerun the venv command with that version.

`pip install cfgrib` on Linux pulls in prebuilt eccodes binaries
automatically (confirmed during this build â€” no separate `apt install
libeccodes-dev` needed here). If you're on Windows and it fails, the
fallback is WSL2 or `conda install -c conda-forge eccodes cfgrib`, which
handles the native library more reliably than pip on Windows.

If you prefer Command Prompt instead of PowerShell, use `.venv\Scripts\activate.bat`.

## Run it

```bash
# 1. Download a few forecast hours of total precipitation
python download_gfs.py --hours 0 3 6 9 12 24 --var APCP --level surface

# 2. Decode + crop + save as arrays using the same --date/--cycle values
#    printed by download_gfs.py. The newer preprocessor writes into
#    data/preprocessed/GFS/YYYYMMDDHH, while the API also supports the
#    existing flat data/preprocessed/*.npy samples in this repo.
python scripts/preprocess_gfs.py --date YYYYMMDD --cycle HH --hours 0 3 6 9 12 24 --vars APCP

# 3. Serve
uvicorn tile_server:app --reload --port 8000
# open http://localhost:8000
```

The app now has three views:

- **Weather Maps** â€” Nigeria-only model/variable/hour maps for GFS and ECMWF when their preprocessed arrays are present.
- **Point Forecast** â€” city or coordinate forecast lookup with meteogram support; upper-air profile/skew-T panels fill in once pressure-level variables are preprocessed.
- **Kogi Outlook** â€” Kogi State precipitation summary from the precipitation fields.

ECMWF setup follows the same pattern:

```bash
python scripts/download_ecmwf.py --latest --steps 0 3 6 9 12 24 48 72
python data_handlers/preprocess_ecmwf.py --date YYYYMMDD --cycle HH --steps 0 3 6 9 12 24 48 72
```

If step 1 fails with a 404 on the `.idx`, the cycle you asked for probably
isn't published yet â€” GFS 0.25 typically lags ~3-4 hours behind the cycle
time. Try an earlier cycle.

## Next step

Start the tile server and verify the map in the browser:

```bash
uvicorn tile_server:app --reload --port 8000
# open http://localhost:8000
```

If the map loads and the step selector shows your processed forecast
hours, the pipeline is working end to end.

## Before you trust the numbers in your report

Read the caveat at the top of `preprocess_gfs.py` about precipitation
accumulation windows. GFS APCP fields are accumulated over a window that
is *not* uniformly "3 hours" across the whole forecast â€” the `.idx`
description string for each message (printed by `download_gfs.py`) tells
you the true window. Check it per step; don't assume.

## Build plan (matches the 3-4 month SIWES scope discussed)

1. **Weeks 1-2** â€” get this starter running against real data end to end;
   write the research section of your report (what GRIB2/NWP/GFS are, why
   precipitation matters for flood risk around Lokoja/Kogi). This is
   where most of your debugging time will actually go â€” budget for it.
2. **Weeks 3-5** â€” tune the map to look presentable: fixed color scale
   across steps (pass `?vmin=&vmax=` consistently instead of relying on
   the current per-tile min/max), zoom/bounds locked to Kogi State, maybe
   a second colormap ramp option.
3. **Weeks 6-7** â€” one additional feature, pick ONE: a second variable
   (2m temperature â€” same pipeline pattern, just change `--var TMP --level
   "2 m above ground"`), or a point-forecast lookup for a handful of Kogi
   towns instead of a second full map layer (much less work than a second
   tile pipeline).
4. **Remaining weeks** â€” report writing, screenshots/screen recording as
   a defense backup in case live internet/demo fails on the day, and only
   deploy it live (Render/Railway free tier) if you have time left over â€”
   your defense requirement (proof of research + result) doesn't need it.

## What's deliberately NOT in this starter

Isolines, wind barbs, skew-T diagrams, multi-model support. All present
in the repo that inspired this, all correctly out of scope for your
timeline. Don't add them unless weeks 1-7 above finish early.

If you prefer Command Prompt instead of PowerShell, use `.venv\Scripts\activate.bat`.

### Windows note for GRIB preprocessing

The FastAPI app and tile server only need the preprocessed `.npy` files. Decoding
new `.grib2` files requires `cfgrib` plus the native ECMWF ecCodes library. On
Windows, `pip install eccodes cfgrib` may install the Python wrappers without the
native DLL, which causes `RuntimeError: Cannot find the ecCodes library`.

Use one of these for preprocessing:

```bash
# Recommended on Windows if you use conda/mamba
conda install -c conda-forge eccodes cfgrib xarray

# Or run the preprocessing commands inside WSL2
```

