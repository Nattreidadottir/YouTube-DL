#!/usr/bin/env python3
"""GUI 端到端自测：YouTube / 哔哩哔哩（分P）→ 原格式 / H.264 / H.265 → 取消 → 退出清理。

用法：
  python3 tools/gui_flow_test.py                 # 两站全测
  python3 tools/gui_flow_test.py --skip-youtube  # 仅测哔哩哔哩（YouTube 网络不可达时）
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT / "app"))

from PySide6.QtWidgets import QApplication

import glass_ui as gui
import main as M
from engine import remux_container
from qt_canvas import QtCanvas

YT = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
BILI = "https://www.bilibili.com/video/BV15dCizXEmN?p=2"
OUT_ROOT = Path(os.environ.get("YTDL_TEST_OUT") or "/tmp/gui-flow-test")
SKIP_YT = "--skip-youtube" in sys.argv
MODES = ("original", "h264", "h265")


def pump(root, seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.02)
        if until and until():
            return True
    return False


def wait_parse(root, app, timeout=120):
    ok = pump(root, timeout, until=lambda: bool(app.combos) and not app.busy)
    if not ok:
        raise RuntimeError("parse timeout: " + str(app.lbl_status.cget("text")))
    if app.lbl_status.cget("fg") == M.RED:
        raise RuntimeError("parse error: " + str(app.lbl_status.cget("text")))


def probe(path: Path):
    out = subprocess.run(
        [str(ROOT / "bin" / "ffprobe"), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    data = json.loads(out.stdout or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt = data.get("format") or {}
    return {
        "vcodec": v.get("codec_name"), "tag": v.get("codec_tag_string"),
        "w": v.get("width"), "h": v.get("height"),
        "acodec": a.get("codec_name"),
        "container": fmt.get("format_name"), "duration": float(fmt.get("duration") or 0),
        "size": int(fmt.get("size") or 0),
    }


def expected_streams(combo: dict, mode: str):
    """返回 (期望视频编码, 期望视频 tag, 期望音频编码)。"""
    if mode == "h265":
        return "hevc", "hvc1", "aac"
    if mode == "h264":
        return "h264", "avc1", "aac"
    vmap = {"vp9": "vp9", "vp09": "vp9", "av01": "av1", "avc1": "h264",
            "hev1": "hevc", "hvc1": "hevc"}
    acodec = (combo.get("a_codec_raw") or combo.get("a_codec") or "").lower()
    if acodec.startswith("mp4a") or acodec == "aac":
        exp_a = "aac"
    elif acodec.startswith("opus"):
        exp_a = "opus"
    elif acodec.startswith("vorbis"):
        exp_a = "vorbis"
    elif acodec.startswith("flac"):
        exp_a = "flac"
    else:
        exp_a = None
    return vmap.get(combo["codec"], combo["codec"]), None, exp_a


def check_download(root, app, height, out_dir: Path, mode: str, expect_part=None):
    out_dir.mkdir(parents=True, exist_ok=True)
    app.last_output = None
    idx = next((i for i, c in enumerate(app.combos) if c["height"] == height), None)
    if idx is None:
        raise RuntimeError(f"no combo {height}p; have {[c['height'] for c in app.combos]}")
    combo = app.combos[idx]
    app.formats.select(idx)
    app.set_mode(mode)
    assert app.mode == mode, app.mode
    assert app.btn_action.cget("text") == M.MODE_INFO[mode]["action"]
    print(f"  mode={mode} combo={combo['height']}p{combo['fps']} v={combo['vid']}/{combo['vext']}"
          f" a={combo.get('aid')}/{combo.get('aext')} raw_a={combo.get('aid_raw')}/{combo.get('aext_raw')}")
    app.out_dir = out_dir
    app.start_download()
    ok = pump(root, 480, until=lambda: app.last_output is not None or
              (not app.busy and app.lbl_status.cget("fg") == M.RED))
    if not app.last_output:
        raise RuntimeError("download failed: " + str(app.lbl_status.cget("text")))

    meta = probe(app.last_output)
    exp_v, exp_tag, exp_a = expected_streams(combo, mode)
    has_audio = bool(combo.get("aid")) or bool(combo.get("has_audio"))
    print(f"  downloaded {app.last_output.name} ({app.last_output.stat().st_size} bytes)")
    print("  probe:", meta)

    if mode == "original":
        audio_ext = combo.get("aext_raw") if combo.get("aid_raw") else ""
        exp_ext = remux_container(combo.get("vext") or "", audio_ext or "")
        assert app.last_output.suffix.lower() == f".{exp_ext}", (app.last_output.name, exp_ext)
        if exp_ext == "mp4":
            assert "mp4" in (meta["container"] or "")
        else:
            assert "webm" in (meta["container"] or "") or "matroska" in (meta["container"] or "")
        assert meta["vcodec"] == exp_v, (meta["vcodec"], exp_v)
        if has_audio:
            assert meta["acodec"] == exp_a, (meta["acodec"], exp_a)
    else:
        assert meta["vcodec"] == exp_v and meta["tag"] == exp_tag, meta
        assert meta["acodec"] == "aac", meta
        assert "mp4" in (meta["container"] or ""), meta
        # 快速转码不应改变分辨率
        assert (meta["w"], meta["h"]) == (combo.get("width"), combo.get("real_height")), (meta, combo)

    if combo.get("duration"):
        assert abs(meta["duration"] - float(combo["duration"])) < 2.0, (meta["duration"], combo["duration"])
    if expect_part:
        assert expect_part in app.last_output.name, app.last_output.name
    tmp = M.SUPPORT / "tmp"
    left = [p.name for p in tmp.iterdir()] if tmp.exists() else []
    assert not left, f"temp leftovers: {left}"
    return app.last_output


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for f in OUT_ROOT.rglob("*"):
        if f.is_file() and f.suffix.lower() in (".mp4", ".mkv", ".webm"):
            f.unlink()

    qapp = QApplication(sys.argv[:1])
    L = gui.Layout(1.0)
    root = QtCanvas(width=L.W, height=L.H)
    app = M.App(root)
    root.show()
    QApplication.processEvents()
    kind = app.attach_native_backdrop()
    QApplication.processEvents()
    print("  window: PySide6 Qt + backdrop =", kind)
    try:
        if not SKIP_YT:
            print("STEP youtube")
            app.url_var.set(YT)
            app._current_url = ""
            app.parse()
            wait_parse(root, app)
            print("  title:", app.info.get("title"), "| combos", len(app.combos))
            check_download(root, app, 360, OUT_ROOT / "yt-h265", "h265")
            check_download(root, app, 360, OUT_ROOT / "yt-orig", "original")

        print("STEP bilibili multi-part")
        app.url_var.set(BILI)
        app._current_url = ""
        app.parse()
        wait_parse(root, app)
        assert app.engine.part_total == 4, app.engine.part_total
        assert app._parts[:2] == ["P1", "P2 · 日"], app._parts
        print("  title:", app.info.get("title"))
        print("  parts:", app._parts)

        app.part_box.current(2)
        app._on_part_change()
        pump(root, 15, until=lambda: app.engine.part_index == 2 and
             "p03" in (app.info.get("title") or ""))
        assert app.engine.part_index == 2, app.engine.part_index
        assert app.engine.active_url.endswith("?p=3"), app.engine.active_url
        print("  switched:", app.info.get("title"), "|", app.engine.active_url)

        for mode in MODES:
            check_download(root, app, 360, OUT_ROOT / f"bili-{mode}", mode, expect_part="[P3")

        print("STEP cancel")
        app.formats.select(0)
        app.set_mode("h265")
        app.out_dir = OUT_ROOT / "cancel"
        app.out_dir.mkdir(parents=True, exist_ok=True)
        app.start_download()
        pump(root, 6)
        assert app.busy
        app.engine.cancel()
        pump(root, 40, until=lambda: not app.busy)
        print("  status:", app.lbl_status.cget("text"))
        pump(root, 2)
        tmp = M.SUPPORT / "tmp"
        left = [p.name for p in tmp.iterdir()] if tmp.exists() else []
        assert not left, f"temp after cancel: {left}"
        pg = subprocess.run(["pgrep", "-fl", "Library/Application Support/YouTube-DL/tmp"],
                            capture_output=True, text=True).stdout.strip()
        assert not pg, pg
        print("  cancel clean")

        print("STEP close")
        app.set_mode("h265")
        app.on_close()
        time.sleep(1)
        assert not (M.SUPPORT / "run.json").exists()
        print("ALL PASS")
        return 0
    except Exception:
        try:
            app.on_close()
        except Exception:
            pass
        raise


if __name__ == "__main__":
    sys.exit(main())
