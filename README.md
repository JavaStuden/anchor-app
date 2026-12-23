# 智能体助播 uni-app 开发版 1.0.0

进度为本地功能联调。安卓和 iOS 共用 Vue 3、Pinia、TypeScript 和一套后端协议。两台手机登录同一账号，发声端直接外放，控制端只发指令。保留小程序和现有服务代码。没有发布到任何服务器或应用商店。

## 体验本机版本

在本机打开 [演示首页](http://127.0.0.1:8765/)。测试账号 `studio`，密码 `studio-demo-01`。预置两篇茶会话术、模拟抖音直播间 10086 和测试时长。另有共享测试码 `LAB-ONE-HOUR`，每个本地账号只能兑换一次。请勿用真实账号、兑换码、录音或直播数据测试。

1. 用普通窗口登录，进入「用哪台设备」，选择「启用发声端」，记下六位码。返回首页。浏览器限制自动播放时，先在发声页主动开始播报或允许此本地站点播放声音。
2. 用隐私窗口或另一浏览器登录同一账号，进入「用哪台设备」，输入六位码并连接。两个普通标签页共享 Cookie，不能模拟两部手机。
3. 在控制端开始播报，点「评论」测试“多少钱”，再暂停主话术并点「关注」。只有发声端应出声。继续后切换话术，最后点「结束直播」。仅测试互动时，可直接选「只开启互动」。
4. 「结束直播」保留配对，停止话术和本场互动。「设备管理 → 结束并断开发声端」释放配对。异常退出后，旧播报约 25 秒内可能仍占用设备名额。

测试音频是 Windows 本机中文语音合成，演示选择的多个音色共用本机语音。关闭真实 GPU、克隆上传、平台扫码与外部评论发送。禁止将 `backend.lab` 部署到公网。

## 本机启动与检查

在 PowerShell 中进入 `D:\部署千问\anchor-app`。现有 Windows 环境已安装依赖。首次重装前端依赖运行 `npm.cmd ci --legacy-peer-deps`。依赖同级 `qwen3-tts-server` 源码、`.venv-qwen-audit` Python 运行环境、Windows 中文语音和 Chrome。使用 `-B` 避免给同级工程写入字节码。

```powershell
npm.cmd run check
npm.cmd test
npm.cmd run build:h5
npm.cmd run build:app
.\tools\check-android.ps1
& '..\.venv-qwen-audit\Scripts\python.exe' -B -m pytest -q tests/test_mobile.py
.\tools\start-lab.ps1
```

最后一条在前台启动服务，端口已被占用时不重复启动。用 Ctrl+C 结束前台服务。若使用本轮已启动的后台联调服务，可运行 `tools/stop-lab.ps1` 停止，该脚本会核对服务进程。浏览器测试在另一个 PowerShell 窗口运行，需预置演示账号处于空闲状态。两项测试只访问本机 8765。并发探针独立建库，不依赖演示服务。

```powershell
$env:PYTHONUTF8='1'
$py='..\.venv-qwen-audit\Scripts\python.exe'
& $py -B tests/browser_library.py
& $py -B tests/browser_flow.py
& $py -B tools/probe.py --baseline
& $py -B tools/probe.py --baseline --wal
& $py -B tools/probe.py
```

## 工程地图

| 文件 | 用途 |
|---|---|
| `src/pages/home/index.vue`、`studio.css` | 小程序直播和我的两个主页面、四个入口、配置与播放栏 |
| `src/pages/home/RoomPanel.vue`、`ClonePanel.vue` | 账号扫码、授权、录音和克隆任务 |
| `src/services/studio.ts` | 账号、权益、话术、生成、角色、命令和回执 |
| `src/services/api.ts`、`model.ts` | 接口、类型、可播放音频选择和平台映射 |
| `src/services/browser.ts` | 仅 H5 的播放验证器 |
| `src/services/native.ts`、`src/uni_modules/anchor-audio` | 原生桥接、安卓前台服务和 iOS 音频引擎 |
| `backend/mobile.py`、`rules.py` | 可挂载到原 FastAPI 的移动端路由与互动调度 |
| `backend/hotpath.py` | 可选的 SQLite 连接复用实验，仅本机启用 |
| `backend/lab.py` | 本机隔离入口，模拟语音与直播事件 |
| `docs/架构与验收.md` | 数据库、性能依据、上线边界与验收清单 |

## 视觉交接

Gemini 可以从 `src/pages/home/` 入手。保留 `useStudio()` 状态与动作、`onBackPress`、`onMounted` 和 `s.run()` 错误处理。手机角色由 `role` 决定，播放状态以 `state` 为准，不能用点击按钮直接把状态改成播放成功。停止、暂停、断开必须保留三个独立行为。不要把原生播放器、计费、授权或定时器移入视觉组件。不要向外部服务提交 `.local/`、客户数据、账号令牌、证书或服务器配置。

