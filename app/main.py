#!/usr/bin/env python3
"""视频下载器 v1.3.0（Qt + 原生透明 Liquid Glass）· YouTube / 哔哩哔哩单窗口下载器。

支持原格式无损封装与 H.265 / H.264 快速转码。界面层由 Tkinter 重写为 PySide6：
- 窗口为无边框、逐像素透明的 QWidget，底层挂原生玻璃：
  macOS 27 用 NSGlassEffectView（Apple 官方液态玻璃，实时模糊/折射/边缘高光），
  旧 macOS 回退 NSVisualEffectView，Windows 用 DWM 亚克力（失败仍逐像素透明可见桌面）；
- 不再内置极光壁纸；面板/按钮/输入框只绘制半透明叠加层（见 app/glass_ui.py）；
- 自绘窗口控制（最小化/关闭）、头部拖动、原生输入框、分P弹窗、错误详情、文件对话框均走 Qt；
- 业务逻辑（解析/分P/下载/转码/单实例/清理/可访问性）保持不变。
"""

from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(HERE))

import platform_utils as plat  # noqa: E402
from engine import (  # noqa: E402
    Engine,
    RunRegistry,
    human_duration,
    human_size,
)
import glass_ui as gui  # noqa: E402
from qt_canvas import QtCanvas, qfont_of  # noqa: E402

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFontDatabase,
    QIcon,
    QKeySequence,
    QPalette,
    QShortcut,
)
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

APP_VERSION = "1.3.1"
APP_ID = "com.local.ytdl.h265"
SUPPORT = plat.support_dir()
SETTINGS = SUPPORT / "settings.json"
DEFAULT_OUT = plat.default_out_dir()

# 兼容旧常量（测试与外部脚本可能引用）
BG = "#070a14"
CARD = "#121823"
CARD_HI = "#1a2233"
FIELD = "#131a2a"
BORDER = "#2a3448"
TEXT = gui.TEXT
SUB = gui.SUB
DIM = gui.DIM
ACCENT = gui.ACCENT
ACCENT_HOVER = "#ff7b95"
ACCENT_DARK = "#d92a49"
ACCENT_SOFT = "#2a1720"
GREEN = gui.GREEN
RED = gui.RED
BILI = "#fb8fab"

MODE_INFO = {
    "original": {
        "chip": "原格式 · 不转码",
        "action": "下载并保存原格式",
        "hint": "原始音视频流无损封装，不重新编码",
    },
    "h265": {
        "chip": "H.265 · MP4",
        "action": "下载并转为 H.265",
        "hint": "快速转码 · 保持原分辨率与帧率",
    },
    "h264": {
        "chip": "H.264 · MP4",
        "action": "下载并转为 H.264",
        "hint": "快速转码 · 保持原分辨率与帧率 · 兼容性更好",
    },
}
MODE_ORDER = ("original", "h265", "h264")


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text("utf-8"))
    except Exception:
        return {}


def save_settings(data: dict):
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass


def short_path(p: Path, width: int = 54) -> str:
    text = str(p)
    home = str(Path.home())
    if text.lower().startswith(home.lower()):
        text = "~" + text[len(home):]
    if len(text) <= width:
        return text
    keep = width - 1
    head = text[: keep // 2 - 1]
    tail = text[-(keep - len(head) - 1):]
    return f"{head}…{tail}"


def fit_text(text: str, limit: int = 32) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ------------------------------------------------------------------ 输入框（Qt 原生 + Tk 兼容方法）
class LineVar:
    """兼容 Tk StringVar 的极简包装：set/get/trace_add。"""

    def __init__(self, entry: "GlassLineEdit | None" = None):
        self.entry = entry
        self._cbs: list = []

    def get(self) -> str:
        return self.entry.text() if self.entry is not None else ""

    def set(self, value):
        value = "" if value is None else str(value)
        if self.entry is not None and self.entry.text() != value:
            self.entry.setText(value)

    def trace_add(self, _mode, cb):
        self._cbs.append(cb)

    def _notify(self, *_a):
        for cb in list(self._cbs):
            try:
                cb()
            except Exception:
                pass


class GlassLineEdit(QLineEdit):
    """链接输入框：原生 QLineEdit（透明圆角样式）+ 兼容旧代码的 configure/selection_clear/icursor。"""

    def __init__(self, parent=None, on_focus=None):
        super().__init__(parent)
        self._on_focus = on_focus
        self.setFrame(False)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        try:
            self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        except Exception:
            pass
        self.setStyleSheet(
            """
            QLineEdit {
                background-color: rgba(8, 13, 26, 132);
                border: 1px solid rgba(255, 255, 255, 36);
                border-radius: 15px;
                color: #f4f7ff;
                selection-background-color: #ff5c7a;
                selection-color: #ffffff;
            }
            QLineEdit:disabled {
                color: rgba(214, 223, 242, 132);
                background-color: rgba(8, 13, 26, 100);
            }
            """
        )
        self.setTextMargins(12, 0, 10, 0)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#a8b4cc"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#f4f7ff"))
        self.setPalette(pal)

    # ---- Tk Entry 兼容方法
    def configure(self, **kw):
        if "state" in kw:
            self.setEnabled(kw["state"] != "disabled")

    config = configure

    def selection_clear(self):
        self.deselect()

    def icursor(self, pos):
        if pos == "end":
            self.end(False)
        elif isinstance(pos, int):
            self.setCursorPosition(pos)

    def focus_set(self):
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def cget(self, key):
        if key == "state":
            return "normal" if self.isEnabled() else "disabled"
        return ""

    # ---- 焦点回调（驱动粉色光环）
    def focusInEvent(self, e):
        super().focusInEvent(e)
        if self._on_focus:
            self._on_focus(True)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if self._on_focus:
            self._on_focus(False)


# ------------------------------------------------------------------ 应用
class App:
    def __init__(self, root: QtCanvas):
        self.root = root
        self.canvas = root
        self.engine = Engine(ROOT)
        self.settings = load_settings()
        # Liquid Glass 可访问性：遵循系统“降低动态效果 / 降低透明度”
        self.reduce_motion = (plat.prefers_reduced_motion()
                              or os.environ.get("YTDL_REDUCE_MOTION") == "1")
        self.reduce_transparency = (plat.prefers_reduced_transparency()
                                    or os.environ.get("YTDL_REDUCE_TRANSPARENCY") == "1")
        gui.configure_accessibility(self.reduce_motion, self.reduce_transparency)
        self.out_dir = Path(self.settings.get("out_dir") or DEFAULT_OUT)
        self.combos: list[dict] = []
        self.info: dict = {}
        self.sel: dict | None = None
        self.busy = False
        self.busy_kind: str | None = None
        self.op = 0
        self.last_output: Path | None = None
        self._last_error: tuple[str, str] | None = None
        self._thumb_cache: dict[str, str] = {}
        self._thumb_queue = queue.Queue()
        self._current_url = ""
        self._meta_extra = ""
        self._parts: list[str] = []
        self._part_total = 1
        self._pressed_hit = None
        self._hover_hit = None
        self._ring_job = None
        self._prewarm_job = None
        self._prewarm_state = {"alive": False}
        self._drag = None
        self._detail_dialog = None
        self.backdrop_kind = "none"

        saved_mode = self.settings.get("output_format")
        self.mode = saved_mode if saved_mode in MODE_INFO else "h265"

        # Qt 使用逻辑像素，Layout 基准 1.0（高 DPI 由 Qt 自动放大）
        self.scale = 1.0
        self.s = 1.0
        self.L = gui.Layout(1.0)

        self.f_title = plat.ui_font()
        families = set(QFontDatabase.families())
        if plat.IS_WIN:
            self.f_mono = "Cascadia Mono" if "Cascadia Mono" in families else (
                "Consolas" if "Consolas" in families else "Courier New")
        else:
            self.f_mono = "SF Mono" if "SF Mono" in families else "Menlo"
        self.assets = gui.Assets(self.s, self.f_title, self.f_mono)

        cookie = self.settings.get("cookiefile")
        self.cookiefile = Path(cookie) if cookie and Path(cookie).exists() else None
        self.engine.set_cookiefile(self.cookiefile)

        root.setWindowTitle(f"视频下载器 v{APP_VERSION}")
        L = self.L
        root.setFixedSize(L.W, L.H)
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = max(self.assets.px(12), (sw - L.W) // 2)
        y = max(self.assets.px(16), (sh - L.H) // 2 - self.assets.px(24))
        y = min(y, max(0, sh - L.H - self.assets.px(40)))
        root.move(x, y)

        icon_ico = HERE / "assets" / "icon.ico"
        icon_png = HERE / "assets" / "icon.png"
        icon_path = icon_ico if (plat.IS_WIN and icon_ico.exists()) else icon_png
        if icon_path.exists():
            try:
                self._icon = QIcon(str(icon_path))
                root.setWindowIcon(self._icon)
            except Exception:
                pass

        self._build_ui()
        self._set_busy(False)
        self._update_cookie_button()
        self._update_mode_ui()

        # 快捷键：⌘Q / ⌘W（Windows 为 Ctrl）
        try:
            self._sc_quit = QShortcut(QKeySequence.StandardKey.Quit, root)
            self._sc_quit.activated.connect(self.on_close)
            self._sc_close = QShortcut(QKeySequence.StandardKey.Close, root)
            self._sc_close.activated.connect(self.on_close)
        except Exception:
            pass

        self._poll_job = root.after(80, self._poll)

        demo = os.environ.get("YTDL_DEMO_URL")
        if not demo and "--demo-url" in sys.argv:
            try:
                demo = sys.argv[sys.argv.index("--demo-url") + 1]
            except IndexError:
                demo = None
        if demo:
            root.after(500, lambda: (self.url_var.set(demo), self.parse()))
        self._schedule_prewarm()

    # ------------------------------------------------------------ 原生玻璃背景
    def attach_native_backdrop(self):
        if gui.REDUCE_TRANSPARENCY:
            try:
                plat.set_backdrop_visible(self.root, False)
            except Exception:
                pass
            self.backdrop_kind = "opaque"
            return self.backdrop_kind
        try:
            self.backdrop_kind = plat.apply_window_backdrop(self.root, radius=self.L.window_radius)
        except Exception:
            self.backdrop_kind = "none"
        return self.backdrop_kind

    # ------------------------------------------------------------ 界面构建
    def _build_ui(self):
        L = self.L
        A = self.assets
        fam = self.f_title
        cv = self.root

        # 0) 降低透明度：无原生玻璃时的不透明深色底（圆角与窗口一致）
        if gui.REDUCE_TRANSPARENCY:
            self._opaque_photo = A.opaque_backdrop(L.W, L.H)
            cv.create_image(0, 0, anchor="nw", image=self._opaque_photo)

        # 1) 半透明玻璃面板叠加层（真实玻璃背景由原生材质提供）
        for rect, radius in ((L.url, 26), (L.info, 26), (L.list_panel, 26), (L.mode, 24), (L.dock, 26)):
            photo, pad = A.panel(rect, radius)
            cv.create_image(rect.x - pad, rect.y - pad, anchor="nw", image=photo)

        # 分区标题条（在信息卡与列表之间的空隙上提供可读底）
        sec_rect = gui.Rect(L.M, L.sec_y - A.px(14), L.CW, A.px(28))
        photo, pad = A.panel(sec_rect, A.px(14), dark_top=66, dark_bot=82, white_top=20,
                             white_bot=6, gloss=12, shadow=0, border_top=120, border_bot=32)
        self._sec_strip_photo = photo
        cv.create_image(sec_rect.x - pad, sec_rect.y - pad, anchor="nw", image=photo)

        # 链接输入框外壳
        self._field_photo = A.field_overlay(L.field)
        cv.create_image(L.field.x, L.field.y, anchor="nw", image=self._field_photo)

        # 2) 顶部标题（阴影提升亮桌面下的对比）
        glyph_photo, gpad = A.glyph(L.glyph.w)
        self._glyph_photo = glyph_photo
        cv.create_image(L.glyph.x - gpad, L.glyph.y - gpad, anchor="nw", image=glyph_photo)
        cv.create_text(L.title_pos[0] + 1, L.title_pos[1] + 1, text="视频下载器", fill="#03050b",
                       font=(fam, 23, "bold"), anchor="w")
        gui.CanvasLabel(cv, L.title_pos[0], L.title_pos[1], text="视频下载器", fill=gui.TEXT,
                        font=(fam, 23, "bold"), anchor="w")
        cv.create_text(L.sub_pos[0] + 1, L.sub_pos[1] + 1,
                       text="YouTube · 哔哩哔哩   |   原格式 / H.265 / H.264", fill="#03050b",
                       font=(fam, 11), anchor="w")
        gui.CanvasLabel(cv, L.sub_pos[0], L.sub_pos[1],
                        text="YouTube · 哔哩哔哩   |   原格式 / H.265 / H.264", fill=gui.SUB,
                        font=(fam, 11), anchor="w")
        cv.create_text(L.head_right[0] + 1, L.head_right[1] + 1, text="单文件输出 · 无残留",
                       fill="#03050b", font=(fam, 10), anchor="e")
        gui.CanvasLabel(cv, L.head_right[0], L.head_right[1], text="单文件输出 · 无残留",
                        fill="#c2cde3", font=(fam, 10), anchor="e")

        # 3) 链接卡片
        gui.CanvasLabel(cv, L.url_label[0], L.url_label[1], text="视频链接", fill=gui.DIM,
                        font=(fam, 10), anchor="w")

        # 输入框焦点光环（画在底层；Entry 为独立子控件）
        self._ring_fx, self._ring_fy = L.field.x, L.field.y
        ring_photo, rpad = A.focus_ring(L.field.w, L.field.h, L.field.h // 2, 100)
        self._ring_pad = rpad
        self.ring_item = cv.create_image(L.field.x - rpad, L.field.y - rpad, anchor="nw",
                                         image=ring_photo, state="hidden")

        self.url_var = LineVar()
        self.entry = GlassLineEdit(cv, on_focus=self._on_field_focus)
        self.url_var.entry = self.entry
        self.entry.setFont(qfont_of((fam, 13)))
        self.entry.setPlaceholderText("粘贴 YouTube 或 哔哩哔哩 视频链接")
        entry_w = L.field.w - A.px(36)
        entry_h = A.px(30)
        self.entry.setGeometry(int(L.field.x + A.px(18)), int(L.field.cy - entry_h / 2), int(entry_w), int(entry_h))
        self.entry.show()
        self.entry.raise_()
        self.url_var.trace_add("write", lambda *a: self._sync_placeholder())
        self.entry.textChanged.connect(self.url_var._notify)
        self.entry.returnPressed.connect(self.parse)

        self.btn_cookie = gui.GlassButton(cv, A, L.cookie_btn, "Cookie", self.choose_cookie,
                                          kind="glass", font=(fam, 9))
        self.btn_paste = gui.GlassButton(cv, A, L.paste_btn, "粘贴", self.paste,
                                         kind="glass", font=(fam, 12, "bold"))
        self.btn_parse = gui.GlassButton(cv, A, L.parse_btn, "解 析", self.parse,
                                         kind="accent", font=(fam, 13, "bold"))

        # 4) 视频信息卡片
        self.thumb = gui.ThumbView(cv, A, L.thumb)
        self.lbl_title = gui.CanvasLabel(cv, L.title_lbl[0], L.title_lbl[1], text="等待解析",
                                         fill=gui.TEXT, font=(fam, 14, "bold"), anchor="nw",
                                         width=L.title_wrap)
        self.lbl_meta = gui.CanvasLabel(cv, L.meta_pos[0], L.meta_pos[1],
                                        text="粘贴链接后自动开始解析，所有操作都在图形界面内完成",
                                        fill=gui.SUB, font=(fam, 11), anchor="w")
        self.lbl_extra = gui.CanvasLabel(cv, L.extra_pos[0], L.extra_pos[1], text="",
                                         fill=gui.DIM, font=(fam, 10), anchor="w")

        # 5) 分区标题
        gui.CanvasLabel(cv, L.sec_label[0], L.sec_label[1], text="可用清晰度与帧率",
                        fill=gui.TEXT, font=(fam, 13, "bold"), anchor="w")
        self.lbl_count = gui.CanvasLabel(cv, L.count_x, L.sec_y, text="", fill=gui.DIM,
                                         font=(fam, 10), anchor="w")
        self.lbl_hint = gui.CanvasLabel(cv, L.sec_hint[0], L.sec_hint[1], text="双击可直接下载",
                                        fill=gui.DIM, font=(fam, 10), anchor="e")
        self.part_box = gui.GlassSelect(cv, A, L.part_sel, on_select=self._on_part_picked,
                                        font=(fam, 10), root=self.root)

        # 6) 清晰度列表
        self.formats = gui.FormatList(
            cv, A, L.list_view, L.row_w, L.row_h, L.row_gap,
            on_pick=self._on_pick, on_activate=self._on_activate, s=self.s,
        )

        # 7) 输出格式
        gui.CanvasLabel(cv, L.mode_label[0], L.mode_label[1], text="输出格式", fill=gui.DIM,
                        font=(fam, 10), anchor="w")
        self.segments = gui.SegmentControl(
            cv, A, L.mode_track, [(k, MODE_INFO[k]["chip"]) for k in MODE_ORDER],
            self.mode, self._on_segment_change, (fam, 10), (fam, 10, "bold"), s=self.s,
        )
        self.lbl_mode_hint = gui.CanvasLabel(cv, L.mode_hint[0], L.mode_hint[1], text="",
                                             fill=gui.DIM, font=(fam, 9), anchor="e")

        # 8) 底部操作坞
        gui.CanvasLabel(cv, L.save_label[0], L.save_label[1], text="保存到", fill=gui.DIM,
                        font=(fam, 10), anchor="w")
        self.lbl_dir = gui.CanvasLabel(cv, L.save_path[0], L.save_path[1],
                                       text=short_path(self.out_dir, 54), fill=gui.SUB,
                                       font=(fam, 10), anchor="w")
        self.btn_dir = gui.GlassButton(cv, A, L.dir_btn, "更改", self.choose_dir,
                                       kind="glass", font=(fam, 10))
        self.lbl_status = gui.CanvasLabel(cv, L.status[0], L.status[1], text="准备就绪",
                                          fill=gui.SUB, font=(fam, 11), anchor="w")
        self.lbl_pct = gui.CanvasLabel(cv, L.pct[0], L.pct[1], text="", fill=gui.DIM,
                                       font=A.font(10, mono=True), anchor="e")
        self.progress = gui.ProgressView(cv, A, L.progress)
        self.lbl_detail = gui.CanvasLabel(cv, L.detail[0], L.detail[1], text="", fill=gui.DIM,
                                          font=(fam, 10), anchor="w")
        cv.tag_bind(self.lbl_detail.item, "<Button-1>", lambda e: self._show_last_error())
        self.btn_reveal = gui.GlassButton(cv, A, L.reveal_btn, "打开所在文件夹", self.reveal,
                                          kind="glass", font=(fam, 11))
        self.btn_action = gui.GlassButton(cv, A, L.action_btn, MODE_INFO[self.mode]["action"],
                                          self.start_download, kind="accent", font=(fam, 12, "bold"))

        # 窗口控制（无边框窗口，自绘最小化 / 关闭）
        self.btn_min = gui.GlassButton(cv, A, L.win_min, "–", self.minimize,
                                       kind="glass", font=(fam, 12, "bold"), radius=L.win_min.h // 2)
        self.btn_close = gui.GlassButton(cv, A, L.win_close, "✕", self.on_close,
                                         kind="danger", font=(fam, 10, "bold"), radius=L.win_close.h // 2)

        cv.create_text(L.version[0] + 1, L.version[1] + 1, text=f"v{APP_VERSION}",
                       fill="#03050b", font=(fam, 9), anchor="e")
        gui.CanvasLabel(cv, L.version[0], L.version[1], text=f"v{APP_VERSION}", fill="#c2cde3",
                        font=(fam, 9), anchor="e")

        self._buttons = [self.btn_cookie, self.btn_paste, self.btn_parse,
                         self.btn_dir, self.btn_reveal, self.btn_action,
                         self.btn_min, self.btn_close]
        self._hits = [self.part_box, *self._buttons, self.segments, self.formats]
        self._reset_parts()

        # 指针事件（QtCanvas → App）
        cv.on_motion = self._on_motion
        cv.on_leave = self._on_leave
        cv.on_press = self._on_press
        cv.on_release = self._on_release
        cv.on_wheel = self._on_wheel
        cv.on_context = self._on_context

    def minimize(self):
        try:
            self.root.showMinimized()
        except Exception:
            pass

    # ------------------------------------------------------------ 指针事件
    def _hit_at(self, x, y):
        for h in self._hits:
            try:
                if h.contains(x, y):
                    return h
            except Exception:
                continue
        return None

    def _on_motion(self, e):
        if self._drag is not None:
            try:
                plat.move_window(self.root, int(e.x_root - self._drag[0]), int(e.y_root - self._drag[1]))
            except Exception:
                pass
            return
        x, y = e.x, e.y
        hit = self._hit_at(x, y)
        if hit is not self._hover_hit:
            if self._hover_hit is not None:
                try:
                    self._hover_hit.set_hover(False)
                except Exception:
                    pass
            self._hover_hit = hit
        if hit is not None:
            try:
                hit.set_hover(True, x, y)
            except TypeError:
                hit.set_hover(True)
        cursor = ""
        if hit is not None and getattr(hit, "enabled", True):
            if hit is self.formats:
                cursor = "hand2" if hit._index_at(x, y) >= 0 else ""
            elif hit is self.segments:
                cursor = "hand2"
            elif hit is self.part_box:
                cursor = "hand2" if hit.visible else ""
            else:
                cursor = "hand2"
        elif self._last_error:
            bb = self.canvas.bbox(self.lbl_detail.item)
            if bb and bb[0] <= x <= bb[2] and (bb[1] - 4) <= y <= (bb[3] + 4):
                cursor = "pointinghand"
        self.canvas.configure(cursor=cursor)

    def _on_leave(self, _e=None):
        if self._drag is not None:
            return
        if self._hover_hit is not None:
            try:
                self._hover_hit.set_hover(False)
            except Exception:
                pass
            self._hover_hit = None
        try:
            self.canvas.configure(cursor="")
        except Exception:
            pass

    def _on_press(self, e):
        L = self.L
        if L.field.contains(e.x, e.y):
            try:
                self.entry.focus_set()
                if not self.busy:
                    self.entry.icursor("end")
            except Exception:
                pass
        if self.part_box._popup is not None and not self.part_box.contains(e.x, e.y):
            self.part_box._close_popup()
        hit = self._hit_at(e.x, e.y)
        if hit is not None:
            self._pressed_hit = hit
            try:
                hit.press(e.x, e.y)
            except Exception:
                self._on_ui_error()
        elif e.y < 84:
            # 顶部空白 / 标题区域：按住拖动窗口
            try:
                self._drag = (e.x_root - self.root.winfo_rootx(), e.y_root - self.root.winfo_rooty())
            except Exception:
                self._drag = None

    def _on_release(self, e):
        self._drag = None
        hit = self._pressed_hit
        self._pressed_hit = None
        if hit is not None:
            try:
                hit.release(e.x, e.y)
            except Exception:
                self._on_ui_error()
        else:
            if not self.L.field.contains(e.x, e.y):
                try:
                    self.root.setFocus(Qt.FocusReason.MouseFocusReason)
                except Exception:
                    pass
        self._on_motion(e)

    def _on_context(self, e):
        """右键菜单：Cookie 按钮可清除 Cookie；任意空白处可看关于 / 退出（无原生菜单栏）。"""
        menu = QMenu(self.root)
        if self.btn_cookie.rect.contains(e.x, e.y) and self.cookiefile and not self.busy:
            act = menu.addAction("清除 Cookie")
            act.triggered.connect(self.clear_cookie)
            menu.addSeparator()
        act_about = menu.addAction(f"关于 视频下载器 v{APP_VERSION}")
        act_about.triggered.connect(self._about)
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self.on_close)
        try:
            menu.exec(QPoint(int(e.x_root), int(e.y_root)))
        except Exception:
            pass

    def _on_wheel(self, e):
        try:
            x, y = e.x, e.y
        except Exception:
            return
        if self.L.list_panel.contains(x, y):
            self.formats.wheel(e.delta, x, y)

    # ------------------------------------------------------------ 输入框焦点
    def _set_ring(self, level: int):
        if level <= 0:
            self.canvas.itemconfigure(self.ring_item, state="hidden")
            return
        photo, pad = self.assets.focus_ring(self.L.field.w, self.L.field.h, self.L.field.h // 2, level)
        self._ring_pad = pad
        self.canvas.itemconfigure(self.ring_item, image=photo, state="normal")
        self.canvas.coords(self.ring_item, self._ring_fx - pad, self._ring_fy - pad)

    def _on_field_focus(self, focused: bool):
        if self._ring_job:
            try:
                self.root.after_cancel(self._ring_job)
            except Exception:
                pass
            self._ring_job = None
        if gui.REDUCE_MOTION:
            self._set_ring(100 if focused else 0)
            return
        seq = [40, 75, 100] if focused else [60, 28, 0]
        delay = 0 if focused else 10

        def step(i=0):
            if i >= len(seq):
                self._ring_job = None
                return
            self._set_ring(seq[i])
            if i + 1 < len(seq):
                self._ring_job = self.root.after(18 if focused else 26, lambda: step(i + 1))
            else:
                self._ring_job = None

        self._ring_job = self.root.after(delay, step)

    # ------------------------------------------------------------ 输出模式
    def _update_mode_ui(self):
        info = MODE_INFO[self.mode]
        self.lbl_mode_hint.configure(text=info["hint"])
        if not self.busy:
            self.btn_action.configure(text=info["action"])

    def _on_segment_change(self, key):
        if self.busy:
            return
        self._apply_mode(key, animate=False)

    def _apply_mode(self, mode, animate=True):
        self.mode = mode
        self.settings["output_format"] = mode
        save_settings(self.settings)
        if animate:
            self.segments.set_current_key(mode)
        self._update_mode_ui()

    def set_mode(self, mode: str):
        if self.busy or mode not in MODE_INFO or mode == self.mode:
            return
        self._apply_mode(mode, animate=True)

    # ------------------------------------------------------------ 输入辅助
    def _sync_placeholder(self):
        return

    @staticmethod
    def _normalize_url(text: str) -> str:
        text = (text or "").strip()
        m = re.search(r"https?://\S+", text)
        if m:
            return m.group(0).rstrip("，。、)）]】>\"'")
        if re.match(r"^(www\.)?(youtube\.com|youtu\.be|bilibili\.com|b23\.tv|bilibili\.tv)/",
                    text, re.I):
            return "https://" + text
        return text

    def paste(self):
        if self.busy:
            return
        try:
            text = self.root.clipboard_get().strip()
        except Exception:
            text = ""
        if not text:
            self._status("剪贴板中没有文本。", DIM)
            return
        url = self._normalize_url(text)
        self.url_var.set(url)
        try:
            self.entry.icursor("end")
        except Exception:
            pass
        if self._valid_url(url):
            self.parse()

    @staticmethod
    def _valid_url(text: str) -> bool:
        text = (text or "").strip()
        return bool(re.match(r"^https?://", text, re.I)) and any(
            h in text.lower() for h in
            ("youtu.be", "youtube.com", "youtube-nocookie.com",
             "bilibili.com", "b23.tv", "bilibili.tv")
        )

    # ------------------------------------------------------------ Cookie
    def _update_cookie_button(self):
        if self.cookiefile:
            self.btn_cookie.configure(text="Cookie ✓", kind="green")
        else:
            self.btn_cookie.configure(text="Cookie", kind="glass")

    def choose_cookie(self):
        if self.busy:
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self.root, "选择 cookies.txt（B 站 1080P+ / 会员画质）", str(Path.home()),
            "Cookie 文件 (*.txt);;所有文件 (*)",
        )
        if not chosen:
            return
        path = Path(chosen)
        try:
            head = path.read_text("utf-8", errors="ignore")[:200]
        except Exception:
            head = ""
        if "Netscape" not in head and "\t" not in head:
            self._status("这不像 Netscape 格式的 cookies.txt，请用浏览器插件导出。", RED)
            return
        self.cookiefile = path
        self.engine.set_cookiefile(path)
        self.settings["cookiefile"] = str(path)
        save_settings(self.settings)
        self._update_cookie_button()
        self._status("Cookie 已启用，正在重新解析以显示更高画质…", GREEN)
        if self._current_url:
            self._current_url = ""
            self.parse()

    def clear_cookie(self):
        if self.busy:
            return
        self.cookiefile = None
        self.engine.set_cookiefile(None)
        self.settings.pop("cookiefile", None)
        save_settings(self.settings)
        self._update_cookie_button()
        self._current_url = ""
        self._status("已清除 Cookie，正在重新解析…", SUB)
        if self._valid_url(self.url_var.get()):
            self.parse()

    # ------------------------------------------------------------ 流程
    def parse(self):
        if self.busy:
            return
        url = self._normalize_url(self.url_var.get())
        self.url_var.set(url)
        if not url:
            self._status("请先粘贴 YouTube 或哔哩哔哩 链接。", RED)
            self.entry.focus_set()
            return
        if not self._valid_url(url):
            self._status("链接看起来不是 YouTube / 哔哩哔哩 地址，请检查。", RED)
            return
        if url == self._current_url and self.combos:
            self._status("该链接已解析，选择清晰度后即可下载。", SUB)
            return
        try:
            self.entry.selection_clear()
        except Exception:
            pass
        self._current_url = url
        self.combos = []
        self.sel = None
        self._parts = []
        self._reset_parts()
        self.formats.set_items([])
        self.lbl_count.configure(text="")
        self.lbl_title.configure(text="正在解析…")
        self.lbl_meta.configure(text="正在获取视频信息与格式列表")
        self._meta_extra = ""
        self.lbl_extra.configure(text="")
        self.thumb.placeholder()
        self._set_busy(True, "parse")
        self.engine.parse(url)
        self.op = self.engine.op
        self._last_error = None
        self.lbl_detail.configure(text="", cursor="")
        self._status("正在解析视频信息…", SUB)
        self.progress.set(None, indeterminate=True)
        self.lbl_pct.configure(text="")

    def _reset_parts(self):
        self._part_total = 1
        try:
            self.part_box.configure(values=[])
            self.part_box.set("")
            self.part_box.pack_forget()
            self.lbl_hint.set_visible(True)
        except Exception:
            pass

    def _on_part_picked(self, _idx):
        self._on_part_change()

    def _on_part_change(self, _event=None):
        if self.busy or not self._parts:
            return
        idx = self.part_box.current()
        if idx < 0:
            return
        self.engine.select_part(idx)
        if self.engine.active_url:
            self.url_var.set(self.engine.active_url)
            self._current_url = self.engine.active_url
        self.progress.set(0.0)
        self.lbl_pct.configure(text="")
        self._status(f"正在切换到 P{idx + 1}…", SUB)
        self._last_error = None
        self.lbl_detail.configure(text="", cursor="")

    def start_download(self):
        if self.busy:
            self.engine.cancel()
            self._status("正在取消并清理临时文件…", RED)
            return
        if not self.combos:
            self._status("请先粘贴链接并解析视频。", RED)
            return
        if self.sel is None:
            self._status("请先在列表中选择一个清晰度。", RED)
            return
        if not self._confirm_dir():
            return
        self._set_busy(True, "download")
        self.engine.download(self.sel, self.out_dir, self.mode)
        self.op = self.engine.op
        self.progress.set(0.0)
        self.lbl_pct.configure(text="0%")
        self._status("准备下载…", SUB)
        self._last_error = None
        self.lbl_detail.configure(text="", cursor="")

    def _confirm_dir(self) -> bool:
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            self._status(f"保存目录不可用：{e}", RED)
            return False
        return True

    def choose_dir(self):
        if self.busy:
            return
        initial = str(self.out_dir if self.out_dir.exists() else Path.home() / "Downloads")
        chosen = QFileDialog.getExistingDirectory(self.root, "选择保存位置", initial)
        if chosen:
            self.out_dir = Path(chosen)
            self.lbl_dir.configure(text=short_path(self.out_dir, 54))
            self.settings["out_dir"] = str(self.out_dir)
            save_settings(self.settings)

    def reveal(self):
        if self.last_output and self.last_output.exists():
            plat.reveal(self.last_output)

    def _on_pick(self, combo: dict):
        self.sel = combo

    def _on_activate(self, combo: dict):
        self.sel = combo
        if not self.busy:
            self.start_download()

    # ------------------------------------------------------------ 状态机
    def _set_busy(self, busy: bool, kind: str | None = None):
        self.busy = busy
        if busy:
            try:
                self.entry.selection_clear()
            except Exception:
                pass
        self.busy_kind = kind if busy else None
        state = "disabled" if busy else "normal"
        try:
            self.entry.configure(state=state)
        except Exception:
            pass
        for btn in (self.btn_paste, self.btn_parse, self.btn_dir, self.btn_cookie):
            btn.set_enabled(not busy)
        self.segments.set_enabled(not busy)
        self.part_box.configure(state="disabled" if (busy or len(self._parts) <= 1) else "readonly")

        if busy and kind == "parse":
            self.btn_parse.configure(text="解析中…")
            self.btn_action.set_enabled(False)
        elif busy and kind == "download":
            self.btn_action.configure(text="取消下载", kind="danger")
            self.btn_action.set_enabled(True)
        else:
            try:
                self.entry.selection_clear()
                self.entry.icursor("end")
            except Exception:
                pass
            self.btn_parse.configure(text="解 析")
            self.btn_action.configure(text=MODE_INFO[self.mode]["action"], kind="accent")
            self.btn_action.set_enabled(bool(self.combos))
        self.btn_reveal.set_enabled(bool(self.last_output and not busy))

    def _status(self, text: str, color: str = SUB):
        self.lbl_status.configure(text=text, fg=color)

    def _on_ui_error(self):
        self._fail("界面处理异常", traceback.format_exc())

    def _fail(self, message: str, detail: str = ""):
        self._set_busy(False)
        self.progress.set(0.0)
        self.lbl_pct.configure(text="")
        self._status(message, RED)
        self._last_error = (message, detail) if detail else None
        if detail:
            self.lbl_detail.configure(text="查看错误详情 →", fg=RED)
            self.lbl_detail.set_cursor("pointinghand")
        else:
            self.lbl_detail.configure(text="", fg=DIM)
            self.lbl_detail.set_cursor("")

    def _show_last_error(self):
        if self._last_error:
            self._show_detail(*self._last_error)

    def _show_detail(self, message: str, detail: str):
        try:
            if self._detail_dialog is not None:
                self._detail_dialog.close()
        except Exception:
            pass
        dlg = QDialog(self.root)
        dlg.setWindowTitle("错误详情")
        dlg.resize(720, 380)
        dlg.setStyleSheet(
            "QDialog { background: #0c111d; }"
            "QPlainTextEdit { background: #080c16; color: #c3cee2; border: 1px solid #2b3549;"
            " border-radius: 8px; padding: 8px; font-family: Menlo, Consolas, monospace; font-size: 12px; }"
        )
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)
        lbl = QLabel(message)
        lbl.setStyleSheet("color: #ff7d90; font-size: 16px; font-weight: bold; background: transparent;")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setPlainText(detail.strip()[:8000])
        lay.addWidget(box, 1)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._detail_dialog = dlg
        dlg.show()

    # ------------------------------------------------------------ 引擎事件
    def _poll(self):
        for _ in range(60):
            try:
                op, kind, data = self.engine.events.get_nowait()
            except queue.Empty:
                break
            if op != self.op:
                continue
            try:
                self._handle(kind, data)
            except Exception:
                self._fail("界面处理异常", traceback.format_exc())
        try:
            while True:
                url, path = self._thumb_queue.get_nowait()
                self._thumb_cache[url] = path
                self.thumb.show(path)
        except queue.Empty:
            pass
        self._poll_job = self.root.after(80, self._poll)

    def _handle(self, kind: str, d: dict):
        if kind == "status":
            self._status(d.get("text", ""), SUB)
            if d.get("progress") is not None and self.busy_kind == "download":
                self._progress_ui(d["progress"], d.get("text", ""), None, None)
        elif kind == "parts":
            parts = d.get("parts") or []
            if len(parts) > 1:
                self._parts = parts
                self._part_total = len(parts)
                self.part_box.configure(values=parts)
                self.part_box.current(min(d.get("index", 0), len(parts) - 1))
                self.part_box.pack()
                self.lbl_hint.set_visible(False)
                if self.busy:
                    self.part_box.configure(state="disabled")
        elif kind == "meta":
            self.info = d
            self.lbl_title.configure(text=d.get("title") or "未命名视频")
            bits = []
            if d.get("uploader"):
                bits.append(d["uploader"])
            if d.get("duration"):
                bits.append(human_duration(d["duration"]))
            if d.get("height"):
                bits.append(f"最高 {d['height']}p")
            self.lbl_meta.configure(text="  ·  ".join(bits) or "已获取视频信息")
            site = "哔哩哔哩" if d.get("site") == "bilibili" else "YouTube"
            extra = site
            if (d.get("part_total") or 1) > 1:
                extra += f" · P{d.get('part_index', 0) + 1}/{(d.get('part_total'))}"
            self._meta_extra = extra
            self.lbl_extra.configure(text=extra)
            self._load_thumb(d.get("thumb") or "")
        elif kind == "formats":
            self.combos = d.get("combos") or []
            self.formats.set_items(self.combos)
            self.lbl_count.configure(text=f"{len(self.combos)} 个选项")
            extra = self._meta_extra or "已就绪"
            self.lbl_extra.configure(text=f"{extra} · 默认已选中最高清晰度")
            self._set_busy(False)
            self.progress.set(0.0)
            self.lbl_pct.configure(text="")
            self._status("解析完成，选择清晰度后点击下载。", GREEN)
        elif kind == "progress":
            if self.busy_kind != "download":
                return
            self._progress_ui(d.get("value") or 0, d.get("text") or "", d.get("speed"), d.get("eta"))
        elif kind == "phase":
            self._status(d.get("text", ""), SUB)
            self.lbl_detail.configure(text="")
        elif kind == "done":
            self._finish(d)
        elif kind == "cancelled":
            self._set_busy(False)
            self.progress.set(0.0)
            self.lbl_pct.configure(text="")
            self._status("已取消，临时文件与子进程已清理。", SUB)
            self.lbl_detail.configure(text="")
        elif kind == "error":
            self._fail(d.get("message") or "发生错误", d.get("detail") or "")

    def _progress_ui(self, value: float, text: str, speed, eta):
        value = max(0.0, min(1.0, float(value)))
        self.progress.set(value)
        self.lbl_pct.configure(text=f"{int(value * 100)}%")
        if text:
            self._status(text, SUB if value < 0.999 else GREEN)
        bits = []
        if speed:
            bits.append(f"{human_size(speed)}/s")
        if eta:
            bits.append(f"剩余 {human_duration(eta)}")
        self.lbl_detail.configure(text="  ·  ".join(bits))

    def _finish(self, d: dict):
        self.last_output = Path(d.get("path") or "")
        self._set_busy(False)
        self.progress.set(1.0)
        self.lbl_pct.configure(text="100%")
        size = human_size(d.get("size"))
        dur = human_duration(d.get("duration"))
        summary = d.get("summary") or "H.265 MP4"
        self._status(f"完成 · {size} · {dur} · {summary}", GREEN)
        self.lbl_detail.configure(text=fit_text(self.last_output.name if self.last_output else "", 34), fg=SUB)
        self.lbl_detail.set_cursor("")

    def _load_thumb(self, url: str):
        if not url:
            self.thumb.placeholder()
            return
        if url in self._thumb_cache:
            self.thumb.show(self._thumb_cache[url])
            return
        self.thumb.placeholder()
        size = (self.thumb.W * 2, self.thumb.H * 2)

        def worker():
            path = self.engine.fetch_thumbnail(url, size=size)
            if path:
                self._thumb_queue.put((url, path))

        threading.Thread(target=worker, daemon=True).start()

    def _about(self):
        QMessageBox.about(
            self.root, "关于",
            f"视频下载器 v{APP_VERSION}\n\n"
            "支持 YouTube 与哔哩哔哩（含分P）。所有操作均在图形界面内完成：\n"
            "解析、选择清晰度与输出格式、下载，并保存为单一文件。\n\n"
            "原格式：原始音视频流无损封装（.mp4 / .webm / .mkv），不重新编码。\n"
            "H.265 / H.264：快速转码，保持原分辨率与帧率，不提供分辨率/码率等高级选项。\n\n"
            "界面：PySide6 + 原生 Liquid Glass（macOS 27 NSGlassEffectView）\n"
            "无内置壁纸，真实桌面透出 + 模糊 + 折射；遵循系统“降低动态效果 / 降低透明度”。\n"
            "下载引擎 yt-dlp · 编码 FFmpeg（VideoToolbox / NVENC / x264 / x265）",
        )

    # ------------------------------------------------------------ 空闲预热
    def _schedule_prewarm(self):
        """启动后空闲时预生成按钮 hover / pressed 的弹性缩放帧。"""
        if os.environ.get("YTDL_NO_PREWARM") or "--no-prewarm" in sys.argv:
            return
        try:
            jobs = []
            scales = (0.99, 1.0, 1.01, 1.02, 1.03, 1.04, 1.05)
            for b in self._buttons:
                variants = [b.kind]
                if b is self.btn_action:
                    variants.append("danger")
                if b is self.btn_cookie:
                    variants.append("green")
                for kind in variants:
                    for sc in scales:
                        for st in ("hover", "pressed"):
                            jobs.append((kind, st, b.rect.w, b.rect.h, b.r, sc))
        except Exception:
            return
        state = {"i": 0, "alive": True}
        self._prewarm_state = state

        def step():
            if not state["alive"]:
                return
            i = state["i"]
            if i >= len(jobs):
                self._prewarm_job = None
                return
            kind, st, w, h, r, sc = jobs[i]
            state["i"] = i + 1
            try:
                self.assets.button(kind, st, w, h, r, scale=sc)
            except Exception:
                pass
            self._prewarm_job = self.root.after(18, step)

        self._prewarm_job = self.root.after(1400, step)

    # ------------------------------------------------------------ 退出
    def on_close(self):
        if self.busy:
            ans = QMessageBox.question(
                self.root, "任务进行中",
                "当前任务尚未完成。退出会取消下载并清理全部子进程与临时文件，确定退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self._status("正在清理下载任务与子进程…", SUB)
        try:
            self.root._sched.clear()
        except Exception:
            pass
        try:
            self._prewarm_state["alive"] = False
        except Exception:
            pass
        for btn in getattr(self, "_buttons", ()):
            try:
                btn.cancel_animation()
            except Exception:
                pass
        try:
            self.segments.cancel_animation()
        except Exception:
            pass
        try:
            self.part_box._close_popup()
        except Exception:
            pass
        try:
            self.engine.shutdown()
        except Exception:
            pass
        try:
            self.root.close()
        except Exception:
            pass
        app = QApplication.instance()
        if app is not None:
            try:
                app.quit()
            except Exception:
                pass


# ------------------------------------------------------------------ 启动
def install_signal_handlers(app: App):
    def handler(_signum, _frame):
        try:
            app.engine.shutdown()
        except Exception:
            pass
        os._exit(0)

    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, handler)
        except Exception:
            pass


def main():
    plat.prepare_process()
    lock = plat.acquire_instance()
    if not lock.ok:
        plat.activate_instance(lock.pid)
        return

    supp = plat.support_dir()
    RunRegistry.cleanup_stale(supp)
    for p in (supp / "thumbs").glob("thumb-*"):
        try:
            p.unlink()
        except Exception:
            pass

    qapp = QApplication(sys.argv[:1])
    qapp.setApplicationName("视频下载器")
    L = gui.Layout(1.0)
    window = QtCanvas(width=L.W, height=L.H)
    app = App(window)
    install_signal_handlers(app)

    window.show()
    QApplication.processEvents()
    kind = app.attach_native_backdrop()
    try:
        with open(plat.log_path(), "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] start v{APP_VERSION} backdrop={kind}\n")
    except Exception:
        pass
    window.raise_()
    window.activateWindow()
    try:
        window.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    except Exception:
        pass
    sys.exit(qapp.exec())


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        tb = traceback.format_exc()
        try:
            supp = plat.support_dir()
            supp.mkdir(parents=True, exist_ok=True)
            (supp / "crash.log").write_text(tb, "utf-8")
        except Exception:
            pass
        try:
            if plat.IS_WIN:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, tb[-1500:], "视频下载器 启动失败", 0x10)
            else:
                subprocess.run(
                    ["osascript", "-e",
                     'display alert "视频下载器 启动失败" message "详情已写入日志。"'],
                    capture_output=True, timeout=10,
                )
        except Exception:
            pass
        raise
