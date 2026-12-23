# 视频下载器（YouTube-DL GUI）

一个纯图形界面的单文件视频下载器：粘贴 YouTube / 哔哩哔哩链接 → 解析标题与全部清晰度/帧率组合 → 选择后下载，最终输出**单一、完整、可播放的本地文件**（不分段、不音画分离）。

当前版本 **v1.3.1**（PySide6 + macOS 原生 Liquid Glass 背景）。

## 功能

- **站点**：YouTube、哔哩哔哩（支持分 P 选择）
- **解析**：粘贴链接一键解析，列出全部可用清晰度 × 帧率组合
- **三种输出模式**（均为单文件 MP4 优先，不涉及分辨率/码率高级选项）：
  | 模式 | 说明 |
  | --- | --- |
  | 原格式 | 只保存不转码，`-c copy` 无损封装，尽量保持原容器（mp4 / webm / mkv） |
  | 转码为 H.265 | 输出 HEVC `hvc1` + AAC 的 `.mp4`，保持源分辨率与帧率 |
  | 转码为 H.264 | 输出 AVC `avc1` + AAC 的 `.mp4`，保持源分辨率与帧率 |
- **硬件编码优先**：macOS 使用 VideoToolbox（`hevc_videotoolbox` / `h264_videotoolbox`），Windows 使用 NVENC（`hevc_nvenc` / `h264_nvenc`），失败自动回退 `libx265` / `libx264`
- **液态玻璃界面**：无边框窗口 + 系统原生 `NSGlassEffectView`（macOS）、圆角玻璃面板/按钮、弹簧按压与高光跟随、分段控件的阻尼弹簧、分 P 弹窗材质化展开；遵循系统「降低动态效果 / 降低透明度」辅助功能设置
- **单实例 + 可清理**：重复启动会激活已有窗口；关闭时清理子进程与临时文件，无残留
- 全流程 GUI：解析、选择、下载、转码/封装、进度与错误提示，均在同一个窗口内完成，启动不弹终端

## 目录结构

```
app/                 应用源码（PySide6）
  main.py            入口、界面组装、事件与状态管理
  glass_ui.py        Liquid Glass 材质、按钮/列表/弹层等自绘控件、图片资源生成
  qt_canvas.py       QPainter 画布与轻量 Tk 风格图元 API
  platform_utils.py  单实例、进程清理、原生玻璃/亚克力挂载、DPI 与字体
  engine.py          yt-dlp 解析/下载、ffmpeg 封装与转码、run.json 进程登记
  assets/            应用图标（png / icns / ico / iconset）
tools/               测试与图标生成脚本
  gui_flow_test.py       全流程自动化测试（解析 → 下载 → 三种模式校验 → 清理）
  liquid_glass_test.py   界面交互 / 可访问性自测（不联网）
  make_icon.py / make_ico.py  图标生成
packaging/Info.plist macOS 应用包描述
build_app.sh         macOS：组装 dist/YouTube-DL.app（需本机 Python 3.13 + vendor 依赖）
build_windows.sh     Windows 便携版：自带 Python 3.13 + PySide6 + ffmpeg + yt-dlp
HANDOFF.md           详细的架构说明、雷区、构建与 Windows 真机验证清单
```

> `dist/`、`vendor/`、`vendor_win/`、`bin/`、`.archive/`、`*.zip` 等构建产物与离线依赖体积很大，已通过 `.gitignore` 排除在版本库之外；它们由构建脚本重新生成或从上游下载。

## 运行与构建

环境：Python 3.13、PySide6-Essentials 6.12+、Pillow、yt-dlp、静态 ffmpeg/ffprobe，以及 macOS 上的 pyobjc（AppKit/Foundation/objc）。

```bash
# 1) 直接运行源码（调试用）
PYTHONPATH=vendor python3 app/main.py
PYTHONPATH=vendor python3 app/main.py --demo-url "https://www.bilibili.com/video/BVxxxx?p=2"

# 2) 构建 macOS 应用包并安装到 ~/Applications
./build_app.sh
cp -R dist/YouTube-DL.app ~/Applications/ && open ~/Applications/YouTube-DL.app

# 3) 组装 Windows 便携版（在 macOS / Linux / Git Bash 下执行，产物在 dist/YouTube-DL-Windows）
./build_windows.sh

# 4) 测试
PYTHONPATH=vendor python3 tools/liquid_glass_test.py --all     # 不联网
PYTHONPATH=vendor python3 tools/gui_flow_test.py --skip-youtube  # 联网，只测哔哩哔哩
```

界面自测可用环境变量 `YTDL_REDUCE_MOTION=1` / `YTDL_REDUCE_TRANSPARENCY=1` 强制开启辅助功能样式；`YTDL_NO_PREWARM=1` 跳过按钮预热。

## 版本

- 当前：`v1.3.1`（对应 git 标签 `v1.3.1`，发布说明见 [Releases](https://github.com/Nattreidadottir/YouTube-DL/releases)）
- `v1.3.1`：修复 macOS 原生窗口阴影在玻璃窗口边缘/圆角留下的 1px 黑色描边（禁用原生窗口阴影）
- 更早版本的完整源码快照保留在本地 `.archive/`（未纳入版本库），每份含 `RESTORE.md` 回退命令
- 详细技术交接、注意事项与待办见 [HANDOFF.md](HANDOFF.md)

## 免责声明

- 本项目仅供学习研究与个人备份使用，请勿用于侵犯他人著作权或违反平台服务条款的用途。
- 下载内容的著作权归原作者及平台所有；使用本工具下载、转码、传播内容所产生的任何法律责任由使用者自行承担。
- 本项目与 YouTube、哔哩哔哩及其关联公司无任何关联，未获其授权或认可；相关名称与商标归各自权利人所有。
- 本项目按「现状」提供，不保证解析接口长期可用（站点改版或风控可能导致失败）。

## 关于 AI 编程

本项目由作者借助 AI 编程工具完成开发与发布：代码、文档与 Release 说明由 AI 生成或经 AI 修订，作者负责提出需求、实机验证与最终审核。AI 生成内容可能存在疏漏，使用前请自行评估；发现问题欢迎提交 Issue。

## 许可

[MIT](LICENSE)
