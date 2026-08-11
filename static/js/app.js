const API = window.location.protocol === 'file:' ? 'http://localhost:8000' : window.location.origin;

const models = {};
const mapState = { lat: 9.1, lon: 8.2, zoom: 6, dragging: false, startX: 0, startY: 0, startLat: 9.1, startLon: 8.2 };
const kogiState = { lat: 7.55, lon: 6.5, zoom: 8, dragging: false, startX: 0, startY: 0, startLat: 7.55, startLon: 6.5 };
const overlayState = { contours: null, wind: null, token: 0 };
const boundaryState = { nigeria: null, kogi: null };
const kogiOutlookState = { data: null };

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
    crosshair: cssVar('--viz-crosshair'),
  };
}

const chartState = { meteogram: null, skewt: null };

function rerenderCharts() {
  const meteogramSvg = $('meteogram');
  const skewtSvg = $('skewt');
  if (meteogramSvg && meteogramSvg.clientWidth && chartState.meteogram) {
    meteogramChart(meteogramSvg, chartState.meteogram);
  }
  if (skewtSvg && skewtSvg.clientWidth && chartState.skewt) {
    skewChart(skewtSvg, chartState.skewt);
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
      rerenderCharts();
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
  const title = scale?.label || 'Layer';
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
  fillSelect($('stepSelect'), data.steps.map((s) => ({ value: s.step, label: `${s.label} ${s.valid_time || ''}` })), data.steps[0]?.step);
  buildScrubber(data.steps);
  const scale = await getJson(`/api/scale?model=${encodeURIComponent(model)}&var=${encodeURIComponent(variable)}`);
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
    label.textContent = `+${stepInfo.step}h${validTime}`;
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
  renderTileSet($('map'), $('mapTiles'), mapState, (z, x, y) => `${API}/tiles/${model}/${variable}/${step}/${z}/${x}/${y}.png`);
  $('mapStatus').textContent = `${model.toUpperCase()} ${variable.replace('_', ' ')} +${step}h | ${mapState.lat.toFixed(2)}, ${mapState.lon.toFixed(2)} z${mapState.zoom}`;
  redrawBoundaryOverlays();
  redrawWeatherOverlays();
}

async function inspectMap(event) {
  if (mapState.dragging) return;
  const point = latLonAt($('map'), mapState, event.clientX, event.clientY);
  try {
    const data = await getJson(`/api/inspect/${activeModel()}/${activeVar()}/${activeStep()}?lat=${point.lat}&lon=${point.lon}`);
    $('mapReadout').style.display = 'block';
    $('mapReadout').innerHTML = `<strong>${fmt(data.value, 2)} ${fmtUnits(data.units)}</strong><span>${data.variable} at ${point.lat.toFixed(2)}, ${point.lon.toFixed(2)} | ${data.valid_time}</span>`;
  } catch {
    $('mapReadout').style.display = 'none';
  }
}

async function initCities() {
  const cities = await getJson('/api/cities');
  const items = Object.entries(cities).map(([key, city]) => ({ value: key, label: city.name, lat: city.lat, lon: city.lon }));
  fillSelect($('citySelect'), items.map((item) => ({ value: item.value, label: item.label })), 'lokoja');
  $('citySelect').addEventListener('change', () => {
    const city = items.find((item) => item.value === $('citySelect').value);
    if (!city) return;
    $('pointLat').value = city.lat.toFixed(2);
    $('pointLon').value = city.lon.toFixed(2);
  });
  $('citySelect').dispatchEvent(new Event('change'));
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
      <span class="key"><span class="swatch-bar" style="background:${t.precip}"></span>Precipitation mm</span>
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
      const lines = [
        `Temp: ${fmt(nearest.temp_2m)} °C`,
        `Dew point: ${fmt(nearest.dewpt_2m)} °C`,
        `Precip: ${fmt(nearest.precip, 2)} mm`,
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

function skewChart(svg, levels) {
  svg.replaceChildren();
  const width = svg.clientWidth || 760;
  const height = svg.clientHeight || 260;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const pad = { left: 56, right: 96, top: 18, bottom: 34 };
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

  const make = (name, attrs = {}, text = null) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name);
    Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
    if (text !== null) el.textContent = text;
    svg.appendChild(el);
    return el;
  };

  const minT = Math.floor((Math.min(...temps) - 6) / 5) * 5;
  const maxT = Math.ceil((Math.max(...temps) + 6) / 5) * 5;
  const minP = Math.min(...data.map((d) => d.pressure));
  const maxP = Math.max(...data.map((d) => d.pressure));
  const logTop = Math.log(minP);
  const logBottom = Math.log(maxP);
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const pressureSpan = logBottom - logTop || 1;
  const skew = 30;
  const y = (pressure) => pad.top + ((logBottom - Math.log(pressure)) / pressureSpan) * plotH;
  const skewOffset = (pressure) => ((logBottom - Math.log(pressure)) / pressureSpan) * skew;
  const x = (temp, pressure) => pad.left + ((temp - minT) / ((maxT - minT) || 1)) * plotW + skewOffset(pressure);

  const pressureTicks = [1000, 925, 850, 700, 500, 300, 250, 200].filter((p) => p <= maxP && p >= minP);
  pressureTicks.forEach((pressure) => {
    const py = y(pressure);
    make('line', { class: 'skewt-grid pressure-grid', x1: pad.left, y1: py.toFixed(1), x2: (width - pad.right + skew).toFixed(1), y2: py.toFixed(1) });
    make('text', { class: 'skewt-axis-label', x: (pad.left - 8).toFixed(1), y: (py + 4).toFixed(1), 'text-anchor': 'end' }, `${pressure}`);
  });

  const dryStarts = [280, 290, 300, 310, 320, 330, 340, 350, 360];
  dryStarts.forEach((theta) => {
    const pathData = [1000, 925, 850, 700, 500, 400, 300, 250, 200]
      .filter((pressure) => pressure <= maxP && pressure >= minP)
      .map((pressure, index) => `${index ? 'L' : 'M'} ${x(kToC(dryAdiabatTempAtPressure(theta, pressure)), pressure).toFixed(1)} ${y(pressure).toFixed(1)}`)
      .join(' ');
    if (pathData) make('path', { class: 'skewt-dry-adiabat', d: pathData });
  });

  const moistStarts = [14, 18, 22, 26, 30];
  moistStarts.forEach((tempC) => {
    const startPressure = 1000;
    const startTempK = cToK(tempC);
    const pathData = [1000, 925, 850, 700, 500, 400, 300, 250, 200]
      .filter((pressure) => pressure <= maxP && pressure >= minP)
      .map((pressure, index) => `${index ? 'L' : 'M'} ${x(kToC(moistAdiabatTempAtPressure(startPressure, startTempK, pressure)), pressure).toFixed(1)} ${y(pressure).toFixed(1)}`)
      .join(' ');
    if (pathData) make('path', { class: 'skewt-moist-adiabat', d: pathData });
  });

  for (let temp = minT; temp <= maxT; temp += 5) {
    make('line', {
      class: 'skewt-grid temp-grid',
      x1: x(temp, maxP).toFixed(1),
      y1: y(maxP).toFixed(1),
      x2: x(temp, minP).toFixed(1),
      y2: y(minP).toFixed(1),
    });
    make('text', { class: 'skewt-axis-label', x: x(temp, maxP).toFixed(1), y: (height - 10).toFixed(1), 'text-anchor': 'middle' }, `${temp}°`);
  }

  make('line', { class: 'skewt-axis', x1: pad.left, y1: pad.top, x2: pad.left, y2: (height - pad.bottom).toFixed(1) });
  make('line', { class: 'skewt-axis', x1: pad.left, y1: (height - pad.bottom).toFixed(1), x2: (width - pad.right + skew).toFixed(1), y2: (height - pad.bottom).toFixed(1) });
  make('text', { class: 'skewt-title-label', x: 10, y: 14 }, 'hPa');
  make('text', { class: 'skewt-title-label', x: (width - 72).toFixed(1), y: 14 }, 'Wind kt');

  const parcel = buildParcelPath(data);
  if (parcel) {
    const parcelPath = parcel.parcelPoints
      .map((point, index) => `${index ? 'L' : 'M'} ${x(point.temp, point.pressure).toFixed(1)} ${y(point.pressure).toFixed(1)}`)
      .join(' ');
    if (parcelPath) make('path', { class: 'skewt-parcel-path', d: parcelPath });
    make('circle', { class: 'skewt-temp-line-point', cx: x(kToC(parcel.tlcl), parcel.plcl).toFixed(1), cy: y(parcel.plcl).toFixed(1), r: 4 });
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
    make('path', { class: lineDef.className, d: pathData });
    data.filter((d) => Number.isFinite(d[lineDef.field])).forEach((d) => {
      make('circle', { class: `${lineDef.className}-point`, cx: x(d[lineDef.field], d.pressure).toFixed(1), cy: y(d.pressure).toFixed(1), r: 3 });
    });
  });

  const legendY = pad.top + 10;
  make('line', { class: 'skewt-temp-line', x1: (pad.left + 6).toFixed(1), y1: legendY, x2: (pad.left + 30).toFixed(1), y2: legendY });
  make('text', { class: 'skewt-legend-label', x: (pad.left + 36).toFixed(1), y: (legendY + 4).toFixed(1) }, 'Temperature');
  make('line', { class: 'skewt-dewpoint-line', x1: (pad.left + 130).toFixed(1), y1: legendY, x2: (pad.left + 154).toFixed(1), y2: legendY });
  make('text', { class: 'skewt-legend-label', x: (pad.left + 160).toFixed(1), y: (legendY + 4).toFixed(1) }, 'Dew point');

  const windX = width - 58;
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
    svg.appendChild(barb);
  });

  const container = svg.parentElement;
  if (container) {
    const pressureScale = (clientY) => {
      const rect = svg.getBoundingClientRect();
      const yPx = clamp(clientY - rect.top, pad.top, height - pad.bottom);
      const pressure = Math.exp(logBottom - ((yPx - pad.top) / plotH) * pressureSpan);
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
        `Wind: ${fmt(Math.hypot(nearest.u || 0, nearest.v || 0), 1)} m/s`,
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
    const first = meteogram.series.find((row) => row.temp_2m !== null || row.precip !== null) || {};
    $('pointMetrics').innerHTML = `
      <div class="metric"><span>Temperature</span><strong>${fmt(first.temp_2m)}<small>°C</small></strong></div>
      <div class="metric"><span>Precipitation</span><strong>${fmt(first.precip)}<small>mm</small></strong></div>
      <div class="metric"><span>Humidity</span><strong>${fmt(first.rh_2m, 0)}<small>%</small></strong></div>
      <div class="metric"><span>Wind</span><strong>${fmt(first.wind_10m)}<small>m/s</small></strong></div>
    `;
    chartState.meteogram = meteogram.series;
    chartState.skewt = skewt.levels || [];
    meteogramChart($('meteogram'), chartState.meteogram);
    skewChart($('skewt'), chartState.skewt);
    setStatus($('pointStatus'), skewtResult.status === 'fulfilled'
      ? `${model.toUpperCase()} point forecast at ${lat.toFixed(2)}, ${lon.toFixed(2)}`
      : `${model.toUpperCase()} surface forecast at ${lat.toFixed(2)}, ${lon.toFixed(2)}; profile data not available yet`);
  } catch (error) {
    chartState.meteogram = null;
    chartState.skewt = null;
    setStatus($('pointStatus'), `Point forecast unavailable: ${error.message}`, true);
    $('pointMetrics').innerHTML = '';
    meteogramChart($('meteogram'), []);
    skewChart($('skewt'), []);
  } finally {
    setBusy($('loadPoint'), false);
  }
}

function renderKogiSummary(data) {
  const summary = data?.summary || {};
  const wettest = summary.wettest_town;
  const peakLabel = summary.peak_step !== null && summary.peak_step !== undefined ? `+${summary.peak_step}h` : '-';
  const risk = summary.highest_risk || 'minimal';
  $('kogiSummary').innerHTML = `
    <div class="metric"><span>Highest Risk</span><strong><span class="risk ${risk}">${risk}</span></strong></div>
    <div class="metric"><span>Peak Forecast</span><strong>${peakLabel}</strong></div>
    <div class="metric"><span>Peak Rainfall</span><strong>${fmt(summary.peak_max_mm, 2)}<small>mm</small></strong></div>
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
        <td>+${row.step}h</td>
        <td>${row.valid_time ? String(row.valid_time).slice(0, 16).replace('T', ' ') : '-'}</td>
        <td class="num">${fmt(row.mean_mm, 2)} mm</td>
        <td class="num">${fmt(row.max_mm, 2)} mm</td>
        <td><span class="risk ${row.risk}">${row.risk}</span></td>
      </tr>
    `).join('');
    renderKogiTownTable();
    setStatus($('kogiStatus'), `${model.toUpperCase()} precipitation outlook for Kogi State`);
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
  $('stepSelect').addEventListener('change', () => { syncScrubberFromSelect(); renderMap(); loadWeatherOverlays(); });
  $('isolinesToggle').addEventListener('change', () => { redrawWeatherOverlays(); loadWeatherOverlays(); });
  $('contourVar')?.addEventListener('change', loadWeatherOverlays);
  $('windToggle').addEventListener('change', () => { redrawWeatherOverlays(); loadWeatherOverlays(); });
  $('windLevel')?.addEventListener('change', loadWeatherOverlays);
  $('windDensity')?.addEventListener('change', loadWeatherOverlays);
  $('pointModel').addEventListener('change', refreshProfileSteps);
  $('nationalBoundaryToggle')?.addEventListener('change', redrawBoundaryOverlays);
  $('stateBordersToggle')?.addEventListener('change', redrawBoundaryOverlays);
  $('loadPoint').addEventListener('click', loadPointForecast);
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



