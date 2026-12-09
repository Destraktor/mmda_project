// Интерфейс: карта, параметры, вызов Python-кода (py/app.py → пакет vrp) через Pyodide.
const COLORS = ['#1f6fd1', '#e8632b', '#0a9a7a', '#7b4fd6', '#d33b4a', '#2f8a1f', '#c48a00', '#d1588f', '#4a4a4a', '#0d8fb3', '#8a5a2b', '#5b6bd1'];
const $ = id => document.getElementById(id);
let DATA, py, map, layerRoutes, markers = [], active = new Set();
const MANUAL = [3, 5, 7, 21];

function minutes(hhmm) { const [h, m] = hhmm.split(':').map(Number); return h * 60 + m; }
function fmt(x, d = 2) { return Number(x).toFixed(d).replace('.', ','); }
function setStatus(t, cls = '') { $('status').className = 'status ' + cls; $('status').textContent = t; }

async function boot() {
  DATA = await (await fetch('data/koptevo.json')).json();
  initMap();
  try {
    py = await loadPyodide({ indexURL: 'vendor/pyodide/' });
    py.FS.mkdirTree('/home/pyodide/vrp');
    // __init__.py хранится как package_init.py: GitHub Pages (Jekyll) не публикует файлы, начинающиеся с «_»
    const files = { '__init__.py': 'package_init.py', 'model.py': 'model.py', 'evaluate.py': 'evaluate.py', 'algorithms.py': 'algorithms.py' };
    for (const [dst, src] of Object.entries(files))
      py.FS.writeFile('/home/pyodide/vrp/' + dst, await (await fetch('py/vrp/' + src)).text());
    py.FS.writeFile('/home/pyodide/app.py', await (await fetch('py/app.py')).text());
    py.runPython('import sys; sys.path.insert(0, "/home/pyodide"); import app');
    $('run').disabled = false; $('cmp').disabled = false; $('run').textContent = 'Рассчитать маршруты';
    setStatus('Python ' + py.runPython('import sys; sys.version.split()[0]') + ' загружен. Можно считать.', 'ok');
  } catch (e) {
    setStatus('Не удалось загрузить Python: ' + e, 'bad'); console.error(e);
  }
}

function initMap() {
  map = L.map('map').setView([55.838, 37.535], 13);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '© OpenStreetMap' }).addTo(map);
  L.marker([DATA.depot.lat, DATA.depot.lon], { title: DATA.depot.name }).addTo(map).bindPopup('<b>Склад</b><br>' + DATA.depot.name);
  layerRoutes = L.layerGroup().addTo(map);
  for (const p of DATA.pvz) {
    const m = L.circleMarker([p.lat, p.lon], { radius: 7, weight: 2, color: '#fff', fillColor: '#1f6fd1', fillOpacity: 1 }).addTo(map);
    m.bindTooltip(`ПВЗ ${p.n} · ${p.hours}`);
    m.on('click', () => { active.has(p.n) ? active.delete(p.n) : active.add(p.n); paint(); });
    m.p = p; markers.push(m); active.add(p.n);
  }
  paint();
  map.fitBounds(L.latLngBounds([[DATA.depot.lat, DATA.depot.lon], ...DATA.pvz.map(p => [p.lat, p.lon])]).pad(0.05));
}
function paint() {
  for (const m of markers) m.setStyle({ fillColor: active.has(m.p.n) ? '#1f6fd1' : '#bdbdbd', radius: active.has(m.p.n) ? 7 : 5 });
}

function config(method) {
  const pts = DATA.pvz.filter(p => active.has(p.n)).map(p => ({ name: 'ПВЗ ' + p.n, n: p.n, lat: p.lat, lon: p.lon, open: p.open, close: p.close }));
  if ($('year').value === 'manual') pts.sort((a, b) => MANUAL.indexOf(a.n) - MANUAL.indexOf(b.n));
  return {
    depot: DATA.depot, points: pts, demand: +$('demand').value, capacity: +$('capacity').value,
    depart: minutes($('depart').value), service: +$('service').value, speed: +$('speed').value, k: +$('k').value,
    method: method || $('method').value, seed: 1, round2: $('year').value === 'manual'
  };
}

async function runSolve() {
  const cfg = config();
  if (!cfg.points.length) { setStatus('Не выбрано ни одного ПВЗ', 'bad'); return; }
  if (cfg.method === 'brute' && cfg.points.length > 8) { setStatus('Полный перебор — не больше 8 ПВЗ (9! = 362 880 вариантов).', 'bad'); return; }
  lock(true); setStatus('Считаю…');
  await new Promise(r => setTimeout(r, 30));
  try {
    const r = JSON.parse(py.globals.get('app').run(JSON.stringify(cfg)));
    show(r, cfg);
    setStatus(r.errors.length ? 'Ошибки: ' + r.errors.join('; ') : `Готово: ${r.method_name}` + (r.checked ? ` (проверено вариантов: ${r.checked})` : ''), r.errors.length ? 'bad' : 'ok');
    if ($('year').value === 'manual') showMatrix(cfg); else $('matcard').style.display = 'none';
  } catch (e) { setStatus('Ошибка: ' + e, 'bad'); console.error(e); }
  lock(false);
}

function show(r, cfg) {
  $('k_km').textContent = fmt(r.km) + ' км';
  $('k_veh').textContent = r.vehicles;
  $('k_late').innerHTML = r.late > 0 ? `<span class="bad">${fmt(r.late, 0)} мин</span>` : '<span class="ok">нет</span>';
  $('k_wait').textContent = fmt(r.wait, 0) + ' мин';
  $('k_time').textContent = r.time_s < 0.01 ? '< 0,01 с' : fmt(r.time_s, 2) + ' с';
  layerRoutes.clearLayers();
  const byName = Object.fromEntries(cfg.points.map(p => [p.name, p]));
  let html = '';
  r.routes.forEach((rt, i) => {
    const c = COLORS[i % COLORS.length];
    const ll = [[DATA.depot.lat, DATA.depot.lon], ...rt.stops.map(s => [byName[s.name].lat, byName[s.name].lon]), [DATA.depot.lat, DATA.depot.lon]];
    L.polyline(ll, { color: c, weight: 4, opacity: .85 }).addTo(layerRoutes);
    rt.stops.forEach((s, k) => L.marker(ll[k + 1], { icon: L.divIcon({ className: '', html: `<div style="background:${c};color:#fff;border-radius:9px;font:600 11px system-ui;padding:1px 5px;border:1.5px solid #fff">${k + 1}</div>` }) }).addTo(layerRoutes));
    html += `<p><span class="sw" style="background:${c}"></span><b>Машина ${i + 1}</b>: Склад → ${rt.stops.map(s => s.name.replace('ПВЗ ', '')).join(' → ')} → Склад · ${fmt(rt.km)} км · ${rt.load} посылок · возврат ${rt.end}</p>
      <table><tr><th>ПВЗ</th><th>Окно</th><th class="num">Прибытие</th><th class="num">Ожидание, мин</th><th class="num">Начало</th><th class="num">Опоздание, мин</th></tr>
      ${rt.stops.map(s => `<tr><td>${s.name}</td><td>${s.tw}</td><td class="num">${s.arr}</td><td class="num">${s.wait}</td><td class="num">${s.start}</td><td class="num ${s.late > 0 ? 'bad' : ''}">${s.late}</td></tr>`).join('')}</table>`;
  });
  $('routes').innerHTML = html;
}

async function runCompare() {
  const cfg = config();
  if (!cfg.points.length) return;
  lock(true); setStatus('Сравниваю методы…'); await new Promise(r => setTimeout(r, 30));
  try {
    const res = JSON.parse(py.globals.get('app').compare(JSON.stringify(cfg)));
    const best = Math.min(...res.map(x => x.km));
    $('cmpout').innerHTML = `<table><tr><th>Метод</th><th class="num">Пробег, км</th><th class="num">Отставание от лучшего, %</th><th class="num">Машин</th><th class="num">Опоздания, мин</th><th class="num">Время, с</th></tr>
      ${res.map(x => `<tr><td>${x.method_name}</td><td class="num">${fmt(x.km)}</td><td class="num">${fmt((x.km / best - 1) * 100, 1)}</td><td class="num">${x.vehicles}</td><td class="num">${fmt(x.late, 0)}</td><td class="num">${x.time_s < 0.01 ? '<0,01' : fmt(x.time_s, 2)}</td></tr>`).join('')}</table>`;
    $('cmpcard').style.display = '';
    setStatus('Сравнение готово', 'ok');
  } catch (e) { setStatus('Ошибка: ' + e, 'bad'); }
  lock(false);
}

function showMatrix(cfg) {
  const m = JSON.parse(py.globals.get('app').matrix(JSON.stringify(cfg)));
  const lab = ['С', ...cfg.points.map(p => p.n)];
  $('matout').innerHTML = `<table><tr><th></th>${lab.map(x => `<th class="num">${x}</th>`).join('')}</tr>${m.map((row, i) => `<tr><th>${lab[i]}</th>${row.map(v => `<td class="num">${fmt(v)}</td>`).join('')}</tr>`).join('')}</table>
    <p class="note">Ожидаемый результат ручного расчёта: ближайший сосед 15,32 км, оптимум (перебор 12 маршрутов) 12,81 км — С–3–7–21–5–С.</p>`;
  $('matcard').style.display = '';
}

function lock(b) { $('run').disabled = b; $('cmp').disabled = b; }

$('year').addEventListener('change', () => {
  const y = $('year').value;
  $('cmpcard').style.display = 'none'; $('matcard').style.display = 'none';
  if (y === 'manual') { active = new Set(MANUAL); $('demand').value = 136; $('method').value = 'brute'; }
  else { active = new Set(DATA.pvz.map(p => p.n)); $('demand').value = DATA.forecast[y]; if ($('method').value === 'brute') $('method').value = 'sa'; }
  paint();
});
$('run').addEventListener('click', runSolve);
$('cmp').addEventListener('click', runCompare);
$('all').addEventListener('click', () => { active = new Set(DATA.pvz.map(p => p.n)); paint(); });
$('none').addEventListener('click', () => { active = new Set(); paint(); });
boot();
