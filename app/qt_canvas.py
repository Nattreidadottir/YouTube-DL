"""Qt 轻量画布层：在透明 Qt 窗口上复刻原 Tk Canvas 的最小绘制/动画接口。

目的：
- 原 `glass_ui.py` 的玻璃控件（按钮/分段/列表/下拉/进度条/标签）全部基于一组很小的
  Canvas 图元 API（create_image/create_text/create_line/coords/itemconfigure/...）。
- 这里用 QPainter 实现同名的图元存储与绘制，控件代码几乎无需重写即可迁移；
- 窗口本身是 `WA_TranslucentBackground` 的 QWidget，配合原生玻璃背景（macOS 27
  NSGlassEffectView / Windows DWM）实现真实桌面透出。

坐标全部为逻辑像素（Qt 高 DPI 会自动按 devicePixelRatio 放大绘制）。
"""

from __future__ import annotations

import itertools
import time
from types import SimpleNamespace

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

# Tk 字号（pt）→ Qt 像素字号：原机 Tk scaling=1.334，字号 9 的 linespace≈17px；
# Qt pixelSize 12 与之等宽等高，所以乘 4/3。
TK_PT_TO_PX = 4.0 / 3.0


# ------------------------------------------------------------------ 调度器（after/after_cancel）
class Scheduler:
    def __init__(self):
        self._timers: dict[int, QTimer] = {}
        self._ids = itertools.count(1)

    def after(self, delay_ms, fn):
        tid = next(self._ids)
        t = QTimer()
        t.setSingleShot(True)
        t.setInterval(max(0, int(delay_ms)))

        def fire():
            self._timers.pop(tid, None)
            try:
                fn()
            except RuntimeError:
                pass
            except Exception:
                import traceback
                traceback.print_exc()

        t.timeout.connect(fire)
        self._timers[tid] = t
        t.start()
        return tid

    def after_cancel(self, tid):
        t = self._timers.pop(tid, None)
        if t is not None:
            try:
                t.stop()
            except Exception:
                pass

    def clear(self):
        for tid in list(self._timers):
            self.after_cancel(tid)


# ------------------------------------------------------------------ 图像
def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


class Photo:
    """包装 QPixmap，兼容旧 `ImageTk.PhotoImage` 的 `.width()/.height()` 接口。"""

    __slots__ = ("pixmap", "_w", "_h")

    def __init__(self, pixmap: QPixmap):
        self.pixmap = pixmap
        self._w = pixmap.width()
        self._h = pixmap.height()

    def width(self):
        return self._w

    def height(self):
        return self._h


def to_photo(img: Image.Image) -> Photo:
    return Photo(pil_to_qpixmap(img))


def _pixmap_of(image) -> QPixmap | None:
    if image is None:
        return None
    if isinstance(image, Photo):
        return image.pixmap
    if isinstance(image, QPixmap):
        return image
    return None


# ------------------------------------------------------------------ 字体
_FONT_CACHE: dict = {}


def qfont_of(font):
    """font: Tk 风格元组 (family, size[, "bold"])，或 QFont。"""
    if isinstance(font, QFont):
        return font
    if font is None:
        font = ("Helvetica", 12)
    key = font
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    family, size = str(font[0]), float(font[1])
    bold = any(str(w).lower() == "bold" for w in tuple(font[2:]))
    qf = QFont(family)
    qf.setPixelSize(max(6, int(round(size * TK_PT_TO_PX))))
    qf.setBold(bold)
    qf.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    _FONT_CACHE[key] = qf
    return qf


# ------------------------------------------------------------------ 图元
class _Item:
    __slots__ = ("kind", "coords", "opts", "state", "bindings")

    def __init__(self, kind, coords, opts):
        self.kind = kind
        self.coords = list(coords)
        self.opts = dict(opts)
        self.state = opts.get("state", "normal")
        self.bindings: dict[str, object] = {}


def _cursor_shape(name):
    name = (name or "").strip().lower()
    if name in ("hand2", "pointinghand", "hand"):
        return Qt.CursorShape.PointingHandCursor
    if name in ("xterm", "ibeam"):
        return Qt.CursorShape.IBeamCursor
    if name in ("crosshair",):
        return Qt.CursorShape.CrossCursor
    if name in ("arrow", ""):
        return Qt.CursorShape.ArrowCursor
    return Qt.CursorShape.ArrowCursor


class QtCanvas(QWidget):
    """透明窗口 + Tk 风格 Canvas 图元引擎。

    可直接作为主窗口（默认），也可作为无边框顶层弹窗（`popup=True`）。
    """

    def __init__(self, parent: QWidget | None = None, width: int = 900, height: int = 980,
                 scheduler: Scheduler | None = None, popup: bool = False, translucent: bool = True):
        if popup:
            flags = Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
            super().__init__(None, flags)
        else:
            flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
            super().__init__(parent, flags)
        if translucent:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, translucent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._sched = scheduler or Scheduler()
        self.resize(width, height)

        self._items: dict[int, _Item] = {}
        self._order: list[int] = []
        self._ids = itertools.count(1)
        self._cursor = ""
        self._cursor_name = ""

        # 供 App 注入的事件回调（接收带 x/y/x_root/y_root 的简单对象）
        self.on_motion = None
        self.on_leave = None
        self.on_press = None
        self.on_release = None
        self.on_wheel = None
        self.on_context = None
        self.on_double_click = None

    # ---------------------------------------------------------- Tk 兼容：调度
    def after(self, delay_ms, fn):
        return self._sched.after(delay_ms, fn)

    def after_cancel(self, tid):
        self._sched.after_cancel(tid)

    # ---------------------------------------------------------- Tk 兼容：窗口杂项
    def title(self, text=None):
        if text is not None:
            self.setWindowTitle(str(text))

    def geometry(self, *_a, **_kw):
        return ""

    def configure(self, **kw):
        if "cursor" in kw:
            self._set_cursor(kw["cursor"])
        if "bg" in kw or "background" in kw:
            pass
        self.update()

    config = configure

    def update_idletasks(self):
        QGuiApplication.processEvents()

    def update(self, *args, **kwargs):  # noqa: A003 - 与 Tk 同名
        super().update(*args, **kwargs)

    def focus_set(self):
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def winfo_rootx(self):
        return int(self.mapToGlobal(QPoint(0, 0)).x())

    def winfo_rooty(self):
        return int(self.mapToGlobal(QPoint(0, 0)).y())

    def winfo_width(self):
        return self.width()

    def winfo_height(self):
        return self.height()

    def winfo_screenwidth(self):
        scr = QGuiApplication.primaryScreen()
        return scr.geometry().width() if scr else 1728

    def winfo_screenheight(self):
        scr = QGuiApplication.primaryScreen()
        return scr.geometry().height() if scr else 1117

    def clipboard_get(self):
        cb = QGuiApplication.clipboard()
        return cb.text() if cb else ""

    def destroy(self):
        self.close()

    def _set_cursor(self, name):
        self._cursor_name = name or ""
        self.setCursor(_cursor_shape(name))

    # ---------------------------------------------------------- Tk 兼容：图元创建
    def create_image(self, x, y, anchor="nw", image=None, state="normal"):
        iid = next(self._ids)
        self._items[iid] = _Item("image", (x, y), {"anchor": anchor, "image": image})
        self._items[iid].state = state
        self._order.append(iid)
        self.update()
        return iid

    def create_text(self, x, y, text="", fill="#ffffff", font=None, anchor="w",
                    justify="left", width=0, state="normal"):
        iid = next(self._ids)
        self._items[iid] = _Item("text", (x, y), {
            "text": "" if text is None else str(text), "fill": fill, "font": font,
            "anchor": anchor, "justify": justify, "width": width,
        })
        self._items[iid].state = state
        self._order.append(iid)
        self.update()
        return iid

    def create_line(self, *coords, fill="#ffffff", width=1, capstyle="butt", joinstyle="round",
                    stipple="", state="normal"):
        iid = next(self._ids)
        self._items[iid] = _Item("line", coords, {
            "fill": fill, "width": width, "capstyle": capstyle, "joinstyle": joinstyle,
            "stipple": stipple,
        })
        self._items[iid].state = state
        self._order.append(iid)
        self.update()
        return iid

    def create_rectangle(self, x0, y0, x1, y1, fill="", outline="", width=1, state="normal"):
        iid = next(self._ids)
        self._items[iid] = _Item("rect", (x0, y0, x1, y1), {"fill": fill, "outline": outline, "width": width})
        self._items[iid].state = state
        self._order.append(iid)
        self.update()
        return iid

    def create_oval(self, x0, y0, x1, y1, fill="", outline="", width=1, state="normal"):
        iid = next(self._ids)
        self._items[iid] = _Item("oval", (x0, y0, x1, y1), {"fill": fill, "outline": outline, "width": width})
        self._items[iid].state = state
        self._order.append(iid)
        self.update()
        return iid

    # ---------------------------------------------------------- Tk 兼容：图元操作
    def coords(self, item, *args):
        it = self._items.get(item)
        if it is None:
            return ()
        if args:
            it.coords = [float(a) if isinstance(a, (int, float)) else a for a in args]
            self.update()
        return tuple(it.coords)

    def move_item(self, item, dx, dy):
        it = self._items.get(item)
        if it is None:
            return
        if it.kind in ("image", "text"):
            it.coords[0] += dx
            it.coords[1] += dy
        elif it.kind == "line":
            for i in range(0, len(it.coords), 2):
                it.coords[i] += dx
                it.coords[i + 1] += dy
        else:
            it.coords[0] += dx
            it.coords[1] += dy
            it.coords[2] += dx
            it.coords[3] += dy
        self.update()

    def itemconfigure(self, item, **kw):
        it = self._items.get(item)
        if it is None:
            return
        if "state" in kw:
            it.state = kw.pop("state")
        for k, v in kw.items():
            if k == "text":
                it.opts["text"] = "" if v is None else str(v)
            elif k in ("image", "fill", "font", "width", "justify", "anchor", "outline",
                       "cursor", "capstyle", "joinstyle"):
                it.opts[k] = v
        self.update()

    def itemcget(self, item, key):
        it = self._items.get(item)
        if it is None:
            return ""
        if key == "state":
            return it.state
        if key in ("text", "fill", "image", "font"):
            return it.opts.get(key, "")
        return it.opts.get(key, "")

    def delete(self, item):
        it = self._items.pop(item, None)
        if it is not None:
            try:
                self._order.remove(item)
            except ValueError:
                pass
            self.update()

    def tag_raise(self, item, above=None):
        if item not in self._items:
            return
        try:
            self._order.remove(item)
        except ValueError:
            return
        if above is not None and above in self._order:
            self._order.insert(self._order.index(above) + 1, item)
        else:
            self._order.append(item)
        self.update()

    def tag_bind(self, item, event, fn):
        it = self._items.get(item)
        if it is not None:
            it.bindings[event] = fn

    def bbox(self, item):
        it = self._items.get(item)
        if it is None:
            return None
        if it.kind == "text":
            x, y = it.coords
            fm = QFontMetricsF(qfont_of(it.opts.get("font")))
            text = it.opts.get("text", "")
            w = it.opts.get("width") or fm.horizontalAdvance(text)
            h = fm.height() if not it.opts.get("width") else fm.height() * (1 + text.count("\n"))
            anchor = it.opts.get("anchor", "w")
            if anchor == "center":
                return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
            if anchor in ("e",):
                return (x - w, y - h / 2, x, y + h / 2)
            if anchor in ("nw", "n"):
                return (x, y, x + w, y + h)
            return (x, y - h / 2, x + w, y + h / 2)
        if it.kind == "image":
            x, y = it.coords
            pm = _pixmap_of(it.opts.get("image"))
            if pm is None:
                return (x, y, x, y)
            return (x, y, x + pm.width(), y + pm.height())
        if len(it.coords) >= 4:
            x0, y0, x1, y1 = it.coords[:4]
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        return None

    # ---------------------------------------------------------- 绘制
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for iid in self._order:
            it = self._items.get(iid)
            if it is None or it.state == "hidden":
                continue
            try:
                if it.kind == "image":
                    self._paint_image(p, it)
                elif it.kind == "text":
                    self._paint_text(p, it)
                elif it.kind == "line":
                    self._paint_line(p, it)
                elif it.kind == "rect":
                    self._paint_rect(p, it, oval=False)
                elif it.kind == "oval":
                    self._paint_rect(p, it, oval=True)
            except Exception:
                continue
        p.end()

    def _paint_image(self, p: QPainter, it: _Item):
        pm = _pixmap_of(it.opts.get("image"))
        if pm is None or pm.isNull():
            return
        x, y = it.coords[0], it.coords[1]
        w, h = pm.width(), pm.height()
        anchor = it.opts.get("anchor", "nw")
        if anchor == "center":
            x -= w / 2
            y -= h / 2
        elif anchor == "n":
            x -= w / 2
        elif anchor == "ne":
            x -= w
        elif anchor == "e":
            x -= w
            y -= h / 2
        elif anchor == "se":
            x -= w
            y -= h
        elif anchor == "s":
            x -= w / 2
            y -= h
        elif anchor == "sw":
            y -= h
        elif anchor == "w":
            y -= h / 2
        p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(0, 0, w, h))

    def _paint_text(self, p: QPainter, it: _Item):
        opt = it.opts
        text = opt.get("text", "")
        if text == "":
            return
        qf = qfont_of(opt.get("font"))
        p.setFont(qf)
        color = QColor(str(opt.get("fill", "#ffffff")))
        p.setPen(QPen(color))
        fm = QFontMetricsF(qf)
        x, y = it.coords[0], it.coords[1]
        anchor = opt.get("anchor", "w")
        width = opt.get("width") or 0
        if width and width > 0:
            flags = int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap)
            if opt.get("justify") == "center":
                flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap)
            if anchor == "center":
                flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap)
                p.drawText(QRectF(x - width / 2, y - 10, width, 400), flags, text)
            elif anchor in ("e",):
                flags = int(Qt.AlignmentFlag.AlignRight | Qt.TextFlag.TextWordWrap)
                p.drawText(QRectF(x - width, y - 6, width, 400), flags, text)
            else:  # nw / w
                y_off = y if anchor == "nw" else y - fm.ascent()
                p.drawText(QRectF(x, y_off, width, 400), flags, text)
            return
        w = fm.horizontalAdvance(text)
        h = fm.height()
        ascent = fm.ascent()
        if anchor == "center":
            p.drawText(QRectF(x - w / 2 - 2, y - h / 2, w + 4, h),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), text)
        elif anchor == "w":
            p.drawText(QRectF(x, y - h / 2, w + 4, h),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
        elif anchor == "e":
            p.drawText(QRectF(x - w - 2, y - h / 2, w + 4, h),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), text)
        elif anchor == "nw":
            p.drawText(QRectF(x, y, w + 4, h),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), text)
        elif anchor == "n":
            p.drawText(QRectF(x - w / 2, y, w + 4, h),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), text)
        elif anchor == "sw":
            p.drawText(QRectF(x, y - h, w + 4, h),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom), text)
        else:
            p.drawText(QRectF(x, y - h / 2, w + 4, h),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)

    def _paint_line(self, p: QPainter, it: _Item):
        c = it.coords
        if len(c) < 4:
            return
        opt = it.opts
        w = max(0.8, float(opt.get("width", 1) or 1))
        col = QColor(str(opt.get("fill", "#ffffff")))
        if opt.get("stipple"):
            col.setAlpha(min(col.alpha(), 110))
        pen = QPen(col, w)
        if str(opt.get("capstyle", "")).lower() == "round":
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if str(opt.get("joinstyle", "")).lower() == "round":
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        pts = [QPointF(float(c[i]), float(c[i + 1])) for i in range(0, len(c) - 1, 2)]
        if len(pts) == 2:
            p.drawLine(pts[0], pts[1])
        elif len(pts) > 2:
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)

    def _paint_rect(self, p: QPainter, it: _Item, oval=False):
        x0, y0, x1, y1 = [float(v) for v in it.coords[:4]]
        rect = QRectF(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        opt = it.opts
        fill = opt.get("fill") or ""
        outline = opt.get("outline") or ""
        p.setPen(Qt.PenStyle.NoPen if not outline else QPen(QColor(str(outline)), float(opt.get("width", 1) or 1)))
        if fill:
            p.setBrush(QBrush(QColor(str(fill))))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        if oval:
            p.drawEllipse(rect)
        else:
            p.drawRect(rect)

    # ---------------------------------------------------------- 鼠标事件 → App 回调
    def _event_obj(self, e, with_delta=False):
        pos = e.position()
        gp = e.globalPosition()
        d = SimpleNamespace(x=pos.x(), y=pos.y(), x_root=gp.x(), y_root=gp.y())
        if with_delta:
            d.delta = e.angleDelta().y() if hasattr(e, "angleDelta") else 0
            try:
                d.delta = 120 if d.delta > 0 else (-120 if d.delta < 0 else 0)
            except Exception:
                pass
        return d

    def _tag_bind_click(self, ev):
        for iid in reversed(self._order):
            it = self._items.get(iid)
            if it is None or it.state == "hidden":
                continue
            fn = it.bindings.get("<Button-1>")
            if not fn:
                continue
            bb = self.bbox(iid)
            if bb and bb[0] <= ev.x <= bb[2] and bb[1] <= ev.y <= bb[3]:
                try:
                    fn(ev)
                except Exception:
                    import traceback
                    traceback.print_exc()
                return True
        return False

    def mousePressEvent(self, e):
        ev = self._event_obj(e)
        if e.button() == Qt.MouseButton.LeftButton:
            self._tag_bind_click(ev)
            if self.on_press:
                self.on_press(ev)
        # 右键只由 contextMenuEvent 派发，避免 macOS 上 press+contextMenu 弹两次菜单
        e.accept()

    def mouseDoubleClickEvent(self, e):
        ev = self._event_obj(e)
        if e.button() == Qt.MouseButton.LeftButton:
            if self.on_double_click:
                self.on_double_click(ev)
            if self.on_press:
                self.on_press(ev)
        e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.on_release:
            self.on_release(self._event_obj(e))
        e.accept()

    def mouseMoveEvent(self, e):
        # 窗口拖动由 App 在 on_motion 中通过回调处理（仅当鼠标左键按下时按钮状态会设置）
        if self.on_motion:
            self.on_motion(self._event_obj(e))
        e.accept()

    def leaveEvent(self, e):
        if self.on_leave:
            self.on_leave(SimpleNamespace(x=-1, y=-1, x_root=0, y_root=0))
        super().leaveEvent(e)

    def wheelEvent(self, e):
        if self.on_wheel:
            self.on_wheel(self._event_obj(e, with_delta=True))
        e.accept()

    def _emit_context(self, ev):
        if self.on_context:
            self.on_context(ev)

    def contextMenuEvent(self, e):
        pos = e.pos()
        gp = e.globalPos()
        self._emit_context(SimpleNamespace(x=pos.x(), y=pos.y(), x_root=gp.x(), y_root=gp.y()))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.on_context:
            pass
        super().keyPressEvent(e)
