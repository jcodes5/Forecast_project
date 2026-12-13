const API = window.location.protocol === 'file:' ? 'http://localhost:8000' : window.location.origin;

const models = {};
let legendScale = null;
const mapState = { lat: 9.1, lon: 8.2, zoom: 6, dragging: false, startX: 0, startY: 0, startLat: 9.1, startLon: 8.2 };
const kogiState = { lat: 7.55, lon: 6.5, zoom: 8, dragging: false, startX: 0, startY: 0, startLat: 7.55, startLon: 6.5 };
const overlayState = { contours: null, wind: null, token: 0 };
const boundaryState = { nigeria: null, kogi: null };
const kogiOutlookState = { data: null };
const compareState = { data: null, loading: false };
let cityItems = [];

const $ = (id) => document.getElementById(id);

// ===== Theme =====
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function chartTheme() {
  return {
    grid: cssVar('--viz-grid'),
    axis: cssVar('--viz-axis'),
    label: cssVar('--viz-label'),
    temp: cssVar('--viz-temp'),
    dewpoint: cssVar('--viz-dewpoint'),
    precip: cssVar('--viz-precip'),
    gfs: cssVar('--viz-gfs'),
    ecmwf: cssVar('--viz-ecmwf'),
    crosshair: cssVar('--viz-crosshair'),
  };
}

const chartState = { meteogram: null, skewt: null, pointMeta: null };

function rerenderCharts() {
  const meteogramSvg = $('meteogram');
  const skewtSvg = $('skewt');
  if (meteogramSvg && meteogramSvg.clientWidth && chartState.meteogram) {
    meteogramChart(meteogramSvg, chartState.meteogram);
  }
  if (skewtSvg && skewtSvg.clientWidth && chartState.skewt) {
    skewChart(skewtSvg, chartState.skewt, chartState.pointMeta);
  }
  const compareSvg = $('compareChart');
  if (compareSvg && compareSvg.clientWidth && compareState.data) {
    comparisonChart(compareSvg, compareState.data);
  }
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem('nwp-theme', theme);
  const btn = $('themeToggle');
  if (btn) {
    btn.setAttribute('aria-pressed', String(theme === 'light'));
    btn.setAttribute('aria-label', `Switch to ${theme === 'light' ? 'dark' : 'light'} theme`);
  }
  requestAnimationFrame(rerenderCharts);
}

// ===== Formatting =====
const UNIT_LABELS = { degC: '°C', mm: 'mm', '%': '%', 'm/s': 'm/s', hPa: 'hPa', gpm: 'gpm', 'J/kg': 'J/kg', kt: 'kt' };
const fmtUnits = (u) => UNIT_LABELS[u] || u || '';

// ===== Status / busy helpers =====
function setStatus(el, message, isError = false) {
  if (!el) return;
  el.textContent = message;
  el.classList.toggle('is-error', Boolean(isError));
}

function setBusy(btn, busy) {
  if (!btn) return;
  btn.disabled = busy;
  btn.classList.toggle('btn-loading', busy);
}

function setButtonEnabled(btn, enabled) {
  if (!btn) return;
  btn.disabled = !enabled;
  btn.setAttribute('aria-disabled', String(!enabled));
}

function updateChartDownloadButtons() {
  setButtonEnabled($('downloadMeteogram'), Array.isArray(chartState.meteogram) && chartState.meteogram.length > 0);
  setButtonEnabled($('downloadSkewt'), Array.isArray(chartState.skewt) && chartState.skewt.length > 0);
  setButtonEnabled($('downloadComparison'), Array.isArray(compareState.data?.series) && compareState.data.series.length > 0);
}

function skeletonMetrics(container, count = 4) {
  if (!container) return;
  container.innerHTML = Array.from({ length: count }, () => '<div class="metric skeleton"></div>').join('');
}

function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }
function lonToWorldX(lon, zoom) { return ((lon + 180) / 360) * (256 * (2 ** zoom)); }
function latToWorldY(lat, zoom) {
  const latRad = lat * Math.PI / 180;
  return (0.5 - Math.log((1 + Math.sin(latRad)) / (1 - Math.sin(latRad))) / (4 * Math.PI)) * (256 * (2 ** zoom));
}
function worldXToLon(x, zoom) { return (x / (256 * (2 ** zoom))) * 360 - 180; }
function worldYToLat(y, zoom) {
  const n = Math.PI - 2 * Math.PI * y / (256 * (2 ** zoom));
  return (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
}
function fmt(value, digits = 1) { return value === null || value === undefined || Number.isNaN(value) ? '-' : Number(value).toFixed(digits); }
function signed(value, digits = 1) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-';
  return `${value > 0 ? '+' : ''}${Number(value).toFixed(digits)}`;
}

function formatAccumulation(accumulation) {
  if (!accumulation || accumulation.start_hour === null || accumulation.start_hour === undefined
    || accumulation.end_hour === null || accumulation.end_hour === undefined) {
    return 'accumulation window unavailable';
  }
  return `${accumulation.start_hour}-${accumulation.end_hour} h accumulation`;
}

function stepInfoFor(step) {
  return (scrubState.steps || []).find((row) => Number(row.step) === Number(step)) || null;
}

function renderAttribution() {
  const text = Object.values(models)
    .map((model) => model.attribution)
    .filter(Boolean)
    .join(' · ');
  document.querySelectorAll('.data-attribution').forEach((el) => {
    el.textContent = text;
  });
}

function activeModel() { return $('modelSelect').value || 'gfs'; }
function activeVar() { return $('varSelect').value || 'precip'; }
function activeStep() { return Number($('stepSelect').value || 0); }
function activeContourVar() { return $('contourVar')?.value || activeVar(); }
function activeWindLevel() { return $('windLevel')?.value || '10m'; }

async function getJson(path) {
  const res = await fetch(`${API}${path}`);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

function fillSelect(select, items, value) {
  select.replaceChildren();
  items.forEach((item) => {
    const opt = document.createElement('option');
    opt.value = item.value;
    opt.textContent = item.label;
    select.appendChild(opt);
  });
  if (value !== undefined) select.value = value;
}

function preferredContourValue(variableMap) {
  if (activeVar() === 'precip' && variableMap?.mslp) return 'mslp';
  return activeVar();
}


function renderContourOptions(variableMap) {
  const contourSelect = $('contourVar');
  if (!contourSelect) return;
  const current = contourSelect.value || 'active';
  const surfaceOptions = [
    { value: 'active', label: 'Active field', available: true },
    { value: 'mslp', label: 'MSLP', available: Boolean(variableMap?.mslp) },
    { value: 'precip', label: 'Precipitation', available: Boolean(variableMap?.precip) },
    { value: 'temp_2m', label: '2m Temperature', available: Boolean(variableMap?.temp_2m) },
    { value: 'dewpt_2m', label: '2m Dew Point', available: Boolean(variableMap?.dewpt_2m) },
    { value: 'rh_2m', label: '2m Relative Humidity', available: Boolean(variableMap?.rh_2m) },
    { value: 'cape', label: 'CAPE', available: Boolean(variableMap?.cape) },
  ];
  const pressureOptions = [
    { value: 'temp_850', label: '850 hPa Temperature', available: Boolean(variableMap?.temp_850) },
    { value: 'rh_850', label: '850 hPa Relative Humidity', available: Boolean(variableMap?.rh_850) },
    { value: 'hgt_500', label: '500 hPa Height', available: Boolean(variableMap?.hgt_500) },
  ];
  contourSelect.replaceChildren();

  const addGroup = (label, options) => {
    const group = document.createElement('optgroup');
    group.label = label;
    options.forEach((item) => {
      if (!item.available) return;
      const option = document.createElement('option');
      option.value = item.value;
      option.textContent = item.label;
      group.appendChild(option);
    });
    if (group.children.length) contourSelect.appendChild(group);
  };

  addGroup('Surface Fields', surfaceOptions);
  addGroup('Pressure-Level Fields', pressureOptions);

  const availableValues = new Set([...surfaceOptions, ...pressureOptions].filter((item) => item.available).map((item) => item.value));
  const fallback = preferredContourValue(variableMap);
  contourSelect.value = availableValues.has(current) ? current : (availableValues.has(fallback) ? fallback : 'active');
}

function setTabs() {
  document.querySelectorAll('.tabs button').forEach((button) => {
    button.addEventListener('click', () => {
      document.querySelectorAll('.tabs button').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.view').forEach((view) => view.classList.remove('active'));
      button.classList.add('active');
      $(button.dataset.view).classList.add('active');
      stopScrubPlayback();
      renderMap();
      renderKogiMap();
      requestAnimationFrame(() => {
        rerenderCharts();
        if (button.dataset.view === 'compare' && !compareState.data && !compareState.loading) {
          loadComparison();
        }
      });
    });
  });
}

function latLonAt(el, state, clientX, clientY) {
  const rect = el.getBoundingClientRect();
  const centerX = lonToWorldX(state.lon, state.zoom);
  const centerY = latToWorldY(state.lat, state.zoom);
  return {
    lat: worldYToLat(centerY + clientY - rect.top - el.clientHeight / 2, state.zoom),
    lon: worldXToLon(centerX + clientX - rect.left - el.clientWidth / 2, state.zoom),
  };
}

function tilePosition(el, state, x, y) {
  const centerX = lonToWorldX(state.lon, state.zoom);
  const centerY = latToWorldY(state.lat, state.zoom);
  return {
    left: x * 256 - centerX + el.clientWidth / 2,
    top: y * 256 - centerY + el.clientHeight / 2,
  };
}

function renderTileSet(el, layer, state, tileUrl) {
  if (!el.clientWidth || !el.clientHeight) return;
  layer.replaceChildren();
  const centerX = lonToWorldX(state.lon, state.zoom);
  const centerY = latToWorldY(state.lat, state.zoom);
  const startX = Math.floor((centerX - el.clientWidth / 2) / 256) - 1;
  const endX = Math.ceil((centerX + el.clientWidth / 2) / 256) + 1;
  const startY = Math.floor((centerY - el.clientHeight / 2) / 256) - 1;
  const endY = Math.ceil((centerY + el.clientHeight / 2) / 256) + 1;
  const maxTile = (2 ** state.zoom) - 1;
  for (let x = startX; x <= endX; x += 1) {
    for (let y = startY; y <= endY; y += 1) {
      if (x < 0 || y < 0 || x > maxTile || y > maxTile) continue;
      const pos = tilePosition(el, state, x, y);
      const base = document.createElement('img');
      base.className = 'tile';
      base.alt = '';
      base.draggable = false;
      base.src = `https://tile.openstreetmap.org/${state.zoom}/${x}/${y}.png`;
      base.style.left = `${pos.left}px`;
      base.style.top = `${pos.top}px`;
      layer.appendChild(base);
      if (tileUrl) {
        const overlay = document.createElement('img');
        overlay.className = 'tile overlay-tile';
        overlay.alt = '';
        overlay.draggable = false;
        overlay.src = tileUrl(state.zoom, x, y);
        overlay.style.left = `${pos.left}px`;
        overlay.style.top = `${pos.top}px`;
        layer.appendChild(overlay);
      }
    }
  }
}


function projectLatLon(el, state, lat, lon) {
  const centerX = lonToWorldX(state.lon, state.zoom);
  const centerY = latToWorldY(state.lat, state.zoom);
  return {
    x: lonToWorldX(lon, state.zoom) - centerX + el.clientWidth / 2,
    y: latToWorldY(lat, state.zoom) - centerY + el.clientHeight / 2,
  };
}

function projectGeoJsonPoint(el, state, point) {
  const [lon, lat] = point;
  return projectLatLon(el, state, lat, lon);
}

function pathFromRing(el, state, ring) {
  if (!Array.isArray(ring) || !ring.length) return '';
  return ring
    .map((point, index) => {
      const projected = projectGeoJsonPoint(el, state, point);
      return `${index === 0 ? 'M' : 'L'} ${projected.x.toFixed(1)} ${projected.y.toFixed(1)}`;
    })
    .concat('Z')
    .join(' ');
}

function pathsFromGeometry(el, state, geometry) {
  if (!geometry) return [];
  if (geometry.type === 'Polygon') {
    return geometry.coordinates.map((ring) => pathFromRing(el, state, ring)).filter(Boolean);
  }
  if (geometry.type === 'MultiPolygon') {
    return geometry.coordinates.flatMap((polygon) => polygon.map((ring) => pathFromRing(el, state, ring)).filter(Boolean));
  }
  return [];
}

async function loadBoundaryData() {
  const requests = [
    getJson('/static/geojson/nigeria-boundary.geojson').then((data) => { boundaryState.nigeria = data; }).catch(() => { boundaryState.nigeria = null; }),
    getJson('/static/geojson/kogi-boundary.geojson').then((data) => { boundaryState.kogi = data; }).catch(() => { boundaryState.kogi = null; }),
  ];
  await Promise.allSettled(requests);
}

function drawBoundaryFeature(overlay, map, state, feature, className) {
  if (!overlay || !map || !feature?.geometry) return;
  const paths = pathsFromGeometry(map, state, feature.geometry);
  paths.forEach((d) => {
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('class', `boundary-line ${className}`);
    path.setAttribute('d', d);
    overlay.appendChild(path);
  });
}

function redrawBoundaryOverlay(overlayId, mapId, state) {
  const overlay = $(overlayId);
  const map = $(mapId);
  if (!overlay || !map) return;
  overlay.setAttribute('viewBox', `0 0 ${map.clientWidth} ${map.clientHeight}`);
  overlay.setAttribute('width', map.clientWidth);
  overlay.setAttribute('height', map.clientHeight);
  overlay.replaceChildren();
  if ($('nationalBoundaryToggle')?.checked) {
    const nigeriaFeature = boundaryState.nigeria?.features?.[0];
    drawBoundaryFeature(overlay, map, state, nigeriaFeature, 'nigeria');
  }
  if ($('stateBordersToggle')?.checked) {
    const kogiFeature = boundaryState.kogi?.features?.[0];
    drawBoundaryFeature(overlay, map, state, kogiFeature, 'kogi');
  }
}

function redrawBoundaryOverlays() {
  redrawBoundaryOverlay('mapBoundaryOverlay', 'map', mapState);
  redrawBoundaryOverlay('kogiBoundaryOverlay', 'kogiMap', kogiState);
}

function clearWeatherOverlay() {
  const overlay = $('weatherOverlay');
  if (overlay) overlay.replaceChildren();
}

function drawContourOverlay(data) {
  const overlay = $('weatherOverlay');
  const map = $('map');
  if (!overlay || !map || !data?.contours) return;
  const style = data.style || {};
  const color = style.color || '#eef4f8';
  const labelStride = Number(style.label_stride || 5);
  const strokeWidth = Number(style.stroke_width || 1.25);
  const contourGroup = document.createElementNS('http://www.w3.org/2000/svg', 'g');
  contourGroup.setAttribute('class', 'contours');
  contourGroup.style.setProperty('--contour-color', color);
  contourGroup.style.setProperty('--contour-width', strokeWidth);
  data.contours.forEach((contour, contourIndex) => {
    let labelCount = 0;
    contour.segments.forEach((segment, segmentIndex) => {
      if (!Array.isArray(segment) || segment.length !== 2) return;
      const a = projectLatLon(map, mapState, segment[0][1], segment[0][0]);
      const b = projectLatLon(map, mapState, segment[1][1], segment[1][0]);
      if ((a.x < -40 && b.x < -40) || (a.y < -40 && b.y < -40) || (a.x > map.clientWidth + 40 && b.x > map.clientWidth + 40) || (a.y > map.clientHeight + 40 && b.y > map.clientHeight + 40)) return;
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      line.setAttribute('class', 'contour-line');
      line.setAttribute('d', `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} L ${b.x.toFixed(1)} ${b.y.toFixed(1)}`);
      contourGroup.appendChild(line);
      const segmentLength = Math.abs(a.x - b.x) + Math.abs(a.y - b.y);
      const shouldLabel = segmentLength > 36 && segmentIndex % labelStride === contourIndex % labelStride && labelCount < 3;
      if (shouldLabel) {
        const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        label.setAttribute('class', 'contour-label');
        label.setAttribute('x', ((a.x + b.x) / 2).toFixed(1));
        label.setAttribute('y', ((a.y + b.y) / 2).toFixed(1));
        label.textContent = `${contour.level}`;
        contourGroup.appendChild(label);
        labelCount += 1;
      }
    });
  });
  overlay.appendChild(contourGroup);
}

function barbPath(knots, length) {
  let remaining = Math.round(knots / 5) * 5;
  let cursor = 0;
  const parts = [];
  while (remaining >= 50) {
    parts.push(`M ${cursor.toFixed(1)} 0 L ${(cursor + 8).toFixed(1)} 4 L ${cursor.toFixed(1)} 8 Z`);
    cursor += 7;
    remaining -= 50;
  }
  while (remaining >= 10) {
    parts.push(`M ${cursor.toFixed(1)} 0 L ${(cursor + 9).toFixed(1)} 6`);
    cursor += 5;
    remaining -= 10;
  }
  if (remaining >= 5) {
    parts.push(`M ${cursor.toFixed(1)} 0 L ${(cursor + 6).toFixed(1)} 4`);
  }
  if (!parts.length) {
    parts.push(`M 0 0 L ${length.toFixed(1)} 0`);
  }
  return parts.join(' ');
}

function drawWindBarb(group, origin, point) {
  const u = Number(point.u) || 0;
  const v = Number(point.v) || 0;
  const speedMs = Number(point.speed) || Math.hypot(u, v);
  const speedKt = speedMs * 1.943844;
  const length = 25;
  const angle = Math.atan2(-v, u) * 180 / Math.PI;
  const barb = document.createElementNS('http://www.w3.org/2000/svg', 'g');
  barb.setAttribute('class', 'wind-barb');
  barb.setAttribute('transform', `translate(${origin.x.toFixed(1)} ${origin.y.toFixed(1)}) rotate(${angle.toFixed(1)})`);

  const shaft = document.createElementNS('http://www.w3.org/2000/svg', 'line');
  shaft.setAttribute('class', 'wind-barb-shaft');
  shaft.setAttribute('x1', '0');
  shaft.setAttribute('y1', '0');
  shaft.setAttribute('x2', length.toFixed(1));
  shaft.setAttribute('y2', '0');
  barb.appendChild(shaft);

  const marks = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  marks.setAttribute('class', 'wind-barb-marks');
  marks.setAttribute('d', barbPath(speedKt, length));
  marks.setAttribute('transform', `translate(${length.toFixed(1)} 0) rotate(180)`);
  barb.appendChild(marks);

  const calm = speedKt < 2;
  if (calm) {
    const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    circle.setAttribute('class', 'wind-barb-calm');
    circle.setAttribute('r', '4');
    circle.setAttribute('cx', '0');
    circle.setAttribute('cy', '0');
    barb.appendChild(circle);
  }
  group.appendChild(barb);
}

function drawWindOverlay(data) {
  const overlay = $('weatherOverlay');
  const map = $('map');
  if (!overlay || !map || !data?.points) return;
  const windGroup = document.createElementNS('http://www.w3.org/2000/svg', 'g');
  windGroup.setAttribute('class', 'wind-vectors');
  data.points.forEach((point) => {
    const origin = projectLatLon(map, mapState, point.lat, point.lon);
    if (origin.x < -30 || origin.y < -30 || origin.x > map.clientWidth + 30 || origin.y > map.clientHeight + 30) return;
    drawWindBarb(windGroup, origin, point);
  });
  overlay.appendChild(windGroup);
}

function renderOverlayLegend() {
  const legend = $('overlayLegend');
  if (!legend) return;
  const rows = [];
  if ($('isolinesToggle')?.checked) {
    const units = overlayState.contours?.units || '';
    const contourName = (overlayState.contours?.variable || activeContourVar()).replace('_', ' ');
    const color = overlayState.contours?.style?.color || '#eef4f8';
    rows.push(`<span class="legend-line contour-sample" style="border-top-color:${color}"></span> Isolines: ${contourName} ${units}`);
  }
  if ($('windToggle')?.checked) {
    rows.push(`<span class="legend-line wind-sample"></span> Wind barbs: ${overlayState.wind?.label || activeWindLevel()}, kt`);
  }
  legend.innerHTML = rows.length ? rows.map((row) => `<div>${row}</div>`).join('') : '';
  legend.style.display = rows.length ? 'block' : 'none';
}

function redrawWeatherOverlays() {
  const overlay = $('weatherOverlay');
  const map = $('map');
  if (!overlay || !map) return;
  overlay.setAttribute('viewBox', `0 0 ${map.clientWidth} ${map.clientHeight}`);
  overlay.setAttribute('width', map.clientWidth);
  overlay.setAttribute('height', map.clientHeight);
  clearWeatherOverlay();
  if ($('isolinesToggle')?.checked) drawContourOverlay(overlayState.contours);
  if ($('windToggle')?.checked) drawWindOverlay(overlayState.wind);
}

async function loadWeatherOverlays() {
  const token = ++overlayState.token;
  const model = activeModel();
  const variable = activeVar();
  const contourVariable = activeContourVar();
  const step = activeStep();
  const windLevel = activeWindLevel();
  const windDensity = Number($('windDensity')?.value || 18);
  overlayState.contours = null;
  overlayState.wind = null;
  clearWeatherOverlay();

  const requests = [];
  if ($('isolinesToggle')?.checked) {
    requests.push(
      getJson(`/api/contours/${encodeURIComponent(model)}/${encodeURIComponent(contourVariable)}/${step}`)
        .then((data) => { overlayState.contours = data; })
        .catch(() => { overlayState.contours = null; }),
    );
  }
  if ($('windToggle')?.checked) {
    requests.push(
      getJson(`/api/wind-barbs/${encodeURIComponent(model)}/${step}?density=${encodeURIComponent(windDensity)}&level=${encodeURIComponent(windLevel)}`)
        .then((data) => { overlayState.wind = data; })
        .catch(() => { overlayState.wind = null; }),
    );
  }
  await Promise.allSettled(requests);
  if (token === overlayState.token) redrawWeatherOverlays();
  renderOverlayLegend();
}
function bindMap(el, state, render, onClick) {
  el.addEventListener('pointerdown', (event) => {
    state.dragging = true;
    state.startX = event.clientX;
    state.startY = event.clientY;
    state.startLat = state.lat;
    state.startLon = state.lon;
    el.classList.add('dragging');
    el.setPointerCapture(event.pointerId);
  });
  el.addEventListener('pointermove', (event) => {
    if (!state.dragging) return;
    const startX = lonToWorldX(state.startLon, state.zoom);
    const startY = latToWorldY(state.startLat, state.zoom);
    state.lon = worldXToLon(startX - (event.clientX - state.startX), state.zoom);
    state.lat = clamp(worldYToLat(startY - (event.clientY - state.startY), state.zoom), 3, 15);
    render();
  });
  ['pointerup', 'pointerleave'].forEach((name) => el.addEventListener(name, () => {
    state.dragging = false;
    el.classList.remove('dragging');
  }));
  el.addEventListener('wheel', (event) => {
    event.preventDefault();
    state.zoom = clamp(state.zoom + (event.deltaY < 0 ? 1 : -1), 5, 10);
    render();
  }, { passive: false });
  el.addEventListener('click', onClick);
}

function rampGradient(stops) {
  if (!Array.isArray(stops) || !stops.length) return '';
  return `linear-gradient(90deg, ${stops.map(({ t, rgba }) =>
    `rgba(${rgba[0]},${rgba[1]},${rgba[2]},${(rgba[3] / 255).toFixed(2)}) ${(t * 100).toFixed(1)}%`).join(', ')})`;
}

function renderLegend(scale) {
  const stepInfo = stepInfoFor(activeStep());
  const accumulation = stepInfo?.accumulation;
  const accumulationLabel = accumulation?.hours ? ` (${accumulation.start_hour}-${accumulation.end_hour} h)` : '';
  const title = `${scale?.label || 'Layer'}${accumulationLabel}`;
  const units = fmtUnits(scale?.units);
  const vmin = scale?.vmin ?? 0;
  const vmax = scale?.vmax ?? 1;
  const mid = (vmin + vmax) / 2;
  const fmtTick = (value) => Number.isInteger(value) ? `${value}` : value.toFixed(1);
  const gradient = rampGradient(scale?.stops);
  $('legend').innerHTML = `
    <div class="legend-title"><span>${title}</span><span>${units}</span></div>
    <div class="legend-ramp"${gradient ? ` style="background-image:${gradient}"` : ''}></div>
    <div class="legend-scale"><span>${fmtTick(vmin)}</span><span>${fmtTick(mid)}</span><span>${fmtTick(vmax)}</span></div>
  `;
}

async function loadModels() {
  const catalog = await getJson('/api/models');
  Object.assign(models, catalog);
  const modelItems = Object.entries(catalog).map(([key, value]) => ({ value: key, label: value.name }));
  ['modelSelect', 'pointModel', 'kogiModel'].forEach((id) => fillSelect($(id), modelItems, modelItems[0]?.value));
  renderAttribution();
}

async function loadVariables() {
  const model = activeModel();
  const data = await getJson(`/api/variables?model=${encodeURIComponent(model)}`);
  const items = Object.entries(data.variables).map(([key, value]) => ({ value: key, label: value.label }));
  fillSelect($('varSelect'), items, items.find((item) => item.value === activeVar())?.value || items[0]?.value);
  renderContourOptions(data.variables);
  await loadSteps();
}

async function loadSteps() {
  const model = activeModel();
  const variable = activeVar();
  const data = await getJson(`/api/steps?model=${encodeURIComponent(model)}&var=${encodeURIComponent(variable)}`);
  if (models[model]) {
    models[model].run = data.run || models[model].run;
    models[model].init_time = data.init_time || models[model].init_time;
  }
  fillSelect($('stepSelect'), data.steps.map((s) => ({ value: s.step, label: `${s.label} ${s.valid_time || ''}` })), data.steps[0]?.step);
  buildScrubber(data.steps);
  const scale = await getJson(`/api/scale?model=${encodeURIComponent(model)}&var=${encodeURIComponent(variable)}`);
  legendScale = scale;
  renderLegend(scale);
  renderMap();
}

// ===== Time scrubber =====
const scrubState = { steps: [], index: 0, playing: false, timer: null };

function stopScrubPlayback() {
  if (scrubState.timer) { clearInterval(scrubState.timer); scrubState.timer = null; }
  scrubState.playing = false;
  const play = $('stepPlay');
  if (play) {
    play.setAttribute('aria-pressed', 'false');
    play.title = 'Play';
    const iconPlay = play.querySelector('.icon-play');
    const iconPause = play.querySelector('.icon-pause');
    if (iconPlay) iconPlay.style.display = '';
    if (iconPause) iconPause.style.display = 'none';
  }
}

function updateScrubUI(index) {
  const n = scrubState.steps.length;
  const track = $('scrubTrack');
  if (!track || !n) return;
  const frac = n > 1 ? index / (n - 1) : 0;
  track.querySelector('.scrub-thumb').style.left = `${(frac * 100).toFixed(2)}%`;
  track.querySelector('.scrub-fill').style.width = `${(frac * 100).toFixed(2)}%`;
  const stepInfo = scrubState.steps[index];
  track.setAttribute('aria-valuenow', String(index));
  track.setAttribute('aria-valuetext', `+${stepInfo.step} hours`);
  const label = $('scrubLabel');
  if (label) {
    const validTime = stepInfo.valid_time ? ` · ${String(stepInfo.valid_time).slice(5, 16).replace('T', ' ')}` : '';
    const accumulation = stepInfo.accumulation?.hours
      ? ` · ${stepInfo.accumulation.start_hour}-${stepInfo.accumulation.end_hour}h acc`
      : '';
    label.textContent = `+${stepInfo.step}h${validTime}${accumulation}`;
  }
  const prev = $('stepPrev');
  const next = $('stepNext');
  if (prev) prev.disabled = index <= 0;
  if (next) next.disabled = index >= n - 1;
}

function setScrubIndex(index, { commit = true } = {}) {
  const n = scrubState.steps.length;
  if (!n) return;
  const clamped = clamp(Math.round(index), 0, n - 1);
  scrubState.index = clamped;
  updateScrubUI(clamped);
  if (commit) {
    const sel = $('stepSelect');
    const step = String(scrubState.steps[clamped].step);
    if (sel && sel.value !== step) {
      sel.value = step;
      sel.dispatchEvent(new Event('change'));
    }
  }
}

function buildScrubber(steps) {
  const bar = $('timeScrubber');
  const track = $('scrubTrack');
  if (!bar || !track) return;
  scrubState.steps = Array.isArray(steps) ? steps : [];
  stopScrubPlayback();
  const n = scrubState.steps.length;
  if (!n) { bar.hidden = true; return; }
  bar.hidden = false;
  track.setAttribute('aria-valuemax', String(n - 1));
  track.style.display = n > 1 ? '' : 'none';
  const ticks = track.querySelector('.scrub-ticks');
  ticks.replaceChildren();
  scrubState.steps.forEach((_, i) => {
    const tick = document.createElement('div');
    tick.className = 'scrub-tick';
    tick.style.left = `${(n > 1 ? (i / (n - 1)) * 100 : 0).toFixed(2)}%`;
    ticks.appendChild(tick);
  });
  setScrubIndex(0, { commit: false });
}

function syncScrubberFromSelect() {
  const sel = $('stepSelect');
  if (!sel || !scrubState.steps.length) return;
  const index = scrubState.steps.findIndex((s) => String(s.step) === sel.value);
  if (index >= 0 && index !== scrubState.index) {
    scrubState.index = index;
    updateScrubUI(index);
  }
}

function bindScrubber() {
  const track = $('scrubTrack');
  if (!track) return;

  const indexFromEvent = (event) => {
    const rect = track.getBoundingClientRect();
    const frac = clamp((event.clientX - rect.left) / (rect.width || 1), 0, 1);
    return Math.round(frac * (scrubState.steps.length - 1));
  };

  track.addEventListener('pointerdown', (event) => {
    if (!scrubState.steps.length) return;
    stopScrubPlayback();
    track.setPointerCapture(event.pointerId);
    track.classList.add('scrubbing');
    setScrubIndex(indexFromEvent(event), { commit: false });
  });
  track.addEventListener('pointermove', (event) => {
    if (!track.classList.contains('scrubbing')) return;
    setScrubIndex(indexFromEvent(event), { commit: false });
  });
  track.addEventListener('pointerup', (event) => {
    track.classList.remove('scrubbing');
    setScrubIndex(indexFromEvent(event));
  });
  track.addEventListener('pointercancel', () => track.classList.remove('scrubbing'));
  track.addEventListener('keydown', (event) => {
    const moves = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity };
    if (!(event.key in moves)) return;
    event.preventDefault();
    stopScrubPlayback();
    const target = moves[event.key] === -Infinity ? 0
      : moves[event.key] === Infinity ? scrubState.steps.length - 1
        : scrubState.index + moves[event.key];
    setScrubIndex(target);
  });

  $('stepPrev')?.addEventListener('click', () => { stopScrubPlayback(); setScrubIndex(scrubState.index - 1); });
  $('stepNext')?.addEventListener('click', () => { stopScrubPlayback(); setScrubIndex(scrubState.index + 1); });
  $('stepPlay')?.addEventListener('click', () => {
    if (scrubState.playing) { stopScrubPlayback(); return; }
    if (scrubState.steps.length < 2) return;
    scrubState.playing = true;
    const play = $('stepPlay');
    play.setAttribute('aria-pressed', 'true');
    play.title = 'Pause';
    play.querySelector('.icon-play').style.display = 'none';
    play.querySelector('.icon-pause').style.display = '';
    scrubState.timer = setInterval(() => {
      setScrubIndex((scrubState.index + 1) % scrubState.steps.length);
    }, 1100);
  });
}

function renderMap() {
  const model = activeModel();
  const variable = activeVar();
  const contourVariable = activeContourVar();
  const step = activeStep();
  const modelInfo = models[model] || {};
  const stepInfo = stepInfoFor(step);
  const accumulation = stepInfo?.accumulation;
  const accumulationText = variable === 'precip' && accumulation?.hours
    ? ` | ${formatAccumulation(accumulation)}`
    : '';
  const runText = modelInfo.run ? ` | run ${modelInfo.run}` : '';
  const initText = modelInfo.init_time ? ` | init ${formatIsoMinute(modelInfo.init_time)} UTC` : '';
  renderTileSet($('map'), $('mapTiles'), mapState, (z, x, y) => `${API}/tiles/${model}/${variable}/${step}/${z}/${x}/${y}.png`);
  $('mapStatus').textContent = `${modelInfo.name || model.toUpperCase()} ${variable.replace('_', ' ')} +${step}h${accumulationText}${runText}${initText} | ${mapState.lat.toFixed(2)}, ${mapState.lon.toFixed(2)} z${mapState.zoom}`;
  redrawBoundaryOverlays();
  redrawWeatherOverlays();
}

async function inspectMap(event) {
  if (mapState.dragging) return;
  const point = latLonAt($('map'), mapState, event.clientX, event.clientY);
  try {
    const data = await getJson(`/api/inspect/${activeModel()}/${activeVar()}/${activeStep()}?lat=${point.lat}&lon=${point.lon}`);
    const accumulation = data.accumulation?.hours
      ? ` | ${data.accumulation.start_hour}-${data.accumulation.end_hour} h accumulation`
      : '';
    const grid = Number.isFinite(data.grid_lat) && Number.isFinite(data.grid_lon)
      ? ` | grid ${data.grid_lat.toFixed(2)}, ${data.grid_lon.toFixed(2)}`
      : '';
    $('mapReadout').style.display = 'block';
    $('mapReadout').innerHTML = `<strong>${fmt(data.value, 2)} ${fmtUnits(data.units)}</strong><span>${data.variable} at ${point.lat.toFixed(2)}, ${point.lon.toFixed(2)} | ${data.valid_time}${accumulation}${grid}</span>`;
  } catch {
    $('mapReadout').style.display = 'none';
  }
}

async function initCities() {
  const cities = await getJson('/api/cities');
  cityItems = Object.entries(cities).map(([key, city]) => ({ value: key, label: city.name, lat: city.lat, lon: city.lon }));
  const options = cityItems.map((item) => ({ value: item.value, label: item.label }));
  fillSelect($('citySelect'), options, 'abuja');
  fillSelect($('compareCitySelect'), options, 'abuja');
  const syncCoordinates = (select, latInput, lonInput) => {
    const city = cityItems.find((item) => item.value === select.value);
    if (!city) return;
    latInput.value = city.lat.toFixed(2);
    lonInput.value = city.lon.toFixed(2);
  };
  $('citySelect').addEventListener('change', () => {
    syncCoordinates($('citySelect'), $('pointLat'), $('pointLon'));
  });
  $('compareCitySelect').addEventListener('change', () => {
    syncCoordinates($('compareCitySelect'), $('compareLat'), $('compareLon'));
    compareState.data = null;
    updateChartDownloadButtons();
    $('compareSummary').innerHTML = '';
    $('compareTable').innerHTML = '';
    comparisonChart($('compareChart'), null);
    setStatus($('compareStatus'), 'Choose Compare Models to load the latest GFS and ECMWF runs.');
  });
  $('citySelect').dispatchEvent(new Event('change'));
  $('compareCitySelect').dispatchEvent(new Event('change'));
}

async function refreshProfileSteps() {
  const model = $('pointModel').value || 'gfs';
  try {
    const data = await getJson(`/api/steps?model=${model}&var=precip`);
    fillSelect($('profileStep'), data.steps.map((s) => ({ value: s.step, label: s.label })), data.steps[0]?.step);
  } catch {
    fillSelect($('profileStep'), [{ value: 0, label: '+0h' }], 0);
  }
}

// ===== Meteogram =====
function niceCeil(value) {
  if (!Number.isFinite(value) || value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const scaled = value / power;
  const nice = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return nice * power;
}

function meteogramChart(svg, series) {
  svg.replaceChildren();
  const t = chartTheme();
  const width = svg.clientWidth || 760;
  const height = svg.clientHeight || 300;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const legendEl = $('meteogramLegend');

  const make = (name, attrs = {}, text = null, parent = svg) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name);
    Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
    if (text !== null) el.textContent = text;
    parent.appendChild(el);
    return el;
  };

  const rows = (series || []).filter((d) => Number.isFinite(d.step));
  const temps = rows.flatMap((d) => [d.temp_2m, d.dewpt_2m]).filter(Number.isFinite);
  const container = svg.parentElement;
  if (container) renderChartTooltip(container, 'chart-tooltip', false, 0, 0, '', []);
  if (!temps.length) {
    if (legendEl) legendEl.innerHTML = '';
    make('text', { x: 20, y: 40, fill: t.label }, 'No series data available');
    return;
  }

  const pad = { left: 48, right: 52, top: 18, bottom: 40 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const minStep = Math.min(...rows.map((d) => d.step));
  const maxStep = Math.max(...rows.map((d) => d.step));
  const x = (step) => pad.left + ((step - minStep) / ((maxStep - minStep) || 1)) * plotW;

  // Left axis: temperature, expanded to multiples of 5
  const minT = Math.floor((Math.min(...temps) - 1) / 5) * 5;
  const maxT = Math.ceil((Math.max(...temps) + 1) / 5) * 5;
  const yTemp = (value) => pad.top + ((maxT - value) / ((maxT - minT) || 1)) * plotH;

  // Right axis: precipitation, padded so bars occupy the lower half
  const precipValues = rows.map((d) => d.precip).filter(Number.isFinite);
  const maxPrecip = Math.max(2, niceCeil(Math.max(0, ...precipValues)));
  const precipTop = maxPrecip * 2;
  const yPrecip = (value) => pad.top + plotH - (clamp(value, 0, precipTop) / precipTop) * plotH;

  // Gridlines + left tick labels (temperature owns the grid)
  const tempStep = (maxT - minT) > 25 ? 10 : 5;
  for (let temp = minT; temp <= maxT; temp += tempStep) {
    const gy = yTemp(temp);
    make('line', { class: 'mg-grid', x1: pad.left, y1: gy.toFixed(1), x2: (width - pad.right).toFixed(1), y2: gy.toFixed(1) });
    make('text', { class: 'mg-label', x: (pad.left - 8).toFixed(1), y: (gy + 4).toFixed(1), 'text-anchor': 'end' }, `${temp}`);
  }
  make('text', { class: 'mg-label', x: pad.left - 34, y: pad.top - 6 }, '°C');

  // Right tick labels (precipitation)
  [0, maxPrecip, precipTop].forEach((value) => {
    const gy = yPrecip(value);
    make('text', { class: 'mg-label', x: (width - pad.right + 8).toFixed(1), y: (gy + 4).toFixed(1) }, `${value}`);
  });
  make('text', { class: 'mg-label', x: (width - pad.right + 8).toFixed(1), y: pad.top - 6 }, 'mm');

  // X ticks: every step when few, thinned when many; date labels on day change
  const tickEvery = Math.max(1, Math.ceil(rows.length / 13));
  let lastDay = null;
  rows.forEach((d, index) => {
    if (index % tickEvery !== 0) return;
    const tx = x(d.step);
    make('line', { class: 'mg-axis', x1: tx.toFixed(1), y1: (height - pad.bottom).toFixed(1), x2: tx.toFixed(1), y2: (height - pad.bottom + 5).toFixed(1) });
    make('text', { class: 'mg-label', x: tx.toFixed(1), y: (height - pad.bottom + 18).toFixed(1), 'text-anchor': 'middle' }, `+${d.step}h`);
    const day = typeof d.valid_time === 'string' ? d.valid_time.slice(0, 10) : null;
    if (day && day !== lastDay) {
      make('text', { class: 'mg-label', x: tx.toFixed(1), y: (height - pad.bottom + 32).toFixed(1), 'text-anchor': 'middle' }, day.slice(5));
      lastDay = day;
    }
  });

  // Axes
  make('line', { class: 'mg-axis', x1: pad.left, y1: pad.top, x2: pad.left, y2: (height - pad.bottom).toFixed(1) });
  make('line', { class: 'mg-axis', x1: (width - pad.right).toFixed(1), y1: pad.top, x2: (width - pad.right).toFixed(1), y2: (height - pad.bottom).toFixed(1) });
  make('line', { class: 'mg-axis', x1: pad.left, y1: (height - pad.bottom).toFixed(1), x2: (width - pad.right).toFixed(1), y2: (height - pad.bottom).toFixed(1) });

  // Precipitation bars
  const spacing = rows.length > 1 ? plotW / (rows.length - 1) : plotW;
  const barWidth = Math.min(24, Math.max(4, spacing * 0.6));
  rows.forEach((d) => {
    if (!Number.isFinite(d.precip) || d.precip <= 0) return;
    const barTop = yPrecip(d.precip);
    const barHeight = pad.top + plotH - barTop;
    if (barHeight <= 0) return;
    make('rect', {
      x: (x(d.step) - barWidth / 2).toFixed(1),
      y: barTop.toFixed(1),
      width: barWidth.toFixed(1),
      height: barHeight.toFixed(1),
      rx: Math.min(3, barWidth / 3).toFixed(1),
      fill: t.precip,
      opacity: '.85',
    });
  });

  // Temperature + dew point lines (gaps where data is missing)
  const linePath = (field) => {
    let path = '';
    let pen = false;
    rows.forEach((d) => {
      if (!Number.isFinite(d[field])) { pen = false; return; }
      path += `${pen ? 'L' : 'M'} ${x(d.step).toFixed(1)} ${yTemp(d[field]).toFixed(1)} `;
      pen = true;
    });
    return path.trim();
  };

  [{ field: 'temp_2m', color: t.temp }, { field: 'dewpt_2m', color: t.dewpoint }].forEach(({ field, color }) => {
    const pathData = linePath(field);
    if (!pathData) return;
    make('path', { d: pathData, fill: 'none', stroke: color, 'stroke-width': '2', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
    const last = [...rows].reverse().find((d) => Number.isFinite(d[field]));
    if (last) {
      make('circle', { cx: x(last.step).toFixed(1), cy: yTemp(last[field]).toFixed(1), r: 3.5, fill: color, stroke: cssVar('--surface'), 'stroke-width': '2' });
    }
  });

  // HTML legend
  if (legendEl) {
    legendEl.innerHTML = `
      <span class="key"><span class="swatch-line" style="background:${t.temp}"></span>Temperature °C</span>
      <span class="key"><span class="swatch-line" style="background:${t.dewpoint}"></span>Dew point °C</span>
      <span class="key"><span class="swatch-bar" style="background:${t.precip}"></span>Accumulated precipitation mm</span>
    `;
  }

  // Hover: crosshair + tooltip on nearest step
  if (container) {
    const crosshair = make('line', { class: 'mg-crosshair', x1: 0, y1: pad.top, x2: 0, y2: (height - pad.bottom).toFixed(1), visibility: 'hidden' });
    const hitArea = make('rect', { x: pad.left, y: pad.top, width: plotW.toFixed(1), height: plotH.toFixed(1), fill: 'transparent' });
    hitArea.style.pointerEvents = 'all';

    const updateTooltip = (event) => {
      const rect = svg.getBoundingClientRect();
      const px = clamp(event.clientX - rect.left, pad.left, width - pad.right);
      let nearest = rows[0];
      let nearestDistance = Infinity;
      rows.forEach((d) => {
        const distance = Math.abs(x(d.step) - px);
        if (distance < nearestDistance) { nearestDistance = distance; nearest = d; }
      });
      const cx = x(nearest.step).toFixed(1);
      crosshair.setAttribute('x1', cx);
      crosshair.setAttribute('x2', cx);
      crosshair.setAttribute('visibility', 'visible');
      const accumulation = nearest.precip_accumulation?.hours
        ? ` (${nearest.precip_accumulation.start_hour}-${nearest.precip_accumulation.end_hour} h)`
        : '';
      const lines = [
        `Temp: ${fmt(nearest.temp_2m)} °C`,
        `Dew point: ${fmt(nearest.dewpt_2m)} °C`,
        `Precip${accumulation}: ${fmt(nearest.precip, 2)} mm`,
        `RH: ${fmt(nearest.rh_2m, 0)} %`,
        `Wind: ${fmt(nearest.wind_10m)} m/s`,
      ];
      const containerRect = container.getBoundingClientRect();
      const rawX = event.clientX - containerRect.left + 14;
      const tipX = rawX > containerRect.width - 200 ? rawX - 220 : rawX;
      const title = `+${nearest.step}h${nearest.valid_time ? ` · ${String(nearest.valid_time).slice(0, 16).replace('T', ' ')}` : ''}`;
      renderChartTooltip(container, 'chart-tooltip', true, tipX, event.clientY - containerRect.top + 14, title, lines);
    };

    hitArea.addEventListener('pointermove', updateTooltip);
    hitArea.addEventListener('pointerleave', () => {
      crosshair.setAttribute('visibility', 'hidden');
      renderChartTooltip(container, 'chart-tooltip', false, 0, 0, '', []);
    });
  }
}

function comparisonChart(svg, data) {
  if (!svg) return;
  svg.replaceChildren();
  const t = chartTheme();
  const width = svg.clientWidth || 760;
  const height = svg.clientHeight || 420;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const legendEl = $('compareLegend');
  const container = svg.parentElement;
  if (container) renderChartTooltip(container, 'chart-tooltip', false, 0, 0, '', []);

  const make = (name, attrs = {}, text = null, parent = svg) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name);
    Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
    if (text !== null) el.textContent = text;
    parent.appendChild(el);
    return el;
  };

  const rows = (data?.series || []).filter((row) => Number.isFinite(row.step));
  if (!rows.length) {
    if (legendEl) legendEl.innerHTML = '';
    make('text', { x: 20, y: 40, fill: t.label }, 'No comparison data available');
    return;
  }

  const gfsColor = t.gfs || '#e9b64f';
  const ecmwfColor = t.ecmwf || '#5cc9a7';
  const pad = { left: 54, right: 52, top: 24, bottom: 44 };
  const gap = 28;
  const plotW = Math.max(120, width - pad.left - pad.right);
  const totalH = Math.max(220, height - pad.top - pad.bottom);
  const precipH = Math.max(80, totalH * 0.52);
  const tempH = Math.max(60, totalH - precipH - gap);
  const tempTop = pad.top + precipH + gap;
  const minStep = Math.min(...rows.map((row) => row.step));
  const maxStep = Math.max(...rows.map((row) => row.step));
  const x = (step) => pad.left + ((step - minStep) / ((maxStep - minStep) || 1)) * plotW;
  const spacing = rows.length > 1 ? plotW / (rows.length - 1) : plotW;

  const precipitationValues = rows
    .flatMap((row) => [row.gfs?.precip, row.ecmwf?.precip])
    .filter(Number.isFinite);
  const maxPrecip = Math.max(2, niceCeil(Math.max(0, ...precipitationValues)));
  const yPrecip = (value) => pad.top + precipH - (clamp(value, 0, maxPrecip) / maxPrecip) * precipH;

  make('text', { class: 'mg-label', x: pad.left, y: pad.top - 7 }, 'Accumulated precipitation (mm)');
  [0, maxPrecip / 2, maxPrecip].forEach((value) => {
    const gy = yPrecip(value);
    make('line', {
      class: 'mg-grid',
      x1: pad.left,
      y1: gy.toFixed(1),
      x2: (width - pad.right).toFixed(1),
      y2: gy.toFixed(1),
    });
    make('text', {
      class: 'mg-label',
      x: (pad.left - 8).toFixed(1),
      y: (gy + 4).toFixed(1),
      'text-anchor': 'end',
    }, `${Number(value.toFixed(1))}`);
  });

  const barWidth = Math.min(18, Math.max(4, spacing * 0.28));
  rows.forEach((row) => {
    const center = x(row.step);
    [
      { value: row.gfs?.precip, offset: -(barWidth + 1), color: gfsColor },
      { value: row.ecmwf?.precip, offset: 1, color: ecmwfColor },
    ].forEach((bar) => {
      if (!Number.isFinite(bar.value) || bar.value <= 0) return;
      const barTop = yPrecip(bar.value);
      const barHeight = pad.top + precipH - barTop;
      if (barHeight <= 0) return;
      make('rect', {
        x: (center + bar.offset).toFixed(1),
        y: barTop.toFixed(1),
        width: barWidth.toFixed(1),
        height: barHeight.toFixed(1),
        rx: Math.min(3, barWidth / 3).toFixed(1),
        fill: bar.color,
        opacity: '.86',
      });
    });
  });

  const temperatureValues = rows
    .flatMap((row) => [row.gfs?.temp_2m, row.ecmwf?.temp_2m])
    .filter(Number.isFinite);
  if (temperatureValues.length) {
    const minT = Math.floor((Math.min(...temperatureValues) - 1) / 5) * 5;
    const maxT = Math.ceil((Math.max(...temperatureValues) + 1) / 5) * 5;
    const yTemp = (value) => tempTop + ((maxT - value) / ((maxT - minT) || 1)) * tempH;
    const tempStep = (maxT - minT) > 25 ? 10 : 5;
    make('text', { class: 'mg-label', x: pad.left, y: tempTop - 8 }, '2 m temperature (°C)');
    for (let temp = minT; temp <= maxT; temp += tempStep) {
      const gy = yTemp(temp);
      make('line', {
        class: 'mg-grid',
        x1: pad.left,
        y1: gy.toFixed(1),
        x2: (width - pad.right).toFixed(1),
        y2: gy.toFixed(1),
      });
      make('text', {
        class: 'mg-label',
        x: (pad.left - 8).toFixed(1),
        y: (gy + 4).toFixed(1),
        'text-anchor': 'end',
      }, `${temp}`);
    }

    const linePath = (key) => {
      let path = '';
      let pen = false;
      rows.forEach((row) => {
        const value = row[key]?.temp_2m;
        if (!Number.isFinite(value)) { pen = false; return; }
        path += `${pen ? 'L' : 'M'} ${x(row.step).toFixed(1)} ${yTemp(value).toFixed(1)} `;
        pen = true;
      });
      return path.trim();
    };
    [{ key: 'gfs', color: gfsColor }, { key: 'ecmwf', color: ecmwfColor }].forEach(({ key, color }) => {
      const pathData = linePath(key);
      if (!pathData) return;
      make('path', {
        d: pathData,
        fill: 'none',
        stroke: color,
        'stroke-width': '2',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      });
      const last = [...rows].reverse().find((row) => Number.isFinite(row[key]?.temp_2m));
      if (last) {
        make('circle', {
          cx: x(last.step).toFixed(1),
          cy: yTemp(last[key].temp_2m).toFixed(1),
          r: 3.5,
          fill: color,
          stroke: cssVar('--surface'),
          'stroke-width': '2',
        });
      }
    });
  } else {
    make('text', { class: 'mg-label', x: pad.left, y: tempTop + 18 }, 'No temperature data available');
  }

  const tickEvery = Math.max(1, Math.ceil(rows.length / 10));
  let lastDay = null;
  rows.forEach((row, index) => {
    if (index % tickEvery !== 0) return;
    const tx = x(row.step);
    make('line', {
      class: 'mg-axis',
      x1: tx.toFixed(1),
      y1: (height - pad.bottom).toFixed(1),
      x2: tx.toFixed(1),
      y2: (height - pad.bottom + 5).toFixed(1),
    });
    make('text', {
      class: 'mg-label',
      x: tx.toFixed(1),
      y: (height - pad.bottom + 18).toFixed(1),
      'text-anchor': 'middle',
    }, `+${row.step}h`);
    const valid = row.gfs?.valid_time || row.ecmwf?.valid_time;
    const day = typeof valid === 'string' ? valid.slice(0, 10) : null;
    if (day && day !== lastDay) {
      make('text', {
        class: 'mg-label',
        x: tx.toFixed(1),
        y: (height - pad.bottom + 32).toFixed(1),
        'text-anchor': 'middle',
      }, day.slice(5));
      lastDay = day;
    }
  });

  make('line', { class: 'mg-axis', x1: pad.left, y1: pad.top, x2: pad.left, y2: (pad.top + precipH).toFixed(1) });
  make('line', { class: 'mg-axis', x1: pad.left, y1: tempTop.toFixed(1), x2: pad.left, y2: (height - pad.bottom).toFixed(1) });
  make('line', { class: 'mg-axis', x1: pad.left, y1: (height - pad.bottom).toFixed(1), x2: (width - pad.right).toFixed(1), y2: (height - pad.bottom).toFixed(1) });
  make('line', { class: 'mg-axis', x1: (width - pad.right).toFixed(1), y1: pad.top, x2: (width - pad.right).toFixed(1), y2: (height - pad.bottom).toFixed(1) });

  if (legendEl) {
    legendEl.innerHTML = `
      <span class="key"><span class="swatch-bar" style="background:${gfsColor}"></span>GFS precipitation</span>
      <span class="key"><span class="swatch-bar" style="background:${ecmwfColor}"></span>ECMWF precipitation</span>
      <span class="key"><span class="swatch-line" style="background:${gfsColor}"></span>GFS temperature</span>
      <span class="key"><span class="swatch-line" style="background:${ecmwfColor}"></span>ECMWF temperature</span>
    `;
  }

  if (container) {
    const crosshair = make('line', {
      class: 'mg-crosshair',
      x1: 0,
      y1: pad.top,
      x2: 0,
      y2: (height - pad.bottom).toFixed(1),
      visibility: 'hidden',
    });
    const hitArea = make('rect', {
      x: pad.left,
      y: pad.top,
      width: plotW.toFixed(1),
      height: (height - pad.top - pad.bottom).toFixed(1),
      fill: 'transparent',
    });
    hitArea.style.pointerEvents = 'all';

    const updateTooltip = (event) => {
      const rect = svg.getBoundingClientRect();
      const px = clamp(event.clientX - rect.left, pad.left, width - pad.right);
      let nearest = rows[0];
      let nearestDistance = Infinity;
      rows.forEach((row) => {
        const distance = Math.abs(x(row.step) - px);
        if (distance < nearestDistance) {
          nearestDistance = distance;
          nearest = row;
        }
      });
      const cx = x(nearest.step).toFixed(1);
      crosshair.setAttribute('x1', cx);
      crosshair.setAttribute('x2', cx);
      crosshair.setAttribute('visibility', 'visible');
      const gfsAccumulation = nearest.gfs?.precip_accumulation?.hours
        ? ` (${nearest.gfs.precip_accumulation.start_hour}-${nearest.gfs.precip_accumulation.end_hour} h)`
        : '';
      const ecmwfAccumulation = nearest.ecmwf?.precip_accumulation?.hours
        ? ` (${nearest.ecmwf.precip_accumulation.start_hour}-${nearest.ecmwf.precip_accumulation.end_hour} h)`
        : '';
      const lines = [
        `GFS precip${gfsAccumulation}: ${fmt(nearest.gfs?.precip, 2)} mm`,
        `ECMWF precip${ecmwfAccumulation}: ${fmt(nearest.ecmwf?.precip, 2)} mm`,
        `GFS temp.: ${fmt(nearest.gfs?.temp_2m)} °C`,
        `ECMWF temp.: ${fmt(nearest.ecmwf?.temp_2m)} °C`,
        `GFS valid: ${nearest.gfs?.valid_time ? String(nearest.gfs.valid_time).slice(0, 16).replace('T', ' ') : '-'}`,
        `ECMWF valid: ${nearest.ecmwf?.valid_time ? String(nearest.ecmwf.valid_time).slice(0, 16).replace('T', ' ') : '-'}`,
      ];
      const containerRect = container.getBoundingClientRect();
      const rawX = event.clientX - containerRect.left + 14;
      const tipX = rawX > containerRect.width - 240 ? rawX - 260 : rawX;
      renderChartTooltip(container, 'chart-tooltip', true, tipX, event.clientY - containerRect.top + 14, `+${nearest.step}h`, lines);
    };

    hitArea.addEventListener('pointermove', updateTooltip);
    hitArea.addEventListener('pointerleave', () => {
      crosshair.setAttribute('visibility', 'hidden');
      renderChartTooltip(container, 'chart-tooltip', false, 0, 0, '', []);
    });
  }
}

const RD = 287.05;
const CP = 1004.0;
const G = 9.80665;
const LV = 2.5e6;
const EPSILON = 0.622;
const KAPPA = RD / CP;

function cToK(value) { return value + 273.15; }
function kToC(value) { return value - 273.15; }
function saturationVaporPressure(tempK) {
  const tempC = kToC(tempK);
  return 6.112 * Math.exp((17.67 * tempC) / (tempC + 243.5));
}

function dryAdiabatTempAtPressure(thetaK, pressureHpa) {
  return thetaK * Math.pow(pressureHpa / 1000, KAPPA);
}

function lclPressure(tempK, dewpointK, pressureHpa) {
  const tlcl = 1 / ((1 / (dewpointK - 56)) + (Math.log(tempK / dewpointK) / 800)) + 56;
  const plcl = pressureHpa * Math.pow(tlcl / tempK, CP / RD);
  return { tlcl, plcl };
}

function moistLapseRate(tempK, pressureHpa) {
  const es = saturationVaporPressure(tempK);
  const denominator = Math.max(pressureHpa - es, 1e-6);
  const mixingRatio = EPSILON * es / denominator;
  const numerator = G * (1 + (LV * mixingRatio) / (RD * tempK));
  const denominatorTerm = CP + ((LV * LV * mixingRatio * EPSILON) / (RD * tempK * tempK));
  return numerator / denominatorTerm;
}

function moistAdiabatTempAtPressure(startPressureHpa, startTempK, targetPressureHpa) {
  if (targetPressureHpa >= startPressureHpa) return startTempK;
  const step = 2;
  let tempK = startTempK;
  let pressure = startPressureHpa;
  while (pressure > targetPressureHpa) {
    const nextPressure = Math.max(targetPressureHpa, pressure - step);
    const gamma = moistLapseRate(tempK, pressure);
    const deltaPressure = pressure - nextPressure;
    tempK -= gamma * RD * tempK * deltaPressure / (G * pressure);
    pressure = nextPressure;
  }
  return tempK;
}

function buildParcelPath(levels) {
  if (!levels?.length) return null;
  const surface = [...levels].filter((level) => Number.isFinite(level.pressure)).sort((a, b) => b.pressure - a.pressure)[0];
  if (!surface || !Number.isFinite(surface.temp) || !Number.isFinite(surface.dewpoint)) return null;
  const startPressure = surface.pressure;
  const startTempK = cToK(surface.temp);
  const dewpointK = cToK(surface.dewpoint);
  const { tlcl, plcl } = lclPressure(startTempK, dewpointK, startPressure);

  const parcelPoints = levels
    .filter((level) => Number.isFinite(level.pressure))
    .sort((a, b) => b.pressure - a.pressure)
    .map((level) => {
      let tempK;
      if (level.pressure >= plcl) {
        tempK = startTempK * Math.pow(level.pressure / startPressure, KAPPA);
      } else {
        tempK = moistAdiabatTempAtPressure(plcl, tlcl, level.pressure);
      }
      return { pressure: level.pressure, temp: kToC(tempK) };
    });

  return { startPressure, startTempK, dewpointK, tlcl, plcl, parcelPoints };
}

function renderChartTooltip(container, className, visible, x, y, title, lines) {
  let tooltip = container.querySelector(`.${className}`);
  if (!tooltip) {
    tooltip = document.createElement('div');
    tooltip.className = className;
    container.appendChild(tooltip);
  }
  if (!visible) {
    tooltip.style.display = 'none';
    return;
  }
  tooltip.style.display = 'block';
  tooltip.style.left = `${x}px`;
  tooltip.style.top = `${y}px`;
  tooltip.innerHTML = `<strong>${title}</strong>${lines.map((line) => `<div>${line}</div>`).join('')}`;
}

function renderSkewTooltip(container, visible, x, y, title, lines) {
  renderChartTooltip(container, 'skewt-hover', visible, x, y, title, lines);
}

function sanitizeFilePart(value) {
  return String(value || 'na').replace(/[^a-zA-Z0-9._-]+/g, '-').replace(/^-+|-+$/g, '');
}

function formatIsoMinute(value) {
  if (!value || typeof value !== 'string') return '-';
  return value.slice(0, 16).replace('T', ' ');
}

function pointMetaForExport() {
  const meta = chartState.pointMeta || {};
  return {
    model: String(meta.model || $('pointModel')?.value || 'gfs').toUpperCase(),
    lat: Number.isFinite(meta.lat) ? meta.lat : Number($('pointLat')?.value || 0),
    lon: Number.isFinite(meta.lon) ? meta.lon : Number($('pointLon')?.value || 0),
    initTime: meta.initTime || '-',
    validTime: meta.validTime || '-',
    step: Number.isFinite(meta.step) ? meta.step : Number($('profileStep')?.value || 0),
    run: meta.run || '-',
  };
}

function cloneSvgWithInlineStyles(svg) {
  const clone = svg.cloneNode(true);
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  clone.setAttribute('xmlns:xlink', 'http://www.w3.org/1999/xlink');

  const sourceNodes = [svg, ...svg.querySelectorAll('*')];
  const cloneNodes = [clone, ...clone.querySelectorAll('*')];
  sourceNodes.forEach((sourceNode, index) => {
    const clonedNode = cloneNodes[index];
    if (!clonedNode) return;
    const computed = getComputedStyle(sourceNode);
    const cssText = Array.from(computed)
      .map((prop) => `${prop}:${computed.getPropertyValue(prop)};`)
      .join('');
    clonedNode.setAttribute('style', cssText);
  });
  return clone;
}

async function exportSvgToPng(svg, fileName, title, subtitle) {
  if (!svg) throw new Error('Chart is not available');
  const width = Math.max(320, Math.round(svg.clientWidth || 760));
  const height = Math.max(200, Math.round(svg.clientHeight || 260));
  const headerHeight = 52;
  const scale = 2;

  const cloned = cloneSvgWithInlineStyles(svg);
  cloned.setAttribute('width', String(width));
  cloned.setAttribute('height', String(height));
  cloned.setAttribute('viewBox', `0 0 ${width} ${height}`);

  const xml = new XMLSerializer().serializeToString(cloned);
  const blob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(blob);

  const img = await new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('Unable to render SVG for download'));
    image.src = url;
  });

  const canvas = document.createElement('canvas');
  canvas.width = width * scale;
  canvas.height = (height + headerHeight) * scale;
  const ctx = canvas.getContext('2d');
  if (!ctx) {
    URL.revokeObjectURL(url);
    throw new Error('Canvas export is not supported in this browser');
  }

  ctx.scale(scale, scale);
  const background = cssVar('--surface') || '#ffffff';
  const textMain = cssVar('--ink') || '#1f2933';
  const textSub = cssVar('--ink-muted') || '#4b5563';
  const line = cssVar('--line') || '#d1d5db';
  ctx.fillStyle = background;
  ctx.fillRect(0, 0, width, height + headerHeight);

  ctx.font = '600 14px "Segoe UI", sans-serif';
  ctx.fillStyle = textMain;
  ctx.fillText(title, 14, 20);
  ctx.font = '12px "Segoe UI", sans-serif';
  ctx.fillStyle = textSub;
  ctx.fillText(subtitle, 14, 38);
  ctx.strokeStyle = line;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, headerHeight - 1);
  ctx.lineTo(width, headerHeight - 1);
  ctx.stroke();

  ctx.drawImage(img, 0, headerHeight, width, height);
  URL.revokeObjectURL(url);

  const dataUrl = canvas.toDataURL('image/png');
  const anchor = document.createElement('a');
  anchor.href = dataUrl;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

async function downloadMeteogramPng() {
  const btn = $('downloadMeteogram');
  if (!chartState.meteogram?.length) return;
  setBusy(btn, true);
  try {
    const meta = pointMetaForExport();
    const fileName = [
      'meteogram',
      sanitizeFilePart(meta.model.toLowerCase()),
      `lat${meta.lat.toFixed(2)}`,
      `lon${meta.lon.toFixed(2)}`,
      sanitizeFilePart(meta.run || meta.initTime || 'run')
    ].join('_') + '.png';
    const title = `${meta.model} Meteogram`;
    const subtitle = `Init ${meta.initTime} | Valid ${meta.validTime} | ${meta.lat.toFixed(2)}N ${meta.lon.toFixed(2)}E | nearest grid cell`;
    await exportSvgToPng($('meteogram'), fileName, title, subtitle);
    setStatus($('pointStatus'), 'Meteogram PNG downloaded.');
  } catch (error) {
    setStatus($('pointStatus'), `Could not export meteogram: ${error.message}`, true);
  } finally {
    setBusy(btn, false);
    updateChartDownloadButtons();
  }
}

async function downloadSkewtPng() {
  const btn = $('downloadSkewt');
  if (!chartState.skewt?.length) return;
  setBusy(btn, true);
  try {
    const meta = pointMetaForExport();
    const fileName = [
      'skewt',
      sanitizeFilePart(meta.model.toLowerCase()),
      `f${String(meta.step).padStart(3, '0')}`,
      `lat${meta.lat.toFixed(2)}`,
      `lon${meta.lon.toFixed(2)}`,
      sanitizeFilePart(meta.run || meta.initTime || 'run')
    ].join('_') + '.png';
    const title = `${meta.model} Skew-T`;
    const subtitle = `Init ${meta.initTime} | Valid ${meta.validTime} | ${meta.lat.toFixed(2)}N ${meta.lon.toFixed(2)}E | nearest grid cell`;
    await exportSvgToPng($('skewt'), fileName, title, subtitle);
    setStatus($('pointStatus'), 'Skew-T PNG downloaded.');
  } catch (error) {
    setStatus($('pointStatus'), `Could not export Skew-T: ${error.message}`, true);
  } finally {
    setBusy(btn, false);
    updateChartDownloadButtons();
  }
}

function skewChart(svg, levels, meta = null) {
  svg.replaceChildren();
  const width = svg.clientWidth || 760;
  const height = svg.clientHeight || 380;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const pad = { left: 42, right: 14, top: 36, bottom: 28 };
  const insetPanelWidth = Math.max(140, Math.min(210, width * 0.24));
  const gutter = 14;
  const plot = {
    x: pad.left,
    y: pad.top,
    w: Math.max(240, width - pad.left - pad.right - insetPanelWidth - gutter),
    h: Math.max(220, height - pad.top - pad.bottom),
  };
  const inset = {
    x: plot.x + plot.w + gutter,
    y: plot.y,
    w: insetPanelWidth,
    h: Math.min(plot.h, insetPanelWidth),
  };
  const data = [...(levels || [])]
    .filter((d) => Number.isFinite(d.pressure))
    .sort((a, b) => b.pressure - a.pressure);
  const temps = data.flatMap((d) => [d.temp, d.dewpoint]).filter((v) => Number.isFinite(v));
  if (!temps.length) {
    const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    text.setAttribute('x', 20);
    text.setAttribute('y', 40);
    text.setAttribute('fill', chartTheme().label);
    text.textContent = 'No profile data available';
    svg.appendChild(text);
    return;
  }

  const make = (name, attrs = {}, text = null, parent = svg) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name);
    Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
    if (text !== null) el.textContent = text;
    parent.appendChild(el);
    return el;
  };

  const initLabel = formatIsoMinute(meta?.initTime) !== '-' ? formatIsoMinute(meta?.initTime) : '-';
  const validLabel = formatIsoMinute(meta?.validTime) !== '-' ? formatIsoMinute(meta?.validTime) : `+${Number(meta?.step || 0)}h`;
  make('text', { class: 'skewt-header', x: 10, y: 18 }, `${String(meta?.model || $('pointModel')?.value || 'NWP').toUpperCase()} Init: ${initLabel}    Valid: ${validLabel}`);
  make('text', { class: 'skewt-header', x: (width - 10).toFixed(1), y: 18, 'text-anchor': 'end' }, `${Number(meta?.lat || 0).toFixed(2)}N  ${Number(meta?.lon || 0).toFixed(2)}E`);

  const minT = Math.floor((Math.min(...temps) - 6) / 5) * 5;
  const maxT = Math.ceil((Math.max(...temps) + 6) / 5) * 5;
  const minP = Math.min(...data.map((d) => d.pressure));
  const maxP = Math.max(...data.map((d) => d.pressure));
  const logTop = Math.log(minP);
  const logBottom = Math.log(maxP);
  const plotW = plot.w;
  const plotH = plot.h;
  const pressureSpan = logBottom - logTop || 1;
  const skew = 34;
  const y = (pressure) => plot.y + ((logBottom - Math.log(pressure)) / pressureSpan) * plotH;
  const skewOffset = (pressure) => ((logBottom - Math.log(pressure)) / pressureSpan) * skew;
  const x = (temp, pressure) => plot.x + ((temp - minT) / ((maxT - minT) || 1)) * plotW + skewOffset(pressure);

  const defs = make('defs');
  const clip = make('clipPath', { id: 'skewt-main-clip' }, null, defs);
  make('rect', { x: plot.x.toFixed(1), y: plot.y.toFixed(1), width: plot.w.toFixed(1), height: plot.h.toFixed(1) }, null, clip);

  make('rect', { class: 'skewt-panel', x: plot.x.toFixed(1), y: plot.y.toFixed(1), width: plot.w.toFixed(1), height: plot.h.toFixed(1) });
  make('rect', { class: 'skewt-panel', x: inset.x.toFixed(1), y: inset.y.toFixed(1), width: inset.w.toFixed(1), height: inset.h.toFixed(1) });

  const mainGroup = make('g', { 'clip-path': 'url(#skewt-main-clip)' });

  const pressureTicks = [1000, 925, 850, 700, 500, 300, 250, 200].filter((p) => p <= maxP && p >= minP);
  pressureTicks.forEach((pressure) => {
    const py = y(pressure);
    make('line', { class: 'skewt-grid pressure-grid', x1: plot.x.toFixed(1), y1: py.toFixed(1), x2: (plot.x + plot.w).toFixed(1), y2: py.toFixed(1) }, null, mainGroup);
    make('text', { class: 'skewt-axis-label', x: (plot.x - 6).toFixed(1), y: (py + 4).toFixed(1), 'text-anchor': 'end' }, `${pressure}`);
  });

  const dryStarts = [275, 280, 285, 290, 295, 300, 305, 310, 315, 320, 325, 330, 335, 340, 345, 350, 355, 360];
  dryStarts.forEach((theta) => {
    const pathData = [1000, 925, 850, 700, 500, 400, 300, 250, 200]
      .filter((pressure) => pressure <= maxP && pressure >= minP)
      .map((pressure, index) => `${index ? 'L' : 'M'} ${x(kToC(dryAdiabatTempAtPressure(theta, pressure)), pressure).toFixed(1)} ${y(pressure).toFixed(1)}`)
      .join(' ');
    if (pathData) make('path', { class: 'skewt-dry-adiabat', d: pathData }, null, mainGroup);
  });

  const moistStarts = [8, 12, 16, 20, 24, 28, 32, 36];
  moistStarts.forEach((tempC) => {
    const startPressure = 1000;
    const startTempK = cToK(tempC);
    const pathData = [1000, 925, 850, 700, 500, 400, 300, 250, 200]
      .filter((pressure) => pressure <= maxP && pressure >= minP)
      .map((pressure, index) => `${index ? 'L' : 'M'} ${x(kToC(moistAdiabatTempAtPressure(startPressure, startTempK, pressure)), pressure).toFixed(1)} ${y(pressure).toFixed(1)}`)
      .join(' ');
    if (pathData) make('path', { class: 'skewt-moist-adiabat', d: pathData }, null, mainGroup);
  });

  for (let temp = minT; temp <= maxT; temp += 5) {
    make('line', {
      class: 'skewt-grid temp-grid',
      x1: x(temp, maxP).toFixed(1),
      y1: y(maxP).toFixed(1),
      x2: x(temp, minP).toFixed(1),
      y2: y(minP).toFixed(1),
    }, null, mainGroup);
    make('text', { class: 'skewt-axis-label', x: x(temp, maxP).toFixed(1), y: (plot.y + plot.h + 16).toFixed(1), 'text-anchor': 'middle' }, `${temp}`);
  }

  make('line', { class: 'skewt-axis', x1: plot.x.toFixed(1), y1: plot.y.toFixed(1), x2: plot.x.toFixed(1), y2: (plot.y + plot.h).toFixed(1) });
  make('line', { class: 'skewt-axis', x1: plot.x.toFixed(1), y1: (plot.y + plot.h).toFixed(1), x2: (plot.x + plot.w).toFixed(1), y2: (plot.y + plot.h).toFixed(1) });
  make('text', { class: 'skewt-title-label', x: (plot.x - 24).toFixed(1), y: (plot.y - 8).toFixed(1) }, 'hPa');
  make('text', { class: 'skewt-title-label', x: (plot.x + plot.w - 30).toFixed(1), y: (plot.y + plot.h + 18).toFixed(1) }, 'Temp (°C)');

  const parcel = buildParcelPath(data);
  if (parcel) {
    const parcelPath = parcel.parcelPoints
      .map((point, index) => `${index ? 'L' : 'M'} ${x(point.temp, point.pressure).toFixed(1)} ${y(point.pressure).toFixed(1)}`)
      .join(' ');
    if (parcelPath) make('path', { class: 'skewt-parcel-path', d: parcelPath }, null, mainGroup);
    make('circle', { class: 'skewt-temp-line-point', cx: x(kToC(parcel.tlcl), parcel.plcl).toFixed(1), cy: y(parcel.plcl).toFixed(1), r: 3.6 }, null, mainGroup);
    make('text', { class: 'skewt-parcel-label', x: (x(kToC(parcel.tlcl), parcel.plcl) + 6).toFixed(1), y: (y(parcel.plcl) - 6).toFixed(1) }, `LCL ${parcel.plcl.toFixed(0)} hPa`);
  }

  function profilePath(field) {
    return data
      .filter((d) => Number.isFinite(d[field]))
      .map((d, i) => `${i ? 'L' : 'M'} ${x(d[field], d.pressure).toFixed(1)} ${y(d.pressure).toFixed(1)}`)
      .join(' ');
  }

  [
    { field: 'temp', className: 'skewt-temp-line', label: 'T' },
    { field: 'dewpoint', className: 'skewt-dewpoint-line', label: 'Td' },
  ].forEach((lineDef) => {
    const pathData = profilePath(lineDef.field);
    if (!pathData) return;
    make('path', { class: lineDef.className, d: pathData }, null, mainGroup);
    data.filter((d) => Number.isFinite(d[lineDef.field])).forEach((d) => {
      make('circle', { class: `${lineDef.className}-point`, cx: x(d[lineDef.field], d.pressure).toFixed(1), cy: y(d.pressure).toFixed(1), r: 2.2 }, null, mainGroup);
    });
  });

  const legendY = plot.y + 12;
  make('line', { class: 'skewt-temp-line', x1: (plot.x + 6).toFixed(1), y1: legendY, x2: (plot.x + 30).toFixed(1), y2: legendY });
  make('text', { class: 'skewt-legend-label', x: (plot.x + 36).toFixed(1), y: (legendY + 4).toFixed(1) }, 'Temp');
  make('line', { class: 'skewt-dewpoint-line', x1: (plot.x + 92).toFixed(1), y1: legendY, x2: (plot.x + 116).toFixed(1), y2: legendY });
  make('text', { class: 'skewt-legend-label', x: (plot.x + 122).toFixed(1), y: (legendY + 4).toFixed(1) }, 'Dewpoint');

  const windX = plot.x + plot.w - 2;
  data.forEach((d) => {
    if (!Number.isFinite(d.u) || !Number.isFinite(d.v)) return;
    const py = y(d.pressure);
    const speedKt = Math.hypot(d.u, d.v) * 1.943844;
    const angle = Math.atan2(-d.v, d.u) * 180 / Math.PI;
    const barb = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    barb.setAttribute('class', 'skewt-wind-barb');
    barb.setAttribute('transform', `translate(${windX.toFixed(1)} ${py.toFixed(1)}) rotate(${angle.toFixed(1)})`);
    const shaft = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    shaft.setAttribute('class', 'skewt-wind-shaft');
    shaft.setAttribute('x1', '0');
    shaft.setAttribute('y1', '0');
    shaft.setAttribute('x2', '22');
    shaft.setAttribute('y2', '0');
    barb.appendChild(shaft);
    const marks = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    marks.setAttribute('class', 'skewt-wind-marks');
    marks.setAttribute('d', barbPath(speedKt, 22));
    marks.setAttribute('transform', 'translate(22 0) rotate(180)');
    barb.appendChild(marks);
    mainGroup.appendChild(barb);
  });

  const winds = data
    .filter((d) => Number.isFinite(d.u) && Number.isFinite(d.v))
    .map((d) => ({ ...d, uKt: d.u * 1.943844, vKt: d.v * 1.943844 }))
    .sort((a, b) => b.pressure - a.pressure);

  if (winds.length) {
    const cx = inset.x + inset.w / 2;
    const cy = inset.y + inset.h / 2;
    const radius = Math.max(34, Math.min(inset.w, inset.h) / 2 - 16);
    const maxSpeed = Math.max(20, Math.ceil(Math.max(...winds.map((d) => Math.hypot(d.uKt, d.vKt))) / 10) * 10);

    for (let ring = 10; ring <= maxSpeed; ring += 10) {
      const rr = (ring / maxSpeed) * radius;
      make('circle', { class: 'hodo-ring', cx: cx.toFixed(1), cy: cy.toFixed(1), r: rr.toFixed(1) });
      make('text', { class: 'hodo-label', x: (cx + rr + 3).toFixed(1), y: (cy - 2).toFixed(1) }, `${ring}`);
    }
    make('line', { class: 'hodo-axis', x1: (cx - radius).toFixed(1), y1: cy.toFixed(1), x2: (cx + radius).toFixed(1), y2: cy.toFixed(1) });
    make('line', { class: 'hodo-axis', x1: cx.toFixed(1), y1: (cy - radius).toFixed(1), x2: cx.toFixed(1), y2: (cy + radius).toFixed(1) });

    const toHodoPoint = (d) => ({
      x: cx + (d.uKt / maxSpeed) * radius,
      y: cy - (d.vKt / maxSpeed) * radius,
    });

    winds.forEach((d, idx) => {
      if (idx >= winds.length - 1) return;
      const a = toHodoPoint(d);
      const b = toHodoPoint(winds[idx + 1]);
      const hue = 260 - (idx / Math.max(1, winds.length - 1)) * 190;
      make('line', {
        class: 'hodo-track',
        x1: a.x.toFixed(1),
        y1: a.y.toFixed(1),
        x2: b.x.toFixed(1),
        y2: b.y.toFixed(1),
        stroke: `hsl(${hue.toFixed(0)} 60% 48%)`,
      });
    });

    [1000, 850, 700, 500, 300, 200].forEach((p) => {
      const level = winds.find((w) => Math.round(w.pressure) === p);
      if (!level) return;
      const pt = toHodoPoint(level);
      make('circle', { class: 'hodo-point', cx: pt.x.toFixed(1), cy: pt.y.toFixed(1), r: 2.4 });
      make('text', { class: 'hodo-label', x: (pt.x + 4).toFixed(1), y: (pt.y - 4).toFixed(1) }, `${p}`);
    });

    make('text', { class: 'hodo-title', x: inset.x.toFixed(1), y: (inset.y - 8).toFixed(1) }, 'Hodograph (kt)');
  }

  const container = svg.parentElement;
  if (container) {
    const pressureScale = (clientY) => {
      const rect = svg.getBoundingClientRect();
      const yPx = clamp(clientY - rect.top, plot.y, plot.y + plot.h);
      const pressure = Math.exp(logBottom - ((yPx - plot.y) / plotH) * pressureSpan);
      return clamp(pressure, minP, maxP);
    };

    const updateTooltip = (event) => {
      const pressure = pressureScale(event.clientY);
      let nearest = null;
      let nearestDistance = Infinity;
      for (const level of data) {
        const distance = Math.abs(level.pressure - pressure);
        if (distance < nearestDistance) {
          nearestDistance = distance;
          nearest = level;
        }
      }
      if (!nearest) {
        renderSkewTooltip(container, false, 0, 0, '', []);
        return;
      }
      const lines = [
        `Temp: ${fmt(nearest.temp, 1)} °C`,
        `Dew point: ${fmt(nearest.dewpoint, 1)} °C`,
        `Wind: ${fmt((Math.hypot(nearest.u || 0, nearest.v || 0) * 1.943844), 1)} kt`,
      ];
      if (Number.isFinite(nearest.rh)) lines.push(`RH: ${fmt(nearest.rh, 0)}%`);
      if (Number.isFinite(nearest.hgt)) lines.push(`Height: ${fmt(nearest.hgt, 0)} gpm`);
      renderSkewTooltip(container, true, event.clientX - container.getBoundingClientRect().left + 14, event.clientY - container.getBoundingClientRect().top + 14, `${nearest.pressure} hPa`, lines);
    };

    svg.addEventListener('mousemove', updateTooltip);
    svg.addEventListener('mouseleave', () => renderSkewTooltip(container, false, 0, 0, '', []));
    svg.addEventListener('touchmove', (event) => {
      const touch = event.touches?.[0];
      if (!touch) return;
      updateTooltip(touch);
    }, { passive: true });
  }
}

async function loadPointForecast() {
  const model = $('pointModel').value || 'gfs';
  const lat = Number($('pointLat').value);
  const lon = Number($('pointLon').value);
  setStatus($('pointStatus'), 'Loading forecast...');
  setBusy($('loadPoint'), true);
  skeletonMetrics($('pointMetrics'));
  try {
    const [meteogramResult, skewtResult] = await Promise.allSettled([
      getJson(`/api/meteogram?model=${model}&lat=${lat}&lon=${lon}`),
      getJson(`/api/skewt?model=${model}&step=${$('profileStep').value || 0}&lat=${lat}&lon=${lon}`)
    ]);
    if (meteogramResult.status !== 'fulfilled') throw meteogramResult.reason;
    const meteogram = meteogramResult.value;
    const skewt = skewtResult.status === 'fulfilled' ? skewtResult.value : { levels: [] };
    const selectedStep = Number($('profileStep').value || 0);
    const fallbackValid = meteogram.series.find((row) => Number(row.step) === selectedStep)?.valid_time
      || meteogram.series.at(-1)?.valid_time
      || null;
    chartState.pointMeta = {
      model,
      lat,
      lon,
      step: selectedStep,
      run: skewt.run || meteogram.run || null,
      initTime: skewt.init_time || meteogram.init_time || null,
      validTime: skewt.valid_time || fallbackValid,
    };
    const first = meteogram.series.find((row) => row.temp_2m !== null || row.precip !== null) || {};
    const precipitationLabel = first.precip_accumulation?.hours
      ? `Accumulated precip. (${first.precip_accumulation.start_hour}-${first.precip_accumulation.end_hour} h)`
      : 'Accumulated precipitation';
    $('pointMetrics').innerHTML = `
      <div class="metric"><span>Temperature</span><strong>${fmt(first.temp_2m)}<small>°C</small></strong></div>
      <div class="metric"><span>${precipitationLabel}</span><strong>${fmt(first.precip)}<small>mm</small></strong></div>
      <div class="metric"><span>Humidity</span><strong>${fmt(first.rh_2m, 0)}<small>%</small></strong></div>
      <div class="metric"><span>Wind</span><strong>${fmt(first.wind_10m)}<small>m/s</small></strong></div>
    `;
    chartState.meteogram = meteogram.series;
    chartState.skewt = skewt.levels || [];
    updateChartDownloadButtons();
    meteogramChart($('meteogram'), chartState.meteogram);
    skewChart($('skewt'), chartState.skewt, chartState.pointMeta);
    const runLabel = meteogram.run ? ` | run ${meteogram.run}` : '';
    const initLabel = meteogram.init_time ? ` | init ${formatIsoMinute(meteogram.init_time)} UTC` : '';
    const gridLabel = meteogram.grid_cell
      ? ` | grid ${meteogram.grid_cell.lat.toFixed(2)}, ${meteogram.grid_cell.lon.toFixed(2)}`
      : '';
    const profileLabel = skewtResult.status === 'fulfilled' ? 'point forecast' : 'surface forecast; profile unavailable';
    setStatus($('pointStatus'), `${model.toUpperCase()} ${profileLabel} at ${lat.toFixed(2)}, ${lon.toFixed(2)}${runLabel}${initLabel}${gridLabel}`);
  } catch (error) {
    chartState.meteogram = null;
    chartState.skewt = null;
    chartState.pointMeta = null;
    updateChartDownloadButtons();
    setStatus($('pointStatus'), `Point forecast unavailable: ${error.message}`, true);
    $('pointMetrics').innerHTML = '';
    meteogramChart($('meteogram'), []);
    skewChart($('skewt'), []);
  } finally {
    setBusy($('loadPoint'), false);
  }
}

function renderComparisonSummary(data) {
  const rows = data?.series || [];
  const focus = rows.find((row) => Number(row.step) === 24)
    || [...rows].reverse().find((row) => Number.isFinite(row.gfs?.precip) || Number.isFinite(row.ecmwf?.precip))
    || rows.at(-1);
  const leadLabel = focus ? `+${focus.step} h` : '-';
  const gfsPrecip = focus?.gfs?.precip;
  const ecmwfPrecip = focus?.ecmwf?.precip;
  const precipDifference = focus?.difference?.precip;
  $('compareSummary').innerHTML = `
    <div class="metric"><span>GFS precip. ${leadLabel}</span><strong>${fmt(gfsPrecip, 2)}<small>mm</small></strong></div>
    <div class="metric"><span>ECMWF precip. ${leadLabel}</span><strong>${fmt(ecmwfPrecip, 2)}<small>mm</small></strong></div>
    <div class="metric"><span>Δ Precipitation</span><strong>${signed(precipDifference, 2)}<small>mm</small></strong></div>
    <div class="metric"><span>Lead Window</span><strong>${rows.length ? `+${rows[0].step} to +${rows.at(-1).step} h` : '-'}</strong></div>
  `;
}

function renderComparisonTable(data) {
  const table = $('compareTable');
  if (!table) return;
  table.innerHTML = (data?.series || []).map((row) => {
    const gfsAccumulation = row.gfs?.precip_accumulation?.hours
      ? ` <small>${row.gfs.precip_accumulation.start_hour}-${row.gfs.precip_accumulation.end_hour}h</small>`
      : '';
    const ecmwfAccumulation = row.ecmwf?.precip_accumulation?.hours
      ? ` <small>${row.ecmwf.precip_accumulation.start_hour}-${row.ecmwf.precip_accumulation.end_hour}h</small>`
      : '';
    return `
      <tr>
        <td>+${row.step}h</td>
        <td>${row.gfs?.valid_time ? formatIsoMinute(row.gfs.valid_time) : '-'}</td>
        <td class="num">${fmt(row.gfs?.precip, 2)} mm${gfsAccumulation}</td>
        <td>${row.ecmwf?.valid_time ? formatIsoMinute(row.ecmwf.valid_time) : '-'}</td>
        <td class="num">${fmt(row.ecmwf?.precip, 2)} mm${ecmwfAccumulation}</td>
        <td class="num">${signed(row.difference?.precip, 2)} mm</td>
        <td class="num">${fmt(row.gfs?.temp_2m)} °C</td>
        <td class="num">${fmt(row.ecmwf?.temp_2m)} °C</td>
        <td class="num">${signed(row.difference?.temp_2m)} °C</td>
      </tr>
    `;
  }).join('');
}

async function loadComparison() {
  const lat = Number($('compareLat').value);
  const lon = Number($('compareLon').value);
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < 3 || lat > 15 || lon < 1.5 || lon > 15.5) {
    setStatus($('compareStatus'), 'Enter a latitude within 3–15°N and longitude within 1.5–15.5°E.', true);
    return;
  }
  compareState.loading = true;
  setBusy($('loadComparison'), true);
  setStatus($('compareStatus'), 'Loading GFS and ECMWF comparison...');
  skeletonMetrics($('compareSummary'));
  $('compareTable').innerHTML = Array.from({ length: 5 }, () =>
    `<tr>${Array.from({ length: 9 }, () => '<td class="skeleton-cell">—</td>').join('')}</tr>`
  ).join('');
  try {
    const data = await getJson(`/api/compare?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
    compareState.data = data;
    renderComparisonSummary(data);
    renderComparisonTable(data);
    comparisonChart($('compareChart'), data);
    updateChartDownloadButtons();
    const gfsRun = data.models?.gfs?.run || 'unavailable';
    const ecmwfRun = data.models?.ecmwf?.run || 'unavailable';
    const gfsInit = data.models?.gfs?.init_time ? formatIsoMinute(data.models.gfs.init_time) : '-';
    const ecmwfInit = data.models?.ecmwf?.init_time ? formatIsoMinute(data.models.ecmwf.init_time) : '-';
    const missing = data.missing_models?.length
      ? ` | unavailable: ${data.missing_models.join(', ')}`
      : '';
    setStatus(
      $('compareStatus'),
      `GFS run ${gfsRun} (init ${gfsInit}) | ECMWF run ${ecmwfRun} (init ${ecmwfInit})${missing}`,
      Boolean(data.missing_models?.length),
    );
  } catch (error) {
    compareState.data = null;
    updateChartDownloadButtons();
    $('compareSummary').innerHTML = '';
    $('compareTable').innerHTML = '';
    comparisonChart($('compareChart'), null);
    setStatus($('compareStatus'), `Comparison unavailable: ${error.message}`, true);
  } finally {
    compareState.loading = false;
    setBusy($('loadComparison'), false);
  }
}

async function downloadComparisonPng() {
  if (!compareState.data?.series?.length) return;
  const btn = $('downloadComparison');
  setBusy(btn, true);
  try {
    const data = compareState.data;
    const lat = Number($('compareLat').value);
    const lon = Number($('compareLon').value);
    const gfsRun = data.models?.gfs?.run || 'na';
    const ecmwfRun = data.models?.ecmwf?.run || 'na';
    const fileName = `comparison_lat${lat.toFixed(2)}_lon${lon.toFixed(2)}_${sanitizeFilePart(gfsRun)}_${sanitizeFilePart(ecmwfRun)}.png`;
    const title = 'GFS vs ECMWF Model Comparison';
    const subtitle = `${lat.toFixed(2)}N ${lon.toFixed(2)}E | GFS ${gfsRun} | ECMWF ${ecmwfRun} | aligned by lead hour`;
    await exportSvgToPng($('compareChart'), fileName, title, subtitle);
    setStatus($('compareStatus'), 'Comparison PNG downloaded.');
  } catch (error) {
    setStatus($('compareStatus'), `Could not export comparison: ${error.message}`, true);
  } finally {
    setBusy(btn, false);
  }
}

function renderKogiSummary(data) {
  const summary = data?.summary || {};
  const wettest = summary.wettest_town;
  const peakLabel = summary.peak_step !== null && summary.peak_step !== undefined ? `+${summary.peak_step}h` : '-';
  const risk = summary.highest_risk || 'minimal';
  $('kogiSummary').innerHTML = `
    <div class="metric"><span>Highest Class</span><strong><span class="risk ${risk}">${risk}</span></strong></div>
    <div class="metric"><span>Peak Forecast</span><strong>${peakLabel}</strong></div>
    <div class="metric"><span>Peak Cumulative</span><strong>${fmt(summary.peak_max_mm, 2)}<small>mm</small></strong></div>
    <div class="metric"><span>Wettest Town</span><strong>${wettest ? wettest.name : '-'}</strong></div>
  `;
}

function renderKogiTownTable() {
  const data = kogiOutlookState.data;
  const table = $('kogiTownTable');
  if (!data || !table) return;
  const step = Number($('kogiStep').value || data.outlook?.[0]?.step || 0);
  const row = data.outlook.find((item) => Number(item.step) === step) || data.outlook[0];
  table.innerHTML = (row?.towns || []).map((town) => `
    <tr>
      <td>${town.name}</td>
      <td class="num">${fmt(town.lat, 2)}</td>
      <td class="num">${fmt(town.lon, 2)}</td>
      <td class="num">${fmt(town.rain_mm, 2)} mm</td>
      <td><span class="risk ${town.risk}">${town.risk}</span></td>
    </tr>
  `).join('');
}
async function loadKogi() {
  const model = $('kogiModel').value || 'gfs';
  setStatus($('kogiStatus'), 'Loading Kogi outlook...');
  setBusy($('loadKogi'), true);
  skeletonMetrics($('kogiSummary'));
  const skeletonRows = (cols) => Array.from({ length: 3 }, () =>
    `<tr>${Array.from({ length: cols }, () => '<td class="skeleton-cell">—</td>').join('')}</tr>`).join('');
  $('kogiTable').innerHTML = skeletonRows(5);
  $('kogiTownTable').innerHTML = skeletonRows(5);
  try {
    const data = await getJson(`/api/kogi-outlook?model=${model}`);
    kogiOutlookState.data = data;
    fillSelect($('kogiStep'), data.outlook.map((row) => ({ value: row.step, label: `+${row.step}h` })), data.outlook[0]?.step);
    renderKogiSummary(data);
    $('kogiTable').innerHTML = data.outlook.map((row) => `
      <tr>
        <td>+${row.step}h${row.accumulation?.hours ? ` <small>(${row.accumulation.start_hour}-${row.accumulation.end_hour}h)</small>` : ''}</td>
        <td>${row.valid_time ? String(row.valid_time).slice(0, 16).replace('T', ' ') : '-'}</td>
        <td class="num">${fmt(row.mean_mm, 2)} mm</td>
        <td class="num">${fmt(row.max_mm, 2)} mm</td>
        <td><span class="risk ${row.risk}">${row.risk}</span></td>
      </tr>
    `).join('');
    renderKogiTownTable();
    setStatus($('kogiStatus'), `${model.toUpperCase()} cumulative screening${data.run ? ` | run ${data.run}` : ''}. ${data.caveat || ''}`);
    renderKogiMap();
  } catch (error) {
    kogiOutlookState.data = null;
    setStatus($('kogiStatus'), `Kogi outlook unavailable: ${error.message}`, true);
    $('kogiSummary').innerHTML = '';
    $('kogiTable').innerHTML = '';
    $('kogiTownTable').innerHTML = '';
  } finally {
    setBusy($('loadKogi'), false);
  }
}

function renderKogiMap() {
  const model = $('kogiModel').value || 'gfs';
  const step = Number($('kogiStep').value || 0);
  renderTileSet($('kogiMap'), $('kogiTiles'), kogiState, (z, x, y) => `${API}/tiles/${model}/precip/${step}/${z}/${x}/${y}.png`);
  redrawBoundaryOverlays();
}

async function init() {
  setTabs();
  bindMap($('map'), mapState, renderMap, inspectMap);
  bindMap($('kogiMap'), kogiState, renderKogiMap, () => {});
  $('zoomIn').addEventListener('click', () => { mapState.zoom = clamp(mapState.zoom + 1, 5, 10); renderMap(); });
  $('zoomOut').addEventListener('click', () => { mapState.zoom = clamp(mapState.zoom - 1, 5, 10); renderMap(); });
  $('modelSelect').addEventListener('change', loadVariables);
  $('varSelect').addEventListener('change', loadSteps);
  $('stepSelect').addEventListener('change', () => {
    syncScrubberFromSelect();
    if (legendScale) renderLegend(legendScale);
    renderMap();
    loadWeatherOverlays();
  });
  $('isolinesToggle').addEventListener('change', () => { redrawWeatherOverlays(); loadWeatherOverlays(); });
  $('contourVar')?.addEventListener('change', loadWeatherOverlays);
  $('windToggle').addEventListener('change', () => { redrawWeatherOverlays(); loadWeatherOverlays(); });
  $('windLevel')?.addEventListener('change', loadWeatherOverlays);
  $('windDensity')?.addEventListener('change', loadWeatherOverlays);
  $('pointModel').addEventListener('change', refreshProfileSteps);
  $('nationalBoundaryToggle')?.addEventListener('change', redrawBoundaryOverlays);
  $('stateBordersToggle')?.addEventListener('change', redrawBoundaryOverlays);
  $('loadPoint').addEventListener('click', loadPointForecast);
  $('downloadMeteogram')?.addEventListener('click', downloadMeteogramPng);
  $('downloadSkewt')?.addEventListener('click', downloadSkewtPng);
  $('loadComparison').addEventListener('click', loadComparison);
  $('downloadComparison')?.addEventListener('click', downloadComparisonPng);
  $('kogiModel').addEventListener('change', loadKogi);
  $('kogiStep').addEventListener('change', () => { renderKogiMap(); renderKogiTownTable(); });
  $('loadKogi').addEventListener('click', loadKogi);

  $('themeToggle')?.addEventListener('click', () => {
    setTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light');
  });
  $('themeToggle')?.setAttribute('aria-pressed', String(document.documentElement.dataset.theme === 'light'));

  $('railToggle')?.addEventListener('click', () => {
    const rail = $('mapRail');
    if (!rail) return;
    const collapsed = rail.classList.toggle('collapsed');
    $('railToggle').setAttribute('aria-expanded', String(!collapsed));
    $('railToggle').title = collapsed ? 'Expand controls' : 'Collapse controls';
  });

  bindScrubber();
  updateChartDownloadButtons();

  let resizeTimer;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      renderMap();
      renderKogiMap();
      rerenderCharts();
    }, 150);
  });

  try {
    await loadBoundaryData();
    await loadModels();
    await loadVariables();
    await initCities();
    await refreshProfileSteps();
    await loadPointForecast();
    await loadKogi();
  } catch (error) {
    $('mapStatus').textContent = `API unavailable: ${error.message}`;
  }
}

init();



