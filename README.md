# 📍 LocationPilot — iOS 定位模拟器（macOS）

![platform](https://img.shields.io/badge/platform-macOS-lightgrey) ![python](https://img.shields.io/badge/python-3.13-blue) ![version](https://img.shields.io/badge/version-v1.1.0-orange) ![license](https://img.shields.io/badge/license-MIT-green)

在**自己的 iPhone / iPad** 上模拟系统定位的开源 macOS 工具，**无需越狱、无需破解**。底层只使用 Apple
官方开发者调试服务（DVT `LocationSimulation`），通过开源项目
[pymobiledevice3](https://github.com/doronz88/pymobiledevice3) 与
[go-ios](https://github.com/danielpaulus/go-ios) 实现，浏览器内一张 Leaflet 地图完成全部操作。

内置 **⌚ 开通向导**：引导国行 Apple Watch 开启在大陆地区被隐藏的健康功能（高血压通知、睡眠呼吸
暂停、房颤历史等）。

> ### ⚠️ 使用前请先读
> - 仅限**你本人拥有的设备**，用于合法的开发调试、地图测试与个人研究。
> - 本项目不含任何商业软件的授权绕过 / 破解 / 去激活逻辑，也不需要越狱。
> - **不要**用于考勤打卡欺诈、游戏作弊、伪造位置骗取权益等违反平台规则或当地法律的场景。
> - 定位模拟只作用于系统定位接口，骗不过需要真实 GPS 信号或带额外风控校验的场景。
> - 手表健康功能受**地区医疗器械监管**限制，能否开通取决于系统版本，系统更新后可能被收回；
>   手表给出的健康读数**不构成医疗诊断**，身体不适请就医，风险与后果由使用者自行承担。

---

## ✨ 功能特性

- **单点定位**：地图双击选点 / 经纬度输入 / 地点搜索，一键定位
- **路线模拟**：多点路径，1–120 km/h 自动移动，支持单程 / 循环
- **拟真运动曲线**：步行 / 骑行 / 驾车模式，真实加减速、驾车随机等红灯、步行速度自然波动，
  并叠加米级 GPS 高斯噪声
- **GPX 导入 / 导出**：支持现成的跑步骑行轨迹（`<trk>/<rte>/<wpt>`），路线可导出标准 GPX
- **摇杆移动**：按住方向键持续平移，适合 AR / 游戏类实时控制
- **历史轨迹**：自动记录最近 60 条，可回放、导出、删除（仅存本机 `history/`）
- **收藏地点**：常用位置本地保存
- **多设备并行**：多台 iPhone 同时接入时各自独立维持隧道、定位与路线
- **USB / WiFi 双连接**：首次插线配对信任后，之后同一局域网内可拔线无线使用，界面实时显示
  🔌 USB / 📶 WiFi 连接徽章
- **恢复真实定位**：一键清除模拟，回到真实 GPS
- **⌚ 开通向导**：系统定位 + 网络出口双锁定，把国行 Apple Watch 被隐藏的健康功能开出来（见下文专节）

---

## 界面预览

<table>
  <tr>
    <th>单点定位 / 地图选点</th>
    <th>路线模拟（拟真运动曲线 · GPX 导入导出）</th>
  </tr>
  <tr>
    <td><img src="docs/screenshots/single-point.png" width="300" alt="单点定位"></td>
    <td><img src="docs/screenshots/route-motion.png" width="300" alt="路线模拟与运动模式"></td>
  </tr>
  <tr>
    <th>历史轨迹（回放 / 导出 / 删除）</th>
    <th>⌚ Apple Watch 外区健康功能开通向导</th>
  </tr>
  <tr>
    <td><img src="docs/screenshots/history.png" width="300" alt="历史轨迹"></td>
    <td><img src="docs/screenshots/wizard.png" width="300" alt="Apple Watch 开通向导"></td>
  </tr>
</table>

---

## 🚀 快速开始

环境要求：一台 Mac（Apple Silicon / Intel 均可）、一根数据线、iPhone / iPad 系统 **iOS 17 及以上**。

```bash
git clone https://github.com/wangjiespark316/LocationPilot.git
cd LocationPilot
bash setup.sh            # 首次运行：自动装好独立 Python 环境与 go-ios，只需一次
python3 server.py        # 启动控制台，浏览器打开 http://127.0.0.1:58765
```

也可以直接**双击 `LocationPilot.command`**，首次会自动完成环境配置并打开浏览器。

`setup.sh` 做的事：用 [uv](https://github.com/astral-sh/uv) 装一份独立 Python 3.13（不动系统
Python）、pip 安装 `pymobiledevice3`、下载单文件版 go-ios 到 `bin/`。虚拟环境、二进制、证书与历史
记录全部在本地生成，仓库本身只有约 2000 行源码。

### iPhone 一次性准备

1. 数据线直连 Mac（不建议经过扩展坞），弹窗时点「**信任此电脑**」并输入锁屏密码；
2. 「设置 → 隐私与安全性 → 开发者模式」打开开发者模式并重启；
3. 网页左侧设备栏出现手机后点「**建立隧道**」，建立期间保持手机**解锁、屏幕常亮**，状态灯变蓝即成功。

---

## 📖 文档导航

| 文档 | 内容 |
|---|---|
| 本页（README） | 功能、快速开始、开通向导、常见问题 |
| [HANDOFF.md](HANDOFF.md) | 交接文档：模块职责、不能破坏的设计约束、真机回归清单（二次开发先读这份） |
| [CHANGELOG.md](CHANGELOG.md) | 版本更新记录（当前 v1.1.0） |
| [LICENSE](LICENSE) | MIT 许可证 |

---

## ⌚ 开通向导：开启 Apple Watch 外区健康功能

### 原理

Apple 依据 **iPhone 的系统定位 + 网络出口所在地区**判断健康功能可用性。LocationPilot 把系统定位
模拟到目标地区，同时让 iPhone 走该地区的网络代理，二者一致后，「健康」App 即会出现对应功能入口；
在手表上激活后，回到大陆日常使用不受影响（系统大版本更新可能重新收回）。

> 目前国行睡眠呼吸暂停、ECG、房颤历史已陆续获批，**高血压通知是主要仍未上线、需要外区激活的功能**。
> 开通向导按 **USB 数据线**场景设计（全局代理会干扰无线隧道，见下方常见问题）。

### 操作步骤（网页向导内也有同一份清单和计时按钮）

1. **Apple Watch 关机**，整个流程结束前不要开机；
2. iPhone 用数据线连 Mac，设备栏蓝灯（隧道已建立）；
3. iPhone 开「飞行模式」，保持 WiFi 开启；
4. iPhone 挂**全局代理**，节点选目标地区（推荐香港），代理需放行局域网（`192.168.* / 10.*`）；
5. 向导里选目标地区（香港 / 纽约 / 洛杉矶 / 新加坡），点「**锁定位置**」——驱动每 2 秒强制重注入
   一次定位，专门扛住「定位服务」开关后的位置回弹；
6. 进「设置 → 隐私与安全性 → 定位服务」**关闭**，用页面上的计时按钮等 **10 秒**后再重新打开；
7. 首次需用 iPhone Safari 访问 `http://<Mac局域网IP>:58765/ca.pem` 安装并信任本地证书（仅一次，
   见下节），再用 `https://<Mac局域网IP>:58767` 打开页面点「**验证位置**」，确认**系统定位**与
   **IP 出口**两项都显示目标地区；
8. 打开 iPhone「健康」App → 右上角头像 →「健康核对清单」，开启高血压通知 / 睡眠呼吸暂停 /
   房颤历史等功能；
9. 全部开完后回到向导点「**恢复真实定位**」，最后再开机手表。

### iPhone 信任本地证书（仅第一次）

Safari 只允许在 HTTPS 安全上下文读取系统定位。本工具在 58767 端口用本地 CA 自动签发证书，
换 WiFi / IP 后服务器证书会自动重签、无需重装 CA：

1. iPhone Safari 访问 `http://192.168.x.x:58765/ca.pem`，提示下载描述文件时点「允许」；
2. 「设置 → 通用 → VPN 与设备管理」安装该描述文件；
3. 「设置 → 通用 → 关于本机 → 证书信任设置」中，打开对 **LocationPilot Local CA** 的完全信任；
4. 之后用 `https://192.168.x.x:58767` 打开页面即可。不想配证书，也可以直接用 iPhone 自带的
   「天气 / 地图」App 确认定位城市。

---

## 工作原理

iOS 17 起第三方无法直接改写 GPS，只能走 Apple 的开发者调试通道：

| 环节 | 实现方式 |
|------|----------|
| 数据通道 | CoreDevice over **RemoteXPC 隧道**（iOS 17+ 必需） |
| 免 root 隧道 | macOS 借用系统自带 `remoted` 的 native 隧道，**无需 sudo** |
| 定位服务 | DVT Instruments 的 `LocationSimulation`（与商业工具所用 `com.apple.dt.simulatelocation` 同一官方机制） |
| 防回弹保活 | 每条设备维持一条 DVT 长连接 + 10 秒心跳，断线自动重连并恢复当前位置；锁定模式 2 秒重注入 |
| 设备发现 | `remoted` native browse（USB + WiFi），go-ios 经 usbmuxd 仅作 USB 兜底 |
| USB / WiFi 判定 | `ioreg` 查 USB 设备树（连接建立后 remoted 会把 WiFi 设备也标记为物理连接，不能据此判断） |

隧道建立后只维护一条 DVT 长连接复用所有指令，单点更新约 50ms，路线与摇杆移动平滑。

---

## 手动运行 / 二次开发

```bash
bash setup.sh                 # 装环境
python3 server.py             # Web 后端用系统 Python，仅标准库 + cryptography
.venv/bin/python driver.py    # 设备驱动（pymobiledevice3，常驻，本地 HTTP 58766）
```

绕过界面直接调用驱动进程：

```bash
# 设置位置
curl -X POST localhost:58766/set -H 'Content-Type: application/json' \
  -d '{"udid":"你的UDID","lat":22.2817,"lng":114.1579}'
# 恢复真实定位
curl -X POST localhost:58766/clear -H 'Content-Type: application/json' -d '{"udid":"你的UDID"}'
```

端口约定：Web HTTP `58765`（可用环境变量 `LP_PORT` 改）、HTTPS `58767`（`LP_HTTPS_PORT`）、
驱动本地 HTTP `127.0.0.1:58766`。

> 二次开发前请先读 [HANDOFF.md](HANDOFF.md)：里面有不能破坏的设计约束（免 root、两层解释器
> 分工、CA 只信任一次等）和真机回归清单。

---

## 常见问题

- **检测不到设备 / 隧道超时**：确认已点「信任」、开发者模式已开、手机解锁且屏幕常亮；第一次必须
  用数据线完成配对。
- **WiFi 下报 `No route to host`**：iPhone 上的全局代理（Shadowrocket / Surge 等）接管了 CoreDevice
  的直连流量。纯 WiFi 定位时暂时关代理；做开通向导这类必须挂代理的操作，**直接插数据线**。
- **手机锁屏后找不到设备**：remoted 会暂停 WiFi 广播，点亮屏幕即可恢复；长时间挂机建议插线。
- **go-ios 下载失败**：`setup.sh` 从 GitHub Releases 拉取，网络不通时给终端配置代理后重跑。
- **地图打不开 / 搜索不可用**：地图瓦片（CARTO / OSM）与 Nominatim 地理编码需要联网；手动输入
  经纬度和地图选点不依赖外部服务。
- **端口被占用**：关闭旧的 LocationPilot 窗口，或用 `LP_PORT` / `LP_HTTPS_PORT` 换端口。
- **局域网里其他设备能改我手机定位吗**：不能。控制接口（改定位、锁定、清历史等）仅限在 Mac 本机
  打开的页面调用；局域网打开的页面只能用于向导验证与下载证书，本机浏览器里随便打开的网页也调不动 driver。
- **HTTPS 起不来 / 证书生成失败**：多为运行 server 的 Python 缺少 `cryptography`。双击
  `LocationPilot.command` 启动时会自动改用 `.venv` 的 Python；手动运行时请用
  `.venv/bin/python server.py`，或重跑 `setup.sh`。
- **改了 driver.py 好像没生效**：新版 server 启动时会自动识别并替换旧版本 driver 进程；
  若仍异常，手动杀掉占用 58766 端口的进程后重启即可。

---

## ⚠️ 已知限制

- **v1.1.0 的真机回归尚未完成**：该版本已通过语法校验，但「设备发现 → 建隧道 → 单点 / 路线 /
  摇杆 → 向导锁定 / 验证 / 恢复」的完整真机回归需在 Mac + iPhone 上按 HANDOFF.md 的清单实测
  确认；本仓库没有自动化测试与 CI，回归全靠真机手测。
- **向导的地区校验粒度有限**：IP 出口只校验到国家码，且定位判据为「距目标点 <50km」，
  深港这类近距离场景可能把真实定位误判为已通过，临界情况请人工复核。
- **依赖未做完整锁定**：`requirements.txt` 只钉死了 `pymobiledevice3` 本体，传递依赖仍浮动；
  完整 lockfile 需在 macOS 上生成（方法见 requirements.txt 注释）。
- **底层通道随 iOS 大版本有变数**：native 隧道与 RSD 解析是 pymobiledevice3 的半私有实现，
  iOS 大版本更新可能变更 CoreDevice 细节；升级 pymobiledevice3 前先新开 venv 并行冒烟测试，
  不要原地直接升级。

---

## 目录结构

```
LocationPilot/
├── LocationPilot.command   # 双击启动（首次自动配置）
├── setup.sh                # 首次环境配置（uv + Python 3.13 + pymobiledevice3 + go-ios）
├── server.py               # Web 后端（系统 Python，标准库；设备缓存/证书/历史/地理编码）
├── driver.py               # 设备驱动（native 隧道 + DVT 长连接，跑在 .venv）
├── discover.py             # 设备发现（native browse + ioreg 物理连接判定）
├── requirements.txt
├── web/                    # Leaflet 地图前端（index.html / app.js / style.css）
├── docs/screenshots/       # 本页预览图
├── .venv/                  # 自动生成，已忽略
├── bin/                    # go-ios 等运行时二进制，自动下载，已忽略
├── certs/                  # 本地 CA 与服务器证书，首次启动自动生成，已忽略
└── history/                # 本机历史轨迹，自动生成，已忽略
```

## 致谢

- [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) — iOS 17+ CoreDevice / DVT 能力
- [go-ios](https://github.com/danielpaulus/go-ios) — 跨平台 iOS 设备通信
- [Leaflet](https://leafletjs.com/)、OpenStreetMap / CARTO 瓦片、Nominatim、ipwho.is

## 📝 后记

这是一个在自有 iPhone + Apple Watch 上实际跑通、并持续自用的个人开源项目：定位模拟与
开通向导（高血压通知、睡眠呼吸暂停）均已在作者设备上开启成功。v1.1.0 是一次基于完整代码
审阅的安全与可靠性修复，审阅清单与后续优化目标都记在 HANDOFF.md 里，欢迎对照提 Issue / PR。

## 许可证

[MIT License](LICENSE)。欢迎在保留版权与免责声明的前提下自由使用、修改与分发。
