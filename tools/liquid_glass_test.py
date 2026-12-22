#!/usr/bin/env python3
"""Liquid Glass（Qt + 原生透明）交互 / 动效 / 可访问性自测（不联网）。

用法：
    python3 tools/liquid_glass_test.py            # 默认模式：弹性按压、跟随高光、弹簧指示器、行显现、分P弹窗展开
    python3 tools/liquid_glass_test.py --reduced  # “降低动态效果”模式：动画必须关闭且交互仍正常
    python3 tools/liquid_glass_test.py --all      # 默认模式跑完后，用子进程再跑 --reduced

说明：
- 会创建真实的 900×980 Qt 透明窗口（macOS 上挂 NSGlassEffectView），请在有图形会话的环境运行；
- 不访问网络、不导入 Cookie，只临时修改 `settings.json` 的 `output_format` 并在结束时还原；
- 若当前系统开启了“降低动态效果”，默认模式会跳过动效断言并提示（可设 YTDL_REDUCE_MOTION=0 覆盖）。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
os.environ.setdefault("YTDL_NO_PREWARM", "1")
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT / "app"))


def pump(seconds, until=None):
    from PySide6.QtWidgets import QApplication

    end = time.time() + seconds
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
        if until and until():
            return True
    return False


def build_app():
    from PySide6.QtWidgets import QApplication

    import glass_ui as gui
    import main as M
    from qt_canvas import QtCanvas

    qapp = QApplication.instance() or QApplication(sys.argv[:1])
    L = gui.Layout(1.0)
    win = QtCanvas(width=L.W, height=L.H)
    app = M.App(win)
    win.show()
    QApplication.processEvents()
    kind = "none"
    try:
        kind = app.attach_native_backdrop()
        print(f"  window: PySide6 Qt, backdrop={kind}, size={win.width()}x{win.height()}")
    except Exception as e:  # pragma: no cover
        print("  backdrop attach failed:", e)
    if kind == "nsglass":
        # 回归防线：原生窗口阴影会在透明玻璃窗口边缘/圆角合成 1px 黑描边（v1.3.0 瑕疵），必须关闭
        try:
            import objc

            nswin = objc.objc_object(c_void_p=int(win.winId())).window()
            assert not nswin.hasShadow(), "nsglass window must disable native NSWindow shadow (edge outline bug)"
            print("  window shadow: off (no edge outline)")
        except AssertionError:
            raise
        except Exception as e:  # pragma: no cover
            print("  shadow check skipped:", e)
    QApplication.processEvents()
    return qapp, win, app, M, gui


def ev(win, x, y, delta=0):
    from types import SimpleNamespace

    return SimpleNamespace(x=float(x), y=float(y),
                           x_root=float(win.winfo_rootx() + x),
                           y_root=float(win.winfo_rooty() + y), delta=delta)


def run_reduced() -> int:
    os.environ["YTDL_REDUCE_MOTION"] = "1"
    os.environ["YTDL_NO_PREWARM"] = "1"
    qapp, win, app, M, gui = build_app()
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    pump(0.25)
    L = app.L
    print("  [reduced] REDUCE_MOTION =", gui.REDUCE_MOTION)
    assert gui.REDUCE_MOTION, "降低动态效果开关未生效"

    # 按压：不缩放、不出高光、不排动画
    r = app.btn_parse.rect
    app._on_motion(ev(win, r.cx, r.cy))
    QTest.mousePress(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(r.cx), int(r.cy))); pump(0.12)
    assert app.btn_parse._scale == 1.0 and app.btn_parse._bounce_job is None
    assert win.itemcget(app.btn_parse.glare_item, "state") == "hidden"
    QTest.mouseRelease(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(r.x - 30), int(r.y - 20))); pump(0.05)

    # 分段：即时到位，无幽灵高光 / 无动画任务
    seg = app.segments
    idx = next(i for i in range(len(seg.chips)) if i != seg.current)
    key = M.MODE_ORDER[idx]
    restore = M.MODE_ORDER[seg.current]
    c = seg.chips[idx]
    app._on_motion(ev(win, c.cx, c.cy)); pump(0.04)
    assert win.itemcget(seg.glare_item, "state") == "hidden"
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(c.cx), int(c.cy))); pump(0.06)
    assert app.mode == key and seg.pos == c.x and seg._job is None
    print("  [reduced] segment switches instantly:", key)

    # 列表：无显现动画
    fake = [{"height": h, "fps": 30, "codec": "vp9", "hdr": False, "size": 1000 * (i + 1),
             "vid": str(i), "aid": "a"} for i, h in enumerate([1080, 720, 480])]
    app.formats.set_items(fake); pump(0.05)
    assert app.formats._reveal_job is None

    # 聚焦光环：直接到位
    app._on_field_focus(True); pump(0.03)
    assert win.itemcget(app.ring_item, "state") == "normal" and app._ring_job is None
    app._on_field_focus(False)

    # 进度条：即时数值、不确定态静态光斑
    app.progress.set(0.52); pump(0.03)
    assert abs(app.progress.value - 0.52) < 1e-6 and app.progress._job is None
    app.progress.set(None, indeterminate=True); pump(0.05)
    assert app.progress._job is None
    app.progress.set(0.0)

    # 分P弹窗：直接完整高度，无展开任务
    app._parts = ["P1", "P2 · 日", "P3 · 英"]
    app._part_total = 3
    app.part_box.configure(values=app._parts)
    app.part_box.current(0)
    app.part_box.pack()
    app.part_box.configure(state="readonly")
    app.lbl_hint.set_visible(False)
    pump(0.05)
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(L.part_sel.cx), int(L.part_sel.cy))); pump(0.06)
    top, _ = app.part_box._popup
    assert getattr(app.part_box, "_popup_job", None) is None
    full_h = app.assets.px(8) * 2 + 3 * app.assets.px(34)
    assert top.height() == full_h, (top.height(), full_h)
    app.part_box._close_popup()
    app._reset_parts()

    app.set_mode(restore); pump(0.08)
    app.on_close(); pump(0.15)
    print("  [reduced] OK")
    return 0


def run_default() -> int:
    qapp, win, app, M, gui = build_app()
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    pump(0.3)
    L = app.L
    saved_mode = app.mode
    reduce_motion = gui.REDUCE_MOTION
    print("  [default] REDUCE_MOTION =", reduce_motion)
    if reduce_motion:
        print("  [default] 系统开启了“降低动态效果”，跳过动效断言（可设 YTDL_REDUCE_MOTION=0 覆盖）")
        app.on_close(); pump(0.15)
        return 0

    # ---- 1) 按钮：悬停跟随高光 + 真实鼠标按压弹性缩放回弹
    b = app.btn_parse
    r = b.rect
    app._on_motion(ev(win, r.x + r.w * 0.3, r.cy))
    assert b.hover and win.itemcget(b.glare_item, "state") == "normal", "悬停高光未出现"
    QTest.mousePress(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(r.x + r.w * 0.3), int(r.cy)))
    peak = 1.0
    for _ in range(30):
        pump(0.02); peak = max(peak, b._scale)
    pump(0.4)
    assert peak >= 1.03, f"按压未鼓起: {peak}"
    assert abs(b._scale - 1.04) < 0.011, b._scale
    QTest.mouseRelease(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(r.x + r.w * 0.3), int(r.cy)))
    lo = 1.0
    for _ in range(45):
        pump(0.02); lo = min(lo, b._scale)
    assert abs(b._scale - 1.0) < 1e-6 and lo <= 0.995, (b._scale, lo)
    print("  [default] press bounce: peak", round(peak, 2), "overshoot down", round(lo, 2), "settled 1.0")

    # ---- 2) 分段控件：悬停幽灵 + 跟随高光；点击弹簧滑动（带过冲）
    seg = app.segments
    idx = next(i for i in range(len(seg.chips)) if i != seg.current)
    key = M.MODE_ORDER[idx]
    restore = M.MODE_ORDER[seg.current]
    c = seg.chips[idx]
    app._on_motion(ev(win, c.x + c.w * 0.7, c.y + c.h * 0.5))
    assert seg._hover_idx == idx
    assert win.itemcget(seg.ghost_item, "state") == "normal"
    assert win.itemcget(seg.glare_item, "state") == "normal"
    start_x = seg.pos
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(c.cx), int(c.cy)))
    extreme = start_x
    for _ in range(36):
        pump(0.02)
        extreme = min(extreme, seg.pos) if c.x < start_x else max(extreme, seg.pos)
    overshoot_px = (c.x - extreme) if c.x < start_x else (extreme - c.x)
    assert app.mode == key and abs(seg.pos - c.x) < 0.01 and seg._job is None
    print("  [default] segment spring: mode ->", key, "| overshoot px", round(overshoot_px, 1), "| settled", seg.pos)
    assert overshoot_px >= 0.4, f"未观察到过冲: {overshoot_px}px"

    # ---- 3) 焦点光环（真实聚焦 QLineEdit）
    app.entry.setFocus(); pump(0.18)
    assert win.itemcget(app.ring_item, "state") == "normal"
    win.setFocus(); pump(0.2)
    assert win.itemcget(app.ring_item, "state") == "hidden"

    # ---- 4) 列表显现 + 真实点击选行 + 滚轮
    fake = [{"height": h, "fps": 30, "codec": "vp9", "hdr": False, "size": 1000 * (i + 1),
             "vid": str(i), "aid": "a"} for i, h in enumerate([2160, 1440, 1080, 720, 480, 360, 240])]
    app.formats.set_items(fake)
    assert app.formats._reveal_job is not None, "列表未启动显现动画"
    assert len(app.formats._row_groups) == 5
    pump(0.9)
    assert app.formats._reveal_job is None
    row_y = L.list_view.y + 1 * (L.row_h + L.row_gap) + L.row_h / 2
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(L.list_view.x + 200), int(row_y))); pump(0.06)
    assert app.formats.selected == 1
    app.formats.wheel(-1, 100, L.list_view.cy); pump(0.04)
    assert app.formats.top == 1
    print("  [default] list reveal + select + wheel OK")

    # ---- 5) 分P弹窗：真实点击打开、高度增长、点选 P3
    app._parts = ["P1", "P2 · 日", "P3 · 英", "P4 · 韩"]
    app._part_total = 4
    app.part_box.configure(values=app._parts)
    app.part_box.current(1)
    app.part_box.pack()
    app.part_box.configure(state="readonly")
    app.lbl_hint.set_visible(False)
    pump(0.1)
    app._on_motion(ev(win, L.part_sel.cx, L.part_sel.cy))
    assert app.part_box.hover and win.itemcget(app.part_box.glare_item, "state") == "normal"
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(L.part_sel.cx), int(L.part_sel.cy))); pump(0.05)
    assert app.part_box._popup is not None
    top, _ = app.part_box._popup
    h_mid = top.height()
    pump(0.35)
    h_end = top.height()
    full_h = app.assets.px(8) * 2 + 4 * app.assets.px(34)
    assert h_end == full_h
    print("  [default] popup materialize: height", h_mid, "->", h_end)
    ih = app.assets.px(34)
    pad_y = app.assets.px(8)
    QTest.mouseClick(top, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(40, pad_y + 2 * ih + ih // 2)); pump(0.25)
    assert app.part_box.current() == 2 and app.part_box._popup is None
    app.part_box._close_popup()
    app._reset_parts()

    app.set_mode(restore); pump(0.5)
    assert app.mode == saved_mode, (app.mode, saved_mode)
    app.on_close(); pump(0.15)
    print("  [default] OK")
    return 0


def main() -> int:
    args = set(sys.argv[1:])
    if "--reduced" in args:
        return run_reduced()
    rc = run_default()
    if rc == 0 and "--all" in args:
        env = dict(os.environ)
        env["YTDL_REDUCE_MOTION"] = "1"
        env["YTDL_NO_PREWARM"] = "1"
        rc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--reduced"], env=env).returncode
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as e:
        print("FAIL:", e)
        raise
