#!/bin/bash
# 组装可双击的 macOS 应用包（自包含代码、ffmpeg、yt-dlp、PySide6/PyObjC 运行时）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP="$ROOT/dist/YouTube-DL.app"
RES="$APP/Contents/Resources"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES/app/assets" "$RES/bin" "$RES/vendor"

cp "$ROOT/packaging/Info.plist" "$APP/Contents/Info.plist"
cp "$ROOT/app/"*.py "$RES/app/"
cp "$ROOT/app/assets/icon.png" "$RES/app/assets/icon.png"
cp "$ROOT/app/assets/icon.ico" "$RES/app/assets/icon.ico" 2>/dev/null || true
cp "$ROOT/app/assets/icon.icns" "$RES/icon.icns"
cp "$ROOT/bin/ffmpeg" "$ROOT/bin/ffprobe" "$RES/bin/"
chmod +x "$RES/bin/ffmpeg" "$RES/bin/ffprobe"

rsync -a --exclude '__pycache__' --exclude '*.pyc' "$ROOT/vendor/" "$RES/vendor/"

cat > "$APP/Contents/MacOS/YouTube-DL" <<'LAUNCHER'
#!/bin/sh
# 单窗口启动器：不打开终端，不产生控制台窗口
BUNDLE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RES="$BUNDLE_DIR/Resources"
LOG="$HOME/Library/Logs/YouTube-DL.log"
mkdir -p "$HOME/Library/Logs"

# 先设置 PYTHONPATH，确保 PySide6 + Pillow + PyObjC（vendor 内为 cp313 wheel）都能导入
export PYTHONPATH="$RES/vendor"
PY=""
for cand in ${YTDL_PYTHON:-} \
    "$HOME"/.workbuddy/binaries/python/versions/*/bin/python3 \
    /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    [ -n "$cand" ] || continue
    [ -x "$cand" ] || continue
    if "$cand" -c 'import PySide6.QtWidgets, PIL' >/dev/null 2>&1; then
        PY="$cand"
        break
    fi
done

if [ -z "$PY" ]; then
    /usr/bin/osascript -e 'display alert "缺少 Python 3 运行时" message "未找到可加载 PySide6 的 Python 3.13。请安装 Python 3.13 或重新运行 WorkBuddy 运行时安装。"' >/dev/null 2>&1 || true
    exit 1
fi

export PYTHONDONTWRITEBYTECODE=1
export PYTHONUNBUFFERED=1
exec "$PY" "$RES/app/main.py" "$@" >>"$LOG" 2>&1
LAUNCHER
chmod +x "$APP/Contents/MacOS/YouTube-DL"

# 本地 ad-hoc 签名，避免 arm64 启动校验问题
codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true

echo "built: $APP"
