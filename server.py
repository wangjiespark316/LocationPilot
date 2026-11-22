#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LocationPilot Web 后端（仅标准库，系统 python3 即可运行）
- 提供地图 Web UI
- 用 go-ios 检测设备（走 usbmux，无需隧道）
- 管理 device driver（driver.py，在 .venv 中运行，持有 native 隧道 + DVT 长连接）
- 把定位/路线命令代理给 driver
"""
import atexit
import json
import os
import secrets
import signal
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "web")
GOIOS = os.path.join(BASE, "bin", "ios")
VENV_PY = os.path.join(BASE, ".venv", "bin", "python")
DRIVER = os.path.join(BASE, "driver.py")
DISCOVER = os.path.join(BASE, "discover.py")
DRIVER_URL = "http://127.0.0.1:58766"
DRIVER_LOG = os.path.join(BASE, "driver.log")
CERTS_DIR = os.path.join(BASE, "certs")
CA_PEM = os.path.join(CERTS_DIR, "LocationPilot-CA.pem")
CA_KEY = os.path.join(CERTS_DIR, "LocationPilot-CA.key")
SRV_PEM = os.path.join(CERTS_DIR, "server.pem")
SRV_KEY = os.path.join(CERTS_DIR, "server.key")
HTTP_PORT = int(os.environ.get("LP_PORT", "58765"))
HTTPS_PORT = int(os.environ.get("LP_HTTPS_PORT", "58767"))
HISTORY_DIR = os.path.join(BASE, "history")
HISTORY_FILE = os.path.join(HISTORY_DIR, "history.json")
HISTORY_MAX = 60

# --- 访问控制 ---
# 控制接口只对 Mac 本机打开的页面开放：启动时生成随机令牌并注入本机页面，
# 局域网其他设备只能打开验证页、下载 CA、查 /api/lan，调不动任何控制接口。
ACCESS_TOKEN = secrets.token_urlsafe(24)
# server 调用 driver 时下发的令牌（启动 driver 时经环境变量传递）
DRIVER_TOKEN = secrets.token_urlsafe(24)
# 与 driver.py 的 DRIVER_VERSION 对应；不一致说明 58766 上跑的是旧版本 driver，需替换
EXPECTED_DRIVER_VERSION = "2"

_history_lock = threading.Lock()

_driver_proc = None


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except FileNotFoundError as ex:
        return 127, "", str(ex)


def last_json(text):
    last = None
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                last = json.loads(line)
            except Exception:
                pass
    return last


def http_json(url, payload=None, timeout=30, headers=None):
    """向 driver 发 GET/POST JSON。"""
    if payload is None:
        req = urllib.request.Request(url, headers=headers or {})
    else:
        h = {"Content-Type": "application/json"}
        if headers:
            h.update(headers)
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(),
            headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def validate_latlng(d):
    """校验经纬度存在且在合法范围内，返回错误文案或 None。"""
    if not isinstance(d, dict):
        return "请求格式不正确"
    try:
        lat, lng = float(d.get("lat")), float(d.get("lng"))
    except Exception:
        return "经纬度缺失或不是数字"
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return "经纬度超出范围（纬度 ±90、经度 ±180）"
    return None


# ---------------------------------------------------------------------------
# 设备检测（native browse 优先，覆盖 USB + WiFi；go-ios 仅作 USB 备用）
# ---------------------------------------------------------------------------
def discover_native():
    """通过 Apple remoted 发现设备，USB 与 WiFi 都能找到。返回完整设备 dict。"""
    if not os.path.exists(VENV_PY):
        return []
    rc, out, err = run([VENV_PY, DISCOVER, "6"], timeout=18)
    for line in reversed((out or "").splitlines()):
        line = line.strip()
        if line.startswith("["):
            try:
                data = json.loads(line)
                if isinstance(data, list):
                    return data
            except Exception:
                pass
    return []


def discover_goios():
    """go-ios 备用（仅 USB）。"""
    rc, out, err = run([GOIOS, "list"], timeout=15)
    data = last_json(out)
    result = []
    for udid in (data.get("deviceList", []) if data else []):
        info = device_info(udid)
        result.append({"udid": udid, "name": info.get("DeviceName"),
                       "version": info.get("ProductVersion"),
                       "product": info.get("ProductType"), "transport": "usb"})
    return result


_device_cache = {"data": [], "ts": 0.0, "seen": 0.0}
_detect_lock = threading.Lock()
DEVICE_CACHE_TTL = 8.0   # native browse 较慢（约 6s），轮询走缓存避免并发堆积
MISS_GRACE_SEC = 20.0    # 检测不到时保留旧结果的宽限期，避免 WiFi 抖动瞬间清空 UI


def detect_devices(force=False):
    """统一设备发现：native（USB+WiFi）优先，go-ios（USB）兜底。结果短缓存 + 单飞锁。"""
    now = time.time()
    if not force and (now - _device_cache["ts"]) < DEVICE_CACHE_TTL:
        return _device_cache["data"]
    with _detect_lock:  # 同一时刻只允许一次 browse，避免轮询堆积 spawn 多个子进程
        now = time.time()
        if not force and (now - _device_cache["ts"]) < DEVICE_CACHE_TTL:
            return _device_cache["data"]
        devs = discover_native()
        if not devs:
            devs = discover_goios()
        _device_cache["ts"] = time.time()
        if devs:
            _device_cache["data"] = devs
            _device_cache["seen"] = _device_cache["ts"]
        elif _device_cache["data"] and (_device_cache["ts"] - _device_cache["seen"]) < MISS_GRACE_SEC:
            pass  # 宽限期内保留旧设备（WiFi 瞬断）
        else:
            _device_cache["data"] = []
        return _device_cache["data"]


def list_devices():
    return [d["udid"] for d in detect_devices()]


def device_info(udid):
    rc, out, err = run([GOIOS, "info", "--udid", udid], timeout=20)
    return last_json(out) or {}


# ---------------------------------------------------------------------------
# Driver 管理（多设备共享一个 driver 进程，按 udid 建会话）
# ---------------------------------------------------------------------------
def driver_health_all():
    """返回 {udid: health}；driver 进程不在时返回 None。"""
    try:
        return http_json(DRIVER_URL + "/health", timeout=6)
    except Exception:
        return None


def driver_health(udid=None):
    allh = driver_health_all()
    if allh is None:
        return None
    if udid:
        return allh.get(udid, {})
    return allh


def _driver_version():
    """查询在跑的 driver 版本：无响应返回 None；旧版 driver（无 /version 接口）返回 ""。"""
    try:
        r = http_json(DRIVER_URL + "/version", timeout=4)
        return str(r.get("driver_version", ""))
    except urllib.error.HTTPError:
        return ""  # 端口上有进程在应答，但不是当前版本
    except Exception:
        return None


def _kill_stale_driver():
    """杀掉占用 driver 端口的旧版本进程。
    必须只匹配 LISTEN 的进程：lsof -i 默认连「远程端口是 58766」的连接也算，
    会把正连着旧 driver 的 server 自己误杀（实测踩过）。"""
    rc, out, err = run(["lsof", "-tiTCP:58766", "-sTCP:LISTEN"])
    for pid in (out or "").split():
        try:
            pid = int(pid)
            if pid != os.getpid():
                os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    for _ in range(10):
        if _driver_version() is None:
            return
        time.sleep(0.5)


def _cleanup_driver():
    if _driver_proc is not None and _driver_proc.poll() is None:
        _driver_proc.terminate()


atexit.register(_cleanup_driver)


def ensure_driver():
    """确保 driver 进程在运行且为当前版本：
    - 旧版本进程（改了 driver.py 后没重启的那种）会被替换，避免新代码不生效；
    - 本 server 拉起的 driver 在 server 退出时一并结束。"""
    global _driver_proc
    ver = _driver_version()
    if ver is not None:
        if ver == EXPECTED_DRIVER_VERSION:
            return True
        _kill_stale_driver()
    if not os.path.exists(VENV_PY):
        raise RuntimeError("缺少运行环境 .venv（pymobiledevice3 未安装）")
    logf = open(DRIVER_LOG, "a")
    logf.write(f"\n===== driver 启动 {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    logf.flush()
    env = dict(os.environ)
    env["LP_DRIVER_TOKEN"] = DRIVER_TOKEN
    _driver_proc = subprocess.Popen(
        [VENV_PY, DRIVER], stdout=logf, stderr=subprocess.STDOUT,
        cwd=BASE, start_new_session=True, env=env)
    for _ in range(40):
        time.sleep(1)
        if _driver_version() == EXPECTED_DRIVER_VERSION:
            return True
    return _driver_version() == EXPECTED_DRIVER_VERSION


def driver_call(path, payload=None, timeout=30):
    """调用 driver 接口（带令牌）；driver 不在/崩溃时自动拉起并重试一次。"""
    hdr = {"X-LP-Token": DRIVER_TOKEN}
    try:
        return http_json(DRIVER_URL + path, payload, timeout=timeout, headers=hdr)
    except Exception:
        if not ensure_driver():
            raise
        return http_json(DRIVER_URL + path, payload, timeout=timeout, headers=hdr)


def connect_device(udid):
    """为指定设备建立隧道会话（driver 进程多设备共享）。"""
    if not ensure_driver():
        raise RuntimeError("driver 启动失败，请查看 driver.log")
    try:
        driver_call("/connect", {"udid": udid}, timeout=60)
    except Exception:
        pass
    # 等待该设备隧道连接
    for _ in range(45):
        h = driver_health(udid)
        if h and h.get("connected"):
            return h
        time.sleep(1)
    return driver_health(udid) or {}


# ---------------------------------------------------------------------------
# 历史轨迹
# ---------------------------------------------------------------------------
def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_history(rows):
    os.makedirs(HISTORY_DIR, exist_ok=True)
    tmp = HISTORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    os.replace(tmp, HISTORY_FILE)


def add_history(entry):
    with _history_lock:
        rows = load_history()
        pts = entry.get("points", [])
        # 路线点过多时降采样，控制 history 文件体积
        if len(pts) > 300:
            idxs = sorted(set(round(i * (len(pts) - 1) / 299) for i in range(300)))
            entry["points"] = [pts[i] for i in idxs]
        rows.insert(0, entry)
        save_history(rows[:HISTORY_MAX])


def device_name(udid):
    for d in detect_devices():
        if d.get("udid") == udid:
            return d.get("name") or udid
    return udid


# ---------------------------------------------------------------------------
# 地理编码
# ---------------------------------------------------------------------------
def geocode(q):
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": q, "format": "json", "limit": 8, "accept-language": "zh-CN"})
    req = urllib.request.Request(url, headers={"User-Agent": "LocationPilot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode())
        return [{"label": d.get("display_name"), "lat": float(d["lat"]), "lng": float(d["lon"])}
                for d in data]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _authorized(self):
        """控制与状态接口只对本机开放；局域网请求需带页面注入的令牌（只有本机页面有）。"""
        if self._is_local():
            return True
        tok = self.headers.get("X-LP-Token")
        return bool(tok) and tok == ACCESS_TOKEN

    def serve_index(self):
        """本机打开时把访问令牌注入页面供前端调控制接口；局域网打开不注入。"""
        try:
            with open(os.path.join(WEB, "index.html"), "r", encoding="utf-8") as f:
                html = f.read()
        except FileNotFoundError:
            self.send_error(404)
            return
        if self._is_local():
            tag = f'<script>window.LP_TOKEN = "{ACCESS_TOKEN}";</script>'
            if '<script src="app.js"></script>' in html:
                html = html.replace('<script src="app.js"></script>',
                                    tag + '<script src="app.js"></script>')
            else:
                html = html.replace("</body>", tag + "</body>")
        body = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_ca(self):
        """提供本地 CA 根证书下载（iPhone Safari 访问会提示安装描述文件）。"""
        try:
            with open(CA_PEM, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/x-x509-ca-cert; charset=utf-8")
        self.send_header("Content-Disposition",
                         'attachment; filename="LocationPilot-CA.crt"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p = u.path
        # 状态/历史/搜索接口仅限本机（局域网访客只可打开页面、下载 CA、查 /api/lan）
        if p in ("/api/state", "/api/history", "/api/geocode") and not self._authorized():
            self.send_json({"ok": False, "error": "未授权：该接口仅限本机访问"}, 403)
            return
        if p == "/api/state":
            devs = detect_devices()
            health = driver_health_all() or {}
            out = []
            for d in devs:
                udid = d.get("udid")
                h = health.get(udid, {})
                ht = h.get("transport")
                transport = ht if ht in ("usb", "wifi") else d.get("transport")
                out.append({
                    "udid": udid, "name": d.get("name"),
                    "version": d.get("version"), "product": d.get("product"),
                    "transport": transport, "tunnel": bool(h.get("connected")),
                    "lock": bool(h.get("lock")), "route": bool(h.get("route")),
                    "speed": h.get("speed"), "error": h.get("error")})
            self.send_json({"devices": out})
        elif p == "/api/history":
            self.send_json({"rows": load_history()})
        elif p == "/api/lan":
            self.send_json({"lan_ip": lan_ip(), "http_port": HTTP_PORT,
                            "https_port": HTTPS_PORT,
                            "secure": bool(getattr(self.server, "is_https", False))})
        elif p == "/ca.pem":
            self.serve_ca()
        elif p == "/api/geocode":
            q = urllib.parse.parse_qs(u.query).get("q", [""])[0]
            self.send_json({"results": geocode(q)})
        elif p in ("/", "/index.html"):
            self.serve_index()
        elif p == "/app.js":
            self.serve_file(os.path.join(WEB, "app.js"), "application/javascript; charset=utf-8")
        elif p == "/style.css":
            self.serve_file(os.path.join(WEB, "style.css"), "text/css; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if not self._authorized():
            self.send_json({"ok": False, "error": "未授权：控制接口仅限本机访问"}, 403)
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        payload = {}
        if length:
            try:
                payload = json.loads(self.rfile.read(length).decode() or "{}")
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
        try:
            if p == "/api/connect":
                devs = detect_devices(force=True)
                udid = payload.get("udid")
                if not udid:
                    if not devs:
                        self.send_json({"ok": False, "error":
                            "未检测到设备：请用数据线连接并在 iPhone 上点“信任”；"
                            "或确保 iPhone 与 Mac 在同一 WiFi（首次需插线配对一次）"})
                        return
                    udid = devs[0]["udid"]
                h = connect_device(udid)
                if h.get("connected"):
                    self.send_json({"ok": True, "transport": h.get("transport"), "udid": udid})
                else:
                    err = h.get("error") or "隧道建立超时，请解锁 iPhone 并保持屏幕常亮后重试"
                    self.send_json({"ok": False, "error": err, "udid": udid})
            elif p == "/api/location":
                err = validate_latlng(payload)
                if err:
                    self.send_json({"ok": False, "error": err}, 400)
                    return
                r = driver_call("/set", payload, timeout=30)
                # 摇杆等高频调用传 record=false，不记历史（旧实现每 0.8 秒一条会刷满 60 条上限）
                if r.get("ok") and payload.get("record", True):
                    add_history({"id": f"h{int(time.time()*1000)}",
                                 "ts": time.time(), "type": "point",
                                 "udid": payload.get("udid"),
                                 "device": device_name(payload.get("udid")),
                                 "points": [{"lat": float(payload["lat"]),
                                             "lng": float(payload["lng"])}]})
                self.send_json(r)
            elif p == "/api/lock":
                err = validate_latlng(payload)
                if err:
                    self.send_json({"ok": False, "error": err}, 400)
                    return
                r = driver_call("/lock", payload, timeout=30)
                self.send_json(r)
            elif p == "/api/reset" or p == "/api/unlock":
                r = driver_call("/unlock", payload, timeout=30)
                self.send_json(r)
            elif p == "/api/route/start":
                pts_err = None
                for x in payload.get("points", []):
                    pts_err = validate_latlng(x)
                    if pts_err:
                        break
                if pts_err:
                    self.send_json({"ok": False, "error": pts_err}, 400)
                    return
                r = driver_call("/route/start", payload, timeout=30)
                if r.get("ok"):
                    add_history({"id": f"h{int(time.time()*1000)}",
                                 "ts": time.time(), "type": "route",
                                 "udid": payload.get("udid"),
                                 "device": device_name(payload.get("udid")),
                                 "mode": payload.get("mode", "constant"),
                                 "speed": payload.get("speed"),
                                 "loop": payload.get("loop", False),
                                 "points": [{"lat": float(x["lat"]),
                                             "lng": float(x["lng"])}
                                            for x in payload.get("points", [])]})
                self.send_json(r)
            elif p == "/api/route/stop":
                r = driver_call("/route/stop", payload, timeout=10)
                self.send_json(r)
            elif p == "/api/history/replay":
                row = next((x for x in load_history() if x.get("id") == payload.get("id")), None)
                if not row:
                    self.send_json({"ok": False, "error": "记录不存在"})
                    return
                udid = row.get("udid")
                if udid and not (driver_health(udid) or {}).get("connected"):
                    connect_device(udid)
                if row["type"] == "route":
                    r = driver_call("/route/start", {
                        "udid": udid, "points": row["points"],
                        "speed": row.get("speed", 10), "loop": row.get("loop", False),
                        "mode": row.get("mode", "constant")}, timeout=30)
                else:
                    p0 = row["points"][0]
                    r = driver_call("/set",
                                    {"udid": udid, "lat": p0["lat"], "lng": p0["lng"]},
                                    timeout=30)
                self.send_json(r)
            elif p == "/api/history/delete":
                with _history_lock:
                    save_history([x for x in load_history() if x.get("id") != payload.get("id")])
                self.send_json({"ok": True})
            elif p == "/api/history/clear":
                with _history_lock:
                    save_history([])
                self.send_json({"ok": True})
            else:
                self.send_error(404)
        except Exception as e:
            self.send_json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)


def lan_ip():
    """获取本机局域网 IP（供 iPhone Safari 访问开通向导）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return None


def lan_ips():
    """枚举本机所有局域网 IPv4（证书 SAN 用，覆盖多网卡/换 IP）。"""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip:
                ips.add(ip)
    except Exception:
        pass
    ip = lan_ip()
    if ip:
        ips.add(ip)
    return sorted(ips)


def ensure_certs():
    """生成（缺失时）本地 CA，并用 CA 每次启动按当前 IP 签发服务器证书。
    iPhone 只需在设置里安装并信任一次 CA，换 IP 后服务器证书自动重签。"""
    import datetime
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    os.makedirs(CERTS_DIR, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)

    def write_key(path, key):
        with open(path, "wb") as f:
            f.write(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption()))
        os.chmod(path, 0o600)  # 私钥仅当前用户可读

    # 1) 根 CA（固定，只生成一次）
    if not (os.path.exists(CA_PEM) and os.path.exists(CA_KEY)):
        ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LocationPilot Local CA")])
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(ca_name).issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
        write_key(CA_KEY, ca_key)
        with open(CA_PEM, "wb") as f:
            f.write(ca_cert.public_bytes(serialization.Encoding.PEM))

    ca_cert = x509.load_pem_x509_certificate(open(CA_PEM, "rb").read())
    ca_key = serialization.load_pem_private_key(open(CA_KEY, "rb").read(), password=None)

    # 2) 服务器证书（每次启动按当前 IP / 主机名重签）
    srv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    srv_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LocationPilot")])
    dns = ["localhost"]
    for h in (socket.gethostname(), socket.gethostname().split(".")[0]):
        if h and h not in dns:
            dns.append(h)
    local = socket.gethostname()
    if local.endswith(".local"):
        dns.append(local)
    else:
        dns.append(local + ".local")
    ips = sorted(set(lan_ips() + ["127.0.0.1"]))
    san = x509.SubjectAlternativeName(
        [x509.DNSName(d) for d in dict.fromkeys(dns)] +
        [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips])
    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(srv_name).issuer_name(ca_cert.subject)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(san, critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(srv_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256()))
    write_key(SRV_KEY, srv_key)
    with open(SRV_PEM, "wb") as f:
        f.write(srv_cert.public_bytes(serialization.Encoding.PEM))
    return ips


def run_https():
    """在后台线程启动 HTTPS 服务（iPhone 验证定位需要安全上下文）。"""
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", HTTPS_PORT), Handler)
        srv.is_https = True
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(SRV_PEM, SRV_KEY)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        srv.serve_forever()
    except Exception as e:
        print(f"[警告] HTTPS 服务启动失败（不影响 HTTP）：{e}")


def main():
    # SIGTERM/SIGHUP（关终端窗口、kill）时也清理本 server 拉起的 driver；
    # atexit 只覆盖正常退出与 Ctrl+C
    def _term(signum, frame):
        _cleanup_driver()
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, _term)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, _term)

    # 生成/续期本地 CA 与服务器证书（iPhone 信任 CA 一次即可，换 IP 自动重签）
    try:
        ips = ensure_certs()
        have_https = True
    except Exception as e:
        ips, have_https = [], False
        print(f"[警告] 证书生成失败，HTTPS 不可用：{e}")
        if isinstance(e, ModuleNotFoundError):
            print("  原因：当前 Python 缺少 cryptography。"
                  "双击 LocationPilot.command 启动会自动改用 .venv 的 Python；"
                  "手动运行时请用 .venv/bin/python server.py，或重跑 setup.sh。")

    # 绑定 0.0.0.0：iPhone 可在同一 WiFi 下用局域网地址打开页面
    srv = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), Handler)
    srv.is_https = False
    print(f"LocationPilot 已启动（HTTP）：http://127.0.0.1:{HTTP_PORT}")
    ip = lan_ip()
    if ip:
        print(f"  iPhone 下载信任证书：http://{ip}:{HTTP_PORT}/ca.pem")
    if have_https:
        threading.Thread(target=run_https, daemon=True).start()
        print(f"LocationPilot 已启动（HTTPS）：https://127.0.0.1:{HTTPS_PORT}")
        if ip:
            print(f"  iPhone 验证页面用：https://{ip}:{HTTPS_PORT}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
