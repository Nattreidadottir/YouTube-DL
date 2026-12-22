# 视频下载器 v1.3.0（PySide6 + 原生透明 Liquid Glass）· 接手与移植说明（HANDOFF）

> **v1.3.1（2026-12-22）修复补丁**：macOS 原生窗口阴影会给透明玻璃窗口的边缘（尤其圆角）合上一圈 1px 近黑描边。`app/platform_utils.py` 的 `_mac_attach_glass` 已改为 `nswin.setHasShadow_(False)`（边缘改由 `NSGlassEffectView` 自带高光棱线界定）。**聚焦相关性**：该瑕疵在窗口为 key / 应用聚焦时最明显——是一圈偏离玻璃轮廓、圆角不同的较粗黑边（用户截图即此状态）；失焦时收缩为紧贴边缘的 1px 细线，在复杂桌面上不易察觉但仍是阴影产物。关闭原生阴影后聚焦/应用内失焦/应用失活三种状态均无描边（已逐一截图对照）。除此之外 v1.3.1 与 v1.3.0 代码相同；下文正文中出现的 “v1.3.0” 均指这一版本系列。

> **读者**：拿到本压缩包、在另一台电脑上接手本项目的 AI Agent（以及操作它的用户）。
> **原工作区**：`/Users/nattreidadottir/Documents/Agent通用工作区/YouTube-DL`（macOS 27.3 / Apple Silicon）
> **功能冻结时间**：2026-12-21；**打包时间**：2026-12-21
> **版本历史**：v1.0.0 扁平深色 Tk 界面 → v1.1.0 Tk 自绘液态玻璃 → v1.2.0 Tk 折射/动效增强 → **v1.3.0 去掉内置极光壁纸，UI 层重写为 PySide6 透明窗口 + 系统原生玻璃（macOS 27 `NSGlassEffectView`）**。
> **改版存档点**（均不随交接 ZIP 附带，位于工作区 `.archive/`，各含 `RESTORE.md` 一键回退）：
> - `.archive/v1.2.0-2026-12-21/`：v1.3.0 之前的 v1.2.0（Tkinter + Pillow 折射版，macOS `.app` + 源码 + Windows 应用代码）
> - `.archive/v1.1.0-2026-12-21/`：v1.2.0 之前的 v1.1.0
> - `.archive/v1.0.0-2026-12-20/`：玻璃改版之前的 v1.0.0（含旧交接 ZIP）
> 文件名：`YouTube-DL-Portable-Kit.zip`（解压后得到单个 `YouTube-DL/` 目录）

> **⚠️ v1.3.0 架构变更，先读这一段**：应用界面已从 Tkinter **整体重写为 PySide6（Qt 6.12）+ 原生透明玻璃**。现在窗口是**真实透出桌面的无边框透明窗口**，不再有任何内置壁纸/极光图；macOS 27 上底层挂的是 Apple 官方 `NSGlassEffectView`（系统实时模糊/折射/边缘高光）。因此本文件中 **§4.7、§4.8 的 Tk/Pillow 折射实现，以及散落在 §5–§8 中关于 Tkinter / Tcl / Pillow 折射 / Tk 测试 / Tk 打包的描述均为 v1.2 历史记录**，仅供对照；**当前实现请看新增的 §4.9、§4.1 的 `qt_canvas.py` 行、§2 的 v1.3 行与 §7 末尾第 28–36 条**。v1.2.0 的完整源码与文档保存在 `.archive/v1.2.0-2026-12-21/source/`。

---

## 0. 先看这里（TL;DR）

这是一个 **Python + PySide6（Qt 6）桌面 GUI** 工具：用户粘贴 YouTube 或哔哩哔哩链接，界面内完成「解析 → 选清晰度/帧率 → 选输出格式 → 下载 → 生成单一可播放文件」。所有耗时工作在后台线程，主线程只做 UI；启动只出现一个窗口，无终端/控制台。**v1.3.0 起界面层不再是 Tkinter**（v1.2 及以前才是），Qt 负责窗口、控件宿主、原生输入框/对话框与文字绘制，业务引擎与进程管理不变。

**界面（v1.3.0，真实透明 + 原生 Liquid Glass）**：窗口是一个**无边框、逐像素透明**的 PySide6 `QWidget`（900×980 逻辑像素，圆角 34），底层由系统原生材质提供真实的“桌面在玻璃后面”效果——**macOS 27：`NSGlassEffectView`（style=Regular，深色外观 DarkAqua，`effectIsInteractive=True`）**，实时模糊、折射、边缘高光都是系统渲染；旧 macOS 回退 `NSVisualEffectView`；Windows 尝试 `SetWindowCompositionAttribute` 亚克力，失败时仍保持逐像素透明（桌面可见、无模糊）。**不再生成/内置任何极光壁纸或背景图**：`app/glass_ui.py` 只画半透明叠加层（面板暗染+白色通透渐变+镜面边框+投影、按钮/胶囊/行/输入框外壳等 RGBA 贴图）与 Qt 原生文字/输入框。保留了 v1.2 的全部交互：按钮弹簧按压（1.04 鼓起/0.99 回弹）、分段指示器阻尼弹簧、指针跟随镜面高光、清晰度行错峰上浮、分P弹窗材质化展开、聚焦光环、进度动画；并遵循系统“降低动态效果 / 降低透明度”（后者隐藏原生玻璃、改画不透明深色圆角底并把面板/按钮变成近不透明）。窗口无系统标题栏：右上角自绘最小化（–）与关闭（✕）玻璃按钮，按住顶部空白/标题区域可拖动窗口；无原生菜单栏，右键任意空白处弹出「关于 / 退出」，右键 Cookie 按钮可「清除 Cookie」。**右下角显示版本号 `v1.3.0`**（标题栏、关于、Info.plist 同步）。实现细节见 §4.9，存档点见 §10。

**三种输出格式**（界面「输出格式」三个按钮，选择会记住到 `settings.json` 的 `output_format`，首次默认 `h265`）：

| 模式 | key | 行为 | 典型输出 |
|------|-----|------|----------|
| 原格式 · 不转码 | `original` | 原始视频/音频流 `-c copy` 无损封装为单个文件，**不重新编码** | `.mp4`（mp4 流）/ `.webm`（webm+webm/opus 流）/ `.mkv`（混合容器回退） |
| H.265 · MP4 | `h265` | 硬件优先的快速转码，保持原分辨率/帧率，按质量（CRF/QP）而非目标码率 | `.mp4`（`hevc/hvc1`） |
| H.264 · MP4 | `h264` | 硬件优先的快速转码，保持原分辨率/帧率，按质量（CRF/QP）而非目标码率 | `.mp4`（`h264/avc1`） |

接手时请先记住 5 件事：

1. **不要破坏验收契约**（第 1 节）：无论哪种模式，输出必须是**单一、完整、可直接播放**的文件（视频 + 音频在同一个文件内），不允许分段、音画分离或让用户自行合并；不提供分辨率/码率等高级选项。
2. **不要给 yt-dlp 设置全局自定义 `http_headers` / User-Agent**（第 7 节）：会让哔哩哔哩直接抽不出格式；目前只有缩略图下载单独用 UA。
3. **源码以 `app/` 为准**，`dist/YouTube-DL.app` 与 `dist/YouTube-DL-Windows/` 是构建产物；改完源码必须同步/重打包，否则运行的仍是旧代码。
4. **macOS 已实际验证通过（v1.3.0：`PySide6 + NSGlassEffectView` 真透明窗口，窗口底图=真实桌面/后方窗口；B 站三模式功能回归 `ALL PASS`；`tools/liquid_glass_test.py --all` 全过；拖动/弹窗定位、最小化/恢复、降低透明度截图检查均过；YouTube 本轮仍因本机网络到不了 youtube.com 未重跑，见 §2）；Windows 包（内置 Python + PySide6 + ffmpeg + yt-dlp，625 MB）只在 macOS 上交叉组装并做过静态校验，尚未在真实 Windows 上启动过**——这是最高优先级待办（第 8 节）。Windows 侧 Qt 平台插件/亚克力回退/无边框拖动/透明窗口是首次真机重点。
5. **如实汇报**：不要声称 Windows 已实测或 YouTube 本轮已实测，除非你真跑过并贴出结果。

快速入口：

- **在 Windows 上**：直接双击 `dist/YouTube-DL-Windows/Start YouTube-DL.vbs` 验证现有包；只改 `app/*.py` 时，把改过的文件复制到 `dist/YouTube-DL-Windows/app/` 即可，无需重装运行时（见 §6.2）。若只改了 `qt_canvas.py/glass_ui.py/main.py/platform_utils.py` 也属于这一类。
- **在 macOS 上**：`./build_app.sh` 重新生成 `dist/YouTube-DL.app`（510 MB，含 PySide6 348 MB + PyObjC）；运行 `python3 app/main.py` 可直接调试（**需要 Python 3.13**；`vendor/` 已附带 PySide6 6.12.1 / Pillow 13.0.0 / pyobjc 13.1 的 cp313 arm64 轮子，`import PySide6.QtWidgets, PIL` 能过即可；PySide6 6.12 的 macOS 轮子最低要求 macOS 14）。
- **读完至少读**：§1 需求、§4 架构、§6 命令、§7 雷区、§8 Windows 验证清单。

---

## 1. 需求与验收契约（不可回退）

| # | 要求 |
|---|------|
| R1 | GUI 输入框粘贴视频链接；在 GUI 中完成解析、选择、下载、封装/转码、进度与错误提示。 |
| R2 | 自动解析并展示视频标题，以及该视频**全部可用的（清晰度 × 帧率）组合**，可任选其一后下载。 |
| R3 | 下载完成后必须生成**单一、完整、可直接播放**的本地文件；不得交付分段文件、音画分离文件或需要用户自行合并的文件。 |
| R4 | 支持三种输出：**原格式（不转码，只做无损封装）**、**H.265 MP4**、**H.264 MP4**。原有“统一 H.265”收紧为可选模式之一，首次默认仍为 H.265 以保持向后兼容。 |
| R5 | 启动时只显示一个 GUI 窗口，**不得额外弹出终端或控制台窗口**（macOS 的 `.app` 与 Windows 的 `pythonw.exe` + `.vbs` 都是为此）。 |
| R6 | 不需要多开：重复启动要检测已运行实例（含异常残留的进程/锁），避免创建第二个实例，并尽量激活已有窗口。 |
| R7 | 关闭时清理自身派生的子进程、下载任务和后台任务，不留下后台残留（含临时目录、运行记录）。 |
| R8 | 支持哔哩哔哩（含多分P：`?p=N` 与分P切换）与 YouTube。 |
| R9 | **所有转码都是不涉及分辨率和码率转换的快速选项**：不缩放、不改帧率、不设置目标码率表；界面**不提供**分辨率、码率等高级选项。 |
| R10 | 原格式模式必须“纯粹保留原格式”：不解码、不重编码，视频流与音频流原样 `-c copy` 封装；下载完成即得到最终文件。 |
| R11 | 界面采用 Liquid Glass 液态玻璃美学：圆角矩形/胶囊按钮、半透明磨砂整体感；格式切换、链接输入框、解析按钮等交互元素为透明玻璃质感并支持动画；界面右下角显示当前版本号；改版前保留可回退的存档点。 |
| R13 | 整窗真实透明、**不要内置极光壁纸**：窗口必须直接透出真实桌面/后方窗口（不能再用自绘背景图伪装）；macOS 27 用系统原生 Liquid Glass（`NSGlassEffectView`）提供实时模糊/折射/边缘高光；Windows 透明窗口 + 亚克力/逐像素透明回退；其余功能（解析/三模式输出、动效、可访问性、单实例、清理）不得回归。 |
| R12 | Liquid Glass 特指 Apple 在 macOS/iOS 最新系统中引入的设计语言（英文原名 Liquid Glass）：按官方规范复查并补齐**动态效果**与**玻璃折射特效**——透镜折射（lensing，而非仅高斯磨砂）、高光随几何/运动（指针）响应、按压与切换的弹性/材质化动效、可访问性（降低动态效果 / 降低透明度）。拒绝只做静态毛玻璃。 |

**验收时检查输出**：
- `h265`：视频流 `codec_name=hevc`、`codec_tag_string=hvc1`；音频 `aac`；容器含 `mp4`。
- `h264`：视频流 `codec_name=h264`、`codec_tag_string=avc1`；音频 `aac`；容器含 `mp4`；分辨率/帧率与所选源一致。
- `original`：扩展名与所选流的“原始容器组”一致（mp4/webm，混合都不可用时 mkv）；视频/音频编码与源流一致（例如 VP9+Opus → `.webm` 仍是 `vp9/opus`；H.264+AAC → `.mp4` 仍是 `h264/aac`）。
- 时长与源一致、文件可完整播放；取消/失败后输出目录无半成品且 `tmp/` 为空。

---

## 2. 当前完成度

| 模块 | 状态 | 证据 / 验证方式 |
|------|------|-----------------|
| **v1.3 真透明窗口 + 原生 Liquid Glass（macOS 27）** | ✅ macOS 实测（全屏截图检查） | `app.attach_native_backdrop()` 返回 `nsglass`：把 Qt 的 QNSView 包进 `NSGlassEffectView`（Regular / DarkAqua / cornerRadius 32 / interactive）。全屏截图显示窗口内直接透出后方彩色窗口与桌面：色块被系统实时模糊/折射，文字与控件叠在玻璃之上清晰可读；不再调用/生成极光壁纸（`render_scene`、`_wallpaper`、SDF 折射网格已删除）。窗口尺寸 900×980，无边框圆角 34 |
| **v1.3 自绘窗口控制 / 拖动 / 右键菜单** | ✅ 实测 | 右上角 – / ✕ 玻璃按钮（QTest 真实点击）：`showMinimized()` 进入最小化、`showNormal()` 恢复；按住顶部空白拖动经 `plat.move_window` 原生移动 NSWindow，`winfo_rootx/rooty` 同步更新，随后的分P弹窗出现在 `win_root + select 右下 + 6` 精确位置（实测 856,797）；右键菜单含「关于 视频下载器 v1.3.0」「退出」，Cookie 启用时另有「清除 Cookie」 |
| **v1.3 PySide6 界面交互自测** | ✅ `tools/liquid_glass_test.py --all` 全过 | 默认模式（真实 QTest 按压/点击 + 同步悬停）：按钮悬停 glare 显示；按压峰值 scale 1.04、释放最低 0.99、稳定 1.0；分段悬停 ghost+glare、点击弹簧过冲约 2.3–2.4px 并到位；焦点光环淡入/隐藏；7 行列表显现 job 启动→归零、真实点击选行、滚轮 top 0→1；分P弹窗高度 122→152、点选 P3 后 index=2；`--reduced` 子进程：按压不缩放无 glare、分段即时到位、无 reveal/ring/progress/popup 任务、弹窗直接完整高度 |
| **v1.3 功能回归（B 站三分P）** | ✅ `tools/gui_flow_test.py --skip-youtube` ALL PASS（51s，Qt 窗口 `backdrop=nsglass`） | 输出与 v1.2 逐字节一致：原格式 14,146,999 B（h264/avc1/aac/mp4，292.416s）、H.264 23,227,898 B（640×360）、H.265 18,106,861 B（hevc/hvc1/aac/mp4，640×360）；取消后 `tmp/` 空、无残留 ffmpeg；关闭后 `run.json` 不存在。本机代理偶发瞬断（一次 `RemoteDisconnected`、一次 `SSL UNEXPECTED_EOF`），重跑即通过（非代码问题） |
| **v1.3 降低透明度（macOS）** | ✅ 截图 + 实测 | `YTDL_REDUCE_TRANSPARENCY=1`：不挂原生玻璃，画不透明深色圆角底 + 面板 alpha≈234–242 + 按钮实色深底；白色文档/彩色背景截图中文字对比清晰；`backdrop=opaque` |
| **v1.3 应用包（macOS）** | ✅ 已构建并验证（510 MB） | `dist/YouTube-DL.app` 启动日志 `start v1.3.0 backdrop=nsglass`，窗口「视频下载器 v1.3.0」900×980；`open dist/YouTube-DL.app`（LaunchServices）与直接运行启动器均正常；ad-hoc `codesign --verify --deep --strict` 通过；单实例第二进程约 3s 退出且只留 1 个实例、关闭后 `run.json` 清除、`tmp/` 空 |
| **v1.3 Windows 便携包** | ⚠️ 仅静态校验（625 MB，未在真实 Windows 运行） | `vendor/` 白名单组装：`yt_dlp` + `PIL`（win pyd）+ `PySide6`（win `.pyd`、`plugins/platforms/qwindows.dll`、Qt6 DLL/框架）+ `shiboken6`（`Shiboken.pyd`、DLL）；无 macOS `objc/AppKit/...`、无 `*.dylib`；`app/*.py` 与源码 MD5 一致；`pythonw.exe` + VBS（ASCII CRLF）；`dist/YouTube-DL-Windows.zip` 233 MB。**Qt/DWM 亚克力/透明窗口在 Windows 上的实际表现待真机验证** |
| **v1.3 已知未做** | ⚠️ | Windows 真机未跑；YouTube 网络不可达未重跑；Windows 亚克力未验证（失败会退回逐像素透明、无模糊）；旧 macOS（<26）只有 NSVisualEffectView 回退而非 NSGlassEffectView（未在本机触发过）；`Increase Contrast` 未接入样式 |
| 原格式模式（B 站，实测） | ✅ macOS 实测 | `gui_flow_test.py --skip-youtube`：P3 360p24 → `[P3 360p24 原格式].mp4`，14,146,999 B，`h264/avc1/aac/mp4`，时长 292.416s 与源一致 |
| H.264 模式（B 站，实测） | ✅ macOS 实测 | P3 360p24 → `[P3 360p24 H.264].mp4`，23,227,898 B，`h264/avc1/aac/mp4`，640×360 未缩放 |
| H.265 模式（B 站，实测） | ✅ macOS 实测 | P3 360p24 → `[P3 360p24 HEVC].mp4`，18,106,861 B，`hevc/hvc1/aac/mp4`，640×360 未缩放 |
| WebM/Opus 原格式封装（合成流） | ✅ 本地实测 | 合成 640×360 VP9 视频 + Opus 音频 → `_remux` → `.webm`，probe 为 `vp9/opus/matroska,webm` |
| progressive（音视频合一）修复（合成流） | ✅ 本地实测 | 合成 `prog.mp4` → H.264/H.265（AAC copy），合成 `prog.webm`（VP9+Opus）→ H.264 + AAC，均有音频流 |
| HDR HEVC 质量模式（合成） | ✅ 本地实测 | 640×360 p010le → `hevc_videotoolbox -q:v 60 -profile:v main10` 输出 `Main 10 / yuv420p10le / hvc1` |
| Liquid Glass 界面 v1.2：透镜折射场景（macOS） | ✅ 本地实测（截图检查） | `render_scene` 约 2.2s（App 初始化约 2.7s）；5 块面板边缘把光带弯折/挤压并带色散，中心轻微磨砂；输入框胶囊外圈折射、内部 `#131a2a` 与 Entry 无缝；按钮从场景采样后折射 + 染色 + 镜面边框；截屏逐区检查文字清晰、无裁切 |
| 指针跟随高光与按压弹性（v1.2） | ✅ 合成事件 + 截图实测 | `tools/liquid_glass_test.py --all`：悬停按钮 glare 显示；按住 parse 按钮 scale 峰值 1.04、稳定 1.04、释放回落最低 0.99、最终 1.0；高光位置随指针坐标量化切换；截图确认按下时内部变亮、按钮略微鼓起 |
| 分段控件弹簧 + 幽灵高光 + 指针高光（v1.2） | ✅ 合成事件 + 截图实测 | 悬停未选中胶囊：ghost/glare 显示；点击后弹簧滑动带过冲（实测约 1.7px 采样峰值）并停在目标、文字渐变/bold/提示/主按钮/`settings.json` 同步；截图确认指针处有高光 |
| 行显现 / 弹窗材质化 / 聚焦光环（v1.2） | ✅ 合成事件实测 | 7 行清晰度 `set_items` 立即排 `_reveal_job`、约 0.5s 后归零（行错峰上移）；分P弹窗高度 4 项从单项高度增长到 152px 后可选 P3 并关闭；输入框聚焦光环淡入/失焦隐藏 |
| 可访问性：降低动态效果 / 降低透明度（v1.2） | ✅ 实测 | `YTDL_REDUCE_MOTION=1`（以及 `--all` 子进程）下：按压 scale 恒 1.0、无 glare/bounce job、分段即时到位无 `_job`、无行显现 job、光环直达、进度即时且不确定态无 tick、弹窗直接完整高度且无 `_popup_job`；`YTDL_REDUCE_TRANSPARENCY=1` 截图：面板深色磨砂不透光带、白玻璃按钮为不透明深底且文字清晰 |
| 版本号与存档点（v1.2） | ✅ | 窗口标题「视频下载器 v1.2.0」、右下角 `v1.2.0`（带 1px 暗影）、关于对话框、Info.plist 1.2.0；`.archive/v1.1.0-2026-12-21/` 保存 v1.2 之前的 v1.1.0，`.archive/v1.0.0-2026-12-20/` 保存 v1.0.0 |
| GUI 三模式切换与持久化 | ✅ macOS 实测 | 依次点击三个按钮：按钮样式/提示/主按钮文案变化，`settings.json` 保存 `output_format`；H.265 默认 |
| 哔哩哔哩单 P / 多 P 解析与切换 | ✅ macOS 实测 | 解析 `BV15dCizXEmN?p=2`，4 个分 P，切到 P3 后 `active_url` 带 `?p=3`，文件名含 `[P3 ...]` |
| 取消 / 正常关闭清理 | ✅ macOS 实测 | 取消 1080P 任务后 `tmp/` 为空、无残留 ffmpeg；退出后 `run.json` 不存在 |
| 重复启动/单实例、异常残留清理 | ✅ macOS 实测（v1.2 复测 + 修复挂起 bug） | v1.2 测试时发现：本机 System Events 自动化权限提示会让第二实例的 `osascript` 挂起，原 `_run_quiet` 用 `subprocess.run(capture_output=True, timeout=…)` 在 kill 后仍等管道 EOF → 第二实例不退出。已改为 `Popen(DEVNULL)+独立进程组+超时 killpg`（单次 ≤1.2s，总最坏约 3.4s）：第二实例约 5s 内退出、仅 1 个 Python 实例、无 osascript 残留；残留 ffmpeg 清理沿用上一轮验证（按 `pid_executable` 校验后终止） |
| YouTube 解析与 H.265 下载 | ⚠️ 上一轮实测；本轮网络不可达未重跑 | 上一轮 `aqz-KE-bpKQ` 360p 48MB `hevc/hvc1/aac/mp4`；本轮本机访问 `youtube.com` TLS 连接失败（`curl` 亦失败，非代码原因），`gui_flow_test.py` 用 `--skip-youtube` 跑完 B 站部分 |
| YouTube 原格式（WebM/Opus） | ⚠️ 仅合成流验证 | 逻辑同 B 站分支，差别只在 `aid_raw` 选 webm 音轨与容器判定；待网络可达后用 `gui_flow_test.py` 全量复测 |
| Cookies 导入（B 站 1080P+/会员） | ⚠️ 逻辑完成，匿名 1080P 实测；付费 Cookie 未实测 | 界面右上角 `Cookie` 按钮 / 文件菜单 |
| macOS 应用包（历史 v1.2.0） | 🗄 已归档 | 完整快照在 `.archive/v1.2.0-2026-12-21/YouTube-DL.app`；v1.3.0 的包见上表 |
| Windows 便携包（历史 v1.2.0） | 🗄 已归档 | 应用代码在 `.archive/v1.2.0-2026-12-21/Windows-app/`；v1.3.0 的包见上表 |
| 直播 / 会员 / 年龄限制 / 地区限制 | ❌ 不可用或被降级 | 见 §9 |
| **v1.2 Tk 界面行（以下带 v1.2 的界面/动效/可访问性/版本行是历史记录）** | 🗄 历史 | v1.2 的 Tk+Pillow 折射实现已存档，当前代码不再包含 `render_scene/_wallpaper/Image.MESH` 等；仅当回退 `.archive/v1.2.0-2026-12-21/` 时才有效 |

> `.workbuddy/memory/2026-12-11.md`、`.workbuddy/memory/2026-12-20.md`、`.workbuddy/memory/2026-12-21.md` 随包附带，可与本文互相印证。
>
> **v1.2 功能回归（macOS，与 v1.1 输出逐字节一致）**：`YTDL_NO_PREWARM=1 python3 tools/gui_flow_test.py --skip-youtube` → `ALL PASS`（48s）：B 站 `BV15dCizXEmN` P3 360p24，原格式 14,146,999 B（h264/avc1/aac/mp4）、H.264 23,227,898 B（640×360）、H.265 18,106,861 B（hevc/hvc1/aac/mp4，640×360）；取消与关闭清理通过；`tmp/` 清空、`run.json` 不存在。

---

## 3. 压缩包内容

```
YouTube-DL/
├── HANDOFF.md                  ← 本文档（先读）
├── build_app.sh                ← macOS .app 打包脚本
├── build_windows.sh            ← Windows 便携版组装脚本（在 macOS/Linux/Git Bash 上运行）
├── app/                        ← 全部应用源码（唯一事实来源）
│   ├── main.py                 ← 应用入口（Qt）：QApplication/QtCanvas 启动、App 逻辑、指针/拖动/窗口控制、单实例/生命周期
│   ├── qt_canvas.py            ← Qt 轻量画布层：QPainter 图元引擎（兼容原 Tk Canvas API）+ QTimer 调度器 + Photo(QPixmap)
│   ├── glass_ui.py             ← Liquid Glass 视觉层 v1.3：半透明叠加层（面板/按钮/输入框/弹窗）与自绘控件/弹簧动效（无内置壁纸）
│   ├── engine.py               ← 解析、清晰度组合、逐流下载、无损封装、H.265/H.264 转码、RunRegistry
│   ├── platform_utils.py       ← 跨平台差异层（锁、清理、激活窗口、路径、字体、DPI）
│   └── assets/                 ← icon.png / icon.icns / icon.ico / icon.iconset/
├── bin/                        ← macOS arm64 静态 ffmpeg / ffprobe 9.1（含 libx264/libx265/h264_videotoolbox/hevc_videotoolbox）
├── vendor/                     ← macOS 用依赖：yt-dlp 2026.12.6 + Pillow 13.0.0（PIL/）+ PySide6-Essentials 6.12.1（PySide6/ 348MB）+ shiboken6 + pyobjc 13.1（objc/、AppKit/、Foundation/、Cocoa/ 等；仅 macOS）
├── vendor_win/                 ← Windows 用依赖（仅供 Windows 打包）：Pillow 13.0.0 + PySide6-Essentials 6.12.1 win_amd64 + shiboken6 win_amd64（含 PySide6/plugins/platforms/qwindows.dll）
├── packaging/
│   └── Info.plist              ← macOS Bundle 配置（Bundle ID com.local.ytdl.h265，显示名“视频下载器”，版本 1.2.0）
├── tools/
│   ├── make_icon.py            ← 生成 icon.png / .icns / .iconset（图标仍写 H.265，未改）
│   ├── make_ico.py             ← 由 icon.png 生成 Windows icon.ico
│   ├── gui_flow_test.py        ← Qt 版 GUI 全流程自测（三模式 + 分P + 取消 + 关闭清理；支持 --skip-youtube）
│   └── liquid_glass_test.py    ← Qt 版液态玻璃自测（不联网，QTest 真实点击/按压）：弹性按压/跟随高光/弹簧指示器/行显现/弹窗展开 + 降低动态效果模式（--all 两种都跑）
├── dist/
│   ├── YouTube-DL.app/         ← 已构建 macOS 应用包（依赖本机带 tkinter 的 Python 3，见 §5.2）
│   └── YouTube-DL-Windows/     ← 已构建 Windows 便携版（整个目录直接拷到 Windows 使用）
│       ├── Start YouTube-DL.vbs          ← 无控制台启动器（双击它）
│       ├── Create Desktop Shortcut.vbs   ← 可选：创建桌面快捷方式（快捷方式名 Video Downloader.lnk）
│       ├── app/ bin/ vendor/ python/     ← 应用、ffmpeg、yt-dlp、自带 Python 3.13.18
│       └── （不含 Python 的 Lib/site-packages、测试、PDB、include、libs 等）
├── .workbuddy/memory/          ← 实现备忘（2026-12-11.md、2026-12-20.md、2026-12-21.md）
└── .archive/v1.0.0-2026-12-20/ ← 玻璃改版前存档点（源码 + 旧 .app + 旧交接 ZIP + RESTORE.md；不随交接 ZIP 附带）
    .archive/v1.1.0-2026-12-21/ ← v1.2 折射/动效增强前存档点（源码 + 旧 .app + Windows 应用代码 + RESTORE.md）
    .archive/v1.2.0-2026-12-21/ ← v1.3 Qt+原生透明重写前存档点（完整 Tkinter 版源码/文档/.app/Windows 应用代码 + RESTORE.md）
```

说明：

- 打包交接 ZIP 时**省略** `dist/YouTube-DL-Windows.zip`（与 `dist/YouTube-DL-Windows/` 内容重复的二次压缩包）、`.build-cache/`、`.archive/`、所有 `__pycache__`、`.DS_Store`、`._*`，以及 ZIP 自身。需要 Windows 单包时：`cd dist && rm -f YouTube-DL-Windows.zip && zip -qr -X YouTube-DL-Windows.zip YouTube-DL-Windows`（不要用 `ditto -c -k`，会混入 `__MACOSX`/`._` 文件）。
- `dist/YouTube-DL.app` 内的 `Contents/Resources/app|bin|vendor` 与源码目录一致（已比对 MD5），但**改完源码后要重新运行 `./build_app.sh`**。
- 原工作区的 `~/Applications/YouTube-DL.app` 是安装副本，不在压缩包内。

---

## 4. 架构与数据流

### 4.1 文件职责

| 文件 | 职责 |
|------|------|
| `app/main.py` | v1.3.0 Qt 版入口：`main()` 先 `prepare_process` → `acquire_instance`（重复则激活已有窗口退出）→ 清理残留/旧缩略图 → `QApplication(sys.argv[:1])` → `QtCanvas(900×980)` → `App(window)` → `window.show()` → `attach_native_backdrop()` → 写启动日志（`backdrop=nsglass|nsvisual|win_acrylic|opaque|none`）→ `qapp.exec()`。`App` 逻辑与 v1.2 相同（解析/分P/下载/模式/设置/错误/退出、`_poll` 每 80ms 取 Engine 事件队列），界面部分改为：`GlassLineEdit`（QLineEdit 兼容层）+ `LineVar`、`_on_press/_on_motion/_on_release/_on_wheel/_on_context` 作为 QtCanvas 回调、右上角 `btn_min/btn_close`、头部拖动（`plat.move_window`）、右键菜单（Cookie 清除/关于/退出）、`QFileDialog/QMessageBox/QDialog/QMenu`、`QShortcut`（Quit/Close）。`APP_VERSION="1.3.0"`；可访问性 `YTDL_REDUCE_MOTION=1`/`YTDL_REDUCE_TRANSPARENCY=1` 仍可强制。 |
| `app/glass_ui.py` | v1.3.0 视觉层（见 §4.9）：`Layout`（900×980 基准，新增 `win_close/win_min` 与 `window_radius=32`）、透明叠加层生成 `_panel_overlay` / `_field_overlay` / `_make_popup_photo` / `_make_button_photo` / `_opaque_backdrop`、`Assets`（Photo=QPixmap：`panel/field_overlay/opaque_backdrop/popup_panel/button/segment/track/row/chip/focus_ring/glyph/thumb_*/progress_*/glare`）、控件 `GlassButton`（弹性缩放+跟随高光）、`SegmentControl`（阻尼弹簧+幽灵/跟随高光）、`FormatList`（错峰上浮）、`GlassSelect`（`_PopupCanvas(QtCanvas, Qt.Popup)` 材质化展开）、`ProgressView`、`ThumbView`、`CanvasLabel`；**已删除 v1.2 的 `render_scene/_wallpaper/_build_lens_mesh/_refract_rgb/_panel_material` 等内置壁纸与 MESH 折射代码**。 |
| `app/qt_canvas.py` | v1.3.0 新增：`Scheduler`（QTimer 实现 after/after_cancel）、`Photo`（QPixmap 包装，`.width()/.height()`）、`pil_to_qpixmap/to_photo`、`qfont_of`（Tk pt→Qt px ×4/3）、`QtCanvas(QWidget)` 轻量图元引擎：兼容原 Tk Canvas 的 `create_image/text/line/rectangle/oval`、`coords/move_item/itemconfigure/itemcget/delete/tag_raise/tag_bind/bbox/configure(cursor=)`、`after/after_cancel`、`winfo_rootx/rooty`、`clipboard_get` 等；`paintEvent` 用 QPainter 抗锯齿绘制图片/文本/线/椭圆/矩形；鼠标事件转成带 `x/y/x_root/y_root` 的对象回调 App（`on_motion/on_leave/on_press/on_release/on_wheel/on_context`，双击也触发 `on_press`；右键 `contextMenuEvent` 也触发 `on_context`）；支持 `popup=True` 作为 `Qt.Popup | FramelessWindowHint | NoDropShadowWindowHint` 顶层透明弹窗。 |
| `app/engine.py` | `Engine`：后台线程任务 + 事件队列。解析（`extract_info`）、切换分P（不联网，复用解析结果）、逐流下载（原生 raw info + 每流独立 `YoutubeDL` 实例）、按模式分流（`_remux` 无损封装 / `_encode` 快速转码）、ffprobe 校验。`RunRegistry`：把子进程 `pid+exe` 记录到 `run.json`，启动时清理残留。 |
| `app/platform_utils.py` | 平台层：原有单实例（macOS `flock` / Win Mutex）、激活已有实例（`_run_quiet` 用 Popen+DEVNULL+进程组限时强杀，修过 osascript 挂起）、进程清理/Job Object、路径/字体/打开定位等；可访问性 `prefers_reduced_motion/transparency/increase_contrast`。**v1.3 新增**：`apply_window_backdrop(window, radius)`（macOS `_mac_attach_glass`：包 `NSGlassEffectView`，缺失时回退 `NSVisualEffectView`；Windows `_win_attach_acrylic`：SetWindowCompositionAttribute 亚克力）、`set_backdrop_visible(window, bool)`、`move_window(window, x, y)`（macOS 直接改 NSWindow.frame；其他平台 `window.move`）、`window_visible_origin(window)`；`ui_font()` 改为 QFontDatabase 查询（不再依赖 Tk）。 |
| `build_app.sh` | macOS 打包：复制源码、`bin/`、`vendor/`、图标、`Info.plist` 到 `dist/YouTube-DL.app`，生成 `Contents/MacOS/YouTube-DL` 启动脚本（搜索 Python、设置 `PYTHONPATH`、重定向日志），并 ad-hoc `codesign`。 |
| `build_windows.sh` | Windows 便携版组装：下载并解压 python-build-standalone 与 BtbN ffmpeg 到 `.build-cache/`，裁剪后复制到 `dist/YouTube-DL-Windows/`，生成 ASCII CRLF 的 VBS 启动器与快捷方式脚本。 |
| `tools/gui_flow_test.py` | Qt 版端到端 GUI 自测（需要联网）：`QApplication` + `QtCanvas` + `App`，`pump` 改为 `QApplication.processEvents()` 循环；断言与 v1.2 相同（YouTube 可选、B 站分P切换、三模式输出校验、取消、关闭清理、`--skip-youtube`）。 |
| `tools/liquid_glass_test.py` | Qt 版不联网交互/可访问性自测：默认模式用 `QTest.mousePress/mouseRelease/mouseClick` 驱动真实 Qt 鼠标事件（按钮弹簧按压 1.04/0.99、分段点击过冲、列表选行、分P弹窗展开与点选），悬停用 `app._on_motion(SimpleNamespace)` 同步断言（原因见 §7 第 35 条）；`--reduced` 子进程验证降低动态效果全部关闭动画；`--all` 依次跑两者；结束时还原 `settings.json` 的 `output_format`。 |
| `tools/make_icon.py` / `make_ico.py` | 生成 macOS / Windows 图标（已生成好，仅在改图标时需要；图标上仍是 “H.265” 字样，属历史遗留，不影响功能）。 |

### 4.2 解析流程（`Engine._parse_worker`）

1. 对 B 站链接先 `resolve_short_url`（`b23.tv` 用 UA 跟随跳转拿最终 URL）；记录原始 `?p=`；B 站解析前用 `strip_part_param` 去掉 `p`，避免 yt-dlp 只返回单 P。
2. `YoutubeDL(self._common_opts(url)).extract_info(url, download=False)`。
   - `_common_opts`：`quiet/no_warnings/noprogress`、`ffmpeg_location`、`cachedir`、`retries=3`、`fragment_retries=3`、`socket_timeout=25`、`concurrent_fragment_downloads=4`、`noplaylist = not is_bilibili(url)`；有 Cookie 时传 `cookiefile`。**不设置 `http_headers`**。
3. 若 `_type == "playlist"`（B 站多 P、或带播放列表的链接）：
   - 过滤有 `formats` 的条目；为空则取第一条的 `webpage_url/url` 再单独 `extract_info`。
   - 否则为每个条目生成 `_part_entry`（`label` 形如 `P3 · 标题片段`，去掉总标题和 `P1` 之类的冗余字样），按请求的 `?p=N` 选中对应条目，`active_url` 取条目的 `webpage_url`（回退用 `_build_part_url`）。
4. 单个视频则 `active_url = info.webpage_url`。
5. `_build_combos(info)` 生成清晰度/帧率组合列表（见 §4.3），`status`（解析完成）→ `meta` → `formats` 事件发给 UI；若多 P 先发 `parts`。
6. `Engine.select_part(index)` 不联网，直接换 `parts[index]` 并重建组合、重发 `meta/status/formats`。GUI 同时把地址栏改成 `engine.active_url`，保证下次下载/刷新针对正确的 P。

### 4.3 清晰度/帧率组合算法（`_build_combos`）

- 取视频流：排除无 `vcodec`、无 `height`、`protocol` 非 `http/https`（排除 mhtml 等）的格式；按「仅视频」与「带音频（progressive）」分组。优先有体积信息的 `video_only`。
- 音频池：仅音频格式；去掉 `format_id` 含 `-drc` 的；得到干净列表 `audios`。
  - **转码用音轨 `best_audio` → `aid`**：优先 `m4a` 且 `acodec` 含 `mp4a`，取 `tbr/abr` 最高者；否则最高码率音频。
  - **原格式用音轨 `raw_audio` → `aid_raw`**：若视频容器是 `webm`，优先从 `audios` 里挑 `ext` 为 `webm/weba` 的最高码率者（通常是 Opus），这样视频+音频可原样封装为 `.webm`；没有匹配或视频非 webm 时退回 `best_audio`。progressive 格式无独立音轨，`aid_raw=None`。
- 分组键：`(显示高度, 帧率)`。高度用短边并 `normalize_height` 归一（B 站 718/1078 → 720/1080；容差约 3.5% 或 2px）；无 fps 按 30。横屏取短边；竖屏不做旋转处理。
- 同组内选代表：`tbr × 编码系数` 最大者，系数 `vp9/vp09=1.0, avc1=0.98, av01=0.94, hev1/hvc1=0.86, 其他 0.9`。
- 估算体积：`filesize` 或 `filesize_approx`；没有且有时长与 `tbr` 时按 `tbr*1000/8*duration`；若需另下音频再加音频估算。列表按 `(height, fps)` 降序。
- 组合字段：`height, real_height, duration, fps, width, codec, hdr, dynamic_range, size, vid, v_tbr, vext, aid, aext, a_codec, a_tbr, a_channels, aid_raw, aext_raw, a_codec_raw, has_audio`。有独立音频时 `aid` 非空；`has_audio=True` 表示视频流本身自带音频（progressive）。

### 4.4 下载与输出流水线（`Engine._download_worker`）

所有临时文件在 `<SUPPORT>/tmp/<run_id>/`（随机 10 位 hex），成功、失败、取消后都在 `finally` 中 `shutil.rmtree(run_dir)`。

1. 重新 `extract_info(active_url, download=False, process=False)` 拿**未经处理**的 raw info（避免解析后 URL 过期）。
2. 逐流下载 `_download_stream`：独立 `YoutubeDL`，`format=fmt_id`，`paths.home=run_dir`，`outtmpl="%(id)s.%(format_id)s.%(ext)s"`，进度 hook 检查取消标记并抛 `DownloadCancelled`；再 `ydl.process_ie_result(copy.deepcopy(raw), download=True)` 直接下载该流。**不要让 yt-dlp 自己 merge**。
   - 音轨选择：`audio_id = (combo.aid_raw or combo.aid) if mode == "original" else combo.aid`。
   - 视频流进度 0.02→0.50（有音频时）/0.65（无音频），音频流 0.50→0.66。
3. 文件名前缀：`sanitize_filename(title)` + `[P{n} ]{height}p{fps} `，分 P 才带 `P{n} `。输出目录 `out_dir.mkdir(parents=True, exist_ok=True)`。
4. **按模式分流**：

   **A. `original`（原格式 · 不转码）**
   - 容器判定 `remux_container(vext, aext)`：把 `mp4/m4v/mov/m4a` 归为 `mp4` 组、`webm/weba` 归为 `webm` 组；无音频时用视频组（非 mp4/webm 回退 `mkv`）；两边同组且为 mp4/webm 时用该容器；否则 `mkv`。`vext` 取 `combo.vext`（回退已下载视频后缀），`aext` 取已下载音频文件后缀。
   - 文件名 `... [{...} 原格式].{ext}`；临时输出 `run_dir/remux.{ext}`。
   - `_remux`：`-i video [-i audio]` → `-map 0:v:0`，有独立音频 `-map 1:a:0`、无独立音频但 `combo.has_audio` 时 `-map 0:a:0?` → `-c copy`（**没有任何重编码参数**）→ mp4 时若是 HEVC 源加 `-tag:v hvc1`，并 `-movflags +faststart`；webm 用 `-f webm`；其余 `-f matroska`；加 `-metadata title=...`。
   - 校验：视频流存在；mp4 时 `format_name` 以 `mov` 开头，webm/mkv 时含 `matroska`/`webm`；有音频时 `acodec` 非空。

   **B. `h265` / `h264`（快速转码，质量模式）**
   - 文件名 `... [{...} HEVC].mp4` / `... [{...} H.264].mp4`；临时输出 `run_dir/encoded.mp4`。
   - 音轨映射：独立音频 `-map 1:a:0`；progressive 源 `-map 0:a:0?`（本轮已修复以前 progressive 会丢音频的问题）。
   - 音频策略：源音轨（`combo.a_codec`，progressive 时取视频流 acodec）是 AAC（`mp4a*`/`aac`）时 **`-c:a copy`**；否则转 AAC（`-b:a 160k`，`audio_channels>2` 用 256k）。
   - 视频编码器（**没有缩放滤镜、没有 `-b:v` 目标码率**；`-fps_mode passthrough` 保持原帧率；`-pix_fmt yuv420p`、bt709；仅 H.265 + HDR 源使用 `p010le` + `main10` + bt2020/smpte2084，H.264 对 HDR 源转为 8-bit SDR/bt709）：
     - **H.265**：macOS `hevc_videotoolbox -allow_sw 1 -q:v 60 -profile:v main|main10` → 失败回退 `libx265 -preset fast -crf 24 -profile:v ... -x265-params log-level=error[:hdr 参数]`；Windows `hevc_nvenc -preset p4 -tune hq -rc constqp -qp 24 -profile:v ... -spatial-aq 1` → 失败回退 `libx265`。`-tag:v hvc1`。
     - **H.264**：macOS `h264_videotoolbox -allow_sw 1 -q:v 62 -profile:v high` → 失败回退 `libx264 -preset veryfast -crf 21 -profile:v high`；Windows `h264_nvenc -preset p4 -tune hq -rc constqp -qp 21 -profile:v high` → 失败回退 `libx264`。`-tag:v avc1`。
   - 公共输出：`-movflags +faststart`、`-metadata title=...`、`-f mp4`。
   - 校验：`vcodec` 为 `hevc`/`h264`；`format_name` 以 `mov`/`mp4` 开头；有音频时 `acodec` 非空。
   - 进度与日志：ffmpeg 走 `-progress pipe:1 -nostats`，逐行解析 `out_time_us` 映射 0.66→0.985；stderr 写 `run_dir/ffmpeg.log`，失败读末尾 12 行作为 `EngineError.detail`；硬件失败自动回退软件，并在状态栏提示。

5. 校验通过后才 `unique_path(out_dir / name)` 定最终名（重名追加 ` (2)` 等），`shutil.move` 到输出目录，发 `done` 事件（`path/size/duration/width/height/mode/summary/vcodec/acodec`）。任何 `EngineError` 发 `error`；取消发 `cancelled`。

> 原来的 `BITRATE_TABLE` 与按源码率收敛的码率逻辑已**在本轮删除**：现在的 H.265/H.264 不看码率表，只用质量参数；界面与引擎均无分辨率/码率等高级参数。

### 4.5 UI ↔ Engine 事件桥

- `Engine.events` 是 `queue.Queue`；每条事件为 `(op, kind, data)`。`op` 是任务代号（`_launch` 时自增）；`App._poll` 每 80ms 排空队列，**只处理 `op == self.op`** 的事件，旧任务迟到事件直接丢弃。
- `kind`：`status`（文本，可带 progress）、`parts`（多 P 标签 + index + total）、`meta`（title/uploader/duration/height/thumb/site/part_index/part_total）、`formats`（combos 列表）、`progress`（value 0~1、text、speed、eta）、`phase`（阶段文字）、`done`（输出信息，含 `mode/summary/vcodec/acodec`）、`error`（message/detail）、`cancelled`。
- 输出格式选择：`App.mode` 取 `settings.get("output_format")`，只接受 `original/h265/h264`，否则回退 `h265`。界面由 `gui.SegmentControl` 绘制并动画；点击回调 `_on_segment_change(key)` → `_apply_mode(key, animate=False)`（只落盘并刷新提示/主按钮文案）；外部/测试调用 `App.set_mode(mode)` → `_apply_mode(mode, animate=True)` 会触发指示器滑动。`MODE_INFO` 的 `chip/action/hint` 文案保持不变（测试断言 `btn_action.cget("text") == MODE_INFO[mode]["action"]`）。导出时 `start_download()` 调 `engine.download(sel, out_dir, self.mode)`。下载/解析中分段控件、按钮、输入框禁用。完成状态栏显示 `完成 · {大小} · {时长} · {summary}`（`原格式` / `H.265 MP4` / `H.264 MP4`）。
- 缩略图走独立 daemon 线程 + `Engine.thumb_queue`，主线程轮询时把已下载的图交给 `ThumbView.show(path)`（`thumb.W/H` 仍为 148×92 逻辑尺寸，`_load_thumb` 以 2 倍尺寸 296×184 请求缩略图）。缩略图存 `<SUPPORT>/thumbs/thumb-*.png`，由 ffmpeg 缩放/裁剪产生；worker 子进程也登记到 `RunRegistry` 并在 shutdown 时 `_kill_aux`。
- 错误提示都在 GUI 内：状态文字变红；有详细 stderr 时底部明细行变「查看错误详情 →」，点击弹窗显示日志；未捕获异常写 `<SUPPORT>/crash.log`（Windows 同时 `MessageBoxW`）。

### 4.6 平台差异层对照（`platform_utils.py`）

| 能力 | macOS (`IS_MAC`) | Windows (`IS_WIN`) |
|------|------------------|--------------------|
| 支持目录 | `~/Library/Application Support/YouTube-DL` | `%LOCALAPPDATA%\YouTube-DL` |
| 日志 | `~/Library/Logs/YouTube-DL.log`（启动器重定向） | `<支持目录>/app.log`（`log_path()`）；`crash.log` 在支持目录 |
| 默认输出 | `~/Downloads/YouTube-DL` | `%USERPROFILE%\Downloads\YouTube-DL` |
| 单实例 | 对 `instance.lock` 做 `fcntl.flock(LOCK_EX\|LOCK_NB)`，写入 pid | 命名 Mutex `Local\YouTubeDL.H265.SingleInstance`（`ERROR_ALREADY_EXISTS=183` 视为已有实例），另写 `instance.pid` |
| 激活已有实例 | `osascript` 把 pid 对应进程置前 + `tell application id "com.local.ytdl.h265" to activate` + 系统通知 | `EnumWindows` 按 pid 找可见顶层窗口 → `ShowWindow(SW_RESTORE)` + `SetForegroundWindow`；找不到则 `MessageBoxW` 提示 |
| 子进程创建 | `start_new_session=True`（独立进程组，便于整组杀） | `creationflags=CREATE_NO_WINDOW(0x08000000)\|CREATE_NEW_PROCESS_GROUP(0x200)` + `STARTUPINFO(STARTF_USESHOWWINDOW, SW_HIDE)`；主进程初始化 Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE=0x2000`），每个 ffmpeg/缩略图子进程 `AssignProcessToJobObject` |
| 终止进程 | `killpg(pgid, SIGTERM/SIGKILL)`，非组长则单杀；`terminate_pid` 用 `SIGKILL` | `taskkill /PID <pid> /T /F`（`CREATE_NO_WINDOW`） |
| 读取进程可执行路径 | libproc `proc_pidpath`（ctypes） | `OpenProcess(QUERY_LIMITED_INFORMATION)` + `QueryFullProcessImageNameW` |
| 外观 | 仓库层不处理标题栏 | `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)` 回退 `SetProcessDpiAwareness(1)`；`SetCurrentProcessExplicitAppUserModelID("com.local.ytdl.h265")`；DWM 深色标题栏属性 20/19；字体 `Microsoft YaHei UI → Microsoft YaHei → Segoe UI`（macOS 用 `PingFang SC → Helvetica Neue → Helvetica`） |
| 打开/定位 | `open` / `open -R` | `os.startfile` / `explorer /select,<path>` |
| 应用图标 | `iconphoto` + `Info.plist` 的 `icon.icns` | `root.iconbitmap(default=icon.ico)`（仅当 `assets/icon.ico` 存在） |
| 可访问性偏好（v1.2） | `defaults read com.apple.universalaccess reduceMotion / reduceTransparency / increaseContrast`（超时 1.5s，失败按 False） | `SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION=0x1042)` 取反判“降低动态效果”；`HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize\EnableTransparency==0` 判“降低透明度”；`SPI_GETHIGHCONTRAST(0x0042)` 检测高对比度 |

单实例流程：`main()` 一开始 `acquire_instance()`；拿不到锁就看 `lock.pid` 并 `plat.activate_instance(pid)`，然后**直接 return 退出**。拿到锁后在 `App` 构造里才做 `RunRegistry.cleanup_stale(SUPPORT)` 和清理旧缩略图（`thumbs/thumb-*`）。

清理流程：`on_close()` → `engine.shutdown()` → `_cancel.set()`、`_kill_proc(force=True)`、`_kill_aux()`、join 工作线程（≤2s）、`_purge_temp()` 清空 `<SUPPORT>/tmp`、`RunRegistry.clear()`（删 `run.json`）→ `root.destroy()`。信号处理 `SIGTERM/SIGINT/SIGHUP` 也走 `engine.shutdown()` 后 `os._exit(0)`。

`RunRegistry`：`run.json` 结构 `{"children": [{"pid": int, "exe": str}, ...], "pid": os.getpid()}`；读改写都在 `RunRegistry._lock` 下；`cleanup_stale` 只处理同时有 `pid` 与 `exe` 的条目，用 `plat.pid_executable(pid)` 对比真实路径（`normcase(realpath(...))`），**不匹配就跳过（防 PID 复用误杀）**；匹配才 `terminate_pid`；然后删 `run.json` 并清空 `tmp/`。

### 4.7 Liquid Glass 界面层（`app/glass_ui.py`，v1.2.0 · 折射 + 动效版）

> 设计依据（英文原版）：WWDC25 Session 219 *Meet Liquid Glass*（Dynamics 1:29 / Adaptivity 6:00 / Principles 10:31）、HIG *Materials* → Liquid Glass（regular / clear 变体、压暗层、可访问性）、*Applying Liquid Glass to custom views* / `glassEffect(_:in:)` / `GlassEffectContainer` / `GlassEffectTransition.materialize|matchedGeometry`、HIG *Motion* 与 *Pointing devices*（lift / highlight、指针与触控差异）。Apple 未公开任何折射/弹簧数值，下面所有参数均为本项目自定的近似值，只为观感与稳定性服务，不要当成官方常量引用。

**总体结构（与 v1.1 相同的硬约束）**：整窗只有一个 900×980 逻辑像素的 `tk.Canvas`（`resizable(False,False)`，不缩放窗口）。`render_scene(W,H,L,s)` 先烘焙静态底图（壁纸 + 玻璃面板 + 输入框胶囊），`App._build_ui` 再把 `scene` 交给 `A.set_backdrop(scene)`（1x RGB），之后按钮/分P胶囊生成材质时采样它做“背后的画面”；原生 `tk.Entry` 嵌在输入框胶囊里，占位 `tk.Label` 压在 Entry 之上；其余文字全部是 Tk Canvas 文本（Retina 清晰、**不把文字画进 PIL 图**）。

**1) 壁纸 `_wallpaper(W,H,s)`（v1.2 重做，为折射提供可弯折的细节）**
- 深色纵向渐变底 `(6,9,19)→(9,14,28)`；6 个大色域光晕（左上珊瑚红、右上玫瑰、右中靛蓝、左中蓝、左下青、右下暖橙，alpha/位置比 v1.1 更靠外更饱和，从玻璃边缘透出）。
- 4 条**流动光带** `_ribbon_layer`：控制点经 `_catmull`（Catmull-Rom）采样 460 段；在 2x 图层上逐点画圆（0.35→1 两端收细）→ `GaussianBlur(glow_sigma*s*SS)` 柔光晕 + 一条更细更亮的白化亮芯 → 降采样到 1x。位置：y≈0.21–0.34（珊瑚→粉→紫→蓝）、y≈0.63–0.73（青→蓝→紫→粉）、y≈0.83–0.91（橙→粉→紫）、左侧纵向 x≈0.10–0.34（粉白→粉→蓝）。它们穿过面板边缘，被折射后能明显看到弯折/挤压。
- 18 个散景光斑（半径 4–26px，颜色取自光带色系，`GaussianBlur(r*0.22)`），多贴近左右/上下边缘。
- 中央暗雾椭圆 `(5,8,18,92)`（比 v1.1 的 112 淡，让光带透出来）、斜向柔光带 `(190,210,255,18)`、暗角（`radial_gradient * 0.40`）、噪点（`Image.blend(rgb, noise, 0.02)`）。
- 性能：新版 `render_scene` 约 **2.2s**（壁纸+4 条 2x 光带约 1.2s，面板折射三通道约 0.6s，其余为滤镜/合成/降采样），App 初始化约 **2.7s**。

**2) 透镜折射（lensing）核心：`_sdf_rrect` / `_build_lens_mesh` / `_refract_rgb`**
- 用圆角矩形有向距离 `_sdf_rrect(x,y,w,h,r)`（内负外正）判断像素是否在边缘“斜面带”内：`inset = -sdf`，`0 < inset < bezel`。
- `_build_lens_mesh(W2,H2,r2,ox,oy,bezel2,depth2,cell,strength,power=2)` 把凸面玻璃边缘写成 Pillow `Image.MESH` 的四边形列表：
  - 在形状局部坐标内按 `cell`（2x 空间）划分网格，顶点位移 `disp = -normal * depth * strength * (1 - inset/bezel)^2`（法线由 SDF 有限差分得到，位移朝形状**内部**，越靠边缘越强；中心平坦不位移）——对应“透镜把背景向边缘压缩/放大”的观感。
  - **两个坑**：① 每个 mesh 项的 dest bbox 必须是**整数**且要加上 `ox, oy` 偏移（`((ox+x0, oy+y0, ox+x1, oy+y1), quad)`），否则整块图会被画到左上角、面板区域只剩黑色；② `Image.transform(..., Image.MESH, ...)` 对 mesh 未覆盖的像素填黑（RGB）而非保留原图，所以必须用**整张带 padding 的裁剪图**做 transform、mesh 只覆盖面板/胶囊区域，再按 `ox, oy` 裁回；`quad` 顺序为 NW, SW, SE, NE。
- `_refract_rgb(crop2, W2, H2, r2, ox, oy, bezel2, depth2, cell, dispersion, power)`：做 3 次 mesh transform，强度分别 `1+dispersion`、`1.0`、`1-dispersion`，取 R/G/B 通道合并 → 边缘轻微**色散**（真实玻璃对不同波长的折射率差）。`Image.Resampling.BILINEAR`。

**3) 面板材质 `_panel_material` + `_glass_panel_layer`**
- `_panel_material(wp1, rect, radius, s, bezel, depth, blur, dispersion, cell=7, sat=1.14, brighten=1.03)`：从 1x 壁纸裁 `rect` 外扩 36·s 的框 → 升到 2x → `_refract_rgb` → `GaussianBlur(max(0.6, blur*s*SS))`（中心轻微磨砂，blur 以逻辑像素给出）→ `ImageEnhance.Color(sat)` / `Brightness(brighten)` → 裁回面板 2x 区域转 RGBA。
  - `REDUCE_TRANSPARENCY=True` 时：`blur≥6`、`sat=1`、`brighten=0.92`，并与实色 `(13,18,33)` 混合 78%（更磨砂更不透明）。
- `_glass_panel_layer`：折射底 → 深色底染（v1.2 新增：`(7,10,22,46)→(9,13,26,68)` 纵向渐变，保文字对比；降低透明度模式下不叠）→ 白通透渐变（上 40 / 下 10，降低透明度 26/8）→ 冷色微调 → 左上椭圆镜面高光（26·s 模糊，alpha 28）→ 底部内阴影 → 圆角遮罩 → 对角线镜面边框（左上白 172 → 右下 46，宽约 1.6·s·2px）→ 顶部内侧高光线（白 62，仅上半）→ 外投影（下移 11·s，黑 126，模糊 20·s·SS）。返回带 pad 的图层。
- `render_scene` 里 5 块面板的折射参数（逻辑像素）：`url` (bezel 24 / depth 16 / blur 1.8 / disp 0.07)、`info` (26/18/2.2/0.05)、`list_panel` (28/20/2.2/0.05)、`mode` (22/16/1.8/0.06)、`dock` (28/20/2.2/0.05)。大面板的 bezel/depth 更大 → “越大越厚、折射越明显”。

**4) 输入框 `_bake_field`（v1.2 改为可折射胶囊）**
- 用 `_panel_material(..., bezel=18, depth=12, blur=1.1, dispersion=0.09, cell=6, sat=1.22, brighten=1.08)` 生成胶囊折射玻璃；然后在内侧 inset `(10·s, 7·s)` 处用圆角矩形（半径 `(h/2-7s)·SS`，1px 高斯软边）填入统一色 **`#131a2a`**（降低透明度模式为 `#171f32` 并更加不透明），保证原生 `Entry`（`bg/disabledbackground=self.field_bg`，位于 x+18、高 30 居中）的矩形背景与胶囊内部无缝融合；外圈 8–10px 的可见玻璃带保留折射 + 上缘高光带（只落在外圈 y<iy，不进入 Entry）+ 底部内阴影带 + 镜面边框（白 176→52）。返回值仍是 `field_bg` 十六进制色，Entry 与占位 Label 的 `bg` 都用它。

**5) 按钮材质 `_make_button_photo(w,h,radius,kind,state,s,backdrop=None,bx=None,by=None,scale=1.0)`**
- 有 `backdrop` 且非降低透明度：裁按钮外扩 `pad/2+14s` 的场景（1x）→ 2x → `_refract_rgb`（胶囊区，bezel=`min(h*0.42,15s)·SS`，depth=`min(h*0.34,11s)·SS`，cell 7s，dispersion 0.09）→ 轻磨砂（0.9·s·SS 高斯）→ 饱和度 ×1.22 → 叠 kind 专属暗底（glass `(5,9,20,54)`、accent `(44,6,18,30)` 等）→ `state=="disabled"` 再压暗 `(5,9,20,124)`（让灰字可读）→ 叠 `_button_style` 的纵向染色渐变 top/bot → 顶部玻璃高光（gloss）→ pressed 内阴影 → 圆角遮罩 → 镜面边框（btop→bbot 对角渐变）→ 外发光/投影（随缩放后的胶囊位置画）→ 合成到带 pad 的画布。
- `scale`（0.9–1.12）：胶囊在固定画布内以中心缩放（画布尺寸不变，布局不抖）；先按未缩放几何采样透视，再 `resize` 到 `sw2×sh2` 后叠染色/高光/边框。`state=="disabled"` 不再生成缩放帧（实际总是 1.0）。
- 无 `backdrop`（分段指示器 `Assets.segment` 调用）：沿用纯染色渐变材质；`REDUCE_TRANSPARENCY=True` 时不再采样场景，改用不透明底：glass `(18,25,42,234)`、accent `(196,52,86,246)`、danger `(150,40,58,238)`、green `(26,96,64,224)`，且白玻璃不再增亮（boost=0），彩色按钮 +22 不透明度，保证白字对比。
- `_button_style`/`_text_color`/`_button_pad` 仍是样式唯一来源（glass/accent/danger/green × normal/hover/pressed/disabled）。

**6) 指针跟随高光 `_make_glare_photo` + `Assets.glare(w,h,r,ix,iy,strength)`**
- 高光是一张与控件同尺寸的 RGBA 图：以 `(ix*w, iy*h)` 为中心的径向光斑，`radial_gradient` 反转后按 `(1-v/255)^2.1` 衰减、乘以圆角形状遮罩、峰值 alpha `≈0.66*strength*255`，白 RGB；`ix` 量化到 6 档（0.08–0.92）、`iy` 量化到 2 档（0.2/0.8 附近）并存 `Assets.cache`，指针在控件内移动时只切缓存图，不实时重绘。
- 各控件使用强度：`GlassButton` hover 0.72 / pressed 1.12；`SegmentControl` 未选中 chip 0.64；`GlassSelect` 0.74。高光图项都在文字图项之下创建（文字保持最上层），按钮/分P在 `_apply`/`set_hover` 更新坐标与可见性；`REDUCE_MOTION=True` 时不显示跟随高光。

**7) `GlassButton`（弹性按压 + 内部点亮）**
- Canvas 项顺序：`img_item`（带 pad 的按钮图）→ `glare_item`（rect 大小）→ `txt_item`（居中文本；pressed 时下移 1px）。
- `set_hover(on, x=None, y=None)` 记录指针位置并显示/更新 GLARE；`press(x,y)` 记录按压点 → 状态切 `pressed`（染色更深、内阴影、glare 1.12）→ `_bounce_to(1.04, response=0.20, damping=0.52)`；`release(x,y)`：若在按钮内先执行 `command()`，按钮仍可用则 `_bounce_to(1.0, response=0.34, damping=0.42)`（带一次向下回弹）；若在按钮外释放则只回弹不触发命令。
- `_bounce_to`：半隐式欧拉积分弹簧 `a = -w0²(x-target) - 2ζw0·v`（`w0=2π/response`，每 16ms tick 内 3 个子步，`dt` 上限 0.028s），显示值量化到 **0.01** 并夹在 [0.97,1.07]（每档一张缓存图：`Assets.button(..., rect=rect, scale=scale)`，key 含 rect 位置与 scale；量化避免每帧生成新图）；当 `|x-target|<0.0012 且 |v|<0.05` 时落到精确值（1.0 或目标）并停止。`set_enabled(False)` 取消动画并复位 `_scale=1.0`；`cancel_animation()` 给 `on_close` 用；`REDUCE_MOTION=True` 时不做缩放也不排动画。
- 量化帧的首次生成约 20–26ms/张，所以 `App._schedule_prewarm()` 在启动 1.6s 后空闲时（`after(24)` 逐张）为 6 个按钮预生成 hover/pressed 的 0.99–1.05 帧（`btn_action` 额外预生成 `danger`，`btn_cookie` 额外预生成 `green`，`btn_parse` 为 accent）。预热约 5.3s（全部完成约 6.9s），期间单帧最大间隔约 107ms（仅启动空闲时）；`YTDL_NO_PREWARM=1` 或 `--no-prewarm` 可关闭（测试用）。若未预热且缺帧，按压动画仍可运行，只是该档首次切换会多等 20ms 左右。

**8) `SegmentControl`（阻尼弹簧 + 幽灵高光 + 指针高光）**
- 组成不变：`track_item`（玻璃轨道）→ `ind_item`（accent 胶囊）→ `ghost_item`（悬停未选中项的 ghost hover 胶囊）→ `glare_item`（悬停 chip 内的跟随高光）→ 3 个文本项。`_place_indicator` 保持层级（ind 在 track 上、ghost 在 ind 上、glare 在 ghost 上）。
- `_animate_to_index` 改为**阻尼弹簧**：`w0 = 2π/(0.24 或距离>1.2·cw 时 0.30)`，`ζ=0.74`（理论过冲约 3.2%，最近 chip 约 4–5px；15ms tick，3 子步半隐式欧拉），位置连续浮点，`_place_indicator` 每帧移动；每帧 `_apply_texts()` 按文本项到指示器中心距离在 `_UNSEL→_SEL` 插值颜色并在 k>0.5 时切 `font_bold`；`|x-target|<0.12 且 |v|<1.2` 时吸附到目标并清 `_job`。`REDUCE_MOTION` 或距离 <1px 时直接到位不排 job。
- `set_hover(on,x,y)`：记录 `_hover_pos`；悬停非当前 chip 时 `_show_ghost()` 显示 ghost 胶囊、`_show_glare()` 显示该 chip 范围内的跟随高光；悬停当前 chip 或按下时隐藏两者。点击当前 chip 不触发；点击其它 chip → `_animate_to_index` 后回调 `on_change(key)` → `App._apply_mode(key, animate=False)`。
- 禁用：`set_enabled(False)` 清 hover/pressed、隐藏 ghost/glare、把指示器换成 accent disabled 材质、文本变暗。

**9) `FormatList`（错峰上浮显现）**
- 行结构不变（`Assets.row(w,h,state)`：normal/hover/selected 胶囊行底图 + 原生文本 + codec/HDR 胶囊 + 估算体积 + 选中行左侧粉条）。`_redraw` 开头 `_stop_reveal()`，重建 `_row_groups = {i: items}`；`_draw_row(i)` 返回该项的 canvas item 列表（不再自己 `+=` 到 `_items`）。
- `set_items(combos)` → `_redraw` → `select(0)`（触发 on_pick / 重绘）→ `_start_reveal()`：把每个可见行的 item `canvas.move` 下移 `10*s`，随后 16ms tick 内按行序号错峰（`stagger=0.045s`、`dur=0.24s`、easeOutCubic）逐帧把偏移量移回 0，结束清 `_reveal_job`；`select`/`hover`/`wheel` 等任何重绘都会先停掉旧显现（直接以终态重画）。`REDUCE_MOTION` 不排 job。行 hover/点击/双击激活逻辑与 v1.1 相同；滚动仍是整行（`top` 整数），右侧细滚动槽 + 粉色滑块。

**10) `GlassSelect`（分P胶囊 + 材质化弹窗）**
- 主 Canvas 上的胶囊由 `Assets.button(kind, state, w, h, h//2, rect=self.rect)` 生成（悬停/按下/弹窗打开时分别 glass hover / glass pressed / accent normal，同样带折射 + 染色，glare 0.74 在 `img_item` 之上、文字/箭头之下）。
- `_open_popup` 创建 `overrideredirect` 的 `Toplevel`（不透明深色圆角面板底图 + 行 + 当前项粉色圆点 + hover 高亮；因 Toplevel 无透明圆角形状，弹窗本体不做半透明）。v1.2 新增**材质化展开**：初始窗口高度为单行 `pad_y*2+ih`，`after(15)` 逐帧按 easeOutCubic（0.18s）把高度增长到完整高度（顶部固定、向下展开）；`_popup_job` 记录任务，`_close_popup` 先取消再销毁；`REDUCE_MOTION` 直接用完整高度不排 job。
- 点选后 `index` 更新 → `_close_popup` → `_apply` → `on_select(idx)` → 绑定 `<<ComboboxSelected>>`；点击主窗口其它位置 / Esc 收起。
- 兼容接口不变：`current()/configure(values=,state=)/bind/set/get/pack/pack_forget/winfo_ismapped/set_visible/contains/set_hover(on,x,y)/press/release`。

**11) `ProgressView` / `ThumbView` / `CanvasLabel`**
- `ProgressView` 与 v1.1 相同（玻璃槽 + 粉红渐变填充按宽度缓存最多 48 帧；数值 0.16s 缓动；`indeterminate=True` 时带外发光的胶囊光斑 0→1→0 往返，24ms 帧）；v1.2 在 `REDUCE_MOTION` 下：数值直接到位、不确定态为**居中静止光斑**（`_tick` 直接 return，无 `after` 任务）。`set(0.0)` 清空；`ProgressView._job` 在 `on_close` 取消。
- `ThumbView`（148×92 圆角缩略图 + 亮边；占位为玻璃播放键）、`CanvasLabel`（兼容 `configure/cget("text"/"fg")/set_visible/set_cursor/bbox`）未改。

**12) 动效/状态清单（v1.2 最终）**
| 交互 | 视觉/动画 | 参数 |
|------|-----------|------|
| 鼠标移入按钮 / 分P胶囊 | 换 hover 材质（更亮染色、外发光/投影、边框更亮）+ 指针处跟随高光 | glare 0.72（按钮）/0.74（分P） |
| 按钮按下 | 换 pressed 材质 + 内部高光增强 + 弹簧鼓起至 1.04（约 4%） | response 0.20 / ζ 0.52，量化 0.01 |
| 按钮释放 | 回落到 1.0 并带一次小回弹（最低约 0.99） | response 0.34 / ζ 0.42 |
| 分段悬停未选中项 | 出现 ghost 玻璃胶囊 + 指针处跟随高光 | glare 0.64 |
| 分段点击切换 | 胶囊阻尼弹簧滑到目标（轻微过冲约 3.2%），文字颜色连续插值并在越过中线时切 bold；提示/主按钮/设置同步 | w0=2π/0.24 或 0.30，ζ 0.74 |
| 解析完成 / 切分P 出列表 | 可见行错峰从下方 10·s 处上浮到终位 | stagger 0.045s，dur 0.24s，easeOutCubic |
| 点击分P胶囊 | 弹窗从单项高度向下材质化展开到完整高度（0.18s），同时胶囊变 accent | easeOutCubic，15ms 帧 |
| 输入框聚焦/失焦 | 粉色焦点光环 40→75→100 淡入 / 60→28→0 淡出 | 18ms / 26ms 帧 |
| 解析中进度条 | 不确定态往返流动光斑 + 外发光 | 24ms 帧 |
| 下载中进度 | 粉红渐变填充按宽度缓动，右侧百分比与速度/剩余时间 | 0.16s 缓动 |
| 降低动态效果 | 关闭：按压缩放、跟随高光、分段弹簧（即时到位）、ghost 高光、行上浮、弹窗展开、光环渐变、进度缓动/往返（改居中静止光斑） | `REDUCE_MOTION` |
| 降低透明度 | 面板重磨砂（blur≥6）+ 与深色实底混合 78%，不采样场景；按钮改不透明深底/实色（白玻璃不加亮）；输入框内底 `#171f32` | `REDUCE_TRANSPARENCY` |

**13) 窗口与版本**：`APP_VERSION="1.2.0"`；标题栏「视频下载器 v1.2.0」、右下角 `v1.2.0`（`L.version`，下面垫 1px 暗色文本阴影保证在亮壁纸上的对比；右上角「单文件输出 · 无残留」同样加暗影）、关于对话框、`packaging/Info.plist`（1.2.0）四处同步。窗口固定 900×980 逻辑像素；`main()` 先 `root.withdraw()` → `App(root)` → `root.deiconify()` → `lift()/focus_force()`。macOS 保留系统菜单栏的命令（关于/文件→导入 Cookie、清除 Cookie/退出）；Windows/Linux 无菜单栏，Cookie 右键菜单提供「清除 Cookie」。

**14) 渲染/缓存约定**
- 形状/材质类资源一律 2x 绘制后 `LANCZOS` 降采样到逻辑像素；不要往 PIL 图里写文字。
- `Assets` 必须在 `tk.Tk()` 之后实例化；所有 `PhotoImage` 引用保存在 `Assets.cache` 或控件属性中防 GC。`Assets.set_backdrop(scene)` 在 `render_scene` 之后、创建按钮之前调用；不调用时按钮退回纯染色材质（兼容旧测试/单元脚本）。缓存 key：`("btn", kind, state, w, h, r, (rect.x, rect.y) 或 None, scale)`、`("glare", w, h, r, ix, iy, strength)`、`("seg", w, h, r, disabled)`、`("row", w, h, state)`、`("chip", w, h, color)`、`("ring", w, h, r, level)`、`("popup", w, h)`、`("ptrack"...` 等；都包含实际像素尺寸，换缩放 `s` 自动重新生成。
- 动画任务登记与取消：`App._poll_job/_ring_job/_prewarm_job`、`ProgressView._job`、`SegmentControl._job`、`FormatList._reveal_job`、`GlassSelect._popup_job`、`GlassButton._bounce_job`（经 `cancel_animation`）；`on_close()` 逐一取消并把 `_prewarm_state["alive"]=False`。

### 4.8 对照 Liquid Glass 规范的复核结论（v1.2.0 做了什么、还差什么）

| 官方要点（英文原版措辞） | v1.1.0 状态 | v1.2.0 处理 |
|---|---|---|
| *Lensing*：materials “dynamically bend, shape, and concentrate light in real time”（219, 2:29） | 只有 16px 高斯模糊 + 白色渐变（典型 glassmorphism），没有弯折 | 新增 SDF 位移网格折射 + 三通道色散：面板/按钮/输入框边缘把背景向内弯折，中心仅 1.1–2.2px 轻磨砂；壁纸增加光带/散景让折射可见 |
| 越大越厚：“flexes and morphs to larger sizes… deeper shadows and more pronounced lensing and refraction”（219, 6:00） | 所有面板同一模糊半径 | 面板 bezel 22–28 / depth 16–20 明显大于按钮（≤15/≤11）；投影随之 |
| “Highlights that respond to geometry and motion”；“illuminate from within”（219, 10:31） | 静态烘焙高光，hover 只换整张图 | 指针位置量化的镜面高光跟随指针（按钮/分段/分P）；按下时内部高光增强（glare 1.12）并伴随弹性鼓起 |
| 交互的 “gel-like flexibility / scale, bounce, shimmer”（219, 3:51；323, 284） | 仅 pressed 换图 + 文本下移 1px；指示器 easeOutBack 固定曲线 | 按钮弹簧按压/回弹（1.04 鼓起、释放回落至 0.99 后稳定 1.0）；分段指示器改阻尼弹簧（约 3.2% 过冲）；文字颜色连续插值 |
| *Materialize*：不以淡入淡出，而是 “gradually modulating the light bending and lensing”（219, 2:55；Applying Liquid Glass） | 分P弹窗/列表整块瞬间出现 | 分P弹窗从触发胶囊向下材质化展开（0.18s）；清晰度行错峰上浮显现 |
| 自适应与可访问性：Reduced Transparency “frostier and obscures more”；Reduced Motion “decreases intensity… disables elastic properties”（219, 18:53；HIG Materials / Motion） | 未处理系统设置 | `platform_utils` 读取 macOS defaults / Windows SPI+注册表；`REDUCE_MOTION` 关闭弹性缩放、过冲、跟随高光、位移显现、弹窗展开、往返光斑；`REDUCE_TRANSPARENCY` 面板重磨砂+深底混合、按钮不透明化；截屏与 `--reduced` 自测验证 |
| HIG：减少文字对比风险、保持 legibility（Materials：regular 变体 “blurs and adjusts luminosity”） | 面板偏暗但无暗染层 | 面板加 `(7,10,22,46)→(9,13,26,68)` 暗染；禁用按钮压暗 `(5,9,20,124)`；右上/版本号文字加 1px 暗影；小字提亮 |
| “Avoid glass in the content layer / glass on glass”；限制同时使用数量（HIG Materials；Applying Liquid Glass 性能） | 面板内嵌玻璃按钮，属玻璃叠玻璃；5 面板 + 多按钮 | **未改变架构**：本工具是单窗口工具类应用，面板是应用的“功能层”容器，按钮为功能性控件（类似 macOS 分组玻璃工具栏）；继续避免在内容层（列表行文字/缩略图）叠加折射；所有折射是静态预渲染，交互阶段只切缓存图，不实时重算 mesh |
| 透视真实桌面（NSVisualEffectView / 系统实时采样） | 不可（Tkinter 自绘） | **仍未实现**，玻璃折射的是应用自身壁纸；这是 Tk 方案的已知取舍（见 §9），如要做需换渲染架构 |

### 4.9 v1.3.0 当前实现：PySide6 透明窗口 + 原生玻璃（替代 §4.7/§4.8）

> §4.7 / §4.8 描述的是 v1.2 的 Tkinter + Pillow 自绘壁纸/折射方案，仅作历史参考（源码在 `.archive/v1.2.0-2026-12-21/`）。当前代码没有任何内置壁纸、`render_scene`、`Image.MESH` 折射；下面是 v1.3.0 的真实结构。

**背景与决策**：用户要求“整个界面变成透明效果，不要内置极光壁纸”。实测本机 Tk 9.0（macOS 27.3）：`wm attributes -transparent True` + `systemTransparent` 背景不是显示黑色就是整窗（含内容）不可见，只能 `-alpha` 整窗统一半透明，无法逐像素透明；Windows 也只有颜色键硬抠图或统一 alpha。于是 UI 层重写为 **PySide6（Qt 6.12.1）**：无边框 `WA_TranslucentBackground` 窗口提供逐像素透明；macOS 27 上用 **PyObjC 挂 Apple 原生 `NSGlassEffectView`** 作背景（系统实时模糊/折射/边缘高光/交互光效），不再自己模拟；Windows 走 Qt 透明窗口 + DWM 亚克力回退。业务逻辑、Engine、RunRegistry、单实例完全保留。

**依赖与平台**（详见 §5）：macOS 运行需要 Python 3.13 + `vendor/` 里的 PySide6-Essentials 6.12.1（cp313 macosx_14_0 universal2，解压 348 MB，**最低 macOS 14**）、shiboken6、pyobjc-core 13.1 + pyobjc-framework-Cocoa 13.1（`objc`、`AppKit` 等）、Pillow 13.0.0、yt-dlp 2026.12.6；Windows 包用 `vendor_win/` 的 win_amd64 版 PySide6/shiboken6/Pillow（解压约 214+3+14 MB），`vendor/` 里 macOS 专属部分不进入 Windows 包。

**1) `app/qt_canvas.py`（新增，约 460 行）**
- `Scheduler`：用 `QTimer(singleShot)` 实现 Tk 风格的 `after(ms, fn) -> id` / `after_cancel(id)` / `clear()`；异常打印 traceback。`QtCanvas.after/after_cancel` 与 `App.root.after` 都走它。
- `Photo`：包 `QPixmap`，保留 `.width()/.height()`；`to_photo(PIL.Image)` 经 RGBA 字节→`QImage(Format_RGBA8888).copy()`→`QPixmap`（逻辑像素=图片像素，Qt 在 Retina 自动 2x 放大绘制）。`qfont_of((family, size[, "bold"]))` → `QFont.pixelSize = round(size × 4/3)`（对照原机 Tk scaling 1.334：Tk 14pt 与 Qt 19px 等宽等高）。
- `QtCanvas(QWidget)`：主窗口模式 `Window|FramelessWindowHint`；弹窗模式 `Popup|FramelessWindowHint|NoDropShadowWindowHint`；均设 `WA_TranslucentBackground`、`WA_NoSystemBackground`、`setMouseTracking(True)`、`StrongFocus`。
- 图元存储：`_items[id] = _Item(kind, coords, opts)`（image/text/line/rect/oval，`state` hidden/normal，可选 `bindings`），`_order` 为 z 序。兼容方法：`create_image/create_text/create_line/create_rectangle/create_oval`、`coords`、`move_item`（**故意不叫 `move`，否则覆盖 `QWidget.move(x,y)` 导致 `root.move(x,y)` 报错——实际踩过**）、`itemconfigure/itemcget`、`delete`、`tag_raise(item, above)`、`tag_bind`、`bbox`、`configure(cursor=...)`（hand2/pointinghand→PointingHand，xterm→IBeam）、`title`、`update_idletasks`、`focus_set`、`winfo_rootx/rooty`（`mapToGlobal(0,0)`）、`winfo_screenwidth/height`（主屏 geometry）、`clipboard_get`、`destroy`（close）。`update()` 只调 `super().update()`（交给 Qt 合并重绘；不要在 update 里 `processEvents()`，会重入）。
- `paintEvent`：QPainter + Antialiasing/TextAntialiasing/SmoothPixmapTransform，按 `_order` 跳过 hidden 绘制：图片按 anchor（nw/center/w/e/n/s/sw/se/ne）贴 `Photo.pixmap`；文本支持 `anchor` center/w/e/nw/n/sw 与 `width>0` 的 `TextWordWrap`（标题两行换行）；线（round cap/join、stipple 降透明度）；椭圆/矩形填充描边。
- 事件：`mousePressEvent`（左键先派发 `tag_bind("<Button-1>")` 命中文本，再 `on_press`；右键/`contextMenuEvent` → `on_context`）、`mouseDoubleClickEvent`（Qt 双击序列是 press/release/**doubleclick**/release，这里也调 `on_press`，否则列表第二次点击收不到 press）、`mouseReleaseEvent`→`on_release`、`mouseMoveEvent`→`on_motion`、`leaveEvent`→`on_leave`、`wheelEvent`→`on_wheel`（`delta=±120`）。事件对象是 `SimpleNamespace(x, y, x_root, y_root[, delta])`。

**2) `app/platform_utils.py` 新增：原生背景、移动窗口**
- `apply_window_backdrop(window, radius)`：
  - macOS `_mac_attach_glass`：`view = objc.objc_object(c_void_p=int(window.winId()))`（QNSView）→ `nswin = view.window()`；`nswin.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))`（让系统玻璃呈深色，白字可读）；保存 `frame`/`qt_pos`；`content = nswin.contentView()`；`content.removeFromSuperview()`；新建 `container = NSView(frame=content.frame())`；若 `AppKit.NSGlassEffectView` 存在：`bg = NSGlassEffectView(frame=container.bounds())`，`setStyle_(0)`（Regular），`setCornerRadius_(32)`，`setEffectIsInteractive_(True)`，autoresizing `2|16|1|4`，`container.addSubview_(bg)`，`bg.setContentView_(content)`，`content.setFrame_(container.bounds())`，`kind="nsglass"`；否则用 `NSVisualEffectView`（`NSVisualEffectMaterialHUDWindow`、`NSVisualEffectBlendingModeBehindWindow`、`NSVisualEffectStateActive`，layer cornerRadius+masksToBounds）把 content 叠在其上，`kind="nsvisual"`。最后 `nswin.setContentView_(container)`，恢复 `saved_frame`（不恢复窗口会跑到 (0,-980) 等怪位置），`container.setFrame_(nswin.contentView().bounds())`，`setHasShadow_(True)`，`orderFrontRegardless()`，`NSApp.activateIgnoringOtherApps_(True)`；保存 `window._backdrop_view` / `window._backdrop_kind`，返回 kind。
  - Windows `_win_attach_acrylic`：`GetParent(winId)` 取 HWND，`SetWindowCompositionAttribute(WCA_ACCENT_POLICY=19)`，`ACCENTPOLICY{AccentState=4 (ACRYLICBLURBEHIND), AccentFlags=2, GradientColor=0xCC1E100A (ABGR 深色 tint, alpha .8)}`；失败返回 `"none"`（窗口仍逐像素透明，只是无模糊）。
  - 其他平台返回 `"none"`。
- **Qt 位置缓存坑（务必记住）**：换掉 `contentView` 后 `QCocoaWindow` 缓存的位置失效——`window.x()/window.y()` 可能变 `(0,0)` 或 `(0,-height)`，`QWidget.move()` 不生效；但 `window.winfo_rootx()/rooty()`（`mapToGlobal` 走 Cocoa 真实坐标）仍正确。因此：
  - 拖动窗口用 `plat.move_window(window, x, y)`：macOS 直接改 `NSWindow.frame`（`origin.x = x; origin.y = NSScreen.mainScreen().frame().size.height - y - window.frame.size.height; setFrame_display_(frame, True)`）；其他平台 `window.move(x,y)`。
  - 拖动起点用 `(e.x_root - root.winfo_rootx(), e.y_root - root.winfo_rooty())`，`_on_motion` 期间调用 `plat.move_window(root, e.x_root - dx, e.y_root - dy)`；**不要**用 `root.x()`。
  - 弹窗/菜单等屏幕坐标一律用 `winfo_rootx/rooty`；实测移动后分P弹窗位置与 `win_root + select.right/bottom + 6` 完全一致（856,797）。
- `set_backdrop_visible(window, visible)`：控制 `_backdrop_view.setHidden_`（降低透明度用）。

**3) `app/glass_ui.py` v1.3 材质与控件**
- 删除整段场景渲染（壁纸/光带/散景/SDF 位移网格/三通道 MESH 折射/折射面板与输入框/`render_scene`）。保留调色板、`Rect`、`Layout`（新增 `win_close` 30×30 @ `(W-M-30, 23)`、`win_min` 在其左 8px、`head_right` 左移 14px、`window_radius=32`；其余坐标与 900×980 不变）、辅助渐变/遮罩函数。
- `_panel_overlay(rect, radius, s, dark_top=104, dark_bot=128, white_top=36, white_bot=11, gloss=30, shadow=100, border_top=178, border_bot=52, tint=(8,12,24))`：2x 超采样 RGBA → 深色纵向暗染（使亮桌面/白文档上文字可读）→ 白色通透渐变 → 冷色微调 `(120,155,255,5)` → 左上椭圆高光（高斯 26·s）→ 底部内阴影（alpha 40）→ 圆角遮罩 → 对角线镜面边框（178→52）→ 顶部内亮线（64，仅上半）→ 下方投影（黑 100，偏移 10·s，高斯 20·s·2x）→ 降采样为 `(w+68, h+68)` 返回 `(img, pad=34)`。`REDUCE_TRANSPARENCY` 时暗染 234→242、白 18→6、gloss 16。**面板不再有任何背景折射/壁纸，只叠在真实玻璃上。**
- `_field_overlay(rect, s)`：输入框外壳胶囊玻璃（暗染 102→122、白 34→9、边框 184→58、顶内亮线 60）；`_make_popup_photo(w,h,s)`：分P弹窗圆角 16 半透明深面板（236/246 暗染 + 白 22/6 + 边框 150→44）。
- `_opaque_backdrop(W,H,s,radius=32)`：降低透明度模式的不透明深色圆角底（(22,29,48)→(8,12,24)）。
- `_make_button_photo(w,h,radius,kind,state,s,backdrop=None,bx=None,by=None,scale=1.0)`：不再采样任何背景；`_BUTTON_BASE = {glass:(8,12,24,52), accent:(86,10,28,74), danger:(92,12,24,84), green:(6,50,32,64)}` 叠一层深色底（hover −14、pressed +20、disabled +76；`REDUCE_TRANSPARENCY` 时 glass +110、其他 +40），再加原 `_button_style` 的染色渐变（v1.3 把 accent/danger 的 alpha 略降以更通透：accent normal 208/190、hover 228/210、pressed 230/218；danger normal 164/154 等）、顶部 gloss、pressed 内阴影、圆角遮罩、镜面边框、外发光/投影；支持固定画布内的 `scale` 量化帧（按胶囊中心缩放）。禁用文字调亮（`#a9b4c9` 等）。
- `Assets`（全部返回 `Photo`）：新增 `panel(rect,radius,**kw)->(photo,pad)`、`field_overlay(rect)`、`opaque_backdrop(W,H)`、`popup_panel(w,h)`；`button(kind,state,w,h,r,rect=None,scale=1.0)` 的缓存 key 去掉 rect 位置（`("btn",kind,state,w,h,r,scale)`）；`set_backdrop()` 保留为空操作；`glare/track/segment/row/chip/focus_ring/glyph/thumb_*/progress_*` 不变（这些 RGBA 贴图天生适合叠在玻璃上）。
- 控件逻辑与 v1.2 相同：`GlassButton`（hover glare 0.72 / pressed 1.12、弹簧 `_bounce_to(1.04, 0.20, 0.52)` / 释放 `(1.0, 0.34, 0.42)`、0.01 量化、`cancel_animation`、`_bounce_job`）、`SegmentControl`（阻尼弹簧 w0=2π/0.24 或 /0.30、ζ0.74、ghost+glare 0.64、`set_hover(on,x,y)`）、`FormatList`（`_start_reveal` 错峰上浮 10*s、stagger 0.045s、dur 0.24s；内部改用 `canvas.move_item`）、`ProgressView`（缓动 0.16s、不定态 24ms 往返、`REDUCE_MOTION` 静态居中光斑/数值直达）、`ThumbView`、`CanvasLabel`（Canvas 文本包装，`set_cursor` 存 opts["cursor"]）。
- **`GlassSelect` 弹窗重写**：`_open_popup` 用 `top = _PopupCanvas(self, w, h)`（继承 `QtCanvas(popup=True, scheduler=owner.cv._sched)`，`Qt.Popup` 顶层透明窗口），画 `a.popup_panel(w,h)` + 每行文本 + 选中项粉色圆点；`px = root.winfo_rootx()+rect.x+rect.w-w`，`py = root.winfo_rooty()+rect.bottom+6`；先 `top.resize(w,start_h)`、`top.move(px,py)`、`top.show()/raise_()`，再 15ms 一帧 easeOutCubic 0.18s 把高度从 `pad_y*2+ih` 增长到 `h`（`_popup_job` 记在 root.after）；行事件走 `top.on_motion/on_press` 回调（`on_press(e)` 用 `e.y` 计算行号），点选后 `_close_popup()` → `_apply()` → `on_select(idx)` → `<<ComboboxSelected>>`。`Qt.Popup` 在点击外部/Esc 时会自动隐藏 → `hideEvent` 调 `owner._on_popup_hidden(self)` 清 `_popup/_popup_job` 并 `_apply()`；`_close_popup` 先 `hide()` 再 `deleteLater()`。`_popup` 仍是 `(top, None)`（兼容 `main` 的 `.popup is not None` 判断）。

**4) `app/main.py` v1.3（Qt 版）**
- 入口：`QApplication(sys.argv[:1])`（**只传程序名**，避免 Qt 解析 `--demo-url` 等自定义参数；自定义参数由 `main` 读 `sys.argv`）、`window = QtCanvas(width=900, height=980)`、`App(window)`、`window.show()`、`QApplication.processEvents()`、`app.attach_native_backdrop()`、写 `~/Library/Logs/YouTube-DL.log`（`start v1.3.0 backdrop=nsglass`）、`raise_()/activateWindow()/setFocus()`、`sys.exit(qapp.exec())`。启动器/单实例/信号处理与 v1.2 同（SIGTERM 等仍 `engine.shutdown()` 后 `os._exit(0)`；崩溃写 `crash.log` + 系统弹窗）。
- `GlassLineEdit(QLineEdit)`：QSS 圆角半透明深底（`rgba(8,13,26,132)`、1px 白 36 边框、radius 15px、选中色 `#ff5c7a`），`setTextMargins(12,0,10,0)`，placeholder `"粘贴 YouTube 或 哔哩哔哩 视频链接"`（QPalette.PlaceholderText `#a8b4cc`），字体 `qfont_of((fam,13))`；`focusIn/OutEvent` 调 `App._on_field_focus`；Tk 兼容 `configure(state=)/selection_clear()/icursor("end")/focus_set()/cget("state")`。`LineVar` 包装 `text()`/`setText()`，`textChanged → _notify`；`returnPressed → parse`。**原生 Entry 直接作为 QtCanvas 子控件固定在 `(field.x+18, field.cy-15, field.w-36, 30)`，`show()/raise_()`。**
- `_build_ui` 顺序：`REDUCE_TRANSPARENCY` 时先画不透明底 → 5 块玻璃面板叠加层（pad 34 处 draw）→ 分区标题条面板（`Rect(M, sec_y-14, CW, 28)`, radius 14, dark 66→82, white 20→6, gloss 12, shadow 0, border 120→32）→ 输入框外壳 → 顶部 glyph + 标题/副标题/右上文案（各画一层 1px 暗影文本 `#03050b` 再加 `CanvasLabel`）→ 视频信息卡（缩略图/标题/元信息，同 v1.2）→ 分区标题/计数/hint/`GlassSelect` → `FormatList` → 输出格式 `SegmentControl` → 保存到/状态/进度/详情/打开文件夹/主按钮 → `btn_min`（–, glass, 圆角 15）与 `btn_close`（✕, danger, 圆角 15）→ 右下版本号（暗影+`v1.3.0`）→ `_buttons=[cookie,paste,parse,dir,reveal,action,min,close]`、`_hits=[part_box,*buttons,segments,formats]` → 绑定 `cv.on_motion/on_leave/on_press/on_release/on_wheel/on_context`。
- 指针/窗口交互：`_on_press(e)` 点到输入框区域先 `entry.focus_set()`（且非 busy 时 `icursor("end")`）、点主画布其它位置关闭分P弹窗；有命中则 `hit.press(x,y)`；**无命中且 `e.y < 84` 时开始拖动窗口**：`_drag = (e.x_root - root.winfo_rootx(), e.y_root - root.winfo_rooty())`（`_on_motion` 里 `plat.move_window(root, e.x_root-_drag[0], e.y_root-_drag[1])`；`_on_release` 清 `_drag`）。`_on_motion` 还负责 hover/glare 坐标传递与 cursor 设置（命中 hand2；错误详情文本 bbox 内 pointinghand）。`_on_wheel` 直接用事件 `e.x/e.y`；`_on_context` 弹出 QMenu（在 Cookie 按钮且已启用 Cookie 时第一项「清除 Cookie」+ 分隔线；始终有「关于 视频下载器 v1.3.0」「退出」）。双击列表行由 `QtCanvas.mouseDoubleClickEvent → on_press` + `FormatList` 的 0.42s 计时触发 `_on_activate`。
- 状态/事件/流程方法（`parse`, `_reset_parts`, `_on_part_change`, `start_download`, `_set_busy`, `_poll`, `_handle`, `_progress_ui`, `_finish`, `_load_thumb`, cookie、`_schedule_prewarm`）与 v1.2 基本逐行一致，仅把 Tk 对话框换成 `QFileDialog/QMessageBox/QDialog(QPlainTextEdit)`、`self.root.after` 走 QTimer、`entry.configure/selection_clear/icursor` 走兼容层。`_schedule_prewarm` 仍预热 `_buttons` 的 hover/pressed 缩放帧（v1.3 生成不含折射，单帧仅几 ms）。
- 快捷键：`QShortcut(QKeySequence.StandardKey.Quit/Close, root)` → `on_close`；`Esc` 由 `Qt.Popup` 自动关闭分P弹窗；`Return` 在输入框内触发解析。
- 窗口无原生标题栏：最小化按钮调用 `root.showMinimized()`（实测 `isMinimized=True`，`showNormal()` 可恢复）；关闭按钮走 `on_close()`（busy 时 QMessageBox 确认 → `root._sched.clear()`、取消按钮/分段动画、关弹窗、`engine.shutdown()`、`root.close()`、`QApplication.quit()`）。

**5) 测试与截图**
- `tools/gui_flow_test.py` 改为 Qt：创建 `QApplication`、`QtCanvas(900×980)`、`App`，`root.show()`、`attach_native_backdrop()`；`pump()` 用 `QApplication.processEvents()` + `sleep(0.02)`。逻辑断言不变；实测 `ALL PASS`（51s，输出与 v1.2 逐字节一致）。
- `tools/liquid_glass_test.py` 重写为 Qt：用 `PySide6.QtTest.QTest.mousePress/mouseRelease/mouseClick` 驱动真实 Qt 鼠标事件（按压缩放/回弹、分段点击、选行、弹窗点选），悬停断言在调用 `app._on_motion(...)` 之后**立刻**进行（`pump` 期间若真实光标不在窗口上，系统会补发 leave/motion 把 hover 清掉——不是产品 bug；用 `CGWarpMouseCursorPosition` 把真实光标移到按钮上已验证真实悬停路径正常：`hover=True, glare normal, cursor hand2`）。
- **截图注意**：透明窗口不能用 `screencapture -x -o -l <wid>` 判断透出效果（只截到窗口自身图层，看起来像深色不透明）；要 `screencapture -x` 全屏后裁剪窗口区域，才能看到桌面/后方窗口透出的真实观感。

**6) 实测现象（macOS 27.3）**
- `App` 初始化约 0.72s（Qt 已导入后）；冷启动 `import PySide6` 首次约 6s（生成字节码），之后约 0.4–0.7s。
- 全屏截图中，窗口后方的彩色窗口/桌面/系统设置窗口被真实玻璃模糊+折射，色带边缘弯曲，边缘出现系统镜面高光；深色外观使白字始终清晰；白色文档背景与高饱和彩色背景两种极端下均可读。
- 采屏幕的 `NSGlassEffectView` 在明亮背景上会显著提亮/折射；我们通过 DarkAqua 外观 + 面板暗染 + 按钮深色底保持白字对比。

---

## 5. 运行环境与依赖（固定版本）

| 组件 | 版本/来源 | 说明 |
|------|-----------|------|
| Python（开发/运行 GUI） | 3.13.12，Tk 9.0（原机：`/Users/nattreidadottir/.workbuddy/binaries/python/versions/3.13.12/bin/python3`） | v1.1.0 起界面依赖 Pillow（v1.2 的折射使用 Pillow 13 的 `Image.MESH`），`vendor/` 内是 **cp313 arm64 wheel**，因此 macOS `.app` 实际要求 Python 3.13（启动器会用 `import tkinter, PIL` 校验并跳过不匹配的解释器）。代码用了 `X \| None` 标注与 `from __future__ import annotations` |
| yt-dlp | `2026.12.6`（`vendor/yt_dlp`，`__version__` 为 `2026.12.06`） | `pip install --target vendor yt-dlp` 装在工作区 `vendor/`；程序 `sys.path` 把 `vendor/` 放在前面 |
| PySide6（GUI，v1.3 起） | `PySide6-Essentials==6.12.1` + `shiboken6==6.12.1` | macOS：`vendor/`（cp310-abi3-macosx_14_0_universal2，解压约 348 MB，**要求 macOS 14+**）；来源 `pip download --no-deps --index-url https://pypi.tuna.tsinghua.edu.cn/simple "PySide6-Essentials==6.12.1" "shiboken6==6.12.1"`（直连 files.pythonhosted 在本机代理下会失败/极慢，用清华镜像）。Windows：`vendor_win/` 放 `pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl` + `shiboken6-...-win_amd64.whl` 解压内容（约 214+3 MB），`build_windows.sh` 用**白名单**只把 `vendor/yt_dlp` + `vendor_win/*` 放进 Windows 包。**macOS 与 Windows 的 PySide6/shiboken6 不能混用**。 |
| PyObjC（仅 macOS，挂原生玻璃） | `pyobjc-core==13.1` + `pyobjc-framework-Cocoa==13.1` | 装入 `vendor/`（`objc/`、`AppKit/`、`Foundation/`、`CoreFoundation/`、`Cocoa/`、`PyObjCTools/` 等，约 3 MB 源码 + 编译扩展）；启动器只校验 `import PySide6.QtWidgets, PIL`，PyObjC 导入失败时 `apply_window_backdrop` 返回 `"none"`（窗口仍逐像素透明，只是没有系统模糊/折射）。**只进 macOS 包，绝不能进 Windows 包**。 |
| Pillow | `13.0.0` | macOS：`pip install --no-deps --target vendor pillow==13.0.0`（`vendor/PIL` + `vendor/pillow-13.0.0.dist-info`，约 13 MB）。Windows：`pip download --no-deps --only-binary=:all: --platform win_amd64 --python-version 313 --implementation cp pillow==13.0.0` 后解压到 `vendor_win/`（含 `PIL/*.pyd`，约 14 MB）；`build_windows.sh` 会把 `vendor_win/` 覆盖进 Windows 包的 `vendor/`，同时排除 macOS 的 `PIL/pillow.libs/pillow-*.dist-info`。**两个平台的 PIL 不能混用**。 |
| macOS ffmpeg / ffprobe | 9.1 静态版，来自 `https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release/ffmpeg.zip` 与 `.../ffprobe.zip` | `bin/` 下为 **arm64**；含 `libx264`、`libx265`、`h264_videotoolbox`、`hevc_videotoolbox`。Intel Mac 需换 x86_64 构建 |
| Windows Python 运行时 | `cpython-3.13.18+20261210-x86_64-pc-windows-msvc-install_only.tar.gz`，来自 `https://github.com/astral-sh/python-build-standalone/releases/download/20261210/cpython-3.13.18%2B20261210-x86_64-pc-windows-msvc-install_only.tar.gz` | 解压后 `python/` 目录；含 `pythonw.exe`、`Lib/tkinter`、`DLLs/_tkinter.pyd`、`tcl/tk8.6` |
| Windows ffmpeg / ffprobe | `https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip` | 解压出 `ffmpeg-master-latest-win64-gpl/bin/{ffmpeg,ffprobe}.exe`；含 `hevc_nvenc`、`h264_nvenc`、`libx264`、`libx265`（用 `ffmpeg.exe -hide_banner -encoders \| findstr /i "hevc h264"` 复核） |
| macOS 最低系统 | `Info.plist` 写 `LSMinimumSystemVersion=14.0`，版本 `1.3.0` | PySide6 6.12.1 的 macOS 轮子标签是 `macosx_14_0_universal2`，故实际要求 macOS 14+；`NSGlassEffectView` 需要 macOS 26+/27，旧系统自动回退 `NSVisualEffectView` |
| 生成工具 | `zip`、`unzip`、`codesign`、`ditto`、`sips`、`iconutil`（macOS 自带）；`tools/make_ico.py` 自行拼 ICO，不依赖 Pillow | |

**网络**：运行时需要能访问 YouTube / 哔哩哔哩及对应 CDN；B 站短链解析访问 `b23.tv`。不需要云服务或 API Key。当前原开发机环境访问 B 站正常、访问 YouTube 的 TLS 连接被重置/超时（`curl` 与 yt-dlp 都失败），所以本次未能现场回归 YouTube；到网络正常的机器后请先跑一次完整 `tools/gui_flow_test.py`。

### 5.1 状态与设置文件

- `settings.json`：`{"out_dir": "<绝对路径>", "cookiefile": "<cookies.txt 绝对路径>", "output_format": "original|h265|h264"}`；字段均可选，Cookie 只存路径引用；缺少 `output_format` 时默认 `h265`。
- `run.json` / `tmp/` / `thumbs/`：运行期状态；退出后 `run.json` 应不存在、`tmp/` 为空。
- 日志：macOS `~/Library/Logs/YouTube-DL.log`（`.app` 启动器的 stdout/stderr 重定向，代码本身不写日志文件）；Windows 启动器 `pythonw` 不重定向，调试请临时用 `python\python.exe app\main.py` 看控制台。
- 测试用隐藏参数：`--demo-url <URL>` 启动后自动填入并解析；`--geom <WxH+X+Y>` 指定窗口位置/尺寸；`--no-prewarm` 关闭启动后按钮帧预热（也可用环境变量 `YTDL_DEMO_URL` / `YTDL_GEOM` / `YTDL_NO_PREWARM=1`）。
- v1.2 可访问性覆盖（调试/测试/截图用）：`YTDL_REDUCE_MOTION=1` 强制“降低动态效果”分支；`YTDL_REDUCE_TRANSPARENCY=1` 强制“降低透明度”分支。正常使用时不需要设置，程序自动读取系统设置（macOS `defaults read com.apple.universalaccess …`、Windows SPI / 注册表 `EnableTransparency`）。

---

## 6. 构建、运行、测试

### 6.1 macOS

```bash
cd YouTube-DL

# 直接运行源码（调试用；会打印 traceback 到当前终端）
python3 app/main.py
# 或指定带 tkinter 的 WorkBuddy Python：
/Users/nattreidadottir/.workbuddy/binaries/python/versions/3.13.12/bin/python3 app/main.py

# 重新打包 .app 并校验签名
chmod +x build_app.sh && ./build_app.sh
codesign --verify --deep --strict dist/YouTube-DL.app

# （可选）安装/更新到 ~/Applications
rm -rf "$HOME/Applications/YouTube-DL.app" && ditto dist/YouTube-DL.app "$HOME/Applications/YouTube-DL.app"

# 启动（可带调试参数）
open dist/YouTube-DL.app --args --demo-url "https://www.bilibili.com/video/BV15dCizXEmN?p=2"

# 全流程自动化测试（需联网；会建真实 Tk 窗口并下载 360p 视频到 /tmp/gui-flow-test）
python3 tools/gui_flow_test.py
python3 tools/gui_flow_test.py --skip-youtube   # 当前网络到不了 YouTube 时只测 B 站三模式 + 取消 + 关闭

# 液态玻璃交互 / 可访问性自测（不联网；不下载；默认模式跑完自动用子进程跑“降低动态效果”模式）
python3 tools/liquid_glass_test.py --all
YTDL_NO_PREWARM=1 python3 tools/liquid_glass_test.py --all        # 跳过启动预热，测试更快更稳
YTDL_REDUCE_TRANSPARENCY=1 python3 app/main.py --demo-url "https://www.bilibili.com/video/BV15dCizXEmN?p=2"  # 手工看降低透明度外观
```

> v1.3 起不再有 `render_scene`（无壁纸烘焙）：`App` 初始化约 0.7s（Qt 已导入后），冷启动首次 `import PySide6` 可能需要数秒（生成字节码）；界面材质只生成几块小尺寸 RGBA 叠加层与按钮帧，启动明显快于 v1.2。`YTDL_NO_PREWARM=1` 仍可关闭按钮帧预热。

`build_app.sh` 生成的 `Contents/MacOS/YouTube-DL` 会先设置 `PYTHONPATH="$RES/vendor"`，再按顺序寻找能通过 `import PySide6.QtWidgets, PIL` 校验的 Python：`$YTDL_PYTHON` → `~/.workbuddy/binaries/python/versions/*/bin/python3` → `/opt/homebrew/bin/python3` → `/usr/local/bin/python3` → `/usr/bin/python3`。找不到时 `osascript` 弹窗提示缺少运行时。**`.app` 没有内嵌 Python**（`vendor/PySide6`、`PIL`、`objc` 均为 cp313 轮子，所以实际要求 Python 3.13 且 macOS 14+）；换到其他 Mac 时需要安装 Python 3.13，或自行内嵌运行时。`build_app.sh` 用 `cp "$ROOT/app/"*.py` 复制全部源码（含 `qt_canvas.py`），并 `rsync` 整个 `vendor/`（含 PySide6 348 MB + PyObjC + Pillow + yt-dlp，最终 `.app` 约 510 MB），然后 `codesign --force --deep --sign -`。

### 6.2 Windows

**A. 直接用已构建包（推荐先做）**

```powershell
# 解压后进入 YouTube-DL\dist\YouTube-DL-Windows
# 1) 双击 Start YouTube-DL.vbs（无控制台窗口；第一次可能被 SmartScreen 拦截，选“更多信息 → 仍要运行”）
# 2) 可选：双击 Create Desktop Shortcut.vbs 在桌面建快捷方式（Video Downloader.lnk）
```

- 只改 `app/main.py`、`app/glass_ui.py`、`app/engine.py`、`app/platform_utils.py` 或 `app/assets/*` 后，**把它们复制到 `dist\YouTube-DL-Windows\app\` 对应位置**，再运行 `Start YouTube-DL.vbs` 即生效（`python\`、`bin\` 不需要动）。注意 `assets` 复制到 `dist\YouTube-DL-Windows\app\assets\`。若动了 `vendor_win/`（Pillow），要把 `vendor_win/` 的内容同步进 `dist\YouTube-DL-Windows\vendor\`。
- 调试时在该目录打开终端执行（会显示 traceback / 日志）：
  ```powershell
  .\python\python.exe .\app\main.py
  ```
  若 `TCL_LIBRARY`/`TK_LIBRARY` 报找不到，临时设置 `$env:TCL_LIBRARY="$PWD\python\tcl\tcl8.6"; $env:TK_LIBRARY="$PWD\python\tcl\tk8.6"`（VBS 启动器会自动设）。
- 需要重新生成 Windows 便携版（完整组装）时，见下面 B。

**B. 重新组装 Windows 便携版**

原脚本 `build_windows.sh` 需要 `bash`、`curl`、`unzip`、`rsync`、`python3`（在 macOS/Linux 或 Windows 的 Git Bash/WSL 中运行）：

```bash
cd YouTube-DL
chmod +x build_windows.sh
./build_windows.sh      # 下载到 .build-cache/ 并重建 dist/YouTube-DL-Windows/
```

> 缓存复用：`build_windows.sh` 现在优先复用已解压的 `.build-cache/python-win/python/` 与 `.build-cache/ffmpeg-win/{ffmpeg,ffprobe}.exe`（存在就不再下载压缩包）；只有目录/文件缺失时才下载。本轮构建时 GitHub 下载很慢，即是用上一版 `dist/YouTube-DL-Windows/` 中同一套运行时回填缓存后重建的（运行时未变，只更新了 `app/` 与 VBS 文案）。注意：`.build-cache/` 不随交接 ZIP 附带。

若在**只有 PowerShell 的 Windows** 上重建，按 `build_windows.sh` 的逻辑用 PowerShell 复现（下面是等价的缓存准备，随后仍需要完成脚本第 38–107 行的文件复制与 VBS 生成；也可以直接把这几步移植为 PowerShell）：

```powershell
$ErrorActionPreference = "Stop"
$root = (Get-Location).Path
$cache = Join-Path $root ".build-cache"
$pyUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/20261210/cpython-3.13.18%2B20261210-x86_64-pc-windows-msvc-install_only.tar.gz"
$ffUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
New-Item -ItemType Directory -Force -Path $cache | Out-Null
if (-not (Test-Path "$cache\python-win.tar.gz")) { curl.exe -L --fail --retry 3 -o "$cache\python-win.tar.gz" $pyUrl }
if (-not (Test-Path "$cache\ffmpeg-win.zip"))   { curl.exe -L --fail --retry 3 -o "$cache\ffmpeg-win.zip"   $ffUrl }
if (-not (Test-Path "$cache\python-win\python\python.exe")) {
    New-Item -ItemType Directory -Force -Path "$cache\python-win" | Out-Null
    tar.exe -xzf "$cache\python-win.tar.gz" -C "$cache\python-win"
}
if (-not (Test-Path "$cache\ffmpeg-win\ffmpeg.exe")) {
    New-Item -ItemType Directory -Force -Path "$cache\ffmpeg-win" | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead("$cache\ffmpeg-win.zip")
    foreach ($n in @("ffmpeg-master-latest-win64-gpl/bin/ffmpeg.exe","ffmpeg-master-latest-win64-gpl/bin/ffprobe.exe")) {
        $e = $zip.Entries | Where-Object { $_.FullName -eq $n }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($e, (Join-Path "$cache\ffmpeg-win" (Split-Path $n -Leaf)), $true)
    }
    $zip.Dispose()
}
```

组装规格（与 `build_windows.sh` 对齐）：

- `app/` ← `app/main.py`、`app/glass_ui.py`、`app/engine.py`、`app/platform_utils.py`、`app/assets/icon.png`、`app/assets/icon.ico`；
- `bin/` ← 缓存出的 `ffmpeg.exe`、`ffprobe.exe`；
- `vendor/` ← 复制 `vendor/` 中的 yt-dlp（**排除** macOS 的 `PIL/`、`pillow.libs/`、`pillow-*.dist-info/`），再复制 `vendor_win/` 的内容（Windows 版 Pillow 13.0.0：`PIL/*.pyd` + `pillow-13.0.0.dist-info`），并排除 `__pycache__`、`*.pyc`；
- `python/` ← 复制 `.build-cache/python-win/python/`，排除 `*.pdb`、`__pycache__`、`Lib/site-packages`、`include`、`libs`、`Scripts`、`tcl/nmake`、`tcl/*.lib`、`tcl/tclConfig.sh`、`tcl/tclooConfig.sh`（**不要**误删 `Lib/tkinter`、`DLLs/_tkinter.pyd`、`DLLs/tcl86t.dll`、`DLLs/tk86t.dll`、`tcl/tcl8.6`、`tcl/tk8.6`、`Lib/ssl.py`、`DLLs/_ssl.pyd`、`libssl-3-x64.dll`、`libcrypto-3-x64.dll`、`Lib/email`、`Lib/http`、`Lib/xml`、`Lib/sqlite3`、`Lib/zipfile*`、`Lib/json`、`Lib/urllib`、`Lib/logging`、`Lib/encodings`）；
- 根目录 `Start YouTube-DL.vbs` 与 `Create Desktop Shortcut.vbs` 可从现有 `dist/YouTube-DL-Windows/` 复制（或从 `build_windows.sh` 的 heredoc 模板重建）；VBS 必须 **纯 ASCII + CRLF**，脚本内容不得写中文，否则 Windows 编码探测可能导致启动失败。启动器设置 `TCL_LIBRARY`/`TK_LIBRARY`/`PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`/`PYTHONDONTWRITEBYTECODE=1`，然后 `sh.Run """pythonw.exe"" ""app\main.py""", 0, False`。

### 6.3 测试与手工验收清单

**自动化 A（v1.3 Qt 界面，不联网）**：`YTDL_NO_PREWARM=1 python3 tools/liquid_glass_test.py --all` 验证：
1. 默认模式（PySide6 Qt + `attach_native_backdrop()` 输出 `backdrop=nsglass`）：悬停 parse 按钮 → `hover=True` 且 `glare_item` 为 normal；用 `QTest.mousePress` 按住 parse → scale 峰值 ≥1.03（实测 1.04）、稳定 1.04，`QTest.mouseRelease` 后最低 ≤0.995（实测 0.99）、最终 1.0；分段未选中项悬停 → `ghost/glare` 为 normal，`QTest.mouseClick` 点击后阻尼弹簧带过冲（实测 2.3–2.4px）并停在目标、模式/主按钮/`settings.json` 同步；`entry.setFocus()` → 光环 normal，失焦隐藏；7 行列表 `set_items` 启动 `_reveal_job` 后归零，真实点击第二行 → `selected==1`，滚轮 `top 0→1`；分P弹窗真实点击打开、高度从约 122→152（完整高度）并可用 `QTest.mouseClick(top, …)` 点选 P3 → `current()==2`、弹窗关闭；结束时还原原 `output_format`。
2. `--reduced` 子进程（`YTDL_REDUCE_MOTION=1`）：按压 `_scale` 恒 1.0 且无 `_bounce_job`、glare 隐藏；分段即时到位无 `_job`；无 `_reveal_job`；光环直达；进度值即时且不确定态无 `_job`；弹窗一次性完整高度且无 `_popup_job`。
3. 手工截图：全屏 `screencapture -x` 后裁剪窗口区域（不要用 `-l <wid>`，透明窗口用窗口截图看不到后方内容）。正常模式应看到桌面/后方彩色窗口透过玻璃被模糊/折射；`YTDL_REDUCE_TRANSPARENCY=1` 应看到不透明深色圆角窗口、文字清晰。`HANDOFF` 作者实测过：解析后 4 清晰度界面、按钮按下鼓起+内部高光、分段悬停 ghost+glare、分P弹窗（4 项）、忙碌 62%+取消按钮、空态占位/等待解析、白文档背景与高饱和彩色背景、降低透明度模式。

**自动化 B（v1.1 延续功能回归）**：`python3 tools/gui_flow_test.py`（当前网络到不了 YouTube 时加 `--skip-youtube`）验证：
1. YouTube `aqz-KE-bpKQ`（未跳过时）：解析 + 360p H.265（`hevc/hvc1/aac/mp4`）+ 360p 原格式（按 `vext/aext_raw` 断言扩展名与原始编码；VP9+Opus 应为 `.webm`）；
2. B 站 `BV15dCizXEmN` 4 个分 P，`app._parts[:2] == ["P1", "P2 · 日"]`，切到 P3 后 `active_url` 以 `?p=3` 结尾、文件名含 `[P3`；
3. P3 360p24 依次跑 `original`（`.mp4`、`h264/avc1/aac`）、`h264`（`h264/avc1/aac/mp4`、分辨率不变）、`h265`（`hevc/hvc1/aac/mp4`、分辨率不变）；校验 `tmp/` 已清空；
4. 1080P 任务 6 秒后取消：`tmp/` 为空、无残留 ffmpeg；
5. `on_close()` 后 `run.json` 不存在；结束时把模式恢复为 `h265` 写回设置。

> 测试硬编码了在线视频 ID 与 B 站分 P 结构（4 个分 P、P2 标签 `P2 · 日`）；若远端视频被删/改，更新测试常量或换视频。非 macOS 上测试里的 `pgrep` 与 `/tmp` 断言需要按平台调整。

**合成流单元测试（不依赖站点，本轮已跑）**：
- 用 `bin/ffmpeg` 生成 4 秒 640×360 的 `v.webm`(VP9 无音)、`a.webm`(Opus)、`v.mp4`/`a.m4a`、`prog.mp4`(H.264+AAC)、`prog.webm`(VP9+Opus)；
- 直接调 `Engine._remux(...)` 断言 `webm+webm→webm (vp9/opus)`、`mp4+m4a→mp4 (h264/aac)`；
- 建 `Engine` 后设 `e._run_dir=tmp`，直接调 `Engine._encode(...)` 验证 progressive mp4→h264/h265（AAC copy）、progressive webm→h264（Opus 转 AAC）；断言分辨率 640×360、时长 4s、tag 为 `hvc1`/`avc1`。

**手工/专项（macOS 已验证；Windows 待做）**：
- 单实例：应用运行时再次启动，第二个进程应在数秒内退出，不出现第二个窗口，已有窗口被激活/提示。
- 残留清理：伪造 `run.json` 指向一个存活的 ffmpeg（`exe` 为绝对路径）→ 启动 → 该进程应被终止且 `tmp/` 被清空；指向不相关进程应**不被**误杀。
- 关闭清理：下载中关闭 → 确认对话框 → 退出后查进程表无 ffmpeg/main.py；`run.json` 不存在。
- 三种模式分别用 `ffprobe -v error -show_entries stream=codec_name,codec_tag_string,width,height -show_entries format=format_name,duration -of json <out>` 校验。
- 模式按钮切换后检查主按钮文案、右侧提示、`settings.json` 的 `output_format` 是否同步；重启后保持上次选择。
- 文件名含中文/表情/超长标题、同名重复下载（应生成 ` (2)`）。
- Cookie 选择（Netscape 格式 `cookies.txt`）：按钮变绿，自动重解析；清除 Cookie 后回到匿名组合。Windows 没有菜单栏，Cookie 按钮右键可弹出「清除 Cookie」。
- Liquid Glass 界面（v1.3.0，已用全屏截图 + Qt 合成/真实事件验证）：窗口直接透出真实桌面/后方窗口（系统玻璃实时模糊/折射/边缘高光，无内置壁纸）；无边框圆角；右上角 – / ✕ 按钮；拖动头部移动窗口；点击输入框出现粉色光环；悬停按钮出现跟随指针高光，按住鼓起（1.04）内部变亮、松手回弹；分段未选中项悬停 ghost+高光，点击弹簧滑动轻微过冲、文字渐白/加粗；解析完成后清晰度行错峰上浮；分P弹窗自单项高度向下展开；忙碌时进度条 62% + 「取消下载」红色玻璃按钮；右下角 `v1.3.0` 始终可见；右键空白处「关于 / 退出」，右键 Cookie 按钮「清除 Cookie」。
- 界面回归脚本（不联网）：Qt 版用 `QApplication` + `QtCanvas(900×980)` + `App`，`root.show(); QApplication.processEvents(); app.attach_native_backdrop()`；事件用 `app._on_motion(SimpleNamespace(...))` 或 `QTest.mouseClick/mousePress/mouseRelease`。**不要**在 `pump` 里期待用合成 `_on_motion` 设置的 hover 一直保留：真实光标不在窗口上时 Qt 会补发 leave/motion 清掉它（断言应在 `_on_motion` 后立即做，或把系统光标真的移到目标上——`CGWarpMouseCursorPosition` 实测有效）。测试用 `screencapture -x` 全屏截图（窗口 `-l` 截图对透明窗口不显示后方内容）。测试脚本跑完若中途失败可能遗留 `settings.json` 的 `output_format`（例如变成 `original`），记得还原并重跑。

---

## 7. 雷区与关键决策（改动前必读）

1. **B 站 + 全局 UA = 抽取失败**：最初给 yt-dlp 传 `http_headers={'User-Agent': ...}` 后，B 站报 `No video formats found`。现在 `_common_opts` **不设** `http_headers`，由 yt-dlp 的 Bilibili 提取器自带 UA/Referer 处理；只有 `fetch_thumbnail` 单独用 UA 下 `hdslb` 图片。不要“好心”加全局 UA。
2. **B 站分 P 的处理**：解析前必须 `strip_part_param`，否则 yt-dlp 只给单个 P；`noplaylist` 只对非 B 站链接打开；分 P 的 `active_url` 要带 `?p=N`。`select_part` 是不联网的本地切换。另：`friendly_error` 曾用裸 `"age" in low and "confirm" in low` 判断年龄限制，会被 “Unable to download **API page** … **Confirm** you are on the latest version” 误伤；现已改为匹配 `confirm your age` / `age-restricted` / `age restricted`，不要改回去。
3. **下载/合并必须自己掌控**：逐流下载使用 `process=False` 的 raw info，再对每条流用独立 `YoutubeDL` + `copy.deepcopy(raw)` + `process_ie_result(download=True)`。不要让 yt-dlp 自动合并。下载完由 `_remux`（原格式）或 `_encode`（转码）生成唯一最终文件到 `run_dir`，校验后再 move。
4. **原格式 = 纯 copy**：`_remux` 只有 `-c copy`，不得偷偷加重编码滤镜；`vext/aext` 决定容器（mp4/webm/mkv 回退）。`aid_raw` 用于原格式（webm 视频优先配 webm/Opus 音轨），`aid` 用于转码（优先 m4a/AAC）。改 `_build_combos` 时不要丢掉这两个音轨字段。
5. **转码不碰分辨率/码率/高级选项**：`_encode` 没有 `-vf scale`、没有 `-b:v/-crf` 码率目标表（旧 `BITRATE_TABLE` 已删），`-fps_mode passthrough` 保持帧率。质量参数：VideoToolbox `-q:v 60`(HEVC) / `62`(H.264)；NVENC `-rc constqp -qp 24`(HEVC) / `21`(H.264)；软件 `libx265 -preset fast -crf 24`、`libx264 -preset veryfast -crf 21`。改参数时不要引入 `-b:v` 目标码率或缩放；`-q:v` 已在 macOS ffmpeg 9.1 实测有效（8s 1080p 编码 <1s），HDR main10 也验证通过。
6. **标签与色彩**：H.265 用 `-tag:v hvc1`、H.264 用 `-tag:v avc1`（QuickTime/Safari 兼容关键）；`-movflags +faststart`；`-f mp4`。仅 H.265 + HDR 源用 `p010le + main10 + bt2020/smpte2084`；HDR 源选 H.264 时强制 `yuv420p + high + bt709`（8-bit SDR），因为 `h264_videotoolbox` 只支持 8-bit 4:2:0。原格式模式对 mp4 中的 HEVC 源加 `-tag:v hvc1`（不改码流）。
7. **硬件编码回退**：macOS `hevc_videotoolbox`/`h264_videotoolbox`、Windows `hevc_nvenc`/`h264_nvenc` 都可能在驱动不支持/参数不被接受时立即失败；`_encode` 依次尝试并回退 `libx265`/`libx264`。失败日志在 `run_dir/ffmpeg.log` 末尾 12 行，经 `EngineError.detail` 传到 UI「查看错误详情」。Windows 的 NVENC `-rc constqp -qp N` 组合**未在真机验证**，若失败会回退软件编码，真机验证时请留意状态栏是否提示「NVIDIA 硬件加速不可用」。
8. **音频策略**：源音轨是 AAC（`a_codec` 以 `mp4a`/`aac` 开头）时转码模式直接 `-c:a copy`（快、无损）；否则（Opus/Vorbis/FLAC 等）转 AAC 160k（>2 声道 256k）。原格式模式永远 copy，不做音频转码。B 站去掉 `-drc` 音轨并优先 m4a；progressive 源（`has_audio=True`、`aid=None`）要用 `-map 0:a:0?`，本轮已修复以前会丢音频的隐患。
9. **成品先写临时目录、ffprobe 校验后才 move**：取消或失败时用户输出目录里**不能**出现半成品/`.part`；`unique_path` 在最后一步才决定最终名；`finally` 一定清 `run_dir`。校验用扩展后的 `probe_media`（返回 `vcodec/vtag/acodec/width/height/duration/format/size`）。
10. **文件名**：`sanitize_filename` 去掉 `\/:*?"<>|` 与控制字符、压缩空白、限 90 字符，并按 **UTF-8 170 字节**截断；后缀标记：`原格式`（ext 随容器）、`HEVC`、`H.264`。三种模式同清晰度文件名互不冲突，`unique_path` 处理重名。
11. **单实例不能只靠“锁文件是否存在”**：macOS 用 `flock`（进程死亡内核自动释放）；Windows 用命名 Mutex。PID 文件只用于激活已有实例。**不要改用普通 pid 文件判定**。
12. **清理绝不能误杀**：`cleanup_stale` 必须校验 `pid_executable(pid)` 与记录的 `exe` 路径匹配后才杀；`terminate_pid` 只在它是进程组组长时 `killpg`，否则只杀单进程。在 macOS 上测试残留清理要注意沙箱权限——之前遇到沙箱内是模拟 PID，需在非沙箱环境验证。
13. **Windows 细节**：
    - 所有 ctypes 调用（`CreateMutexW`、`OpenProcess`、`QueryFullProcessImageNameW`、`SetInformationJobObject`、`MessageBoxW` 等）都显式设了 `argtypes/restype`，且 `JOBOBJECT_BASIC_LIMIT_INFORMATION` 的时间字段用 `c_longlong`（不是 `wintypes.LARGE_INTEGER`）——小心 64 位句柄截断。
    - 启动器用 `pythonw.exe` + VBS `sh.Run(..., 0, False)`，全程无控制台；不要改成 `python.exe` 或 `cscript` 直接显示窗口。VBS 保持纯 ASCII CRLF。
    - ffmpeg 用 `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` + `STARTUPINFO(SW_HIDE)`，`popen_kwargs()` 已封装；主进程 Job Object `KILL_ON_JOB_CLOSE`。
    - Windows 路径大小写不敏感；`RunRegistry` 比较路径用 `normcase`。
    - 字体回退用微软雅黑；滚轮 `event.delta` 是 ±120 的倍数，`FormatList._wheel` 已按平台换步长；`prepare_process()` 必须在 `Tk()` 前调用。
14. **名称与路径**：`APP_NAME = "YouTube-DL"` 决定支持目录与默认下载目录名，改它会让旧设置/旧锁/旧清理记录失效。macOS Bundle ID `com.local.ytdl.h265`、Windows Mutex 名 `Local\YouTubeDL.H265.SingleInstance` 仍沿用历史命名（显示名已改为“视频下载器”），如需统一要同步 `platform_utils.py`、`Info.plist`、`platform_utils.acquire_instance` 的 Mutex 名与 `activate_instance` 的 app id。
15. **Windows 运行时裁剪清单**：`build_windows.sh` 的 `rsync` 排除项删掉了 `Lib/site-packages` 等；重新生成运行时时，务必验证 `python\python.exe -c "import tkinter, ssl, sqlite3, json, zipfile, email, http.client, xml.etree.ElementTree, ctypes, logging, uuid"` 全部成功。
16. **yt-dlp 需要时可升级**：`python3 -m pip install --upgrade --target vendor yt-dlp`，然后重新跑打包脚本把新 `vendor/` 复制进 `.app` 与 Windows 目录；不要手改 `vendor/yt_dlp`。
17. **Liquid Glass 是应用内自绘的“模拟玻璃”，不是 NSVisualEffectView**：整个 UI 由一张极光壁纸 + 5 块带 SDF 透镜折射的面板静态底图 + RGBA 叠加层 + 原生文本组成；没有调用 macOS 私有毛玻璃 API，也不透出桌面真实壁纸。v1.2 的折射/色散/高光/弹簧都是应用内实现（见 §4.7），不依赖系统新 API，因此在旧版 macOS 与 Windows 上同样生效。不要为了“更真”去贸然引入 NSVisualEffectView/pyobjc（会破坏 Windows 兼容与现有 Canvas 架构）。
18. **Canvas 窗口项永远压在图形项之上**：URL 的占位文字必须用嵌入 `tk.Label`（`placeholder_item`）放在 `Entry` 之后；不要改回 `CanvasLabel`（会被 Entry 盖住）。`Entry` 的 `bg/disabledbackground` 必须用 `_bake_field` 返回的统一底色（普通 `#131a2a`，降低透明度 `#171f32`），且胶囊内侧的圆角平涂区域（inset `10*s, 7*s`）必须完全覆盖 Entry 窗口（x+18、30 高居中），改输入框折射或尺寸时要同步，否则 Entry 矩形会在玻璃上露出接缝。聚焦光环（`ring_item`）创建在 Entry 之前，只画在胶囊边缘，不会盖住输入区域。
19. **几何与 resizable 的顺序**：必须 `root.geometry(...)` + `root.update_idletasks()` 之后再 `root.resizable(False, False)`；若先设 resizable 再 geometry，未映射的 macOS 窗口会被锁成很小的尺寸。正式入口 `main()` 走 `root.withdraw() → App(root) → root.deiconify()`；测试脚本也建议先 withdraw 再 deiconify，否则系统可能把窗口压到 962px 高。
20. **动画任务要能收尾**：`App._poll_job/_ring_job/_prewarm_job`、`ProgressView._job`、`SegmentControl._job`、`FormatList._reveal_job`、`GlassSelect._popup_job`、`GlassButton._bounce_job`（经 `cancel_animation()`）、`part_box._popup_job` 都是 after 任务；`on_close()` 会逐个取消、对按钮/分段调用 `cancel_animation()`、把 `_prewarm_state["alive"]=False`。新增动画时请登记并在退出时取消，否则测试里 `root.destroy()` 后再 `update()` 会报 `invalid command name`。点击分段控件时 `SegmentControl.release` 已启动弹簧动画并回调 `_on_segment_change`，App 侧必须走 `_apply_mode(..., animate=False)`，否则动画会被重置重放；只有外部 `set_mode()` 才 `animate=True`。`REDUCE_MOTION=True` 时任何新动画都要跳过排 job、直接落到终态（参照 `_bounce_to`/`_animate_to_index`/`_start_reveal`/`_open_popup`/`_on_field_focus`/`ProgressView.set` 的写法）。
21. **指针交互统一走 Canvas 分发**：新增可点击元素要实现 `contains/set_hover(on, x=None, y=None)/press(x, y)/release(x, y)`，并加入 `App._hits`（顺序即优先级）；不要给每个元素绑 `<Button-1>`（会与全局分发/弹窗关闭逻辑打架）。`_on_motion` 以 `hit.set_hover(True, x, y)` 把指针坐标传给控件（用于跟随高光），控件 `set_hover` 必须同时兼容只传 `on` 的调用（旧的 `set_hover(False)`）。输入框、占位 Label 与分P弹窗是独立窗口，不经过 Canvas 分发。
22. **Pillow 使用边界**：只用 Pillow 画形状/渐变/模糊/遮罩/位移网格，不往图里写文字；文字一律 Tk 原生（Retina 清晰）。`vendor/` 放 macOS 版（cp313 arm64），`vendor_win/` 放 Windows 版（cp313 win_amd64）；`build_windows.sh` 必须排除 macOS 的 PIL 再覆盖 `vendor_win/`。所有生成图都进 `Assets.cache`（key 含 `rect` 位置与 `scale` 等）；指针移动时 `Assets.glare` 只在进入新的量化档位（6×2 网格）时首次生成一张小图（约几毫秒），其余命中缓存；`ProgressView` 填充图按宽度缓存最多 48 帧。不要在 `_on_motion` 里做 `render_scene`、`_refract_rgb` 或生成新的按钮状态帧。
23. **Pillow `Image.MESH` 折射的三个硬坑**（v1.2，改 `_build_lens_mesh`/`_refract_rgb` 前必读）：
    - mesh 每项的 dest bbox 必须是**整数**（否则 `TypeError: 'float' object cannot be interpreted as an integer`），且要加 `ox, oy` 偏移：`((ox+x0, oy+y0, ox+x1, oy+y1), quad)`；`quad` 顺序 NW, SW, SE, NE。
    - `transform(size, Image.MESH, mesh)` 对 mesh 未覆盖的像素填**黑色**——所以先用带 pad 的裁剪图做 transform（mesh 只覆盖面板/胶囊区域），再按 `(ox, oy, ox+W2, oy+H2)` 裁回；千万不要直接对无 pad 的整图做 MESH 再指望边缘保留。
    - 位移方向取 `-SDF 梯度 * depth * (1-inset/bezel)^2`（朝形状内部采样）；色散 = 三次 transform 强度 `1±dispersion` 后取 R/B 通道合并。坐标/bezel/depth 都在 **2x 空间**，别忘了乘 `SS=2` 与 `s`；`radius` 要 `min(r, W/2, H/2)` 防胶囊 rx 越界。改动后立刻看一张面板截图（折射失效时通常是整块黑或完全无弯折）。
24. **场景与按钮帧只做一次，交互阶段不要重算**：`render_scene` 约 2.2s 只在启动执行一次；按钮每个 `(kind, state, rect 位置, scale)` 首次约 20–26ms；所以 `App._schedule_prewarm()` 在空闲时预热 hover/pressed 缩放帧（0.99–1.05），`YTDL_NO_PREWARM=1`/`--no-prewarm` 仅供测试。若调整按钮缩放范围（`_bounce_to` 里 `[0.97,1.07]` 与量化 0.01）或新增按钮，记得同步 `_schedule_prewarm` 的 `scales` 列表与 `tools/liquid_glass_test.py` 的峰值断言；新按钮也要加入 `self._buttons`（`on_close` 才会取消它的 `_bounce_job`）。
25. **可访问性开关必须在 `render_scene` / 控件创建之前设置**：`App.__init__` 里先 `plat.prefers_reduced_motion()/prefers_reduced_transparency()`（及 `YTDL_REDUCE_*=1` 环境变量覆盖）→ `gui.configure_accessibility(...)` → 再 `render_scene`。`REDUCE_TRANSPARENCY` 的分支写在 `_panel_material`、`_bake_field`、`_make_button_photo` 的 `else` 路径与初始染色 boost 判断里；`REDUCE_MOTION` 分支散在 `_bounce_to`、`_glare_visible`、`_show_glare`、`_animate_to_index`、`_start_reveal`、`_open_popup`、`_on_field_focus`、`ProgressView.set/_tick`——新增动效时务必两处都考虑。`prefers_increase_contrast()` 只做了检测，尚未用于样式。
26. **高光图项与按钮缩放帧的层级**：按钮 `img_item → glare_item → txt_item`；分段 `track → ind → ghost → glare → texts`；分P `img → glare → txt/chev`。glare 永远在文字之下、在底图之上；`_place_indicator`/`_show_glare` 需保持 `glare` 在 `ghost` 之上。按钮按下/释放缩放通过 `self._scale` 量化 + `Assets.button(..., rect=rect, scale=...)` 实现，`key` 必须带 rect 位置与 scale；`cancel_animation()` 复位到 1.0；`set_enabled(False)` 也会取消动画并复位。
27. **macOS 第二实例激活必须限时且不能留 osascript**：`activate_instance` 用 `System Events` 与 `tell application id "com.local.ytdl.h265" to activate` 把已有窗口置前；当自动化权限尚未授权时，`osascript` 会挂在系统授权提示上。`_run_quiet` 必须保持 `Popen(stdin/stdout/stderr=DEVNULL, start_new_session=True)` + `wait(timeout≤1.2)`，超时 `killpg(SIGKILL)` 整组（`_notify_mac` 1.0s）。**不要改回 `subprocess.run(capture_output=True, timeout=…)`**：kill 掉 osascript 后若其子进程继承了管道，`communicate()` 会一直等 EOF，第二实例将永不退出（v1.2 构建过程中实际踩到；修复后最坏约 3.4s 返回、无残留 osascript）。新增任何会弹系统 UI 的辅助子进程调用也要用这种“DEVNULL + 进程组 + 限时强杀”的模式。

28. **【v1.3 Qt】包裹 NSGlassEffectView 后 Qt 窗口几何缓存会坏**：替换 `nsWindow.contentView` 后，`window.x()/window.y()` 可能变成 `(0,0)`/`(0,-980)`，`QWidget.move()` 无效；但 `winfo_rootx()/rooty()`（`mapToGlobal`）仍给出真实屏幕坐标。所以：拖动窗口必须走 `plat.move_window(window,x,y)`（macOS 直接 `NSWindow.setFrame_display_`，y 轴按 `NSScreen.mainScreen().frame().size.height - y - h` 换算成 Cocoa 左下原点）；弹窗与任何全局定位用 `winfo_rootx/rooty`；拖动起点用 `e.x_root - root.winfo_rootx()`。**不要**把 `plat.move_window` 改回 `window.move()`；也不要因为 `window.pos()` 返回 (0,0) 就以为窗口不在屏幕上（NSWindow 实际位置是对的）。
29. **【v1.3 Qt】`QtCanvas.move` 命名冲突**：`QtCanvas` 既是窗口又是“画布”，图元平移必须命名为 `move_item`；若叫 `move` 会覆盖 `QWidget.move(x,y)`，`root.move(x,y)` 报 `missing 1 required positional argument`。同理谨慎在 QtCanvas 上定义与 QWidget 同名的方法（`geometry/update/close` 等）；目前 `geometry()` 被保留成返回空串的兼容占位，仅因内部不再调用。`update()` 只调 `super().update()`，不要在里面 `processEvents()`。
30. **【v1.3 Qt】事件 plumbing**：`QtCanvas.mousePressEvent` 先派发 `tag_bind("<Button-1>")` 命中的文本（错误详情链接），再调 `App.on_press`；右键同时由 `mousePressEvent`（RightButton）和 `contextMenuEvent` 触发 `on_context`；滚轮 `delta` 统一转 ±120，`FormatList.wheel` 只看符号；**Qt 双击的第二个点击是 `mouseDoubleClickEvent` 而不是 `mousePressEvent`**，所以 `mouseDoubleClickEvent` 里也调 `on_press`，否则列表双击激活（0.42s 计时）永远不触发。`QLineEdit` 是 Canvas 的子控件，它的点击/键盘事件不经过 Canvas（靠 `focusInEvent/focusOutEvent → _on_field_focus`、`textChanged → LineVar._notify`、`returnPressed → parse`）。
31. **【v1.3 Qt】输入框样式**：`GlassLineEdit` 用 QSS `background-color: rgba(8,13,26,132)` + `border-radius: 15px`，Qt 会把 rgba 背景合成在父控件已画内容之上；若改成不透明色会挡住胶囊玻璃。占位符颜色必须写 `QPalette.ColorRole.PlaceholderText`（QSS 的 color 不覆盖 placeholder）；`WA_MacShowFocusRect` 关掉系统焦点框、由 `ring_item` 自绘粉色光环。`setTextMargins(12,0,10,0)` 给圆角留内边距。
32. **【v1.3 Qt】无边框窗口的拖动/最小化/关闭**：拖动只在 `hit is None and e.y < 84` 时启动（避免从按钮/输入框拖）；`btn_min` 调 `root.showMinimized()`（Qt/PyObjC 包裹后仍工作，`isMinimized()` 为 True，`showNormal()` 可恢复）；`btn_close` 走 `on_close()`；没有原生菜单栏，`_about` 通过右键菜单「关于」访问；`QShortcut(StandardKey.Quit/Close)` 提供 ⌘Q/⌘W（Win 为 Ctrl）。右键菜单用 `menu.exec(QPoint(e.x_root, e.y_root))`，全局坐标取自 Qt 事件。
33. **【v1.3】依赖分平台，绝不能混装**：`vendor/` 是 macOS 版（`PySide6` py3.13 universal2 dylibs/frameworks + `shiboken6` + `objc/AppKit/Foundation/CoreFoundation/PyObjCTools/Cocoa` + Pillow mac + yt-dlp）；`vendor_win/` 是 Windows 版（`PySide6` `.pyd`/DLL/`plugins/platforms/qwindows.dll` + `shiboken6` + Pillow win）。`build_windows.sh` 用**白名单**只从 `vendor/` 取 `yt_dlp/` 与 `yt_dlp-*.dist-info`，再整份复制 `vendor_win/`（不要改回“复制 vendor 再排除”，实测会漏掉 `AppKit/Foundation/PyObjCTools/bin/share` 等 macOS 残留）。Windows 包自检最少看：`vendor/PySide6/plugins/platforms/qwindows.dll`、`PySide6/QtCore.pyd`、`PySide6/QtWidgets.pyd`、`shiboken6/Shiboken.pyd`、`PIL/_imaging.cp313-win_amd64.pyd`；mac 包里必须有 `vendor/PySide6/`、`vendor/objc/`。下载 wheel 用清华镜像（`--index-url https://pypi.tuna.tsinghua.edu.cn/simple`），files.pythonhosted 在本机代理下会失败。
34. **【v1.3】PySide6 启动/打包代价**：`PySide6-Essentials` macOS 解压 348 MB、Windows 214 MB，`.app` 510 MB、Windows 目录 625 MB（zip 233 MB）、交接 ZIP 随 vendor 增大到 **668 MB**（18,622 个文件）；冷启动首次 `import PySide6` 较慢（可能数秒，之后约 0.4–0.7s）。macOS wheel 标签 `macosx_14_0_universal2` → `Info.plist LSMinimumSystemVersion=14.0`。`build_app.sh` 用 `cp app/*.py` 避免漏掉新增 `qt_canvas.py`；`codesign --force --deep --sign -` 对嵌入的 Qt frameworks/dylibs 有效（`codesign --verify --deep --strict` 通过）。启动器校验 `import PySide6.QtWidgets, PIL`（PyObjC 可选：导入失败时无原生玻璃但仍透明窗口）。
35. **【v1.3】测试与截图的假象**：(a) `screencapture -l <wid>` 截透明窗口只包含窗口自身图层，看起来像深色不透明底——**不能**用来判断“是否透出桌面”，必须 `screencapture -x` 全屏后裁剪；(b) 合成 hover 后如果 `processEvents()` 时真实光标不在窗口上，Qt 会送来 leave/motion 把 hover/glare 清掉（`part_box.hover=False`）；同步断言，或用 CoreGraphics `CGWarpMouseCursorPosition`（本机实测可触发真实 `mouseMoveEvent` → hover/glare/`hand2`）；(c) `QTest.mouseClick/mousePress/mouseRelease` 是可靠的；`QTest.mouseMove` 在本机对未激活/特殊窗口不稳，不要依赖它做 hover 测试；(d) `tools/gui_flow_test.py` 首次运行可能遇到本机代理瞬断（`Unable to connect to proxy / RemoteDisconnected`），重跑即可，不是代码问题。
36. **【v1.3】可访问性在 Qt 下的落点**：`REDUCE_MOTION` 逻辑全部保留（`_bounce_to`、glare、分段弹簧、行显现、弹窗高度、光环、进度）；`REDUCE_TRANSPARENCY` 分支在 `glass_ui._panel_overlay`（暗染 234→242）、`_make_button_photo`（base +110/+40）、`Assets.panel` 缓存 key、`App._build_ui`（先画 `opaque_backdrop`）和 `App.attach_native_backdrop`（直接返回 `"opaque"`，不挂系统玻璃）。改材质参数时记得两边都检查；`prefers_increase_contrast()` 仍只检测未用样式。

---

## 8. Windows 真机首次验证清单（当前最高优先级）

> 现状：v1.3.0 Windows 便携包（625 MB，含 Python 3.13.18 + PySide6 6.12.1 + ffmpeg + yt-dlp，`dist/YouTube-DL-Windows.zip` 233 MB）在 macOS 上交叉组装，只做了静态校验：`app/*.py` MD5 与源码一致、`vendor/` 白名单无 macOS 残留（无 `objc/AppKit/...`、无 `*.dylib`）、`PySide6/plugins/platforms/qwindows.dll`、`PySide6/QtCore.pyd`、`PySide6/QtWidgets.pyd`、`shiboken6/Shiboken.pyd`、`PIL/_imaging.cp313-win_amd64.pyd`、VBS ASCII CRLF 均在；**从未在真实 Windows 上启动过**。Qt 版首次真机风险比 v1.2 高（Qt 平台插件、分层窗口透明、DWM 亚克力、无边框事件、弹窗透明合成），请按顺序验证并记录：

1. 解压整个 `YouTube-DL-Windows/`，双击 `Start YouTube-DL.vbs`。预期：只出现一个无边框、圆角、900×980 的窗口「视频下载器 v1.3.0」，无控制台/黑框。若窗口不出现或闪退：
   - 查看 `%LOCALAPPDATA%\YouTube-DL\crash.log` 与 `app.log`（启动成功时 main 会写 `start v1.3.0 backdrop=...`）；
   - 在 `YouTube-DL-Windows` 下开 cmd 运行 `.\python\python.exe .\app\main.py` 看 stderr。常见：
     * `Could not load the Qt platform plugin "windows"` → 确认 `vendor\PySide6\plugins\platforms\qwindows.dll` 存在且未被安全软件隔离；可临时 `set QT_QPA_PLATFORM_PLUGIN_PATH=%CD%\vendor\PySide6\plugins\platforms`；把 `vendor\PySide6\Qt\bin` 加进 PATH 帮助定位缺的 Qt6*.dll；
     * `ImportError: DLL load failed while importing QtCore` → 缺 MSVC 运行库或 DLL 被隔离（`vendor\PySide6`、`vendor\shiboken6` 内自带 msvcp140/vcruntime140 系列，检查是否齐全）；
     * `No module named PySide6` → `vendor\PySide6` 没进包（`build_windows.sh` 白名单没复制到 `vendor_win`）。
2. 观感：窗口是否**真实透出桌面**（拖动窗口时后面壁纸/窗口随之变化）。`app.log` 的 `backdrop=` 若为 `win_acrylic` 表示亚克力模糊生效；为 `none` 表示亚克力 API 失败但 Qt 逐像素透明仍生效（桌面可见、无模糊，UI 仍可用）。检查圆角、微软雅黑文字清晰度、无裁切（底部坞与 `v1.3.0` 可见）；窗口尺寸固定 900×980（高 DPI 见第 10 步）。
3. 拖动/窗口控制：按住顶部空白/标题区拖动应平滑移动（Windows 走 `window.move`）；右上角 – 最小化 / 任务栏恢复；✕ 退出；右键空白出现「关于 视频下载器 v1.3.0」「退出」；启用 Cookie 后右键 Cookie 按钮出现「清除 Cookie」。
4. 输入/悬停：点击输入框出现粉色光环、能输入/粘贴、回车解析；鼠标移到 解析/粘贴/更改/主按钮 上应变亮并在指针处出现跟随高光；按住按钮鼓起约 4% 且内部变亮、松手回弹；移出窗口 hover 消失。
5. 输出格式分段：悬停未选中胶囊出现幽灵高光；点击后指示器弹簧滑动带轻微过冲、文字变白加粗、右侧提示/主按钮/`settings.json` 同步；重启保持上次选择。
6. 分P：解析 `https://www.bilibili.com/video/BV15dCizXEmN` → 右上出现分P胶囊；点击后弹窗应为无系统边框的圆角深色面板，从单项高度向下展开到完整高度，点击 P3 后标题/列表/地址栏更新并关闭；点击外部或 Esc 也能关闭。若弹窗全透明看不见/黑块：这是 `_PopupCanvas`（`Qt.Popup | FramelessWindowHint` + `WA_TranslucentBackground`）在 Windows 的兼容性问题，可先把 popup 改为 `translucent=False` 并给面板底图完全不透明作为临时方案再迭代。
7. 三种输出模式（B 站 360p；网络允许时再测 YouTube）：与 v1.2 验收一致——原格式 `.mp4` h264/avc1/aac；H.264 23.2MB h264/avc1/aac 640×360；H.265 18.1MB hevc/hvc1/aac/mp4 640×360；NVENC 失败自动回退 libx264/libx265；用 `bin\ffprobe.exe` 贴出字段。
8. 取消/关闭清理/单实例/残留：下载中取消；下载中关闭确认；再次双击 Start VBS 第二进程应在约 3–5 秒内退出且只保留 1 个实例（`activate_instance` 在 Windows 用 `EnumWindows`，不同于 macOS 的 osascript）；退出后 `run.json` 不存在、`tmp` 为空、任务管理器无 `ffmpeg.exe`/`pythonw.exe` 残留。
9. 可访问性：设置→辅助功能→视觉效果→关闭「动画效果」→重启（或 cmd `set YTDL_REDUCE_MOTION=1` 后 `python\python.exe app\main.py`）：按压不鼓起、分段即时到位、弹窗不展开；设置→个性化→颜色→关闭「透明效果」→重启（或 `set YTDL_REDUCE_TRANSPARENCY=1`）：应显示不透明深色圆角底+近不透明面板，文字清晰。
10. 高 DPI（100% / 125% / 150%）：Qt 使用逻辑像素（`Layout(1.0)`，窗口 900×980 逻辑像素，由 Qt 映射到物理像素）；检查文字/按钮是否溢出、是否模糊、点击是否偏移。若异常记录缩放、屏幕分辨率与 `win.devicePixelRatioF()`。
11. 中文路径、中文/超长标题、重复下载 ` (2)`、Cookie 导入（Netscape cookies.txt）同 v1.2。
12. 把结果如实写回本文件（把 §2 的 v1.3 Windows 行改为 ✅/❌ 并贴证据/堆栈/截图）。

**可能的 Windows Qt 问题预判**：
- **窗口全黑/不透明**：`WA_TranslucentBackground` 需要 Windows 10 1803+ 的逐像素透明合成；若黑屏，先试 `set YTDL_REDUCE_TRANSPARENCY=1`（不透明底保底），再查 PySide6 版本与显卡驱动。
- **亚克力无效/掉帧**：`SetWindowCompositionAttribute` 在部分 Win11 版本与 Qt 分层窗口组合下可能无效或开销高；不影响功能，退化为逐像素透明→可接受，或改用 `DwmSetWindowAttribute(DWMWA_SYSTEMBACKDROP_TYPE)` 方案并真机验证。
- **拖不动窗口**：只在 y<84 且无命中控件处启动拖动；检查 `_on_press` 的 `hit is None and e.y < 84` 与 `winfo_rootx/rooty`（Qt 在 Windows 上 `mapToGlobal` 正常）。
- **弹窗位置/遮挡**：`Qt.Popup` 默认置顶并抓取鼠标；若多显示器负坐标异常，记录 `top.pos()` 与 `winfo_rootx/rooty` 再补偿。
- **enter/return 被输入法吃掉** → 用 `entry.returnPressed`（Qt 标准信号）并测试中文输入法组合下回车。
- **Qt 插件/VC 运行库缺失** → 见第 1 步；打包时 `vendor/PySide6/Qt/bin`、`vendor/PySide6/plugins` 必须完整保留，不能裁剪 `platforms/qwindows.dll`、`styles`、`imageformats` 等目录。

---

## 9. 已知限制与未完成事项

**功能/行为限制**
- **界面 v1.3 已改为真实透明窗口 + 原生玻璃**：macOS 27 用系统 `NSGlassEffectView`（真实透出桌面、系统实时模糊/折射/边缘高光），更旧 macOS 回退 `NSVisualEffectView`（仅模糊，无折射/玻璃边缘）；Windows 为逐像素透明 + 尝试 DWM 亚克力（失败=透明但无模糊，未真机验证）。整窗共用一块系统玻璃，**没有逐面板独立折射**；v1.2 的内置极光壁纸与 Pillow SDF 折射代码已删除（存档在 `.archive/v1.2.0-2026-12-21/`）。窗口固定 900×980 逻辑像素、不可拉伸、无边框：没有系统标题栏/红绿灯/最大化，只在右上角自绘 – 与 ✕ 并支持按住头部拖动；没有原生菜单栏，关于/退出与清除 Cookie 放在右键菜单。PySide6 依赖使 `.app` 达 510 MB、Windows 包 625 MB；冷启动首次导入 Qt 可能需数秒；`prefers_increase_contrast()` 仍未接入样式；图标仍写着 “H.265”。
- 原格式模式保留原始编码与采样，**不保证所有播放器都能直接解码**：例如 YouTube VP9/Opus 的 `.webm` 建议用 Chrome/Edge/VLC/IINA；若所选视频与音频容器无法组成纯 mp4/webm（如 webm 视频找不到 webm 音频），会无损封装为 `.mkv`（FFmpeg 副本，不重编码）。
- 原格式模式的体积/时长与源一致；转码模式按质量参数重新编码，体积可能与源明显不同（如 B 站 360p 示例：原格式 14.1MB、H.264 23.2MB、H.265 18.1MB），这是“无码率目标”的预期行为。
- HDR 源选 H.264 会输出 8-bit SDR（bt709），不做 HDR→SDR 色调映射；HDR 保留仅限 H.265 模式（VideoToolbox 实测支持 main10；Windows 上 `hevc_nvenc` main10 未实测）。
- 直播（`is_live`）、YouTube 会员专属/年龄限制/需登录、B 站番剧/地区限制/大会员清晰度（无 Cookie 时）不可用或被降级；Cookie 只支持 Netscape `cookies.txt`。
- YouTube 播放列表若被解析为 playlist，会被当成多个「分P」展示；B 站合集同理。
- 仅支持横屏/短边归一；竖屏/非常规分辨率按短边归一显示，排序可能不直观。
- 没有下载队列/批量多选；一次一个下载任务；不提供历史记录。
- 不支持系统代理设置界面（依赖环境变量/系统网络）。

**工程/移植待办（按优先级）**
1. **Windows 真机验证并修复**（§8），把结果写回本文件或新备忘；唯一没有 runtime 实证的平台。重点验证（v1.3）：PySide6/Qt 平台插件加载与无边框透明窗口、DWM 亚克力是否生效/回退是否可读、拖动/最小化/弹窗（Qt.Popup）在 Windows 的行为、指针 hover 高光与弹簧按压、可访问性（动画/透明效果关闭）、三模式 NVENC 回退、Job Object/单实例/无控制台。
2. **在可访问 YouTube 的网络复跑 `tools/gui_flow_test.py` 全量**（不带 `--skip-youtube`），确认 YouTube 的 H.265 与“原格式（VP9+Opus → .webm）”端到端通过，并把结果记入 §2。
3. **macOS 自包含**：`.app` 依赖本机 Python 3.13（`vendor/PySide6`、`PIL`、`objc` 都是 cp313 轮子，PySide6 6.12 要求 macOS 14+）；给无开发环境的 Mac 用时需内嵌 Python 运行时（类似 Windows 包）。`bin/ffmpeg` 为 arm64；Intel Mac 需换 x86_64 ffmpeg 与对应 PySide6 轮子（Essentials 是 universal2，理论兼容）。
3.5 **视觉后续（可选）**：v1.3 已实现真实桌面透出 + macOS 27 原生 `NSGlassEffectView`（系统液态玻璃）；仍可做：逐面板独立 `NSGlassEffectView`/玻璃分组（目前整窗一块玻璃 + 自绘叠加层）、窗口可缩放、Windows 亚克力真机适配、原生菜单栏/系统红绿灯（当前自绘按钮）、`Increase Contrast` 样式、把图标从 “H.265” 重绘为多格式图标。
4. **升级 yt-dlp** 并回归（站点解析规则经常变）；可考虑应用内加“检查更新”提示。
5. 测试脚本平台化：把 `pgrep`、`/tmp` 等 Unix 假设改为 `platform_utils` 等价实现，使 `tools/gui_flow_test.py` 也能在 Windows 上跑。
6. 打包/分发：代码签名与公证；把 `build_windows.sh` 的组装移植为 PowerShell 原生脚本。
7. 可选增强：下载队列、代理设置、其它站点（需同步改 `_valid_url` / `_normalize_url` 白名单）、更多硬件编码回退（QSV/AMF）、图标去除“H.265-only”字样。

---

## 10. 给接手 Agent 的工作约定

- 改代码前先 `python3 -m py_compile app/main.py app/glass_ui.py app/qt_canvas.py app/engine.py app/platform_utils.py tools/liquid_glass_test.py tools/gui_flow_test.py`；改完必须重跑受影响路径的测试（功能：`tools/gui_flow_test.py --skip-youtube`；界面/动效：`tools/liquid_glass_test.py --all`），并在最终汇报里贴出 `ffprobe` 关键字段（vcodec/tag/acodec/format/宽高/时长）、文件大小、输出路径；界面改动要截图检查关键状态（默认模式 & `YTDL_REDUCE_TRANSPARENCY=1`）。
- **存档点与回退**：`.archive/v1.2.0-2026-12-21/` 保存了 v1.3 重写前的 v1.2.0（Tkinter + Pillow 折射完整源码/文档/`.app`/Windows 应用代码/`RESTORE.md`）；`.archive/v1.1.0-2026-12-21/` 保存 v1.1.0；`.archive/v1.0.0-2026-12-20/` 保存 v1.0.0。若 v1.3 的 Qt/透明方案在目标机器不可接受，按 `.archive/v1.2.0-2026-12-21/RESTORE.md` 恢复源码、`dist`、`~/Applications` 与 Windows 应用代码即可（回退到 Tk 版不需要 macOS/Windows 的 PySide6，但 `vendor/` 里留着 PySide6 无害；如需彻底还原可再删 `vendor/PySide6|shiboken6|objc|AppKit|Foundation|CoreFoundation|PyObjCTools|Cocoa|pyobjc_*` 与 `vendor_win` 的 PySide6/shiboken6）。三个存档点均不随交接 ZIP 附带。
- 不夸大验证：区分「代码已写」「静态校验」「合成流实测」「真机/真站实测」。不要把本文件里的“已完成”当成你所在新机器的验证结果。
- 保持 UI 单窗口、无终端：macOS 不要用普通 shell 脚本双击启动；Windows 不要引入常驻控制台窗口。
- 更新 `vendor/` 时只动 `vendor/`，然后重打包；不要手改第三方库文件。
- 新发现的问题/决策追加到 `.workbuddy/memory/`（按日期）或本文件的「已知限制/待办」。
- 用户使用中文交流；界面文案为简体中文；回复简洁但要包含结果与风险。

### 关键命令速查

```bash
# 语法检查
python3 -m py_compile app/main.py app/glass_ui.py app/qt_canvas.py app/engine.py app/platform_utils.py tools/gui_flow_test.py tools/liquid_glass_test.py

# macOS 重建 + 校验 + 安装副本
./build_app.sh && codesign --verify --deep --strict dist/YouTube-DL.app
rm -rf "$HOME/Applications/YouTube-DL.app" && ditto dist/YouTube-DL.app "$HOME/Applications/YouTube-DL.app"

# Windows 包重建（macOS/Linux/Git Bash）
./build_windows.sh && cd dist && rm -f YouTube-DL-Windows.zip && zip -qr -X YouTube-DL-Windows.zip YouTube-DL-Windows

# 输出文件校验（视频编码/tag/分辨率/音频/容器/时长）
./bin/ffprobe -v error -show_entries stream=codec_name,codec_tag_string,width,height -show_entries format=format_name,duration -of json "<output>"

# GUI 全流程测试
python3 tools/gui_flow_test.py                 # YouTube + 哔哩哔哩
python3 tools/gui_flow_test.py --skip-youtube  # 仅哔哩哔哩（当前网络到不了 YouTube 时）

# 液态玻璃交互/可访问性自测（不联网）
YTDL_NO_PREWARM=1 python3 tools/liquid_glass_test.py --all
```

### 相关档案
- 备忘：`.workbuddy/memory/2026-12-11.md`、`.workbuddy/memory/2026-12-20.md`、`.workbuddy/memory/2026-12-21.md`
- 自动化测试：`tools/gui_flow_test.py`（联网功能回归）、`tools/liquid_glass_test.py`（不联网界面/动效/降低动态效果自测）
- 改版存档点：`.archive/v1.2.0-2026-12-21/`（v1.3 Qt 重写之前，Tkinter 最终版）、`.archive/v1.1.0-2026-12-21/`（v1.2 之前）、`.archive/v1.0.0-2026-12-20/`（玻璃 UI 之前）；各含 `RESTORE.md` 回退命令
- v1.3 新增核心文件：`app/qt_canvas.py`（Qt 图元引擎）、`app/glass_ui.py`（透明叠加层+控件）、`app/main.py`（Qt 入口）、`app/platform_utils.py` 的 `apply_window_backdrop/move_window`；v1.2 历史实现在存档与 §4.7/§4.8
- 图标生成：`tools/make_icon.py`（macOS）、`tools/make_ico.py`（Windows）

---

## 11. GitHub 与 git 版本管理（2026-12-22 新增）

- 工作区自 2026-12-22 起为 git 仓库：分支 `main`，远端 `origin` = https://github.com/Nattreidadottir/YouTube-DL （公开仓库）。
- 首个提交 `68760d2`（即标签 `v1.3.0`）纳入 29 个文件：`app/` 源码与图标、`tools/`、`packaging/`、`build_app.sh`、`build_windows.sh`、`HANDOFF.md`、`README.md`、`.gitignore`、`.gitattributes`。`dist/`、`vendor/`、`vendor_win/`、`bin/`、`.archive/`、`*.zip`、`.workbuddy/` 属于构建产物/离线依赖/本地数据，由 `.gitignore` 排除；需要时用 `build_app.sh`、`build_windows.sh` 重新生成，或按 §5 重新下载 vendor。
- 凭据：GitHub CLI `~/.local/bin/gh`（v2.108.0）已登录账号 `Nattreidadottir`，并已执行 `gh auth setup-git`（全局 git credential helper = `gh auth git-credential`，令牌保存在 keyring）。之后在本目录直接 `git push`、`git pull`、`gh pr create` 等无需再输入令牌。
- 发版流程：改 `app/main.py` 的 `APP_VERSION`、`packaging/Info.plist`、README/HANDOFF 中的版本号 → 测试（§6）→ `git add -A && git commit -m "vX.Y.Z: ..."` → `git tag -a vX.Y.Z -m "..."` → `git push && git push --tags`。
- 仓库级提交身份为 `nattreidadottir <nattreidadottir@users.noreply.github.com>`（未改全局配置），需要时用 `git config user.name` / `git config user.email` 修改。
- `.archive/` 的旧版本快照不在仓库里（体积大）；版本历史以 git 标签 + `.archive/` 双轨保留。
