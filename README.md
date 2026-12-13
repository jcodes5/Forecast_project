# ForecastFusion

A weather mapping and point forecast platform inspired by gkbrkgrr.com. ForecastFusion serves preprocessed GFS and ECMWF arrays as map tiles, supports point inspection, and includes a Kogi State precipitation outlook.

## Current Features

- Weather Maps: Nigeria-only map tiles for available GFS and ECMWF variables.
- Point Forecast: city or coordinate lookup with meteogram support.
- Profile/Skew-T API: fills in when pressure-level variables are preprocessed.
- Kogi Outlook: precipitation summary and risk table for Kogi State.
- Map Overlays: optional isolines for the selected field and 10m wind vectors when wind components are available.
- Data pipeline: byte-range GFS downloader, ECMWF Open Data downloader, and preprocessors that crop fields to Nigeria.

## Project Layout

```text
download_gfs.py                  # NOAA GFS byte-range downloader
ingest.py                        # Automated download/preprocess/publish pipeline
tile_server.py                   # FastAPI app and tile/API server
index.html                       # App shell
static/css/style.css             # Frontend styles
static/js/app.js                 # Frontend map and forecast logic
scripts/preprocess_gfs.py        # GFS GRIB -> Nigeria .npy/.json
scripts/download_ecmwf.py        # ECMWF Open Data downloader
data_handlers/preprocess_ecmwf.py# ECMWF GRIB -> Nigeria .npy/.json
data_handlers/nigeria_bbox.py    # Nigeria/Kogi bounds and city list
data/preprocessed/               # Server-readable arrays
Dockerfile / docker-compose*.yml # Container deployment (Caddy or Tailscale Funnel)
DEPLOY.md                        # Production hosting and automation guide
```

## Setup

Use the same Python environment for installing packages and running scripts.

```powershell
py -3.13 -m venv point
.\point\Scripts\Activate.ps1
pip install -r requirements.txt
```

If you already have the `point` venv, use it directly:

```powershell
.\point\Scripts\python.exe -m pip install -r requirements.txt
```

## Run The App

```powershell
.\point\Scripts\python.exe -m uvicorn tile_server:app --reload --port 8000
```

Open:

```text
http://127.0.0.1:8000
```

## Production Deployment

`ingest.py` automates the whole pull/download/preprocess/publish cycle with
retries, a run lock, atomic publishing, and retention. See [DEPLOY.md](DEPLOY.md)
for Docker Compose, systemd/Caddy, and no-card hosting options (Azure for
Students, Dynu, and Tailscale Funnel).

```powershell
# One pass, latest available GFS and ECMWF cycles
.\point\Scripts\python.exe ingest.py

# Keep running (checks every 30 minutes)
.\point\Scripts\python.exe ingest.py --loop

# Preview commands without downloading anything
.\point\Scripts\python.exe ingest.py --dry-run
```

For containers:

```bash
cp .env.example .env   # set DOMAIN
docker compose up -d --build
```

## GFS Workflow

For the common surface weather map fields, use the batch shortcut:

```powershell
.\point\Scripts\python.exe download_gfs.py --date 20260720 --cycle 18 --hours 3 6 9 12 --surface-defaults
```

For the first useful profile and Skew-T pressure levels, use:

```powershell
.\point\Scripts\python.exe download_gfs.py --date 20260720 --cycle 18 --hours 3 6 9 12 --profile-basic
```

You can also request custom pressure-level fields directly:

```powershell
.\point\Scripts\python.exe download_gfs.py --date 20260720 --cycle 18 --hours 3 6 9 12 --vars TMP RH UGRD VGRD HGT --levels 850 700 500
```

Preprocess surface fields:

```powershell
.\point\Scripts\python.exe scripts\preprocess_gfs.py --date 20260720 --cycle 18 --hours 3 6 9 12 --vars APCP TMP DPT RH UGRD VGRD PRMSL
```

Preprocess profile fields:

```powershell
.\point\Scripts\python.exe scripts\preprocess_gfs.py --date 20260720 --cycle 18 --hours 3 6 9 12 --vars TMP RH UGRD VGRD HGT --levels 850 700 500
```

Output goes to:

```text
data/preprocessed/GFS/2026072018/
```

Verify profile endpoints after preprocessing:

```text
http://127.0.0.1:8000/api/profile?model=gfs&step=3&lat=7.8&lon=6.74
http://127.0.0.1:8000/api/skewt?model=gfs&step=3&lat=7.8&lon=6.74
```

## ECMWF Workflow

Start small first. The ECMWF downloader writes separate surface and pressure-level GRIB files for each step.

```powershell
.\point\Scripts\python.exe scripts\download_ecmwf.py --latest --steps 3 6 9 12
```

Or use a specific cycle:

```powershell
.\point\Scripts\python.exe scripts\download_ecmwf.py --date 20260720 --cycle 18 --steps 3 6 9 12
```

Expected raw files:

```text
data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_sfc.grib2
data/raw/ecmwf-hres/YYYYMMDD/HH/ecmwf_hres_YYYYMMDD_HH_f003_pl.grib2
```

Preprocess:

```powershell
.\point\Scripts\python.exe data_handlers\preprocess_ecmwf.py --date YYYYMMDD --cycle HH --steps 3 6 9 12
```

Output goes to:

```text
data/preprocessed/ecmwf-hres/YYYYMMDDHH/
```

Verify:

```text
http://127.0.0.1:8000/api/models
http://127.0.0.1:8000/api/variables?model=ecmwf
http://127.0.0.1:8000/tiles/ecmwf/precip/3/6/33/29.png
```

## Windows Note For GRIB Preprocessing

The FastAPI app only needs preprocessed `.npy` files. Decoding new `.grib2` files requires `cfgrib` plus the native ECMWF ecCodes library.

On Windows, `pip install eccodes cfgrib` may install Python wrappers without a usable native DLL. Note that a conda-installed `eccodes.dll` can also be blocked by Windows Smart App Control (`OSError ... error 0x11c7: An Application Control policy has blocked this file`). The reliable fix is the `ecmwflibs` wheel, which bundles its own ecCodes DLL (already in `requirements.txt`):

```powershell
.\point\Scripts\python.exe -m pip install ecmwflibs
```

The preprocess scripts import `ecmwflibs` automatically when it is available. Alternatives: `conda install -c conda-forge eccodes cfgrib xarray`, or run preprocessing inside WSL2. You can still run the web app on Windows after the `.npy/.json` files are created.

## Useful Checks

```powershell
.\point\Scripts\python.exe -c "from fastapi.testclient import TestClient; import tile_server; c=TestClient(tile_server.app); print(c.get('/api/models').json())"
```

Check variables:

```text
http://127.0.0.1:8000/api/variables?model=gfs
http://127.0.0.1:8000/api/variables?model=ecmwf
```

## Next Build Targets

- Add more pressure-level fields for profile and Skew-T views.
- Split `static/js/app.js` into feature files once behavior is stable.
- Improve overlay styling, labeling density, and add true meteorological wind barb symbols if needed.
- Add Kogi-only precipitation thresholds and explanations for your report/defense.
