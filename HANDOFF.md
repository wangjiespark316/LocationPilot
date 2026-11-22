# LocationPilot 交接文档（HANDOFF）

> 给接手优化的 AI / 开发者：先通读 README.md 与全部源码，再看这份文档。
> 本文档基于 2026-11-22 对仓库 HEAD `8ff3d67` 的逐文件代码审阅。

## 项目解决什么问题

- 在 macOS 上**免越狱**给 iPhone / iPad 模拟系统定位。底层只用 Apple 官方开发者调试通道
  （DVT `LocationSimulation`），经 CoreDevice / RemoteXPC 隧道，由 pymobiledevice3 + go-ios 实现。
- 内置 **Apple Watch 外区健康功能开通向导**：把 iPhone 系统定位模拟到目标地区，同时让 iPhone
  走同地区的网络代理出口，二者一致后在「健康」App 里开启国行未上线的功能
  （高血压通知、睡眠呼吸暂停、房颤历史等），开完恢复真实定位，手表回大陆日常使用不受影响。
- 红线：仅限自有设备、合法开发调试与个人研究；不做考勤欺诈、游戏作弊等用途（见 README）。

## 模块职责

| 文件 | 运行环境 | 职责 |
|---|---|---|
| `LocationPilot.command` | bash | 双击启动器：首次自动跑 setup.sh；杀掉占用 58765 的旧实例；前台以**系统 python3** 运行 server.py，关窗即停 |
| `server.py` | 系统 Python，仅标准库（证书部分用 `cryptography`） | Web 后端：HTTP `0.0.0.0:58765` + HTTPS `0.0.0.0:58767`；托管 `web/` 静态页；编排设备发现；托管 driver 子进程；把前端命令代理给 driver；历史记录读写（`history/history.json`，上限 60 条，tmp+replace 原子写）；本地 CA 生成、按当前局域网 IP 集合重签服务器证书 |
| `driver.py` | `.venv` Python（pymobiledevice3） | 常驻进程，本地 HTTP `127.0.0.1:58766`；借 macOS 系统 `remoted` 建 native CoreDevice 隧道（**免 root**）；每台设备一个 `DeviceSession`，持有 DVT LocationSimulation 长连接；普通模式 10 秒心跳重注入保活，**锁定模式 2 秒强制重注入**对抗定位回弹；路线模拟 1 秒一 tick，含匀速/步行/骑行/驾车拟真档案（加减速、高斯抖动、红绿灯停车状态机） |
| `discover.py` | `.venv` Python，被 server 反复以子进程调用 | 走 remoted native browse 发现设备（USB + WiFi），用 `ioreg -p IOUSB` 判断是否物理插线，结果以 JSON 输出到 stdout |
| `bin/ios`（go-ios v1.3.2） | setup.sh 下载的二进制 | 仅作设备发现兜底（`list`，仅 USB）和 `info` 查询，主路径已是 native browse |
| `web/` | 浏览器（Leaflet） | 四个 Tab：单点定位 / 路线模拟（GPX 导入导出、摇杆）/ 历史轨迹 / ⌚开通向导；每 5 秒轮询 `/api/state`。向导验证用浏览器 Geolocation 读系统定位（Safari 只在 HTTPS 安全上下文开放，故有 58767 与 CA 信任流程），并请求 `ipwho.is` 查手机 IP 出口国家码 |

端口约定：Web HTTP `58765`（`LP_PORT` 可改）、driver `127.0.0.1:58766`、Web HTTPS `58767`（`LP_HTTPS_PORT` 可改）。

## 已实现功能与真机验证情况

已实现：单点定位（地图双击/经纬度/地点搜索）、路线模拟（1–120 km/h、单程/循环）、拟真运动曲线、
GPX 导入导出、摇杆移动、历史轨迹（最近 60 条，回放/导出/删除）、收藏地点、多设备并行、
USB/WiFi 双连接与徽章、一键恢复真实定位、开通向导全流程（预置香港/纽约/洛杉矶/新加坡、锁定、
10 秒倒计时助手、定位+IP 双验证、本地 CA 一次信任、换 IP 自动重签服务器证书）。

验证情况：作者已在自有 iPhone + Apple Watch 上跑通定位模拟与向导开通（高血压通知、睡眠呼吸暂停
已开启）。**仓库无自动化测试、无 CI，回归全靠真机手测**；「已验证环境矩阵」
（iOS 版本 × macOS 版本 × pymobiledevice3 版本）尚未建立，待补。

## 不能破坏的约束

1. **免 root**：隧道必须借系统 `remoted` 的 native 隧道，不得改成 sudo 启动。
2. **只用官方 DVT 调试通道**，不引入越狱、私有注入或 MITM 拦截手段。
3. **两层解释器分工不变**：server.py 维持「系统 Python + 标准库（+ cryptography）」可运行；
   driver.py 维持在 `.venv` 内运行。不要把两层合并成一个进程/一个环境。
4. **CA 只信任一次**：换局域网 IP 只重签服务器证书、不要求重装 CA 的设计不能破坏。
5. `.gitignore` 必须继续排除 `.venv/`、`bin/`、`certs/`、`history/` 与运行日志；
   证书私钥、设备信息、真实位置不得进仓库。
6. **恢复真实定位是向导收尾的必经步骤**，其成败必须真实反馈给用户，不得无条件报成功。
7. 向导按 **USB 数据线**场景设计（全局代理会接管并干扰 WiFi 隧道），不要改成默认走 WiFi。
8. 历史记录文件保持原子写（tmp + `os.replace`），上限 60 条与路线点降采样逻辑保留。

## 已知问题（2026-11-22 代码审阅，按优先级）

**高**
- A1：server 的局域网端口同时是完整控制面且**零鉴权**——同网任何设备可 POST 改定位、清历史、下载 CA。
- B1：driver 崩溃后无人拉起；重启 server 不重启 driver，改了 driver.py 不杀旧进程不生效（版本偏斜）。
- C1：server.py 依赖 `cryptography`，但 setup/启动链路没有任何一步为系统 Python 安装它；
  干净 Mac 上 HTTPS 会静默失效，向导第 3 步验证不可用，只在终端留一行警告。

**中**
- A2：driver 的 58766 不校验 Content-Type/Origin，本机浏览器打开的任意网页可用简单请求 POST 调用它。
- B2：摇杆每 0.8 秒发一次定位且每次都记一条历史，约一分钟刷满 60 条上限，挤掉真实记录。
- B3：恢复真实定位失败被吞异常，`/unlock` 无条件回 ok，前端会假报「已恢复」。
- B4：路线自然结束后 route 标志不复位，UI 长期显示「路线中」；退出时无条件清 error 会抹掉断线证据。
- C2：依赖锁定不完整——requirements.txt 只钉 pymobiledevice3 本体，传递依赖浮动；go-ios 下载无 `--fail`、无校验和。
- D1/D2：向导 IP 校验只到国家码且单点依赖 ipwho.is，自定义目标时跳过校验；定位判据「距目标 <50km」
  对深港这类近距离场景可能把真实定位误判为通过。
- E3：driver 完全没有日志，故障无时间线可查；多处 `except: pass` 让失败无声。

**低**：私钥文件权限应收紧到 600；锁定模式建议加自动过期（如 15 分钟）防关页面后手机长期钉在外区；
证书自检面板；下线设备会话清理；若干并发小瑕疵（dict 遍历无快照、history 写无锁、call_async 超时不取消）。

**核心长期风险**：native 隧道与 RSD 解析是 pymobiledevice3 的半私有实现，iOS 大版本（26/27）
可能变更 CoreDevice 细节。pymobiledevice3 现钉死 11.29.0，升级必须走「新开 venv 并行试装 →
连接/定位冒烟 → 再切换」的流程，不要原地直接升级。

## 本次优化目标与验收标准（待作者确认后执行）

**目标 1：接口安全加固（A1 + A2）**
验收：局域网其他设备无法调用任何控制接口（改定位/锁定/清历史均被拒）；
iPhone Safari 仍能打开验证页、下载并信任 CA、完成第 3 步验证；Mac 本机操作不受影响。

**目标 2：连接与恢复可靠性（B1 + B3）**
验收：手动杀掉 driver 进程后，下一次定位操作自动拉起并恢复会话与上次坐标；
恢复真实定位在连接异常时前端明确报错、绝不假报成功，真机上恢复后地图定位回到真实位置。

**目标 3：干净环境可跑通（C1 + C2）**
验收：在系统 Python 未装过 cryptography 的环境里从 setup.sh 全新走一遍，HTTPS 正常、
向导全流程可完成；依赖有完整锁定（含传递依赖），go-ios 下载失败时报清晰错误。

**通用验收（任何改动都要过）**：真机回归清单——设备发现（USB/WiFi）→ 建隧道 →
单点定位 → 路线（含循环）→ 摇杆 → 历史回放 → 向导：锁定 → 关/开定位服务 → 验证 →
在健康 App 开功能 → 恢复真实定位。全程不得出现定位回弹、恢复失败、证书需重装等回归。
