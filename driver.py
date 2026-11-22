#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LocationPilot device driver（常驻进程，多设备）
- 为每台 iPhone 建立 iOS 17+ native CoreDevice 隧道（macOS 借用 Apple remoted，免 root）
- 每个设备持有一个 DVT LocationSimulation 长连接
- 通过本地 HTTP（127.0.0.1:58766）接收 set / clear / route / lock 命令，
  所有请求带 udid 以区分设备；支持匀速 / 步行 / 骑行 / 驾车（拟真运动）
"""
import asyncio
import contextlib
import json
import logging
import math
import os
import random
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pymobiledevice3.remote import native_tunnel
from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation

PORT = 58766
HEARTBEAT_SEC = 10   # 普通模式保活心跳间隔
LOCK_INTERVAL_SEC = 2.0  # 锁定模式：2 秒强制重注入

# driver 版本号：server 启动时据此识别并替换旧版本进程（改了 driver 不重启不生效的问题）
DRIVER_VERSION = "2"
# server 启动 driver 时通过环境变量下发随机令牌，POST 接口必须带 X-LP-Token 才放行；
# 未设置令牌（手动单独运行 driver）时，拒绝带 Origin 的浏览器跨站请求
DRIVER_TOKEN = os.environ.get("LP_DRIVER_TOKEN", "")

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [driver] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("lp-driver")

# 拟真运动参数（cruise 由用户速度覆盖）
# accel/decel：加减速 km/h/s；jitter：GPS 噪声标准差(米)；stops：红绿灯停车；cv：巡航速度波动(相对)
MOTION = {
    "constant": dict(accel=999.0, decel=999.0, jitter=0.0, stops=False, cv=0.0, label="匀速"),
    "walk":     dict(accel=3.0,  decel=5.0,  jitter=3.0, stops=False, cv=0.12, label="步行"),
    "bike":     dict(accel=6.0,  decel=9.0,  jitter=2.0, stops=False, cv=0.07, label="骑行"),
    "drive":    dict(accel=12.0, decel=16.0, jitter=5.0, stops=True,  cv=0.0, label="驾车"),
}


class DeviceSession:
    def __init__(self, udid):
        self.udid = udid
        self.rsd = None
        self.dvt = None
        self.loc = None
        self.dvt_cm = None
        self.loc_cm = None
        self.connected = False
        self.error = ""
        self.transport = "?"  # usb / wifi
        self.last_location = None  # (lat, lng) 未抖动的真实路径位置
        self.route_task = None
        self.route_stop = asyncio.Event()
        self.heartbeat_task = None
        self._connecting = False
        self.lock_mode = False
        self.lock_interval = LOCK_INTERVAL_SEC
        # 运动状态
        self.route_state = None  # dict: mode/cruise/cur_speed/phase/wait/next_stop/cur_cruise

    # ------------------------------------------------------------------ 隧道
    async def _close(self):
        for name in ("loc_cm", "dvt_cm"):
            cm = getattr(self, name, None)
            if cm is not None:
                with contextlib.suppress(Exception):
                    await cm.__aexit__(None, None, None)
        self.loc = self.dvt = self.loc_cm = self.dvt_cm = None
        self.rsd = None

    async def _probe_transport(self):
        try:
            from discover import physical_usb_attached
            usb = await asyncio.to_thread(physical_usb_attached)
            self.transport = "usb" if usb else "wifi"
        except Exception:
            pass

    async def connect(self):
        if self._connecting:
            return self.connected
        self._connecting = True
        self.connected = False
        try:
            await self._close()
            self.rsd = await native_tunnel.establish_native_rsd(serial=self.udid)
            await self._probe_transport()
            self.dvt_cm = DvtProvider(self.rsd)
            self.dvt = await self.dvt_cm.__aenter__()
            self.loc_cm = LocationSimulation(self.dvt)
            self.loc = await self.loc_cm.__aenter__()
            self.connected = True
            self.error = ""
            log.info("设备 …%s 已连接（%s）", self.udid[-4:], self.transport)
            if self.last_location is not None:
                with contextlib.suppress(Exception):
                    await self.loc.set(*self.last_location)
            return True
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            self.connected = False
            log.warning("设备 …%s 连接失败：%s", self.udid[-4:], self.error)
            return False
        finally:
            self._connecting = False

    async def _with_reconnect(self, coro_factory):
        if not self.connected:
            if not await self.connect():
                raise RuntimeError(self.error or "未连接设备")
        try:
            return await coro_factory()
        except Exception as e:
            self.connected = False
            await self._close()
            if not await self.connect():
                raise RuntimeError(self.error or f"设备已断开，重连失败：{e}")
            return await coro_factory()

    # ------------------------------------------------------------------ 定位
    async def set(self, lat, lng):
        lat, lng = float(lat), float(lng)
        await self._with_reconnect(lambda: self.loc.set(lat, lng))
        self.last_location = (lat, lng)

    async def lock(self, lat, lng):
        self.stop_route()
        self.lock_mode = True
        await self.set(lat, lng)

    async def clear(self):
        """恢复真实定位。失败时抛异常、不再吞掉，由调用方如实反馈给用户。"""
        self.stop_route()
        self.lock_mode = False
        self.route_state = None
        # 先清本地状态：即使设备侧清除失败，心跳也不会再重注入模拟坐标
        self.last_location = None
        if self.loc is None:
            return True
        await self._with_reconnect(lambda: self.loc.clear())
        return True

    async def unlock(self):
        return await self.clear()

    # ------------------------------------------------------------------ 心跳
    def start_heartbeat(self):
        # 可能在 HTTP 线程被调用，必须提交到 LOOP 线程（ensure_future 在非 loop 线程会失调度）
        if self.heartbeat_task is None:
            self.heartbeat_task = asyncio.run_coroutine_threadsafe(
                self._heartbeat(), LOOP)

    async def _heartbeat(self):
        while True:
            try:
                await asyncio.sleep(self.lock_interval if self.lock_mode else HEARTBEAT_SEC)
                if self.last_location is None:
                    continue
                if self.route_task is not None and not self.lock_mode:
                    continue  # 路线模式自带每秒推进
                if not self.connected:
                    await self.connect()
                    continue
                # 路线模式下 last_location 是真实路径点；锁定/单点直接重注入
                try:
                    await self.loc.set(*self.last_location)
                    self.error = ""
                except Exception:
                    self.connected = False
                    await self._close()
                    if await self.connect():
                        self.error = ""
                    else:
                        self.error = self.error or "连接中断，正在等待重连…"
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    # ------------------------------------------------------------------ 路线
    def stop_route(self):
        task = self.route_task
        if task:
            self.route_stop.set()
            self.route_task = None
            # 旧实现只靠事件位轮询退出，卡在重连里时停止响应很慢；同时取消任务立即生效
            if LOOP is not None:
                LOOP.call_soon_threadsafe(task.cancel)

    async def play_route(self, points, speed_kmh, loop, mode="constant"):
        self.stop_route()
        self.route_stop = asyncio.Event()
        stop_evt = self.route_stop

        async def _runner():
            try:
                await self._route_loop(points, float(speed_kmh), bool(loop), mode, stop_evt)
            finally:
                # 路线结束（自然走完/被取消/异常）后复位 route 标志，
                # 旧实现永不复位，UI 会一直显示“路线中”
                if self.route_task is asyncio.current_task():
                    self.route_task = None

        self.route_task = asyncio.ensure_future(_runner())

    @staticmethod
    def _haversine(a, b):
        R = 6371.0088
        p1, p2 = math.radians(a[0]), math.radians(b[0])
        dphi = math.radians(b[0] - a[0])
        dl = math.radians(b[1] - a[1])
        h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * R * math.asin(math.sqrt(h))

    @staticmethod
    def _interp(a, b, frac):
        return (a[0] + (b[0] - a[0]) * frac, a[1] + (b[1] - a[1]) * frac)

    @staticmethod
    def _jitter(lat, lng, meters):
        """在路径点附近叠加 GPS 高斯噪声（米），返回抖动后坐标。"""
        dlat = random.gauss(0, meters) / 111320.0
        dlng = random.gauss(0, meters) / (111320.0 * max(0.1, math.cos(math.radians(lat))))
        return lat + dlat, lng + dlng

    def _advance(self, points, seg, cursor, dist_km):
        """从 (seg, cursor) 沿路径前进 dist_km，返回 (seg, cursor, reached_end)。"""
        while dist_km > 1e-9 and seg < len(points) - 1:
            b = points[seg + 1]
            seg_len = self._haversine(cursor, b)
            if seg_len <= 1e-9:
                cursor = b
                seg += 1
                continue
            if dist_km >= seg_len:
                dist_km -= seg_len
                cursor = b
                seg += 1
            else:
                cursor = self._interp(cursor, b, dist_km / seg_len)
                dist_km = 0.0
        return seg, cursor, seg >= len(points) - 1

    async def _route_loop(self, points, cruise, loop, mode, stop_evt):
        """沿路径模拟移动；constant 匀速，其余按拟真运动参数加减速/停车/抖动。"""
        prof = MOTION.get(mode, MOTION["constant"])
        tick = 1.0
        seg = 0
        cursor = points[0]
        state = dict(mode=mode, cruise=cruise, cur_speed=0.0,
                     phase="moving", wait=0.0, next_stop=random.uniform(0.25, 0.9),
                     cur_cruise=float(cruise))
        self.route_state = state
        completed = False  # 是否自然到达终点（决定退出时是否清 error）

        async def safe_set(lat, lng):
            for _ in range(30):
                if stop_evt.is_set():
                    return False
                try:
                    await self.set(lat, lng)
                    self.error = ""
                    return True
                except Exception:
                    self.error = "设备连接中断，正在等待重连…"
                    try:
                        await asyncio.wait_for(stop_evt.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        pass
            return False

        await self.set(cursor[0], cursor[1])
        while not stop_evt.is_set():
            # ---- 1. 目标速度 / 停车状态机
            if mode == "constant":
                state["cur_speed"] = cruise
            else:
                if state["phase"] == "moving":
                    # 巡航速度缓慢波动（步行/骑行）
                    if prof["cv"]:
                        state["cur_cruise"] += random.gauss(0, cruise * prof["cv"] * 0.25)
                        lo, hi = cruise * (1 - prof["cv"]), cruise * (1 + prof["cv"])
                        state["cur_cruise"] = min(hi, max(lo, state["cur_cruise"]))
                    target = state["cur_cruise"]
                    # 驾车：临近红绿灯
                    if prof["stops"]:
                        state["next_stop"] -= state["cur_speed"] * tick / 3600.0
                        if state["next_stop"] <= 0:
                            state["phase"] = "braking"
                elif state["phase"] == "braking":
                    target = 0.0
                    if state["cur_speed"] <= 0.3:
                        state["phase"] = "waiting"
                        state["wait"] = random.uniform(12, 35)
                elif state["phase"] == "waiting":
                    target = 0.0
                    state["wait"] -= tick
                    if state["wait"] <= 0:
                        state["phase"] = "moving"
                        state["next_stop"] = random.uniform(0.25, 0.9)
                else:
                    target = state["cur_cruise"]
                # 加减速逼近目标
                cur = state["cur_speed"]
                if cur < target:
                    cur = min(target, cur + prof["accel"] * tick)
                elif cur > target:
                    cur = max(target, cur - prof["decel"] * tick)
                state["cur_speed"] = cur

            # ---- 2. 沿路径前进
            move_km = state["cur_speed"] * tick / 3600.0
            seg, cursor, end = self._advance(points, seg, cursor, move_km)

            # ---- 3. 输出位置（叠加抖动）
            out_lat, out_lng = cursor
            if prof["jitter"] and state["cur_speed"] >= 0:
                out_lat, out_lng = self._jitter(cursor[0], cursor[1], prof["jitter"])
            if not await safe_set(out_lat, out_lng):
                break

            # ---- 4. 终点 / 循环
            if end and state["cur_speed"] <= 0.3 and not (mode == "constant"):
                pass  # 拟真模式自然到终点
            if seg >= len(points) - 1:
                if loop:
                    seg = 0
                    cursor = points[0]
                    state["phase"] = "moving"
                    state["cur_speed"] = 0.0 if mode != "constant" else cruise
                    state["next_stop"] = random.uniform(0.25, 0.9)
                else:
                    completed = True
                    break
            try:
                await asyncio.wait_for(stop_evt.wait(), timeout=tick)
            except asyncio.TimeoutError:
                pass
        # 仅自然到达终点才清 error；被停止或 safe_set 重试耗尽退出时保留错误信息，
        # 旧实现无条件清掉会把“连接中断”的证据抹掉
        if completed:
            self.error = ""

    # ------------------------------------------------------------------ 状态
    def health(self):
        return {
            "udid": self.udid,
            "driver_version": DRIVER_VERSION,
            "connected": self.connected,
            "error": self.error,
            "transport": self.transport,
            "route": self.route_task is not None,
            "lock": self.lock_mode,
            "last_location": self.last_location,
            "speed": (self.route_state or {}).get("cur_speed"),
            "phase": (self.route_state or {}).get("phase"),
        }


class SessionManager:
    def __init__(self):
        self.sessions = {}
        self.lock = threading.Lock()

    def get(self, udid):
        if not udid:
            raise RuntimeError("缺少 udid")
        s = self.sessions.get(udid)
        if s is None:
            with self.lock:
                s = self.sessions.get(udid)
                if s is None:
                    s = DeviceSession(udid)
                    self.sessions[udid] = s
                    s.start_heartbeat()
        return s

    def health_all(self):
        # 先快照再遍历，避免与 HTTP 线程新增会话并发时 dict 尺寸变化报错
        return {u: s.health() for u, s in list(self.sessions.items())}


MANAGER = SessionManager()
LOOP = None


def call_async(coro):
    fut = asyncio.run_coroutine_threadsafe(coro, LOOP)
    try:
        return fut.result(timeout=90)
    except Exception:
        # 超时/失败后取消协程，避免它在 LOOP 上继续跑、与后续命令叠加执行
        fut.cancel()
        raise


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _udid(self, data, query):
        udid = data.get("udid") or urllib_qs(query).get("udid", [None])[0]
        return udid

    def _authorized(self):
        """POST 接口鉴权：server 下发了令牌时必须带对；
        未设令牌（手动单独运行）时拒绝带 Origin 的浏览器跨站请求，
        防止随便打开一个网页就能调用本机 driver 改定位。"""
        if DRIVER_TOKEN:
            return self.headers.get("X-LP-Token") == DRIVER_TOKEN
        return self.headers.get("Origin") is None

    @staticmethod
    def _latlng(data):
        """校验经纬度存在且在合法范围内，返回 (lat, lng) 或 None。"""
        try:
            lat, lng = float(data["lat"]), float(data["lng"])
        except Exception:
            return None
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return None
        return lat, lng

    def do_GET(self):
        base, _, query = self.path.partition("?")
        if base == "/version":
            self._json({"driver_version": DRIVER_VERSION, "pid": os.getpid()})
        elif base == "/health":
            udid = urllib_qs(query).get("udid", [None])[0]
            if udid:
                s = MANAGER.sessions.get(udid)
                self._json(s.health() if s else {"connected": False, "udid": udid})
            else:
                self._json(MANAGER.health_all())
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        base, _, _ = self.path.partition("?")
        length = int(self.headers.get("Content-Length", 0) or 0)
        data = {}
        if length:
            try:
                data = json.loads(self.rfile.read(length).decode() or "{}")
            except Exception:
                data = {}
        if not self._authorized():
            self._json({"ok": False, "error": "未授权的请求"}, 403)
            return
        try:
            udid = self._udid(data, self.path)
            if base == "/connect":
                s = MANAGER.get(udid)
                ok = call_async(s.connect())
                self._json({"ok": ok, "error": s.error, "transport": s.transport})
            elif base == "/set":
                ll = self._latlng(data)
                if ll is None:
                    self._json({"ok": False, "error": "经纬度缺失或超出范围"}, 400)
                    return
                s = MANAGER.get(udid)
                call_async(s.set(*ll))
                self._json({"ok": True})
            elif base == "/lock":
                ll = self._latlng(data)
                if ll is None:
                    self._json({"ok": False, "error": "经纬度缺失或超出范围"}, 400)
                    return
                s = MANAGER.get(udid)
                call_async(s.lock(*ll))
                self._json({"ok": True, "lock": True})
            elif base in ("/clear", "/unlock"):
                s = MANAGER.get(udid)
                ok = call_async(s.unlock())
                # 回读确认本地模拟坐标已清，才算真的恢复成功（旧实现无条件回 ok 会假报）
                self._json({"ok": bool(ok) and s.last_location is None})
            elif base == "/route/start":
                pts = [(float(x["lat"]), float(x["lng"])) for x in data.get("points", [])]
                if len(pts) < 2:
                    self._json({"ok": False, "error": "至少需要 2 个路径点"})
                    return
                s = MANAGER.get(udid)
                call_async(s.play_route(pts, data.get("speed", 10),
                                       data.get("loop", False), data.get("mode", "constant")))
                self._json({"ok": True})
            elif base == "/route/stop":
                s = MANAGER.sessions.get(udid)
                if s:
                    s.stop_route()
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)


def urllib_qs(query):
    import urllib.parse
    return urllib.parse.parse_qs(query)


def run_http():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.serve_forever()


def main():
    global LOOP
    LOOP = asyncio.new_event_loop()
    asyncio.set_event_loop(LOOP)
    threading.Thread(target=run_http, daemon=True).start()
    log.info("driver v%s 已启动（127.0.0.1:%s，令牌校验：%s）",
             DRIVER_VERSION, PORT, "开" if DRIVER_TOKEN else "关")
    # 设备会话由 server.py 通过 /connect 按需建立（支持多设备）
    LOOP.run_forever()


if __name__ == "__main__":
    main()
