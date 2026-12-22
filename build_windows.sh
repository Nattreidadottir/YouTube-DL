#!/bin/bash
# 组装 Windows 便携版：自带 Python 3.13 + PySide6 + ffmpeg + yt-dlp
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
CACHE="$ROOT/.build-cache"
OUT="$ROOT/dist/YouTube-DL-Windows"
PY_TAR="$CACHE/python-win.tar.gz"
PY_DIR="$CACHE/python-win/python"
FF_ZIP="$CACHE/ffmpeg-win.zip"
FF_DIR="$CACHE/ffmpeg-win"

PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261210/cpython-3.13.18%2B20261210-x86_64-pc-windows-msvc-install_only.tar.gz"
FF_URL="https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"

mkdir -p "$CACHE"

# 已解压的运行时缓存可直接复用（避免每次重下 300MB+）；缺失时才下载压缩包
if [ ! -d "$PY_DIR" ]; then
    if [ ! -f "$PY_TAR" ]; then
        echo "downloading Python runtime..."
        curl -L --fail --retry 3 -m 900 -o "$PY_TAR" "$PY_URL"
    fi
    rm -rf "$CACHE/python-win"
    mkdir -p "$CACHE/python-win"
    tar -xzf "$PY_TAR" -C "$CACHE/python-win"
fi
if [ ! -f "$FF_DIR/ffmpeg.exe" ] || [ ! -f "$FF_DIR/ffprobe.exe" ]; then
    if [ ! -f "$FF_ZIP" ]; then
        echo "downloading ffmpeg..."
        curl -L --fail --retry 3 -m 1200 -o "$FF_ZIP" "$FF_URL"
    fi
    rm -rf "$FF_DIR"
    mkdir -p "$FF_DIR"
    unzip -q -j "$FF_ZIP" "ffmpeg-master-latest-win64-gpl/bin/ffmpeg.exe" \
        "ffmpeg-master-latest-win64-gpl/bin/ffprobe.exe" -d "$FF_DIR"
fi

rm -rf "$OUT"
mkdir -p "$OUT/app/assets" "$OUT/bin" "$OUT/vendor" "$OUT/python"

cp "$ROOT/app/"*.py "$OUT/app/"
cp "$ROOT/app/assets/icon.png" "$ROOT/app/assets/icon.ico" "$OUT/app/assets/"
cp "$FF_DIR/ffmpeg.exe" "$FF_DIR/ffprobe.exe" "$OUT/bin/"
# 白名单组装 vendor/：跨平台纯 Python 的 yt-dlp 取自 vendor/；
# Pillow / PySide6 / shiboken6 的 Windows cp313 版取自 vendor_win/（不放入 macOS 的 PySide6/PyObjC）
mkdir -p "$OUT/vendor/yt_dlp"
rsync -a --exclude '__pycache__' --exclude '*.pyc' "$ROOT/vendor/yt_dlp/" "$OUT/vendor/yt_dlp/"
rsync -a "$ROOT/vendor/"yt_dlp-*.dist-info "$OUT/vendor/" 2>/dev/null || true
if [ -d "$ROOT/vendor_win" ]; then
    rsync -a --exclude '__pycache__' --exclude '*.pyc' "$ROOT/vendor_win/" "$OUT/vendor/"
fi
if [ ! -f "$OUT/vendor/PySide6/plugins/platforms/qwindows.dll" ] || [ ! -f "$OUT/vendor/PySide6/QtCore.pyd" ]; then
    echo "ERROR: vendor_win is missing Windows PySide6 (PySide6/plugins/platforms/qwindows.dll)" >&2
    exit 1
fi
rsync -a \
    --exclude '*.pdb' --exclude '__pycache__' \
    --exclude 'Lib/site-packages' --exclude 'include' --exclude 'libs' \
    --exclude 'Scripts' --exclude 'tcl/nmake' --exclude 'tcl/*.lib' \
    --exclude 'tcl/tclConfig.sh' --exclude 'tcl/tclooConfig.sh' \
    "$PY_DIR/" "$OUT/python/"

# 启动器：wscript 运行，全程无控制台窗口
python3 - "$OUT" <<'PYEOF'
import sys
from pathlib import Path

out = Path(sys.argv[1])

launcher = r'''Option Explicit
Dim fso, sh, env, base, py, app
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
py = base & "\python\pythonw.exe"
app = base & "\app\main.py"
If Not fso.FileExists(py) Then
    MsgBox "Python runtime is missing:" & vbCrLf & py, 16, "Video Downloader"
    WScript.Quit 1
End If
If Not fso.FileExists(app) Then
    MsgBox "Application files are missing:" & vbCrLf & app, 16, "Video Downloader"
    WScript.Quit 1
End If
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = base
On Error Resume Next
Set env = sh.Environment("PROCESS")
If Not env Is Nothing Then
    env("TCL_LIBRARY") = base & "\python\tcl\tcl8.6"
    env("TK_LIBRARY") = base & "\python\tcl\tk8.6"
    env("PYTHONUTF8") = "1"
    env("PYTHONIOENCODING") = "utf-8"
    env("PYTHONDONTWRITEBYTECODE") = "1"
End If
On Error GoTo 0
sh.Run """" & py & """ """ & app & """", 0, False
'''

shortcut = r'''Option Explicit
Dim fso, sh, base, desktop, lnk
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
desktop = sh.SpecialFolders("Desktop")
Set lnk = sh.CreateShortcut(desktop & "\Video Downloader.lnk")
lnk.TargetPath = base & "\Start YouTube-DL.vbs"
lnk.WorkingDirectory = base
lnk.IconLocation = base & "\app\assets\icon.ico"
lnk.Description = "YouTube / Bilibili downloader (original / H.265 / H.264)"
lnk.Save
MsgBox "Desktop shortcut created.", 64, "Video Downloader"
'''

for name, text in (("Start YouTube-DL.vbs", launcher),
                   ("Create Desktop Shortcut.vbs", shortcut)):
    (out / name).write_bytes(text.replace("\n", "\r\n").encode("ascii"))
PYEOF

echo "built: $OUT"
du -sh "$OUT"
