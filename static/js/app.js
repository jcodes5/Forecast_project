const API = window.location.protocol === 'file:' ? 'http://localhost:8000' : window.location.origin;

const models = {};
const mapState = { lat: 9.1, lon: 8.2, zoom: 6, dragging: false, startX: 0, startY: 0, startLat: 9.1, startLon: 8.2 };
const kogiState = { lat: 7.55, lon: 6.5, zoom: 8, dragging: false, startX: 0, startY: 0, startLat: 7.55, startLon: 6.5 };
const overlayState = { contours: null, wind: null, token: 0 };

const $ = (id) => document.getElementById(id);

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

function setTabs() {
  document.querySelectorAll('.tabs button').forEach((button) => {
    button.addEventListener('click', () => {
      document.querySelectorAll('.tabs button').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.view').forEach((view) => view.classList.remove('active'));
      button.classList.add('active');
      $(button.dataset.view).classList.add('active');
      renderMap();
      renderKogiMap();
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

function clearWeatherOverlay() {
  const overlay = $('weatherOverlay');
  if (overlay) overlay.replaceChildren();
}

function drawContourOverlay(data) {
  const overlay = $('weatherOverlay');
  const map = $('map');
  if (!overlay || !map || !data?.contours) return;
  const contourGroup = document.createElementNS('http://www.w3.org/2000/svg', 'g');
  contourGroup.setAttribute('class', 'contours');
  data.contours.forEach((contour) => {
    let labelPlaced = false;
    contour.segments.forEach((segment) => {
      if (!Array.isArray(segment) || segment.length !== 2) return;
      const a = projectLatLon(map, mapState, segment[0][1], segment[0][0]);
      const b = projectLatLon(map, mapState, segment[1][1], segment[1][0]);
      if ((a.x < -40 && b.x < -40) || (a.y < -40 && b.y < -40) || (a.x > map.clientWidth + 40 && b.x > map.clientWidth + 40) || (a.y > map.clientHeight + 40 && b.y > map.clientHeight + 40)) return;
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      line.setAttribute('class', 'contour-line');
      line.setAttribute('d', `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} L ${b.x.toFixed(1)} ${b.y.toFixed(1)}`);
      contourGroup.appendChild(line);
      if (!labelPlaced && Math.abs(a.x - b.x) + Math.abs(a.y - b.y) > 28) {
        const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        label.setAttribute('class', 'contour-label');
        label.setAttribute('x', ((a.x + b.x) / 2).toFixed(1));
        label.setAttribute('y', ((a.y + b.y) / 2).toFixed(1));
        label.textContent = `${contour.level}`;
        contourGroup.appendChild(label);
        labelPlaced = true;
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
    rows.push(`<span class="legend-line contour-sample"></span> Isolines: ${activeVar().replace('_', ' ')} ${units}`);
  }
  if ($('windToggle')?.checked) {
    rows.push(`<span class="legend-line wind-sample"></span> Wind barbs: 10m, kt`);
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
  const step = activeStep();
  overlayState.contours = null;
  overlayState.wind = null;
  clearWeatherOverlay();

  const requests = [];
  if ($('isolinesToggle')?.checked) {
    requests.push(
      getJson(`/api/contours/${model}/${variable}/${step}`)
        .then((data) => { if (token === overlayState.token) overlayState.contours = data; })
        .catch(() => { if (token === overlayState.token) overlayState.contours = null; })
    );
  }
  if ($('windToggle')?.checked) {
    requests.push(
      getJson(`/api/wind-barbs/${model}/${step}?density=${$('windDensity')?.value || 18}`)
        .then((data) => { if (token === overlayState.token) overlayState.wind = data; })
        .catch(() => { if (token === overlayState.token) overlayState.wind = null; })
    );
  }
  await Promise.allSettled(requests);
  if (token === overlayState.token) redrawWeatherOverlays();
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

function renderLegend(scale) {
  const title = scale?.label || 'Layer';
  const units = scale?.units || '';
  const vmin = scale?.vmin ?? 0;
  const vmax = scale?.vmax ?? 1;
  $('legend').innerHTML = `
    <div class="legend-title"><span>${title}</span><span>${units}</span></div>
    <div class="legend-ramp"></div>
    <div class="legend-scale"><span>${vmin}</span><span>${((vmin + vmax) / 2).toFixed(0)}</span><span>${vmax}</span></div>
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
  await loadSteps();
}

async function loadSteps() {
  const model = activeModel();
  const variable = activeVar();
  const data = await getJson(`/api/steps?model=${encodeURIComponent(model)}&var=${encodeURIComponent(variable)}`);
  fillSelect($('stepSelect'), data.steps.map((s) => ({ value: s.step, label: `${s.label} ${s.valid_time || ''}` })), data.steps[0]?.step);
  const scale = await getJson(`/api/scale?model=${encodeURIComponent(model)}&var=${encodeURIComponent(variable)}`);
  renderLegend(scale);
  renderMap();
}

function renderMap() {
  const model = activeModel();
  const variable = activeVar();
  const step = activeStep();
  renderTileSet($('map'), $('mapTiles'), mapState, (z, x, y) => `${API}/tiles/${model}/${variable}/${step}/${z}/${x}/${y}.png`);
  $('mapStatus').textContent = `${model.toUpperCase()} ${variable.replace('_', ' ')} +${step}h | ${mapState.lat.toFixed(2)}, ${mapState.lon.toFixed(2)} z${mapState.zoom}`;
}

async function inspectMap(event) {
  if (mapState.dragging) return;
  const point = latLonAt($('map'), mapState, event.clientX, event.clientY);
  try {
    const data = await getJson(`/api/inspect/${activeModel()}/${activeVar()}/${activeStep()}?lat=${point.lat}&lon=${point.lon}`);
    $('mapReadout').style.display = 'block';
    $('mapReadout').innerHTML = `<strong>${fmt(data.value, 2)} ${data.units || ''}</strong><span>${data.variable} at ${point.lat.toFixed(2)}, ${point.lon.toFixed(2)} | ${data.valid_time}</span>`;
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

function lineChart(svg, series, fields) {
  svg.replaceChildren();
  const width = svg.clientWidth || 760;
  const height = svg.clientHeight || 220;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const pad = { left: 42, right: 16, top: 14, bottom: 28 };
  const points = fields.flatMap((field) => series.map((d) => d[field]).filter((v) => v !== null && v !== undefined && Number.isFinite(v)));
  if (!points.length) {
    const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    text.setAttribute('x', 20);
    text.setAttribute('y', 40);
    text.setAttribute('fill', '#aebac2');
    text.textContent = 'No series data available';
    svg.appendChild(text);
    return;
  }
  const minX = Math.min(...series.map((d) => d.step));
  const maxX = Math.max(...series.map((d) => d.step));
  const minY = Math.min(...points);
  const maxY = Math.max(...points);
  const x = (step) => pad.left + ((step - minX) / ((maxX - minX) || 1)) * (width - pad.left - pad.right);
  const y = (value) => height - pad.bottom - ((value - minY) / ((maxY - minY) || 1)) * (height - pad.top - pad.bottom);
  [['M', pad.left, pad.top, pad.left, height - pad.bottom], ['M', pad.left, height - pad.bottom, width - pad.right, height - pad.bottom]].forEach((axis) => {
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', axis[1]); line.setAttribute('y1', axis[2]); line.setAttribute('x2', axis[3]); line.setAttribute('y2', axis[4]);
    line.setAttribute('stroke', 'rgba(255,255,255,.28)');
    svg.appendChild(line);
  });
  fields.forEach((field, index) => {
    const color = ['#72d0b5', '#f0c76a', '#78aee8'][index % 3];
    const pathData = series.filter((d) => Number.isFinite(d[field])).map((d, i) => `${i ? 'L' : 'M'} ${x(d.step).toFixed(1)} ${y(d[field]).toFixed(1)}`).join(' ');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', pathData);
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke', color);
    path.setAttribute('stroke-width', '2.5');
    svg.appendChild(path);
  });
}

function skewChart(svg, levels) {
  svg.replaceChildren();
  const width = svg.clientWidth || 760;
  const height = svg.clientHeight || 220;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const pad = { left: 42, right: 16, top: 14, bottom: 26 };
  const temps = levels.flatMap((d) => [d.temp, d.dewpoint]).filter((v) => Number.isFinite(v));
  if (!temps.length) {
    const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    text.setAttribute('x', 20);
    text.setAttribute('y', 40);
    text.setAttribute('fill', '#aebac2');
    text.textContent = 'No profile data available';
    svg.appendChild(text);
    return;
  }
  const minT = Math.min(...temps) - 3;
  const maxT = Math.max(...temps) + 3;
  const minP = Math.min(...levels.map((d) => d.pressure));
  const maxP = Math.max(...levels.map((d) => d.pressure));
  const x = (temp, pressure) => pad.left + ((temp - minT) / ((maxT - minT) || 1)) * (width - pad.left - pad.right) + (1000 - pressure) * 0.05;
  const y = (pressure) => pad.top + ((maxP - pressure) / ((maxP - minP) || 1)) * (height - pad.top - pad.bottom);
  function profilePath(field) {
    return levels.filter((d) => Number.isFinite(d[field])).map((d, i) => `${i ? 'L' : 'M'} ${x(d[field], d.pressure).toFixed(1)} ${y(d.pressure).toFixed(1)}`).join(' ');
  }
  [
    { field: 'temp', color: '#ef796f' },
    { field: 'dewpoint', color: '#72d0b5' },
  ].forEach((lineDef) => {
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', profilePath(lineDef.field));
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke', lineDef.color);
    path.setAttribute('stroke-width', '2.5');
    svg.appendChild(path);
  });
}

async function loadPointForecast() {
  const model = $('pointModel').value || 'gfs';
  const lat = Number($('pointLat').value);
  const lon = Number($('pointLon').value);
  $('pointStatus').textContent = 'Loading forecast...';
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
      <div class="metric"><span>Temperature</span><strong>${fmt(first.temp_2m)} degC</strong></div>
      <div class="metric"><span>Precipitation</span><strong>${fmt(first.precip)} mm</strong></div>
      <div class="metric"><span>Humidity</span><strong>${fmt(first.rh_2m, 0)}%</strong></div>
      <div class="metric"><span>Wind</span><strong>${fmt(first.wind_10m)} m/s</strong></div>
    `;
    lineChart($('meteogram'), meteogram.series, ['temp_2m', 'precip']);
    skewChart($('skewt'), skewt.levels || []);
    $('pointStatus').textContent = skewtResult.status === 'fulfilled'
      ? `${model.toUpperCase()} point forecast at ${lat.toFixed(2)}, ${lon.toFixed(2)}`
      : `${model.toUpperCase()} surface forecast at ${lat.toFixed(2)}, ${lon.toFixed(2)}; profile data not available yet`;
  } catch (error) {
    $('pointStatus').textContent = `Point forecast unavailable: ${error.message}`;
    $('pointMetrics').innerHTML = '';
    lineChart($('meteogram'), [], ['temp_2m']);
    skewChart($('skewt'), []);
  }
}

async function loadKogi() {
  const model = $('kogiModel').value || 'gfs';
  $('kogiStatus').textContent = 'Loading Kogi outlook...';
  try {
    const data = await getJson(`/api/kogi-outlook?model=${model}`);
    fillSelect($('kogiStep'), data.outlook.map((row) => ({ value: row.step, label: `+${row.step}h` })), data.outlook[0]?.step);
    $('kogiTable').innerHTML = data.outlook.map((row) => `
      <tr>
        <td>+${row.step}h</td>
        <td>${row.valid_time || '-'}</td>
        <td>${fmt(row.mean_mm, 2)} mm</td>
        <td>${fmt(row.max_mm, 2)} mm</td>
        <td><span class="risk ${row.risk}">${row.risk}</span></td>
      </tr>
    `).join('');
    $('kogiStatus').textContent = `${model.toUpperCase()} precipitation outlook for Kogi State`;
    renderKogiMap();
  } catch (error) {
    $('kogiStatus').textContent = `Kogi outlook unavailable: ${error.message}`;
    $('kogiTable').innerHTML = '';
  }
}

function renderKogiMap() {
  const model = $('kogiModel').value || 'gfs';
  const step = Number($('kogiStep').value || 0);
  renderTileSet($('kogiMap'), $('kogiTiles'), kogiState, (z, x, y) => `${API}/tiles/${model}/precip/${step}/${z}/${x}/${y}.png`);
}

async function init() {
  setTabs();
  bindMap($('map'), mapState, renderMap, inspectMap);
  bindMap($('kogiMap'), kogiState, renderKogiMap, () => {});
  $('zoomIn').addEventListener('click', () => { mapState.zoom = clamp(mapState.zoom + 1, 5, 10); renderMap(); });
  $('zoomOut').addEventListener('click', () => { mapState.zoom = clamp(mapState.zoom - 1, 5, 10); renderMap(); });
  $('modelSelect').addEventListener('change', loadVariables);
  $('varSelect').addEventListener('change', loadSteps);
  $('stepSelect').addEventListener('change', renderMap);
  $('isolinesToggle').addEventListener('change', () => { redrawWeatherOverlays(); loadWeatherOverlays(); });
  $('windToggle').addEventListener('change', () => { redrawWeatherOverlays(); loadWeatherOverlays(); });
  $('pointModel').addEventListener('change', refreshProfileSteps);
  $('loadPoint').addEventListener('click', loadPointForecast);
  $('kogiModel').addEventListener('change', loadKogi);
  $('kogiStep').addEventListener('change', renderKogiMap);
  $('loadKogi').addEventListener('click', loadKogi);
  window.addEventListener('resize', () => { renderMap(); renderKogiMap(); redrawWeatherOverlays(); lineChart($('meteogram'), [], ['temp_2m']); });

  try {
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



