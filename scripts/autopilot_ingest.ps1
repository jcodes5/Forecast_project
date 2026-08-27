$ErrorActionPreference = "Stop"

Set-Location "C:\Users\jatto\point_forecast"
$py = ".\point\Scripts\python.exe"

Write-Host "=== Autopilot ingest started: $(Get-Date -Format s) ==="

# 1) Download latest likely GFS cycle
& $py .\download_gfs.py --hours 0 3 6 9 12 24 --surface-defaults --profile-basic

# 2) Preprocess newest GFS raw run
$gfsDate = Get-ChildItem .\data\raw -Directory |
  Where-Object { $_.Name -match '^\d{8}$' } |
  Sort-Object Name -Descending |
  Select-Object -First 1

if ($gfsDate) {
  $gfsCycle = Get-ChildItem $gfsDate.FullName -Directory |
    Where-Object { $_.Name -match '^\d{2}$' } |
    Sort-Object Name -Descending |
    Select-Object -First 1

  if ($gfsCycle) {
    Write-Host "Processing GFS run: $($gfsDate.Name)$($gfsCycle.Name)"
    & $py .\scripts\preprocess_gfs.py --date $gfsDate.Name --cycle $gfsCycle.Name --hours 0 3 6 9 12 24 --vars APCP TMP DPT RH UGRD VGRD PRMSL
    & $py .\scripts\preprocess_gfs.py --date $gfsDate.Name --cycle $gfsCycle.Name --hours 0 3 6 9 12 24 --vars TMP RH UGRD VGRD HGT --levels 1000 925 850 700 500 300 250 200
  } else {
    Write-Warning "No GFS cycle folder found under $($gfsDate.FullName)."
  }
} else {
  Write-Warning "No dated GFS raw folder found under data/raw."
}

# 3) Download latest likely ECMWF cycle
& $py .\scripts\download_ecmwf.py --latest --steps 3 6 9 12 24

# 4) Preprocess newest ECMWF raw run
$ecDate = Get-ChildItem .\data\raw\ecmwf-hres -Directory |
  Sort-Object Name -Descending |
  Select-Object -First 1

if ($ecDate) {
  $ecCycle = Get-ChildItem $ecDate.FullName -Directory |
    Where-Object { $_.Name -match '^\d{2}$' } |
    Sort-Object Name -Descending |
    Select-Object -First 1

  if ($ecCycle) {
    Write-Host "Processing ECMWF run: $($ecDate.Name)$($ecCycle.Name)"
    & $py .\data_handlers\preprocess_ecmwf.py --date $ecDate.Name --cycle $ecCycle.Name --steps 3 6 9 12 24
  } else {
    Write-Warning "No ECMWF cycle folder found under $($ecDate.FullName)."
  }
} else {
  Write-Warning "No ECMWF raw folder found under data/raw/ecmwf-hres."
}

Write-Host "=== Autopilot ingest completed: $(Get-Date -Format s) ==="
