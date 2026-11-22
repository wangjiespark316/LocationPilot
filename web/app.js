/* LocationPilot 前端交互 */
const $ = (id) => document.getElementById(id);
/* 访问令牌：server 仅向本机打开的页面注入 window.LP_TOKEN；局域网页面没有，
   其控制接口请求会被 server 拒绝（向导验证是纯前端检测，不受影响） */
const LP_HEADERS = { 'Content-Type': 'application/json' };
if (window.LP_TOKEN) LP_HEADERS['X-LP-Token'] = window.LP_TOKEN;
const API = (path, opts) => fetch(path, { headers: LP_HEADERS, ...opts }).then(r => r.json());

function log(msg, type = '') {
  const el = $('log');
  const line = document.createElement('div');
  if (type) line.className = 'log-line ' + type;
  const t = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  line.textContent = `[${t}] ${msg}`;
  el.appendChild(line);
  el.scrollTop = el.scrollHeight;
}
function toast(msg) {
  let t = document.querySelector('.toast');
  if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t); }
  t.textContent = msg; t.classList.add('show');
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), 2200);
}

/* ---------- 地图 ---------- */
// 所有底图均为 WGS-84 坐标系，与 iOS 定位坐标一致，避免高德/腾讯(GCJ-02)的偏移
const map = L.map('map', { zoomControl: true }).setView([30.657, 104.065], 12);
const baseLayers = {
  '街道图': L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
    attribution: 'Esri · HERE · Garmin', maxZoom: 19
  }),
  '卫星图': L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
    attribution: 'Esri · Maxar · Earthstar Geographics', maxZoom: 19
  }),
  'OpenStreetMap': L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
  }),
};
baseLayers['街道图'].addTo(map);
L.control.layers(baseLayers, null, { position: 'topright', collapsed: false }).addTo(map);

let targetMarker = null;
let routeLine = null;
let waypoints = [];
let activeUdid = null;   // 当前操作的设备
let routeMode = 'constant';  // 运动模式：constant/walk/bike/drive
const MODE_LABEL = { constant: '匀速', walk: '🚶步行', bike: '🚴骑行', drive: '🚗驾车' };

function setTarget(lat, lng, pan = true) {
  if (targetMarker) targetMarker.setLatLng([lat, lng]);
  else targetMarker = L.marker([lat, lng]).addTo(map);
  if (pan) map.panTo([lat, lng]);
  $('latInput').value = lat.toFixed(7);
  $('lngInput').value = lng.toFixed(7);
}

map.on('dblclick', (e) => {
  L.DomEvent.stopPropagation(e);
  setTarget(e.latlng.lat, e.latlng.lng);
  if (activeTab === 'route') addWaypoint(e.latlng.lat, e.latlng.lng);
});
map.on('click', (e) => {
  if (activeTab === 'route') addWaypoint(e.latlng.lat, e.latlng.lng);
});

/* ---------- Tab ---------- */
let activeTab = 'point';
document.querySelectorAll('.tab').forEach(t => t.onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelectorAll('.tab-body').forEach(x => x.classList.remove('active'));
  t.classList.add('active');
  activeTab = t.dataset.tab;
  $('tab-' + activeTab).classList.add('active');
  if (activeTab === 'history') loadHistoryList();
});

/* ---------- 设备状态（多设备）---------- */
function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
let lastDevices = [];

async function refreshState() {
  let devs = [];
  try {
    const s = await fetch('/api/state').then(r => r.json());
    devs = s.devices || [];
  } catch (e) { devs = []; }
  lastDevices = devs;

  // activeUdid 校正
  if (devs.length && !devs.some(d => d.udid === activeUdid)) {
    activeUdid = devs[0].udid;
  } else if (!devs.length) {
    activeUdid = null;
  }

  const list = $('deviceList');
  if (!devs.length) {
    list.innerHTML = '<div class="muted" style="padding:6px 2px">未检测到设备：请插数据线点“信任”，或让 iPhone 与 Mac 连同一 WiFi</div>';
  } else {
    list.innerHTML = '';
    devs.forEach(d => {
      const cls = d.tunnel ? 'tunnel' : 'online';
      const tp = d.tunnel
        ? (d.transport === 'wifi' ? '📶WiFi' : '🔌USB')
        : '未连接';
      let tags = '';
      if (d.lock) tags += '<span class="dtag lock">🔒锁定</span>';
      if (d.route) tags += `<span class="dtag route">${d.speed!=null?Math.round(d.speed):''}km/h</span>`;
      const el = document.createElement('div');
      el.className = 'device-item' + (d.udid === activeUdid ? ' active' : '');
      el.innerHTML = `
        <div class="status-dot ${cls}"></div>
        <div class="device-meta">
          <div class="name-row">
            <span class="dname">${esc(d.name || d.udid)}</span>
            <span class="dconn">${tp}</span>
            ${tags}
          </div>
          <div class="muted">iOS ${esc(d.version)} · ${esc(d.product || '')}</div>
        </div>`;
      el.onclick = () => { activeUdid = d.udid; refreshState(); };
      list.appendChild(el);
    });
  }

  // 当前设备隧道提示
  const cur = devs.find(d => d.udid === activeUdid);
  if (cur && !cur.tunnel) {
    $('tunnelWarn').classList.remove('hidden');
    $('tunnelTitle').textContent = `需要为「${cur.name || cur.udid}」建立隧道`;
    $('btnConnect').disabled = false; $('btnConnect').textContent = '建立隧道';
  } else {
    $('tunnelWarn').classList.add('hidden');
  }
}

$('btnRefresh').onclick = refreshState;
$('btnConnect').onclick = async () => {
  if (!activeUdid) { toast('请先选择设备'); return; }
  const btn = $('btnConnect'); btn.disabled = true; btn.textContent = '正在建立…';
  log('正在建立 CoreDevice 隧道（iOS 17+ 首次较慢）…', 'warn');
  try {
    const r = await fetch('/api/connect', {
      method: 'POST', headers: LP_HEADERS,
      body: JSON.stringify({ udid: activeUdid })
    }).then(r => r.json());
    if (r.ok) { log('隧道建立成功', 'ok'); toast('隧道已连接'); }
    else { log('隧道建立失败：' + r.error, 'err'); toast('建立失败：' + r.error); }
  } catch (e) { log('隧道请求失败：' + e, 'err'); }
  btn.disabled = false; btn.textContent = '建立隧道';
  refreshState();
};
setInterval(refreshState, 5000);

/* ---------- 单点 ---------- */
$('btnSet').onclick = async () => {
  const lat = parseFloat($('latInput').value), lng = parseFloat($('lngInput').value);
  if (isNaN(lat) || isNaN(lng)) return toast('请输入有效经纬度或在地图选点');
  if (!activeUdid) return toast('请先连接设备');
  log(`发送定位：${lat}, ${lng}`, 'warn');
  const r = await API('/api/location', { method: 'POST', body: JSON.stringify({ lat, lng, udid: activeUdid }) });
  if (r.ok) { log('定位成功', 'ok'); toast('已设置模拟位置'); }
  else { log('失败：' + r.error, 'err'); toast('失败：' + r.error); }
};
$('btnReset').onclick = async () => {
  if (!activeUdid) return toast('请先连接设备');
  const r = await API('/api/reset', { method: 'POST', body: JSON.stringify({ udid: activeUdid }) });
  if (r.ok) { log('已恢复真实定位', 'ok'); toast('已恢复真实定位'); }
  else log('恢复失败：' + r.error, 'err');
};
$('btnGeo').onclick = async () => {
  const q = $('geoQuery').value.trim();
  if (!q) return;
  $('geoResults').innerHTML = '<div class="muted" style="padding:6px">搜索中…</div>';
  const r = await API('/api/geocode?q=' + encodeURIComponent(q));
  if (!r.results || !r.results.length) { $('geoResults').innerHTML = '<div class="muted" style="padding:6px">无结果</div>'; return; }
  $('geoResults').innerHTML = '';
  r.results.slice(0, 8).forEach(p => {
    const d = document.createElement('div');
    d.className = 'geo-item'; d.textContent = p.label;
    d.onclick = () => { setTarget(p.lat, p.lng); map.setZoomTo ? null : null; map.setZoom(Math.max(map.getZoom(), 14)); };
    $('geoResults').appendChild(d);
  });
};

/* ---------- 路线 ---------- */
function addWaypoint(lat, lng) {
  waypoints.push({ lat, lng });
  redrawRoute();
}
function redrawRoute() {
  const list = $('waypointList');
  list.innerHTML = '';
  waypoints.forEach((p, i) => {
    const d = document.createElement('div');
    d.className = 'wp-item';
    d.innerHTML = `<span class="idx">${i + 1}</span><span class="coord">${p.lat.toFixed(6)}, ${p.lng.toFixed(6)}</span>`;
    list.appendChild(d);
  });
  if (routeLine) routeLine.remove();
  if (waypoints.length > 1) routeLine = L.polyline(waypoints.map(p => [p.lat, p.lng]), { color: '#3b82f6', weight: 3, dashArray: '6 6' }).addTo(map);
  if (waypoints.length) {
    if (!window._wpMark) window._wpMark = L.layerGroup().addTo(map);
    window._wpMark.clearLayers();
    waypoints.forEach((p, i) => L.marker([p.lat, p.lng], {
      icon: L.divIcon({ className: '', html: `<div style="background:#3b82f6;color:#fff;width:22px;height:22px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;border:2px solid #fff">${i + 1}</div>` })
    }).addTo(window._wpMark));
  }
}
$('btnUndoWp').onclick = () => { waypoints.pop(); redrawRoute(); };
$('btnClearWp').onclick = () => { waypoints = []; redrawRoute(); };
$('speed').oninput = (e) => $('speedVal').textContent = e.target.value + ' km/h';

// 运动模式按钮：选择模式并设置推荐速度
document.querySelectorAll('.motion-preset').forEach(b => {
  b.onclick = () => {
    routeMode = b.dataset.mode;
    document.querySelectorAll('.motion-preset').forEach(x => x.classList.remove('primary'));
    b.classList.add('primary');
    $('speed').value = b.dataset.speed;
    $('speedVal').textContent = b.dataset.speed + ' km/h';
  };
});

let loopRoute = false;
$('btnLoopOff').onclick = () => { loopRoute = false; $('btnLoopOff').classList.add('primary'); $('btnLoopOn').classList.remove('primary'); };
$('btnLoopOn').onclick = () => { loopRoute = true; $('btnLoopOn').classList.add('primary'); $('btnLoopOff').classList.remove('primary'); };
$('btnStartRoute').onclick = async () => {
  if (waypoints.length < 2) return toast('请在地图上点击至少 2 个路径点，或导入 GPX');
  if (!activeUdid) return toast('请先连接设备');
  const speed = parseFloat($('speed').value);
  const r = await API('/api/route/start', { method: 'POST',
    body: JSON.stringify({ points: waypoints, speed, loop: loopRoute, mode: routeMode, udid: activeUdid }) });
  if (r.ok) {
    log(`开始路线模拟（${MODE_LABEL[routeMode]} · ${speed} km/h）`, 'ok');
    $('btnStartRoute').classList.add('hidden'); $('btnStopRoute').classList.remove('hidden');
  }
  else toast('失败：' + r.error);
};
$('btnStopRoute').onclick = async () => {
  await API('/api/route/stop', { method: 'POST', body: JSON.stringify({ udid: activeUdid }) });
  $('btnStartRoute').classList.remove('hidden'); $('btnStopRoute').classList.add('hidden');
  log('路线模拟已停止', 'warn');
};

/* ---------- GPX 导入 / 导出 ---------- */
function parseGpx(text) {
  const doc = new DOMParser().parseFromString(text, 'text/xml');
  if (doc.querySelector('parsererror')) return [];
  let nodes = doc.querySelectorAll('trkpt');
  if (!nodes.length) nodes = doc.querySelectorAll('rtept');
  if (!nodes.length) nodes = doc.querySelectorAll('wpt');
  const pts = [];
  nodes.forEach(n => {
    const lat = parseFloat(n.getAttribute('lat'));
    const lng = parseFloat(n.getAttribute('lon'));
    if (!isNaN(lat) && !isNaN(lng)) pts.push({ lat, lng });
  });
  return pts;
}
function buildGpx(points, name) {
  let s = `<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="LocationPilot" xmlns="http://www.topografix.com/GPX/1/1">\n`;
  s += `  <trk>\n    <name>${esc(name)}</name>\n    <trkseg>\n`;
  points.forEach(p => { s += `      <trkpt lat="${p.lat.toFixed(7)}" lon="${p.lng.toFixed(7)}"></trkpt>\n`; });
  s += `    </trkseg>\n  </trk>\n</gpx>\n`;
  return s;
}
function downloadText(filename, text, mime) {
  const blob = new Blob([text], { type: mime || 'application/gpx+xml' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
function stamp() {
  const d = new Date(), p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
}
$('btnGpxImport').onclick = () => $('gpxFile').click();
$('gpxFile').onchange = (e) => {
  const f = e.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    const pts = parseGpx(reader.result);
    if (pts.length < 2) { toast('GPX 未解析到有效轨迹点'); return; }
    waypoints = pts;
    redrawRoute();
    map.fitBounds(L.latLngBounds(pts.map(p => [p.lat, p.lng])).pad(0.1));
    log(`已导入 GPX：${pts.length} 个点`, 'ok');
    toast(`已导入 ${pts.length} 个点`);
  };
  reader.readAsText(f);
  e.target.value = '';
};
$('btnGpxExport').onclick = () => {
  if (waypoints.length < 2) return toast('当前没有可导出的路径');
  const name = 'LocationPilot-' + stamp();
  downloadText(name + '.gpx', buildGpx(waypoints, name));
  toast('已导出 GPX');
};

/* ---------- 摇杆 ---------- */
$('jsSpeed').oninput = (e) => $('jsSpeedVal').textContent = e.target.value + ' km/h';
let jsState = { active: false, dir: null, lat: null, lng: null, speed: 15 };
let jsTimer = null;
const DIRS = { up: [0, 1], down: [0, -1], left: [-1, 0], right: [1, 0] };
document.querySelectorAll('.dpad-btn[data-dir]').forEach(btn => {
  const dir = btn.dataset.dir;
  const start = (e) => {
    e.preventDefault();
    if (!targetMarker) {
      // 没有目标点时，用一个默认坐标（北京）；建议先点地图
      return toast('请先在地图上双击设定起点');
    }
    jsState.active = true; jsState.dir = dir;
    jsState.lat = parseFloat($('latInput').value); jsState.lng = parseFloat($('lngInput').value);
    btn.classList.add('pressed');
    if (!jsTimer) jsTimer = setInterval(jsTick, 800);
    jsTick();
  };
  const end = (e) => { e.preventDefault(); btn.classList.remove('pressed'); jsState.active = false; jsState.dir = null; };
  btn.addEventListener('mousedown', start); btn.addEventListener('touchstart', start);
  btn.addEventListener('mouseup', end); btn.addEventListener('mouseleave', end); btn.addEventListener('touchend', end);
});
async function jsTick() {
  if (!jsState.active || !jsState.dir) return;
  // 每 0.8 秒移动一次，距离 = 速度(km/h) 换算
  const dt = 0.8 / 3600;
  const dist = jsState.speed * dt; // km
  const [dx, dy] = DIRS[jsState.dir];
  // 1 度纬度 ≈ 111.32km；经度随纬度
  const dLat = (dist * dy) / 111.32;
  const dLng = (dist * dx) / (111.32 * Math.cos(jsState.lat * Math.PI / 180));
  jsState.lat += dLat; jsState.lng += dLng;
  setTarget(jsState.lat, jsState.lng, false);
  const r = await API('/api/location', { method: 'POST', body: JSON.stringify({ lat: jsState.lat, lng: jsState.lng, udid: activeUdid, record: false }) });
  if (!r.ok) { log('摇杆发送失败：' + r.error, 'err'); clearInterval(jsTimer); jsTimer = null; }
}
$('jsSpeed').onchange = (e) => jsState.speed = parseFloat(e.target.value);
$('btnJsReset').onclick = $('btnReset').onclick;

/* ---------- ⌚ 外区功能开通向导 ---------- */
let wzTarget = null; // {lat, lng, cc, name}
const CC_NAME = { HK: '香港', US: '美国', SG: '新加坡' };

function wzDistanceKm(lat1, lng1, lat2, lng2) {
  const R = 6371, rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad, dLng = (lng2 - lng1) * rad;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

document.querySelectorAll('.wz-preset').forEach(b => {
  b.onclick = () => {
    wzTarget = { lat: parseFloat(b.dataset.lat), lng: parseFloat(b.dataset.lng),
                 cc: b.dataset.cc, name: b.dataset.name };
    setTarget(wzTarget.lat, wzTarget.lng);
    document.querySelectorAll('.wz-preset').forEach(x => x.classList.remove('primary'));
    b.classList.add('primary');
    toast('已选择目标地区：' + wzTarget.name);
  };
});

$('wzLock').onclick = async () => {
  if (!wzTarget) {
    const lat = parseFloat($('latInput').value), lng = parseFloat($('lngInput').value);
    if (isNaN(lat)) return toast('请先点选一个目标地区');
    wzTarget = { lat, lng, cc: '', name: '自定义' };
  }
  if (!activeUdid) return toast('请先连接设备');
  const btn = $('wzLock'); btn.disabled = true; btn.textContent = '锁定中…';
  log(`进入锁定模式：${wzTarget.name}（每 2 秒强制重注入）`, 'warn');
  const r = await API('/api/lock', { method: 'POST',
    body: JSON.stringify({ lat: wzTarget.lat, lng: wzTarget.lng, udid: activeUdid }) });
  btn.disabled = false; btn.textContent = '🔒 锁定位置（每 2 秒强制重注入）';
  if (r.ok) { log('锁定成功，可在手机上执行开关定位服务等操作', 'ok'); toast('已锁定'); }
  else { log('锁定失败：' + r.error, 'err'); toast('失败：' + r.error); }
};

$('wzUnlock').onclick = async () => {
  if (!activeUdid) return toast('请先连接设备');
  const r = await API('/api/unlock', { method: 'POST', body: JSON.stringify({ udid: activeUdid }) });
  if (r.ok) { log('已退出锁定并恢复真实定位', 'ok'); toast('已恢复真实定位'); }
  else toast('失败：' + r.error);
};

$('wzCountdown').onclick = () => {
  let n = 10;
  $('wzCd').textContent = '保持关闭… ' + n + ' 秒';
  const t = setInterval(() => {
    n--;
    if (n <= 0) { clearInterval(t); $('wzCd').textContent = '✅ 现在重新打开定位服务'; }
    else $('wzCd').textContent = '保持关闭… ' + n + ' 秒';
  }, 1000);
};

// 局域网/HTTPS 引导：Safari 只在安全上下文（HTTPS 或 localhost）才允许读系统定位
const onMac = location.hostname === '127.0.0.1' || location.hostname === 'localhost';
(async () => {
  let info = null;
  try { info = await fetch('/api/lan').then(r => r.json()); } catch (e) {}
  const ip = info && info.lan_ip ? info.lan_ip : null;
  const hp = info ? info.http_port : location.port;
  const sp = info ? info.https_port : (Number(location.port) + 2);
  const caUrl = ip ? `http://${ip}:${hp}/ca.pem` : null;
  const httpsUrl = ip ? `https://${ip}:${sp}` : null;
  const hint = $('wzLanHint');

  if (window.isSecureContext) {
    // 已在 HTTPS（或 Mac localhost）：定位 API 可用
    hint.innerHTML = onMac
      ? `✅ Mac 端可操作；<b>系统定位验证请用 iPhone Safari 打开</b>：<a href="${httpsUrl}" target="_blank">${httpsUrl}</a><br>` +
        `（此页显示的是 Mac 位置，以手机端为准）`
      : `✅ 当前为安全连接（HTTPS），直接点上方「验证位置」，Safari 弹窗时选「<b>允许</b>」即可读到系统定位。`;
  } else if (ip) {
    // HTTP 局域网页面：需先信任 CA，再用 HTTPS
    hint.innerHTML =
      `🔐 iPhone 验证系统定位需要 HTTPS，一次性配置两步：<br>` +
      `① iPhone Safari 打开 <a href="${caUrl}">${caUrl}</a> 下载证书 → 弹「已下载描述文件」后去 ` +
      `「设置→通用→VPN与设备管理」安装，再到「设置→通用→关于本机→证书信任设置」打开对 LocationPilot 的信任；<br>` +
      `② 然后用 <b>https</b> 打开 <a href="${httpsUrl}">${httpsUrl}</a>（Safari 提示证书时选「显示详细信息→访问此网站」）。`;
  } else {
    hint.textContent = '在 Mac 上可用此页面操作；第 3 步验证需在 iPhone 上用 HTTPS 打开本机地址。';
  }
})();

$('wzVerify').onclick = async () => {
  const box = $('wzResult');
  box.className = 'wz-result muted';
  box.textContent = '检测中（定位权限请点“允许”）…';

  // 1) 系统定位：iPhone Safari 返回的是 CoreLocation，模拟成功后应为外区坐标
  const sys = await new Promise(res => {
    if (!navigator.geolocation) return res({ error: '浏览器不支持定位' });
    navigator.geolocation.getCurrentPosition(
      p => res({ lat: p.coords.latitude, lng: p.coords.longitude }),
      e => res({ error: e.message || '定位被拒绝' }),
      { timeout: 12000, enableHighAccuracy: true });
  });

  // 2) IP 出口：直接从手机浏览器请求，反映手机代理出口
  let ip = null;
  try {
    ip = await fetch('https://ipwho.is/').then(r => r.json());
  } catch (e) {
    ip = { success: false, error: String(e) };
  }

  let html = '';
  if (sys.error) {
    html += `<div class="wz-bad">📡 系统定位：网页无权获取（${sys.error}）</div>`;
    // iOS Safari 对非 HTTPS 的局域网页面（http://192.168.x.x）直接禁用定位 API，属浏览器限制
    if (/permission|denied|secure|拒绝/i.test(sys.error)) {
      html += `<div class="wz-ok">👉 这是 Safari 对 HTTP 局域网页面的限制，<b>不代表定位失败</b>。<br>请改用 iPhone 自带「天气」App：显示目标城市天气即为定位成功；或打开「地图」点定位箭头确认。</div>`;
    }
  } else {
    const d = wzTarget ? wzDistanceKm(sys.lat, sys.lng, wzTarget.lat, wzTarget.lng) : null;
    const ok = d !== null && d < 50;
    html += `<div class="${ok ? 'wz-ok' : 'wz-bad'}">📡 系统定位：${sys.lat.toFixed(4)}, ${sys.lng.toFixed(4)} ` +
      (d === null ? '' : (ok ? `✅ 距目标 ${d.toFixed(1)} km` : `❌ 距目标 ${d.toFixed(1)} km，仍是原位置`)) +
      `</div>`;
  }
  if (ip && ip.success) {
    const ok = wzTarget && wzTarget.cc ? ip.country_code === wzTarget.cc : null;
    html += `<div class="${ok === null ? '' : (ok ? 'wz-ok' : 'wz-bad')}">🌐 IP 出口：${ip.country || ''}（${ip.country_code}）· ${ip.city || ''}` +
      (ok === null ? '' : (ok ? ' ✅ 与目标地区一致' : ` ❌ 应为 ${CC_NAME[wzTarget.cc] || wzTarget.cc}（检查全局代理）`)) +
      `</div>`;
  } else {
    html += `<div class="wz-bad">🌐 IP 出口：检测失败（${(ip && ip.error) || '代理或网络异常'}）</div>`;
  }
  html += `<div class="muted" style="margin-top:4px">提示：Mac 上验证显示的是 Mac 的位置，以手机端结果为准。</div>`;
  box.className = 'wz-result';
  box.innerHTML = html;
};

/* ---------- 历史轨迹 ---------- */
async function loadHistoryList() {
  const box = $('historyList');
  if (!box) return;
  let rows = [];
  try { rows = (await fetch('/api/history').then(r => r.json())).rows || []; } catch (e) {}
  if (!rows.length) { box.innerHTML = '<div class="muted" style="padding:6px 2px">暂无历史记录</div>'; return; }
  box.innerHTML = '';
  rows.forEach(r => {
    const when = new Date(r.ts * 1000).toLocaleString('zh-CN', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
    const icon = r.type === 'route' ? '🛣️' : '📍';
    const meta = r.type === 'route'
      ? `${MODE_LABEL[r.mode] || r.mode} · ${r.speed}km/h · ${r.points.length}点${r.loop ? ' · 循环' : ''}`
      : `${r.points[0].lat.toFixed(5)}, ${r.points[0].lng.toFixed(5)}`;
    const el = document.createElement('div');
    el.className = 'history-item';
    el.innerHTML = `
      <div class="hi-main">
        <div class="hi-title">${icon} ${esc(r.device || r.udid)} <span class="muted">${when}</span></div>
        <div class="muted">${meta}</div>
      </div>
      <div class="hi-actions">
        <button class="btn ghost small" data-act="replay">回放</button>
        <button class="btn ghost small" data-act="gpx">GPX</button>
        <button class="btn ghost small" data-act="del">删除</button>
      </div>`;
    el.querySelectorAll('button').forEach(b => {
      b.onclick = async () => {
        const act = b.dataset.act;
        if (act === 'replay') {
          if (r.udid) activeUdid = r.udid;
          const res = await fetch('/api/history/replay', {
            method: 'POST', headers: LP_HEADERS,
            body: JSON.stringify({ id: r.id })
          }).then(x => x.json());
          if (res.ok) {
            toast('已开始回放');
            if (r.type === 'route') {
              waypoints = r.points.map(p => ({ lat: p.lat, lng: p.lng }));
              redrawRoute();
              // 切到路线 tab
              document.querySelector('.tab[data-tab="route"]').click();
            }
            log(`回放历史：${r.device} ${meta}`, 'ok');
          } else toast('回放失败：' + res.error);
        } else if (act === 'gpx') {
          const name = `LocationPilot-${r.id}`;
          downloadText(name + '.gpx', buildGpx(r.points, name));
        } else if (act === 'del') {
          await fetch('/api/history/delete', {
            method: 'POST', headers: LP_HEADERS,
            body: JSON.stringify({ id: r.id })
          });
          loadHistoryList();
        }
      };
    });
    box.appendChild(el);
  });
}
$('btnHistoryRefresh').onclick = loadHistoryList;
$('btnHistoryClear').onclick = async () => {
  if (!confirm('确定清空全部历史记录？此操作不可恢复。')) return;
  await fetch('/api/history/clear', { method: 'POST', headers: LP_HEADERS });
  loadHistoryList();
  toast('已清空历史');
};

/* ---------- 收藏 ---------- */
let favs = JSON.parse(localStorage.getItem('lp_favs') || '[]');
function saveFavs() { localStorage.setItem('lp_favs', JSON.stringify(favs)); }
function renderFavs() {
  const box = $('favList'); box.innerHTML = '';
  favs.forEach((f, i) => {
    const d = document.createElement('div');
    d.className = 'fav-item';
    d.innerHTML = `<div class="nm">${f.name}<div class="cc">${f.lat.toFixed(6)}, ${f.lng.toFixed(6)}</div></div>`;
    const go = document.createElement('button'); go.className = 'btn ghost small'; go.textContent = '前往';
    go.onclick = () => { setTarget(f.lat, f.lng); };
    const del = document.createElement('button'); del.className = 'btn danger small'; del.textContent = '删';
    del.onclick = () => { favs.splice(i, 1); saveFavs(); renderFavs(); };
    d.appendChild(go); d.appendChild(del); box.appendChild(d);
  });
}
$('btnAddFav').onclick = () => {
  const lat = parseFloat($('latInput').value), lng = parseFloat($('lngInput').value);
  if (isNaN(lat)) return toast('先在地图选一个位置');
  const name = $('favName').value.trim() || ('地点 ' + (favs.length + 1));
  favs.push({ name, lat, lng }); saveFavs(); renderFavs(); $('favName').value = '';
  toast('已收藏');
};
renderFavs();

/* 初始化 */
log('LocationPilot 已就绪', 'ok');
refreshState();
