#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LocationPilot 设备发现（在 .venv 中运行，需 pymobiledevice3）
- 走 Apple remoted（native browse），同时覆盖 USB 与 WiFi 两种接口
- 用 ioreg 查 USB 设备树作为“是否物理插线”的权威判据：
  remoted 在活动连接后会把网络设备也标记为 attachedPhysically，不可靠；
  只要 USB 设备树里挂着 iPhone/iPad 即判为 USB，否则为 WiFi。
- 输出 JSON 数组：[{udid,name,version,product,marketing,transport,state}]
用法: python discover.py [browse超时秒，默认5]
"""
import asyncio
import json
import re
import subprocess
import sys

from pymobiledevice3.remote import native_tunnel
from pymobiledevice3.remote.remote_service_discovery import parse_device_kvs_data

_IOS_USB_RE = re.compile(r'kUSBProductString"\s*=\s*"(iPhone|iPad|iPod)"')


def physical_usb_attached():
    """USB 设备树是否挂着 iPhone/iPad（物理连接最权威判据）。"""
    try:
        r = subprocess.run(["ioreg", "-p", "IOUSB", "-l"],
                           capture_output=True, text=True, timeout=6)
        return bool(_IOS_USB_RE.search(r.stdout))
    except Exception:
        return False


async def discover(timeout: float):
    usb = physical_usb_attached()
    devs = await native_tunnel.browse_native_devices(timeout=timeout)
    out = []
    for d in devs:
        cs = d.get("connectionState", {}) or {}
        raw = cs.get("rawCase")
        transport = "usb" if usb else "wifi"
        flat = {}
        try:
            parsed = parse_device_kvs_data(d.get("deviceKVSData")) or {}
            for domain, val in parsed.items():
                if isinstance(val, dict):
                    flat.update(val)
        except Exception:
            pass
        out.append({
            "udid": d.get("udid"),
            "name": flat.get("DeviceName") or d.get("name"),
            "version": flat.get("ProductVersion"),
            "product": flat.get("ProductType") or d.get("model"),
            "marketing": flat.get("MarketingNameString"),
            "transport": transport,
            "state": raw,
        })
    return out


def main():
    timeout = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    out = asyncio.run(discover(timeout))
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
