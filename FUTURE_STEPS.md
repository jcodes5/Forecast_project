# Future Development Steps

Use this as the project roadmap after the current weather maps, point forecast, Kogi outlook, isolines, and wind barbs are working.

## 1. Finish ECMWF End-To-End

Goal: make the model dropdown reliably show both GFS and ECMWF.

Steps:

1. Download a small ECMWF test run first using `scripts/download_ecmwf.py --latest --steps 3 6 9 12`.
2. Preprocess only a few forecast hours, such as 3, 6, 9, and 12.
3. Confirm raw `_sfc.grib2` and `_pl.grib2` files appear under `data/raw/ecmwf-hres/YYYYMMDD/HH/`, then confirm processed files appear under `data/preprocessed/ecmwf-hres/YYYYMMDDHH/`.
4. Open `/api/models` and confirm ECMWF appears.
5. Open `/api/variables?model=ecmwf` and confirm variables appear.
6. Compare one ECMWF tile against the equivalent GFS tile.

Do not expand ECMWF to many variables until the small test works.

## 2. Add Pressure-Level Data For Profiles

Goal: make the Point Forecast profile and Skew-T panels useful.

Downloader support is now prepared. Use the shortcut below for the first useful pressure-level dataset:

```powershell
.\point\Scripts\python.exe download_gfs.py --date YYYYMMDD --cycle HH --hours 3 6 9 12 --profile-basic
```

This downloads:

- `TMP`
- `RH`
- `UGRD`
- `VGRD`
- `HGT`

At these levels:

- 850 hPa
- 700 hPa
- 500 hPa

Then preprocess the same fields:

```powershell
.\point\Scripts\python.exe scripts\preprocess_gfs.py --date YYYYMMDD --cycle HH --hours 3 6 9 12 --vars TMP RH UGRD VGRD HGT --levels 850 700 500
```

After preprocessing, check:

```text
/api/profile?model=gfs&step=3&lat=7.8&lon=6.74
/api/skewt?model=gfs&step=3&lat=7.8&lon=6.74
```

If these endpoints return pressure levels with temperature, humidity, wind, and height values, move to step 3.

## 3. Improve The Skew-T View

Goal: move from a simple profile chart to a more recognizable meteorological chart.

Current baseline implemented:

1. Pressure-axis labels.
2. Temperature grid lines.
3. Temperature and dew point profile lines with point markers.
4. Wind barbs beside pressure levels when `UGRD` and `VGRD` are available.
5. Pressure-level height fields exposed by `/api/profile` when `HGT` has been preprocessed.

Future optional polish:

1. Add dry/moist reference lines only if needed for presentation.
2. Add parcel diagnostics only if your report requires them.
3. Add hover readouts for exact level values.

Keep this lightweight. A full professional Skew-T engine is a separate project.

## 4. Refine Kogi Outlook

Goal: make Kogi Outlook report-ready for flood/rainfall interpretation.

Current baseline implemented:

1. Risk thresholds are defined in the API and returned as `thresholds`.
2. Kogi summary fields are returned as `summary`, including highest risk, peak forecast hour, peak rainfall, and wettest town.
3. Kogi towns are included: Lokoja, Okene, Idah, Kabba, Ankpa, Ajaokuta.
4. The frontend shows a summary strip, forecast-hour outlook table, and selected-hour town rainfall table.

Current thresholds:

```text
Minimal: < 1 mm
Low: 1-10 mm
Moderate: 10-25 mm
High: 25-59 mm
Extreme: >= 60 mm
```

Future optional polish:

1. Add true daily or 24-hour accumulated totals after the precipitation accumulation window is standardized.
2. Add export-ready report text if needed for your defense or operational report.
3. Tune thresholds based on your local flood/rainfall reporting requirements.

## 5. Improve Map Overlays

Goal: make overlays clearer and less noisy.

Tasks:

1. Add contour color choices by variable.
2. Reduce precipitation isoline clutter.
3. Add labels only every few contour segments.
4. Let users choose wind density.
5. Add support for pressure-level wind barbs, not only 10m wind.
6. Add MSLP isolines when pressure data exists.

## 6. Split JavaScript By Feature

Goal: make frontend code easier to maintain.

Suggested files:

```text
static/js/api.js
static/js/map_core.js
static/js/weather_maps.js
static/js/overlays.js
static/js/point_forecast.js
static/js/kogi_outlook.js
static/js/charts.js
```

Do this after behavior is stable. Splitting too early makes debugging harder.

## 7. Add Data Availability Indicators

Goal: make missing data obvious to the user.

Tasks:

1. Show available models.
2. Show available variables per model.
3. Disable unavailable overlay toggles.
4. Show a clear message when wind components are missing.
5. Show the latest model run time in the toolbar.

## 8. Add Nigeria Boundaries

Goal: make maps look more professional.

Tasks:

1. Add Nigeria national boundary GeoJSON.
2. Add Kogi State boundary GeoJSON.
3. Add optional state borders.
4. Keep boundaries as SVG/GeoJSON overlays, not raster tiles.

## 9. Add Caching

Goal: improve performance once the data grows.

Backend caching targets:

- loaded `.npy` arrays
- contour calculations
- wind vector samples

Frontend caching targets:

- contour JSON per model/variable/step
- wind JSON per model/step/density

## 10. Deployment Preparation

Goal: make the project demo-safe.

Tasks:

1. Add a `data/sample/` or documented sample dataset.
2. Add a startup command to README.
3. Add screenshots for offline defense/demo fallback.
4. Add environment notes for Windows, WSL2, and conda.
5. Test the app without internet basemap access if possible.

## Recommended Order

Follow this order:

1. ECMWF small test. Code support is prepared; run the download/preprocess commands and verify `/api/variables?model=ecmwf`.
2. Pressure-level GFS profile data.
3. Kogi Outlook refinement.
4. Overlay polish.
5. JavaScript file split.
6. Boundary overlays.
7. Caching.
8. Deployment/demo polish.

The main rule: keep each stage working before expanding scope.
