# 砺儒云学习助手 · LiRu Watcher

<p align="center">
  <img src="assets/icon.png" width="120" alt="LiRu Watcher icon">
</p>

> 面向华南师范大学砺儒云课堂的 Windows 可视化视频学习助手：在 Chrome 登录一次，刷新课程名单，勾选含视频的课程，一键后台推进并实时查看观看进度。

[![Release](https://img.shields.io/github/v/release/Yuhiko495/liru-watcher)](https://github.com/Yuhiko495/liru-watcher/releases)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-2563eb)](https://github.com/Yuhiko495/liru-watcher/releases)
[![Python](https://img.shields.io/badge/python-3.10%2B-0ea5a8)](https://github.com/Yuhiko495/liru-watcher)
[![License](https://img.shields.io/github/license/Yuhiko495/liru-watcher)](LICENSE)

## ✨ 功能

- **Chrome 登录，自动接手**：点击「打开 Chrome 登录」后使用应用专属 Chrome 配置完成学校统一身份认证；通过本机 CDP 读取会话，无需手动复制 Cookie（也可手动导入作为备用）。
- **动态刷新课程名单**：读取当前账号全部已选课程，识别每个章节下的 `fsresource` 资源，自动排除 PPTX / DOCX / XLSX / MP3 等非视频文件，只把真实视频列入任务。
- **多课程勾选**：显示全部课程和其中含视频的课程；默认勾选未完成的视频课程，可自由调整。
- **一键后台推进**：纯后台 HTTP 累计服务端认可的观看时长，不播放视频、不下载视频、不占用带宽；按视频独立调度，约 0.3–1 次请求/秒。
- **实时监控**：每 0.5 秒刷新总进度、已完成/待完成数量、累计有效上报、预计剩余时间、正在推进的视频列表。
- **随时暂停 / 继续 / 停止**：服务端已有进度保留，再次开始自动续跑。
- **逐页核验与持久化**：完成后重新读取每个视频页面确认「已完成」；课程和进度缓存在本机，下次启动即可看到。
- **隐私优先**：会话仅保存在本机，用 Windows DPAPI 加密，日志、状态、清单不包含 Cookie 或视频签名 token。

> **范围说明**：本工具只处理视频活动的后台观看进度，不提交章节小测、不修改成绩。平台页面规则（2026-12：105 个视频，完成 30 个视频得成绩1满分；5 次章节小测为成绩2；总评 = 成绩1×50% + 成绩2×50%）以课程方最新说明为准。请遵守学校学术诚信与课程要求。

## 📥 下载使用

前往 [Releases](https://github.com/Yuhiko495/liru-watcher/releases/latest) 下载：

- `LiRuWatcher-v2.0.0-win64.exe` — 单文件 Windows 10/11 64 位版本（约 9.6 MB）
- `LiRuWatcher-v2.0.0-win64.exe.sha256` — 校验文件

1. 确保电脑已安装 Google Chrome。
2. 双击 `LiRuWatcher-v2.0.0-win64.exe`。程序会在后台启动仅限本机访问的界面服务，并用 Chrome 打开可视化学习面板。
3. 首次使用点击「打开 Chrome 登录」，在弹出的专属 Chrome 窗口内完成统一身份认证；应用会自动读取并加密保存会话、刷新课程。
4. 在「学习面板」确认勾选的含视频课程，点击「开始后台学习」。
5. 在右侧「实时学习监控」或「视频明细」查看进度；关闭学习面板页面后，后台进程会在约 15 秒内自动退出并保存状态。

> 发布版使用已有的 Chrome 显示界面；源代码运行时还可选择 pywebview 原生窗口（`python run.py`）。如果 Chrome 不是默认浏览器，可把程序打开的本地地址复制到 Chrome；建议将 Chrome 设为默认浏览器以获得一键体验。

## 🖥 从源码运行

环境：Windows 10/11、Python 3.10+、Google Chrome。

```powershell
git clone https://github.com/Yuhiko495/liru-watcher.git
cd liru-watcher
python -m pip install -r requirements.txt
python run.py
```

源代码模式使用 pywebview（Edge WebView2）原生窗口；打包后的单文件版使用 Chrome + 本机回环桥接，不依赖 .NET / pythonnet。

## 🧠 计分与协议（v2.0）

| 平台行为 | 程序处理 |
| --- | --- |
| 每个视频页面显示「我的播放进度」「我的观看时长」「已完成/未完成」 | 解析 `fsresource-media-title`、`num-bfjd`、`num-gksc`、`tips-completion` |
| 单次进度上报 `time` 最大约 59 秒，60 会被忽略 | 单次最多 59 秒；目标秒数 `ceil(视频时长) + 1`；末次上报 `finish=1, progress=100` |
| 同一视频有冷却；不同视频冷却相互独立 | 每项独立 `next_ready = 成功时间 + 本次秒数 + 1s`，未增长则退避重试 |
| 已开启完成跟踪的课程以「已完成」为准 | `tracked == true` 时只有服务端返回「已完成」才算完成，并最终逐页复核 |
| 部分课程没有完成标记，只返回百分比 | 自动识别为 untracked；达到 100% 且已发送结束标记即视为完成 |
| 禁止同时观看多个视频仅由前端提示 | 采用与原生播放器相同的同源 AJAX 协议串行上报，为每个视频生成唯一 `unique` |
| `fsresource` 也承载课件、PPT、音频 | 只把存在 `playerdata`、可读取 HLS 时长且非音频扩展名的项目认定为视频 |

### 实测示例（开发账号）

- 5 门已选课程 → 3 门含视频 → 105 + 23 + 39 = **167 个视频**
- 军理课 105 个视频在一轮真实运行中全部达到「已完成」，1453 次成功上报，0 次无效拒绝
- 其他视频课程发现后默认不强迫用户开始；是否执行由用户勾选并点击按钮决定

## 🗂 项目结构

```text
liru-watcher/
├─ run.py                     # 入口（源码 pywebview；冻结版 Chrome 界面壳）
├─ liru_app/
│  ├─ moodle.py               # 会话、AJAX 协议、页面解析
│  ├─ session.py              # DPAPI + 专属 Chrome CDP 登录会话
│  ├─ catalog.py              # 课程发现、视频识别、HLS 时长
│  ├─ engine.py               # 后台并发调度、限速、暂停/续跑、核验
│  ├─ controller.py           # 应用状态机与 UI 快照
│  ├─ desktop.py              # pywebview 桌面壳 / 冻结版分派
│  └─ browser_shell.py        # Release 用本机回环 HTTP 桥接
├─ web/                       # 纯 HTML/CSS/JS 界面（无外部 CDN）
├─ assets/                    # 应用图标
├─ packaging/                 # PyInstaller spec 与 Windows 版本信息
├─ scripts/build_windows.ps1  # 一键构建 Windows 单文件版
└─ tests/                     # unittest：解析、加密、目录、引擎、控制器
```

## 🔐 数据与隐私

默认数据目录：`%LOCALAPPDATA%\LiRuWatcher`

| 文件 | 内容 |
| --- | --- |
| `session.dpapi` | Windows DPAPI 加密的会议 Cookie，仅当前 Windows 用户可解密 |
| `catalog.json` | 最近一次同步的公开课程/视频标题、时长、进度（无凭据） |
| `app.log` | 运行日志（无 Cookie） |
| `ui-profile/` / `webview/` / `chrome-profile/` | Chrome / WebView 本地缓存 |

清除本机会话：界面左下角「清除登录」。云端课程进度不受影响。

## 🛠 开发、测试与构建

```powershell
python -m pip install -r requirements-dev.txt
python -X utf8 -m unittest discover -s tests -v
powershell -ExecutionPolicy Bypass -File .\scripts\build_windows.ps1
```

测试覆盖：进度页面解析（跟踪/未跟踪/非视频）、DPAPI 加密往返、目录扫描与时长缓存、59 秒上限、冷却重试、多视频并发、鉴权失效、暂停/继续/停止、控制器快照与持久化等。

## ⚠️ 免责声明

本项目仅供技术研究与个人学习效率辅助。使用者应自行确认其使用方式符合学校规定、课程要求及所在地区法律；因使用或误用造成的任何后果由使用者自行承担。平台接口或页面结构可能更新，如失效请提交 Issue 或自行调整解析逻辑。

## 📄 License

[MIT](LICENSE) © 2026 Yuhiko495
