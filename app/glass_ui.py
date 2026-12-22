"""Liquid Glass 视觉层（v1.3 · Qt 原生透明版）：真实桌面透出的玻璃控件 + 弹簧动效。

架构：
- 窗口是 PySide6 的透明无边框 QWidget；底层由 platform_utils 挂上 macOS 27 的
  NSGlassEffectView（真·液态玻璃：实时模糊/折射/边缘高光）或 NSVisualEffectView / Windows 亚克力；
- 本模块不再烘焙任何内置壁纸/折射背景，只生成**半透明叠加层**（面板、按钮、输入框、
  行、胶囊等 RGBA 贴图）与原生文本，通过 qt_canvas.QtCanvas 以 QPainter 绘制；
- 控件逻辑（GlassButton 弹簧按压、SegmentControl 阻尼弹簧、FormatList 错峰显现、
  GlassSelect 材质化展开、ProgressView、跟随指针高光、可访问性开关）沿用 v1.2；
- 可访问性：REDUCE_MOTION 关闭弹性/位移/跟随高光；REDUCE_TRANSPARENCY 时面板与按钮
  接近不透明（App 同时停用原生玻璃底并铺深色不透明底）。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from qt_canvas import Photo, QtCanvas, Scheduler, pil_to_qpixmap, to_photo


def _photo(img):
    return to_photo(img)


# ------------------------------------------------------------------ 调色板
TEXT = "#f4f7ff"
TEXT_SOFT = "#dce4f5"
SUB = "#b3bfd6"
DIM = "#9aa6bf"
FAINT = "#7c89a3"
ACCENT = "#ff5c7a"
ACCENT_SOFT = "#ff9db2"
GREEN = "#73f0b0"
RED = "#ff7d90"
AMBER = "#ffcf8a"
BLUE = "#8ec8ff"
WHITE = "#ffffff"

_UNSEL = (184, 196, 218)
_SEL = (255, 255, 255)
_DISABLED = (110, 122, 146)

# 可访问性开关（启动时由 platform_utils 检测后写入）
REDUCE_MOTION = False
REDUCE_TRANSPARENCY = False


def configure_accessibility(reduce_motion: bool = False, reduce_transparency: bool = False):
    """对应系统的“降低动态效果 / 降低透明度”：关掉弹性动画，玻璃更磨砂、更不透明。"""
    global REDUCE_MOTION, REDUCE_TRANSPARENCY
    REDUCE_MOTION = bool(reduce_motion)
    REDUCE_TRANSPARENCY = bool(reduce_transparency)

_LANCZOS = Image.Resampling.LANCZOS
_BICUBIC = Image.Resampling.BICUBIC


# ------------------------------------------------------------------ 基础工具
def hex_rgb(c):
    if isinstance(c, (tuple, list)):
        return tuple(int(v) for v in c[:3])
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def rgba(c, a=255):
    if isinstance(c, str):
        r, g, b = hex_rgb(c)
    else:
        r, g, b = int(c[0]), int(c[1]), int(c[2])
        if len(c) > 3 and a == 255:
            a = int(c[3])
    return (r, g, b, max(0, min(255, int(a))))


def mix_rgb(c1, c2, t):
    c1 = hex_rgb(c1) if isinstance(c1, str) else c1
    c2 = hex_rgb(c2) if isinstance(c2, str) else c2
    t = max(0.0, min(1.0, t))
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def mix_hex(c1, c2, t):
    r, g, b = mix_rgb(c1, c2, t)
    return f"#{r:02x}{g:02x}{b:02x}"


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def _vgrad_rgba(w, h, top, bot):
    top, bot = rgba(top), rgba(bot)
    strip = Image.new("RGBA", (1, max(1, h)))
    px = strip.load()
    for y in range(max(1, h)):
        t = y / max(1, h - 1)
        px[0, y] = tuple(int(round(top[i] + (bot[i] - top[i]) * t)) for i in range(4))
    return strip.resize((max(1, w), max(1, h)), Image.Resampling.BILINEAR)


def _vgrad_rgb(w, h, top, bot):
    top = hex_rgb(top) if isinstance(top, str) else tuple(top[:3])
    bot = hex_rgb(bot) if isinstance(bot, str) else tuple(bot[:3])
    strip = Image.new("RGB", (1, max(1, h)))
    px = strip.load()
    for y in range(max(1, h)):
        t = y / max(1, h - 1)
        px[0, y] = tuple(int(round(top[i] + (bot[i] - top[i]) * t)) for i in range(3))
    return strip.resize((max(1, w), max(1, h)), Image.Resampling.BILINEAR)


def _diag_grad_rgba(w, h, c1, c2):
    """从左上到右下的对角渐变（RGBA）。先画 96x96 再放大，足够平滑。"""
    n = 96
    small = Image.new("RGBA", (n, n))
    px = small.load()
    c1, c2 = rgba(c1), rgba(c2)
    for y in range(n):
        for x in range(n):
            t = (x + y) / (2 * (n - 1))
            px[x, y] = tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(4))
    return small.resize((max(1, w), max(1, h)), Image.Resampling.BILINEAR)


def _round_mask(w, h, r):
    m = Image.new("L", (max(1, w), max(1, h)), 0)
    ImageDraw.Draw(m).rounded_rectangle(
        (0, 0, max(0, w - 1), max(0, h - 1)), radius=max(0, min(r, w // 2, h // 2)), fill=255
    )
    return m


def _composite_layer(dst, layer, xy):
    x, y = int(round(xy[0])), int(round(xy[1]))
    # 裁剪到画布范围
    sw, sh = layer.size
    if x >= dst.width or y >= dst.height or x + sw <= 0 or y + sh <= 0:
        return
    if x < 0 or y < 0 or x + sw > dst.width or y + sh > dst.height:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(dst.width, x + sw), min(dst.height, y + sh)
        layer = layer.crop((x0 - x, y0 - y, x1 - x, y1 - y))
        x, y = x0, y0
    dst.alpha_composite(layer, dest=(x, y))


# ------------------------------------------------------------------ 布局
@dataclass
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2

    def contains(self, x, y):
        return self.x <= x <= self.right and self.y <= y <= self.bottom


class Layout:
    """基准 900x980，按缩放系数 s 换算为实际像素。"""

    def __init__(self, s: float = 1.0):
        self.s = s

        def r(v):
            return int(round(v * s))

        self.r = r
        self.W = r(900)
        self.H = r(980)
        M = r(28)
        self.M = M
        self.CW = self.W - 2 * M

        # 顶部
        self.glyph = Rect(M, r(22), r(44), r(44))
        self.title_pos = (r(84), r(40))
        self.sub_pos = (r(85), r(65))
        # 无边框窗口的自绘窗口控制（最小化 / 关闭）
        self.win_close = Rect(self.W - M - r(30), r(23), r(30), r(30))
        self.win_min = Rect(self.win_close.x - r(8) - r(30), r(23), r(30), r(30))
        self.head_right = (self.win_min.x - r(14), r(46))
        self.window_radius = r(32)

        # 链接卡片
        self.url = Rect(M, r(98), self.CW, r(118))
        self.url_label = (M + r(22), r(117))
        self.cookie_btn = Rect(self.url.right - r(22) - r(86), r(104), r(86), r(26))
        self.field = Rect(M + r(20), r(141), r(548), r(48))
        self.paste_btn = Rect(self.field.right + r(10), r(141), r(82), r(48))
        self.parse_btn = Rect(self.paste_btn.right + r(10), r(141),
                              self.url.right - r(20) - (self.paste_btn.right + r(10)), r(48))

        # 视频信息
        self.info = Rect(M, r(228), self.CW, r(132))
        self.thumb = Rect(M + r(18), r(248), r(148), r(92))
        self.title_lbl = (self.info.x + r(186), r(252))
        self.title_wrap = self.info.w - r(186) - r(22)
        self.meta_pos = (self.info.x + r(186), r(319))
        self.extra_pos = (self.info.x + r(186), r(341))

        # 分区标题
        self.sec_y = r(388)
        self.sec_label = (M + r(12), self.sec_y)
        self.sec_hint = (self.W - M - r(12), self.sec_y)
        self.part_sel = Rect(self.W - M - r(12) - r(206), self.sec_y - r(16), r(206), r(32))
        self.count_x = M + r(12) + r(174)

        # 列表
        self.list_panel = Rect(M, r(406), self.CW, r(242))
        self.list_view = Rect(M + r(12), r(416), self.CW - r(24), r(222))
        self.row_h = r(40)
        self.row_gap = r(4)
        self.row_w = self.CW - r(32)

        # 输出格式
        self.mode = Rect(M, r(660), self.CW, r(72))
        self.mode_label = (M + r(20), r(696))
        self.mode_track = Rect(M + r(94), r(674), r(446), r(44))
        self.mode_hint = (self.W - M - r(20), r(696))

        # 底部
        self.dock = Rect(M, r(744), self.CW, r(196))
        self.save_label = (M + r(20), r(768))
        self.save_path = (M + r(72), r(768))
        self.dir_btn = Rect(self.dock.right - r(20) - r(64), r(754), r(64), r(28))
        self.status = (M + r(20), r(807))
        self.pct = (self.dock.right - r(20), r(807))
        self.progress = Rect(M + r(20), r(828), self.CW - r(40), r(8))
        self.detail = (M + r(20), r(886))
        self.action_btn = Rect(self.dock.right - r(20) - r(216), r(862), r(216), r(46))
        self.reveal_btn = Rect(self.action_btn.x - r(10) - r(148), r(864), r(148), r(42))
        self.version = (self.W - M, r(962))


# ------------------------------------------------------------------ 透明玻璃叠加层（无内置壁纸）
def _panel_overlay(rect, radius, s, dark_top=104, dark_bot=128, white_top=36, white_bot=11,
                   gloss=30, shadow=100, border_top=178, border_bot=52, tint=(8, 12, 24)):
    """生成一块叠加在真实玻璃背景上的半透明面板（RGBA）：暗染 + 白色通透渐变 + 高光 + 镜面边框 + 投影。"""
    SS = 2
    w2, h2 = rect.w * SS, rect.h * SS
    r2 = min(int(round(radius * SS)), w2 // 2, h2 // 2)
    mask = _round_mask(w2, h2, r2)
    if REDUCE_TRANSPARENCY:
        dark_top, dark_bot = 234, 242
        white_top, white_bot = 18, 6
        gloss = 16
    body = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    body = Image.alpha_composite(body, _vgrad_rgba(
        w2, h2, (tint[0], tint[1], tint[2], dark_top),
        (tint[0] + 2, tint[1] + 3, tint[2] + 4, dark_bot)))
    body = Image.alpha_composite(body, _vgrad_rgba(w2, h2, (255, 255, 255, white_top), (255, 255, 255, white_bot)))
    body = Image.alpha_composite(body, Image.new("RGBA", (w2, h2), (120, 155, 255, 5)))
    hl = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    ImageDraw.Draw(hl).ellipse((-w2 * 0.18, -h2 * 0.85, w2 * 0.62, h2 * 0.45), fill=(255, 255, 255, gloss))
    hl = hl.filter(ImageFilter.GaussianBlur(max(2, 26 * s)))
    body = Image.alpha_composite(body, hl)
    shade = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rounded_rectangle((0, int(h2 * 0.72), w2 - 1, h2 - 1), radius=r2, fill=(2, 5, 12, 40))
    shade = shade.filter(ImageFilter.GaussianBlur(max(1, 8 * s)))
    body = Image.alpha_composite(body, shade)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    bw = max(2, int(round(1.5 * SS)))
    inner = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, w2 - 1 - bw, h2 - 1 - bw), radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(w2, h2, (255, 255, 255, border_top), (255, 255, 255, border_bot))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    line = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    inset = bw + max(1, int(SS * 0.8))
    ImageDraw.Draw(line).rounded_rectangle((inset, inset, w2 - 1 - inset, h2 - 1 - inset),
                                           radius=max(1, r2 - inset), outline=(255, 255, 255, 64), width=max(1, int(SS * 0.7)))
    lm = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(lm).rectangle((0, 0, w2, int(h2 * 0.55)), fill=255)
    line.putalpha(ImageChops.multiply(line.getchannel("A"), lm))
    body = Image.alpha_composite(body, line)

    pad2 = int(round(34 * s * SS))
    layer = Image.new("RGBA", (w2 + 2 * pad2, h2 + 2 * pad2), (0, 0, 0, 0))
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((pad2, pad2 + int(10 * s * SS), pad2 + w2 - 1, pad2 + h2 - 1 + int(10 * s * SS)),
                                         radius=r2, fill=(0, 0, 0, shadow))
    sh = sh.filter(ImageFilter.GaussianBlur(max(2, 20 * s * SS)))
    layer = Image.alpha_composite(layer, sh)
    layer.alpha_composite(body, dest=(pad2, pad2))
    pad = int(round(34 * s))
    out = layer.resize((rect.w + 2 * pad, rect.h + 2 * pad), _LANCZOS)
    return out, pad


def _field_overlay(rect, s):
    """链接输入框的玻璃胶囊外圈（RGBA）；中间由透明 QLineEdit 叠一层深色圆角输入底。"""
    SS = 2
    w2, h2 = rect.w * SS, rect.h * SS
    r2 = min(h2 // 2, w2 // 2)
    if REDUCE_TRANSPARENCY:
        dtop, dbot, wtop, wbot = 234, 240, 18, 6
    else:
        dtop, dbot, wtop, wbot = 102, 122, 34, 9
    body = _vgrad_rgba(w2, h2, (6, 10, 20, dtop), (8, 13, 25, dbot))
    body = Image.alpha_composite(body, _vgrad_rgba(w2, h2, (255, 255, 255, wtop), (255, 255, 255, wbot)))
    mask = _round_mask(w2, h2, r2)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    bw = max(2, int(round(1.5 * SS)))
    inner = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, w2 - 1 - bw, h2 - 1 - bw), radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(w2, h2, (255, 255, 255, 184), (255, 255, 255, 58))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    line = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    inset = bw + max(1, int(SS * 0.8))
    ImageDraw.Draw(line).rounded_rectangle((inset, inset, w2 - 1 - inset, h2 - 1 - inset),
                                           radius=max(1, r2 - inset), outline=(255, 255, 255, 60), width=max(1, int(SS * 0.7)))
    lm = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(lm).rectangle((0, 0, w2, int(h2 * 0.55)), fill=255)
    line.putalpha(ImageChops.multiply(line.getchannel("A"), lm))
    body = Image.alpha_composite(body, line)
    return body.resize((rect.w, rect.h), _LANCZOS)


def _make_popup_photo(w, h, s):
    SS = 2
    w2, h2 = w * SS, h * SS
    r2 = min(int(16 * s * SS), w2 // 2, h2 // 2)
    mask = _round_mask(w2, h2, r2)
    body = _vgrad_rgba(w2, h2, (15, 22, 38, 236), (9, 14, 26, 246))
    body = Image.alpha_composite(body, _vgrad_rgba(w2, h2, (255, 255, 255, 22), (255, 255, 255, 6)))
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    bw = max(2, int(round(1.4 * SS)))
    inner = Image.new("L", (w2, h2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, w2 - 1 - bw, h2 - 1 - bw), radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(w2, h2, (255, 255, 255, 150), (255, 255, 255, 44))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    return body.resize((w, h), _LANCZOS)


def _opaque_backdrop(W, H, s, radius=32):
    """降低透明度模式下的不透明深色底（圆角与窗口玻璃一致）。"""
    SS = 2
    w2, h2 = W * SS, H * SS
    r2 = int(radius * s * SS)
    body = _vgrad_rgba(w2, h2, (22, 29, 48, 255), (8, 12, 24, 255))
    body.putalpha(_round_mask(w2, h2, r2))
    return body.resize((W, H), _LANCZOS)


# ------------------------------------------------------------------ 图像资源
def _button_pad(kind, s):
    if kind in ("accent", "danger", "green"):
        return int(round(16 * s))
    return int(round(8 * s))


def _button_style(kind, state):
    """返回 (top, bot, border_top, border_bot, gloss, glow_color, glow_alpha, glow_blur, shadow_alpha)。"""
    if kind == "glass":
        styles = {
            "normal": ((255, 255, 255, 34), (255, 255, 255, 13), (255, 255, 255, 118), (255, 255, 255, 42), 26, (255, 255, 255), 0, 0, 0),
            "hover": ((255, 255, 255, 62), (255, 255, 255, 26), (255, 255, 255, 172), (255, 255, 255, 74), 40, (255, 255, 255), 34, 1.0, 22),
            "pressed": ((255, 255, 255, 22), (255, 255, 255, 24), (255, 255, 255, 108), (255, 255, 255, 56), 14, (255, 255, 255), 0, 0, 10),
            "disabled": ((255, 255, 255, 14), (255, 255, 255, 7), (255, 255, 255, 56), (255, 255, 255, 26), 8, (255, 255, 255), 0, 0, 0),
        }
        return styles[state]
    if kind == "accent":
        styles = {
            "normal": ((255, 120, 150, 208), (219, 42, 86, 190), (255, 255, 255, 215), (255, 255, 255, 68), 56, (255, 80, 114), 84, 0.55, 76),
            "hover": ((255, 140, 168, 228), (236, 60, 102, 210), (255, 255, 255, 240), (255, 255, 255, 96), 70, (255, 92, 126), 128, 0.62, 82),
            "pressed": ((214, 48, 86, 230), (180, 30, 66, 218), (255, 255, 255, 185), (255, 255, 255, 66), 28, (255, 80, 114), 50, 0.45, 42),
            "disabled": ((126, 76, 92, 88), (90, 54, 68, 80), (255, 255, 255, 66), (255, 255, 255, 30), 12, (255, 255, 255), 0, 0, 0),
        }
        return styles[state]
    if kind == "danger":
        styles = {
            "normal": ((255, 104, 124, 164), (198, 40, 66, 154), (255, 238, 241, 200), (255, 238, 241, 66), 44, (255, 78, 100), 68, 0.55, 58),
            "hover": ((255, 124, 140, 204), (222, 50, 78, 194), (255, 245, 247, 215), (255, 245, 247, 86), 50, (255, 84, 106), 104, 0.62, 60),
            "pressed": ((198, 48, 72, 200), (165, 28, 52, 190), (255, 235, 238, 160), (255, 235, 238, 60), 18, (255, 74, 98), 38, 0.45, 34),
            "disabled": ((120, 62, 74, 80), (84, 44, 54, 74), (255, 255, 255, 55), (255, 255, 255, 25), 8, (255, 255, 255), 0, 0, 0),
        }
        return styles[state]
    if kind == "green":
        styles = {
            "normal": ((72, 222, 148, 66), (34, 150, 92, 52), (175, 245, 205, 180), (175, 245, 205, 62), 28, (72, 222, 148), 40, 0.5, 26),
            "hover": ((88, 234, 160, 88), (46, 170, 106, 66), (200, 250, 220, 215), (200, 250, 220, 86), 40, (72, 222, 148), 72, 0.58, 32),
            "pressed": ((42, 170, 104, 84), (28, 126, 78, 72), (190, 245, 215, 150), (190, 245, 215, 56), 16, (72, 222, 148), 32, 0.45, 18),
            "disabled": ((60, 110, 84, 56), (38, 80, 60, 46), (255, 255, 255, 50), (255, 255, 255, 22), 8, (255, 255, 255), 0, 0, 0),
        }
        return styles[state]
    return _button_style("glass", state)


def _text_color(kind, state):
    if state == "disabled":
        return {"accent": "#e3cfd4", "danger": "#dfc6cc", "green": "#b9d3c6"}.get(kind, "#a9b4c9")
    if kind == "green":
        return "#c9f8dc" if state != "hover" else "#e5fff1"
    return "#ffffff"


def _make_glare_photo(w, h, r, ix, iy, s, strength=1.0):
    """指针跟随的镜面高光：以 (ix, iy)（0..1 归一化）为中心的柔和径向光斑，裁切在圆角形状内。"""
    SS = 2
    W2, H2 = w * SS, h * SS
    r2 = min(int(r * SS), W2 // 2, H2 // 2)
    cx, cy = ix * W2, iy * H2
    R = max(10, int(max(W2 * 0.44, H2 * 1.05) * 1.12))
    grad = Image.radial_gradient("L")
    falloff = grad.resize((2 * R, 2 * R), Image.Resampling.BILINEAR).point(
        lambda v: int(255 * (1.0 - v / 255.0) ** 2.1 + 0.5))
    alpha = Image.new("L", (W2, H2), 0)
    alpha.paste(falloff, (int(round(cx - R)), int(round(cy - R))))
    mask = _round_mask(W2, H2, r2)
    alpha = ImageChops.multiply(alpha, mask)
    k = 0.66 * strength
    alpha = alpha.point(lambda v: min(255, int(v * k)))
    img = Image.new("RGBA", (W2, H2), (255, 255, 255, 0))
    img.putalpha(alpha)
    return img.resize((w, h), _LANCZOS)


_BUTTON_BASE = {
    "glass": (8, 12, 24, 52),
    "accent": (86, 10, 28, 74),
    "danger": (92, 12, 24, 84),
    "green": (6, 50, 32, 64),
}


def _make_button_photo(w, h, radius, kind, state, s, backdrop=None, bx=None, by=None, scale=1.0):
    """半透明玻璃胶囊按钮（RGBA，叠在真实玻璃背景上）。"""
    SS = 2
    top, bot, btop, bbot, gloss_a, glow_c, glow_a, glow_k, shadow_a = _button_style(kind, state)
    if REDUCE_TRANSPARENCY:
        boost = 0 if kind == "glass" else 22
        top = (top[0], top[1], top[2], min(255, int(top[3] + boost)))
        bot = (bot[0], bot[1], bot[2], min(255, int(bot[3] + boost)))
    pad = _button_pad(kind, s)
    P = pad * SS
    W2, H2 = w * SS, h * SS
    scale = max(0.9, min(1.12, float(scale or 1.0)))
    sw2 = max(2, int(round(W2 * scale)))
    sh2 = max(2, int(round(H2 * scale)))
    ox = P + (W2 - sw2) // 2
    oy = P + (H2 - sh2) // 2
    sr2 = min(int(radius * SS * scale), sw2 // 2, sh2 // 2)
    canvas = Image.new("RGBA", (W2 + 2 * P, H2 + 2 * P), (0, 0, 0, 0))

    if glow_a or shadow_a:
        gl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(gl)
        if shadow_a:
            gd.rounded_rectangle((ox, oy + int(4 * SS), ox + sw2 - 1, oy + sh2 - 1 + int(4 * SS)),
                                 radius=sr2, fill=(2, 4, 10, shadow_a))
            gl = gl.filter(ImageFilter.GaussianBlur(max(1, pad * SS * 0.45)))
        if glow_a and glow_c:
            gl2 = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            ImageDraw.Draw(gl2).rounded_rectangle((ox, oy, ox + sw2 - 1, oy + sh2 - 1), radius=sr2,
                                                  fill=rgba(glow_c, glow_a))
            gl2 = gl2.filter(ImageFilter.GaussianBlur(max(1, pad * SS * glow_k)))
            gl = Image.alpha_composite(gl, gl2)
        canvas = Image.alpha_composite(canvas, gl)

    # 深色底：保证在明亮桌面壁纸 / 白色窗口之上白字仍有足够对比
    base = _BUTTON_BASE.get(kind, (8, 12, 24, 52))
    ba = base[3]
    if state == "hover":
        ba = max(0, ba - 14)
    elif state == "pressed":
        ba += 20
    elif state == "disabled":
        ba += 76
    if REDUCE_TRANSPARENCY:
        ba = min(255, ba + (110 if kind == "glass" else 40))
    body = Image.new("RGBA", (sw2, sh2), (base[0], base[1], base[2], int(ba)))
    body = Image.alpha_composite(body, _vgrad_rgba(sw2, sh2, top, bot))
    mask = _round_mask(sw2, sh2, sr2)
    if gloss_a:
        hl = Image.new("RGBA", (sw2, sh2), (0, 0, 0, 0))
        ImageDraw.Draw(hl).rounded_rectangle(
            (int(2 * SS), int(1.5 * SS), sw2 - int(2 * SS), int(sh2 * 0.54)),
            radius=max(1, sr2 - int(2 * SS)), fill=(255, 255, 255, gloss_a))
        hl = hl.filter(ImageFilter.GaussianBlur(max(1, 2.2 * SS)))
        body = Image.alpha_composite(body, hl)
    if state == "pressed":
        sh = Image.new("RGBA", (sw2, sh2), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((0, int(sh2 * 0.35), sw2 - 1, sh2 - 1),
                                             radius=sr2, fill=(0, 0, 0, 42))
        sh = sh.filter(ImageFilter.GaussianBlur(max(1, 3 * SS)))
        body = Image.alpha_composite(body, sh)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))

    bw = max(2, int(round(1.5 * SS)))
    inner = Image.new("L", (sw2, sh2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, sw2 - 1 - bw, sh2 - 1 - bw),
                                            radius=max(1, sr2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(sw2, sh2, btop, bbot)
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)

    canvas.alpha_composite(body, dest=(ox, oy))
    return canvas.resize((w + 2 * pad, h + 2 * pad), _LANCZOS)


def _make_track_photo(w, h, radius, s):
    SS = 2
    W2, H2 = w * SS, h * SS
    r2 = min(radius * SS, H2 // 2)
    img = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    mask = _round_mask(W2, H2, r2)
    body = _vgrad_rgba(W2, H2, (6, 10, 20, 96), (10, 14, 26, 118))
    # 上缘内阴影
    sh = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((0, 0, W2 - 1, H2 - 1), radius=r2,
                                         outline=(0, 0, 0, 95), width=int(4 * SS))
    sh = sh.filter(ImageFilter.GaussianBlur(max(1, 2 * SS)))
    body = Image.alpha_composite(body, sh)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    # 细边框
    bw = max(2, int(1.3 * SS))
    inner = Image.new("L", (W2, H2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, W2 - 1 - bw, H2 - 1 - bw),
                                            radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(W2, H2, (255, 255, 255, 58), (255, 255, 255, 18))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    img.alpha_composite(body)
    return img.resize((w, h), _LANCZOS)


def _make_row_photo(w, h, state, s):
    SS = 2
    W2, H2 = w * SS, h * SS
    r2 = int(14 * s * SS)
    pad = int(10 * s * SS)
    canvas = Image.new("RGBA", (W2 + 2 * pad, H2 + 2 * pad), (0, 0, 0, 0))
    if state == "selected":
        top, bot = (255, 108, 140, 62), (255, 150, 178, 26)
        btop, bbot = (255, 196, 210, 152), (255, 130, 158, 58)
        glow_c, glow_a = (255, 88, 122), 46
        gloss = 30
    elif state == "hover":
        top, bot = (255, 255, 255, 34), (255, 255, 255, 17)
        btop, bbot = (255, 255, 255, 86), (255, 255, 255, 38)
        glow_c, glow_a = (255, 255, 255), 18
        gloss = 20
    else:
        top, bot = (255, 255, 255, 13), (255, 255, 255, 6)
        btop, bbot = (255, 255, 255, 34), (255, 255, 255, 15)
        glow_c, glow_a = None, 0
        gloss = 8

    if glow_a:
        gl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(gl).rounded_rectangle((pad, pad, pad + W2 - 1, pad + H2 - 1), radius=r2,
                                             fill=rgba(glow_c, glow_a))
        gl = gl.filter(ImageFilter.GaussianBlur(max(1, pad * 0.55)))
        canvas = Image.alpha_composite(canvas, gl)

    body = _vgrad_rgba(W2, H2, top, bot)
    mask = _round_mask(W2, H2, r2)
    if gloss:
        hl = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
        ImageDraw.Draw(hl).rounded_rectangle(
            (int(2 * SS), int(1.5 * SS), W2 - int(2 * SS), int(H2 * 0.52)),
            radius=max(1, r2 - int(2 * SS)), fill=(255, 255, 255, gloss))
        hl = hl.filter(ImageFilter.GaussianBlur(max(1, 2 * SS)))
        body = Image.alpha_composite(body, hl)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    bw = max(2, int(1.3 * SS))
    inner = Image.new("L", (W2, H2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, W2 - 1 - bw, H2 - 1 - bw),
                                            radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(W2, H2, btop, bbot)
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    canvas.alpha_composite(body, dest=(pad, pad))
    out = canvas.resize((w + 2 * int(round(10 * s)), h + 2 * int(round(10 * s))), _LANCZOS)
    return out, int(round(10 * s))


def _make_chip_photo(w, h, color, s):
    SS = 2
    W2, H2 = w * SS, h * SS
    r2 = H2 // 2
    img = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    body = _vgrad_rgba(W2, H2, rgba(color, 58), rgba(color, 26))
    mask = _round_mask(W2, H2, r2)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    bw = max(2, int(1.2 * SS))
    inner = Image.new("L", (W2, H2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, W2 - 1 - bw, H2 - 1 - bw),
                                            radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(W2, H2, rgba(mix_rgb(color, "#ffffff", 0.45), 150), rgba(color, 64))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    img.alpha_composite(body)
    return img.resize((w, h), _LANCZOS)


def _make_focus_ring(w, h, radius, s, level):
    SS = 2
    pad = int(round(14 * s))
    P = pad * SS
    W2, H2 = w * SS, h * SS
    r2 = min(radius * SS, H2 // 2)
    canvas = Image.new("RGBA", (W2 + 2 * P, H2 + 2 * P), (0, 0, 0, 0))
    # 外发光
    gl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).rounded_rectangle((P, P, P + W2 - 1, P + H2 - 1), radius=r2,
                                         outline=rgba("#ff7d96", int(170 * level)), width=int(4 * SS))
    gl = gl.filter(ImageFilter.GaussianBlur(max(1, 5 * SS)))
    canvas = Image.alpha_composite(canvas, gl)
    # 亮边
    ring = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rd.rounded_rectangle((P, P, P + W2 - 1, P + H2 - 1), radius=r2,
                         outline=(255, 196, 208, int(205 * level)), width=max(2, int(1.5 * SS)))
    canvas = Image.alpha_composite(canvas, ring)
    return canvas.resize((w + 2 * pad, h + 2 * pad), _LANCZOS), pad


def _make_glyph(size, s):
    SS = 2
    n = size * SS
    pad = int(10 * s * SS)
    canvas = Image.new("RGBA", (n + 2 * pad, n + 2 * pad), (0, 0, 0, 0))
    gl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).rounded_rectangle((pad, pad, pad + n - 1, pad + n - 1), radius=int(n * 0.32),
                                         fill=(255, 86, 120, 150))
    gl = gl.filter(ImageFilter.GaussianBlur(max(1, 8 * s * SS)))
    canvas = Image.alpha_composite(canvas, gl)
    body = _vgrad_rgba(n, n, (255, 126, 156, 252), (212, 40, 84, 244))
    mask = _round_mask(n, n, int(n * 0.31))
    hl = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    ImageDraw.Draw(hl).rounded_rectangle((int(2 * SS), int(2 * SS), n - int(2 * SS), int(n * 0.5)),
                                         radius=int(n * 0.28), fill=(255, 255, 255, 70))
    hl = hl.filter(ImageFilter.GaussianBlur(max(1, 2 * SS)))
    body = Image.alpha_composite(body, hl)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    inner = Image.new("L", (n, n), 0)
    bw = max(2, int(1.4 * SS))
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, n - 1 - bw, n - 1 - bw),
                                            radius=max(1, int(n * 0.31) - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(n, n, (255, 255, 255, 210), (255, 255, 255, 55))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    # 播放三角
    tri = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    cx, cy = n * 0.52, n * 0.5
    u = n * 0.16
    ImageDraw.Draw(tri).polygon([(cx - u * 0.72, cy - u), (cx - u * 0.72, cy + u), (cx + u * 1.08, cy)],
                                fill=(255, 255, 255, 242))
    tri = tri.filter(ImageFilter.GaussianBlur(max(0.6, 0.5 * SS)))
    body = Image.alpha_composite(body, tri)
    canvas.alpha_composite(body, dest=(pad, pad))
    return canvas.resize((size + 2 * int(round(10 * s)), size + 2 * int(round(10 * s))), _LANCZOS), int(round(10 * s))


def _make_thumb_placeholder(w, h, s):
    SS = 2
    W2, H2 = w * SS, h * SS
    r2 = int(16 * s * SS)
    body = _vgrad_rgba(W2, H2, (34, 46, 74, 205), (14, 20, 35, 220))
    mask = _round_mask(W2, H2, r2)
    hl = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    ImageDraw.Draw(hl).ellipse((-W2 * 0.2, -H2 * 0.9, W2 * 0.7, H2 * 0.6), fill=(255, 255, 255, 24))
    hl = hl.filter(ImageFilter.GaussianBlur(max(2, 10 * SS)))
    body = Image.alpha_composite(body, hl)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    # 中央圆形 + 播放三角
    cx, cy, rr = W2 * 0.5, H2 * 0.5, H2 * 0.24
    circ = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    ImageDraw.Draw(circ).ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(255, 255, 255, 28),
                                 outline=(255, 255, 255, 110), width=max(2, int(1.2 * SS)))
    u = rr * 0.44
    ImageDraw.Draw(circ).polygon([(cx - u * 0.62, cy - u), (cx - u * 0.62, cy + u), (cx + u * 1.0, cy)],
                                 fill=(255, 255, 255, 205))
    body = Image.alpha_composite(body, circ)
    # 边框
    bw = max(2, int(1.4 * SS))
    inner = Image.new("L", (W2, H2), 0)
    ImageDraw.Draw(inner).rounded_rectangle((bw, bw, W2 - 1 - bw, H2 - 1 - bw),
                                            radius=max(1, r2 - bw), fill=255)
    bmask = ImageChops.subtract(mask, inner)
    grad = _diag_grad_rgba(W2, H2, (255, 255, 255, 125), (255, 255, 255, 36))
    grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
    body = Image.alpha_composite(body, grad)
    return body.resize((w, h), _LANCZOS)


def _make_thumb_from_file(path, w, h, s):
    im = Image.open(path).convert("RGB")
    big = (w * 2, h * 2)
    im = ImageOps.fit(im, big, method=_LANCZOS)
    mask = Image.new("L", big, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big[0] - 1, big[1] - 1),
                                           radius=int(32 * s), fill=255)
    out = Image.new("RGBA", big, (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    # 亮边
    bd = Image.new("RGBA", big, (0, 0, 0, 0))
    ImageDraw.Draw(bd).rounded_rectangle((1, 1, big[0] - 2, big[1] - 2), radius=int(32 * s),
                                         outline=(255, 255, 255, 95), width=max(2, int(1.2 * 2 * s)))
    out = Image.alpha_composite(out, bd)
    return out.resize((w, h), _LANCZOS)


class Assets:
    """按需生成并缓存所有 Photo（QPixmap 包装）。必须在 QApplication 创建之后实例化。"""

    def __init__(self, s=1.0, fam="PingFang SC", mono="SF Mono"):
        self.s = s
        self.fam = fam
        self.mono = mono
        self.cache = {}
        self.backdrop = None

    def set_backdrop(self, scene_rgb=None):
        """v1.3 起玻璃背景由系统原生材质提供，此接口保留为空操作（兼容旧脚本）。"""
        self.backdrop = None

    def panel(self, rect, radius, **kw):
        key = ("panel", rect.w, rect.h, radius, REDUCE_TRANSPARENCY, tuple(sorted(kw.items())))
        if key not in self.cache:
            img, pad = _panel_overlay(rect, radius, self.s, **kw)
            self.cache[key] = (_photo(img), pad)
        return self.cache[key]

    def field_overlay(self, rect):
        key = ("fieldov", rect.w, rect.h, REDUCE_TRANSPARENCY)
        if key not in self.cache:
            self.cache[key] = _photo(_field_overlay(rect, self.s))
        return self.cache[key]

    def opaque_backdrop(self, W, H):
        key = ("opaque", W, H)
        if key not in self.cache:
            self.cache[key] = _photo(_opaque_backdrop(W, H, self.s))
        return self.cache[key]

    def popup_panel(self, w, h):
        key = ("popup", w, h)
        if key not in self.cache:
            self.cache[key] = _photo(_make_popup_photo(w, h, self.s))
        return self.cache[key]

    def font(self, size, weight="normal", mono=False):
        fam = self.mono if mono else self.fam
        if weight and weight != "normal":
            return (fam, size, weight)
        return (fam, size)

    def px(self, v):
        return int(round(v * self.s))

    def button_pad(self, kind):
        return _button_pad(kind, self.s)

    def button(self, kind, state, w, h, r, rect=None, scale=1.0):
        scale = round(float(scale or 1.0), 3)
        key = ("btn", kind, state, w, h, r, scale)
        if key not in self.cache:
            self.cache[key] = _photo(_make_button_photo(w, h, r, kind, state, self.s, scale=scale))
        return self.cache[key]

    def button_text_color(self, kind, state):
        return _text_color(kind, state)

    def glare(self, w, h, r, ix, iy, strength=0.82):
        ix = round(clamp(ix, 0.08, 0.92) * 6) / 6.0
        iy = round(clamp(iy, 0.2, 0.8) * 2) / 2.0
        strength = round(float(strength), 2)
        key = ("glare", w, h, r, ix, iy, strength)
        if key not in self.cache:
            self.cache[key] = _photo(_make_glare_photo(w, h, r, ix, iy, self.s, strength))
        return self.cache[key]

    def track(self, w, h, r):
        key = ("track", w, h, r)
        if key not in self.cache:
            self.cache[key] = _photo(_make_track_photo(w, h, r, self.s))
        return self.cache[key]

    def segment(self, w, h, r, disabled=False):
        key = ("seg", w, h, r, disabled)
        if key not in self.cache:
            img = _make_button_photo(w, h, r, "accent", "disabled" if disabled else "normal", self.s)
            self.cache[key] = (_photo(img), self.button_pad("accent"))
        return self.cache[key]

    def row(self, w, h, state):
        key = ("row", w, h, state)
        if key not in self.cache:
            img, pad = _make_row_photo(w, h, state, self.s)
            self.cache[key] = (_photo(img), pad)
        return self.cache[key]

    def chip(self, w, h, color):
        key = ("chip", w, h, color)
        if key not in self.cache:
            self.cache[key] = _photo(_make_chip_photo(w, h, hex_rgb(color), self.s))
        return self.cache[key]

    def focus_ring(self, w, h, r, level):
        key = ("ring", w, h, r, level)
        if key not in self.cache:
            img, pad = _make_focus_ring(w, h, r, self.s, level)
            self.cache[key] = (_photo(img), pad)
        return self.cache[key]

    def glyph(self, size):
        key = ("glyph", size)
        if key not in self.cache:
            img, pad = _make_glyph(size, self.s)
            self.cache[key] = (_photo(img), pad)
        return self.cache[key]

    def thumb_placeholder(self, w, h):
        key = ("thumbph", w, h)
        if key not in self.cache:
            self.cache[key] = _photo(_make_thumb_placeholder(w, h, self.s))
        return self.cache[key]

    def thumb_from_file(self, path, w, h):
        img = _make_thumb_from_file(path, w, h, self.s)
        return _photo(img)

    def progress_track(self, w, h):
        key = ("ptrack", w, h)
        if key not in self.cache:
            img = _make_chip_photo(w, h, hex_rgb("#0b1120"), self.s)
            # 换成更暗的玻璃槽
            SS = 2
            W2, H2 = w * SS, h * SS
            r2 = H2 // 2
            base = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
            body = _vgrad_rgba(W2, H2, (10, 16, 30, 200), (18, 26, 46, 210))
            mask = _round_mask(W2, H2, r2)
            body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
            bw = max(2, int(1.2 * SS))
            inner = Image.new("L", (W2, H2), 0)
            ImageDraw.Draw(inner).rounded_rectangle((bw, bw, W2 - 1 - bw, H2 - 1 - bw),
                                                    radius=max(1, r2 - bw), fill=255)
            bmask = ImageChops.subtract(mask, inner)
            grad = _diag_grad_rgba(W2, H2, (255, 255, 255, 95), (255, 255, 255, 38))
            grad.putalpha(ImageChops.multiply(grad.getchannel("A"), bmask))
            base.alpha_composite(Image.alpha_composite(body, grad))
            self.cache[key] = _photo(base.resize((w, h), _LANCZOS))
        return self.cache[key]

    def progress_fill(self, w, h):
        w = max(1, int(w))
        SS = 2
        W2, H2 = max(2, w * SS), h * SS
        r2 = H2 // 2
        base = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
        body = _vgrad_rgba(W2, H2, (255, 128, 154, 250), (255, 78, 118, 245))
        # 右端更亮一点，形成液体的流动感
        hi = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
        ImageDraw.Draw(hi).ellipse((W2 * 0.55, -H2 * 0.6, W2 * 1.05, H2 * 0.5), fill=(255, 235, 240, 75))
        hi = hi.filter(ImageFilter.GaussianBlur(max(1, H2 * 0.5)))
        body = Image.alpha_composite(body, hi)
        mask = _round_mask(W2, H2, min(r2, W2 // 2))
        body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
        base.alpha_composite(body)
        return _photo(base.resize((w, h), _LANCZOS))

    def progress_glow(self, w, h):
        key = ("pglow", w, h)
        if key not in self.cache:
            SS = 2
            W2, H2 = w * SS, h * SS
            pad = int(H2 * 0.6)
            base = Image.new("RGBA", (W2 + 2 * pad, H2 + 2 * pad), (0, 0, 0, 0))
            gl = Image.new("RGBA", base.size, (0, 0, 0, 0))
            ImageDraw.Draw(gl).rounded_rectangle((pad, pad, pad + W2 - 1, pad + H2 - 1), radius=H2 // 2,
                                                 fill=(255, 96, 132, 130))
            gl = gl.filter(ImageFilter.GaussianBlur(max(2, 5 * SS)))
            base = Image.alpha_composite(base, gl)
            body = _vgrad_rgba(W2, H2, (255, 170, 190, 255), (255, 100, 136, 255))
            bm = _round_mask(W2, H2, H2 // 2)
            body.putalpha(ImageChops.multiply(body.getchannel("A"), bm))
            base.alpha_composite(body, dest=(pad, pad))
            out = base.resize((w + 2 * int(round(6 * self.s)), h + 2 * int(round(6 * self.s))), _LANCZOS)
            self.cache[key] = (_photo(out), int(round(6 * self.s)))
        return self.cache[key]


# ------------------------------------------------------------------ 原生 Canvas 标签
class CanvasLabel:
    """用 Canvas text 实现的标签，兼容旧 tk.Label 的 configure/cget 调用。"""

    def __init__(self, canvas, x, y, text="", fill=SUB, font=None, anchor="w",
                 justify="left", width=0, state="normal"):
        self.canvas = canvas
        self.font = font
        self._fill = fill
        self._text = "" if text is None else str(text)
        self.item = canvas.create_text(
            x, y, text=self._text, fill=fill, font=font, anchor=anchor,
            justify=justify, width=width or 0, state=state,
        )

    def configure(self, **kw):
        if "text" in kw:
            self._text = "" if kw["text"] is None else str(kw["text"])
            self.canvas.itemconfigure(self.item, text=self._text)
        if "fg" in kw or "fill" in kw:
            self._fill = kw.get("fg", kw.get("fill"))
            self.canvas.itemconfigure(self.item, fill=self._fill)
        if "font" in kw:
            self.font = kw["font"]
            self.canvas.itemconfigure(self.item, font=self.font)
        if "width" in kw:
            self.canvas.itemconfigure(self.item, width=kw["width"])
        if "cursor" in kw:
            try:
                self.canvas.itemconfigure(self.item, cursor=kw["cursor"] or "")
            except Exception:
                pass
        if "state" in kw:
            self.canvas.itemconfigure(self.item, state=kw["state"])
        if "justify" in kw:
            self.canvas.itemconfigure(self.item, justify=kw["justify"])

    def cget(self, key):
        if key == "text":
            return self._text
        if key in ("fg", "fill", "foreground"):
            return self._fill
        if key == "font":
            return self.font
        return ""

    def set_visible(self, visible: bool):
        self.canvas.itemconfigure(self.item, state="normal" if visible else "hidden")

    def set_cursor(self, cursor: str):
        try:
            self.canvas.itemconfigure(self.item, cursor=cursor or "")
        except Exception:
            pass

    def bbox(self):
        return self.canvas.bbox(self.item)


# ------------------------------------------------------------------ 按钮
class GlassButton:
    def __init__(self, canvas, assets: Assets, rect: Rect, text, command=None,
                 kind="glass", font=None, radius=None):
        self.cv = canvas
        self.a = assets
        self.rect = rect
        self.kind = kind
        self.font = font
        self.command = command
        self.r = rect.h // 2 if radius is None else radius
        self.text = str(text)
        self.enabled = True
        self.hover = False
        self.pressed = False
        self.pad = assets.button_pad(self.kind)
        self.visible = True
        self._scale = 1.0
        self._hx, self._hy = rect.cx, rect.cy
        self._glare_kind = None
        self._bounce_job = None
        self._b_x = 1.0
        self._b_v = 0.0
        self._b_target = 1.0
        self.img_item = canvas.create_image(rect.x - self.pad, rect.y - self.pad, anchor="nw")
        self.glare_item = canvas.create_image(rect.x, rect.y, anchor="nw", state="hidden")
        self.txt_item = canvas.create_text(rect.cx, rect.cy, text=self.text, font=font,
                                           fill="#ffffff", anchor="center")
        self._apply()

    def _state(self):
        if not self.enabled:
            return "disabled"
        if self.pressed:
            return "pressed"
        return "hover" if self.hover else "normal"

    def _glare_visible(self):
        return self.enabled and self.visible and (self.hover or self.pressed) and not REDUCE_MOTION

    def _update_glare(self):
        """指针跟随高光：hover 时柔和，按下时更亮（“从内部被点亮”）。"""
        if not self._glare_visible():
            if self._glare_kind is not None:
                self.cv.itemconfigure(self.glare_item, state="hidden")
                self._glare_kind = None
            return
        r = self.rect
        ix = clamp((self._hx - r.x) / max(1, r.w), 0.08, 0.92)
        iy = clamp((self._hy - r.y) / max(1, r.h), 0.2, 0.8)
        strength = 1.12 if self.pressed else 0.72
        kind = (ix, iy, strength)
        state = "normal" if self.visible else "hidden"
        if kind != self._glare_kind:
            photo = self.a.glare(r.w, r.h, self.r, ix, iy, strength)
            self.cv.itemconfigure(self.glare_item, image=photo)
            self.cv.coords(self.glare_item, r.x, r.y)
            self._glare_kind = kind
        self.cv.itemconfigure(self.glare_item, state=state)
        self.cv.tag_raise(self.glare_item, self.img_item)

    def _apply(self):
        st = self._state()
        photo = self.a.button(self.kind, st, self.rect.w, self.rect.h, self.r,
                              rect=self.rect, scale=getattr(self, "_scale", 1.0))
        self.pad = self.a.button_pad(self.kind)
        self.cv.itemconfigure(self.img_item, image=photo)
        self.cv.coords(self.img_item, self.rect.x - self.pad, self.rect.y - self.pad)
        self.cv.itemconfigure(self.txt_item, text=self.text, fill=self.a.button_text_color(self.kind, st), font=self.font)
        dy = 1 if st == "pressed" else 0
        self.cv.coords(self.txt_item, self.rect.cx, self.rect.cy + dy)
        state = "normal" if self.visible else "hidden"
        self.cv.itemconfigure(self.img_item, state=state)
        self.cv.itemconfigure(self.txt_item, state=state)
        self._update_glare()

    def configure(self, **kw):
        changed = False
        if "text" in kw:
            self.text = str(kw["text"])
            changed = True
        if "kind" in kw and kw["kind"] != self.kind:
            self.kind = kw["kind"]
            self.pad = self.a.button_pad(self.kind)
            changed = True
        if "state" in kw:
            self.set_enabled(kw["state"] != "disabled")
        if "command" in kw:
            self.command = kw["command"]
        if changed:
            self._apply()

    def cget(self, key):
        if key == "text":
            return self.text
        if key == "state":
            return "normal" if self.enabled else "disabled"
        if key == "kind":
            return self.kind
        return ""

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self.enabled:
            return
        self.enabled = enabled
        if not enabled:
            self.hover = False
            self.pressed = False
            self._cancel_bounce()
            if self._scale != 1.0:
                self._scale = 1.0
        self._apply()

    def set_visible(self, visible):
        self.visible = bool(visible)
        state = "normal" if self.visible else "hidden"
        self.cv.itemconfigure(self.img_item, state=state)
        self.cv.itemconfigure(self.txt_item, state=state)
        self._update_glare()

    def contains(self, x, y):
        return self.visible and self.rect.contains(x, y)

    def set_hover(self, on, x=None, y=None):
        if not self.enabled or not self.visible:
            return
        if x is not None and y is not None:
            if (x, y) != (self._hx, self._hy):
                self._hx, self._hy = x, y
                if self.hover or self.pressed:
                    self._update_glare()
        if on != self.hover:
            self.hover = on
            self._apply()

    def press(self, x, y):
        if not self.enabled or not self.visible:
            return
        self._hx, self._hy = x, y
        self.pressed = True
        self._apply()
        # 液态弹性：按下时轻微“鼓起”并回弹（约 +4%，带一点过冲）
        self._bounce_to(1.04, response=0.20, damping=0.52)

    def release(self, x, y):
        if not self.enabled or not self.visible:
            return False
        was = self.pressed
        self.pressed = False
        inside = self.contains(x, y)
        self.hover = inside
        self._hx, self._hy = x, y
        self._apply()
        if was and inside:
            if self.command:
                self.command()
            if self.enabled and self.visible:
                self._bounce_to(1.0, response=0.34, damping=0.42)
            return True
        if was:
            self._bounce_to(1.0, response=0.34, damping=0.42)
        return False

    # ---- 弹性缩放动画（弹簧积分，量化到 0.01 以复用预渲染帧）
    def _cancel_bounce(self):
        if self._bounce_job:
            try:
                self.cv.after_cancel(self._bounce_job)
            except Exception:
                pass
            self._bounce_job = None

    def cancel_animation(self):
        self._cancel_bounce()
        if self._scale != 1.0:
            self._scale = 1.0
            if self.visible:
                self._apply()

    def _bounce_to(self, target, response=0.26, damping=0.5):
        self._cancel_bounce()
        if REDUCE_MOTION or not self.visible or not self.enabled:
            # 降低动态效果：不做任何弹性缩放，保持静止尺寸
            if self._scale != 1.0:
                self._scale = 1.0
                self._apply()
            return
        w0 = 2.0 * math.pi / max(0.05, response)
        k = w0 * w0
        c = 2.0 * damping * w0
        self._b_x = float(self._scale)
        self._b_v = 0.0
        self._b_target = float(target)
        last = [time.perf_counter()]

        def step():
            now = time.perf_counter()
            dt = min(0.028, max(0.002, now - last[0]))
            last[0] = now
            x, v, tgt = self._b_x, self._b_v, self._b_target
            h = dt / 3.0
            for _ in range(3):
                a = -k * (x - tgt) - c * v
                v += a * h
                x += v * h
            self._b_x, self._b_v = x, v
            q = round(max(0.97, min(1.07, x)) * 100) / 100.0
            if abs(q - self._scale) > 1e-6:
                self._scale = q
                self._apply()
            if abs(x - tgt) < 0.0012 and abs(v) < 0.05:
                self._scale = round(tgt, 2) if tgt != 1.0 else 1.0
                self._apply()
                self._bounce_job = None
                return
            self._bounce_job = self.cv.after(16, step)

        self._bounce_job = self.cv.after(1, step)


# ------------------------------------------------------------------ 输出格式分段控件
class SegmentControl:
    def __init__(self, canvas, assets: Assets, track: Rect, options, current_key, on_change,
                 font_normal, font_bold, s=1.0):
        """options: [(key, label), ...]"""
        self.cv = canvas
        self.a = assets
        self.track = track
        self.keys = [k for k, _ in options]
        self.labels = [lb for _, lb in options]
        self.font_normal = font_normal
        self.font_bold = font_bold
        self.on_change = on_change
        self.enabled = True
        self._hover_idx = None
        self._pressed_idx = None
        self._hover_pos = (track.cx, track.cy)
        self._glare_kind = None
        self._job = None
        self._last_colors = [None] * len(options)
        self._last_bold = [None] * len(options)

        pad_x = assets.px(4)
        gap = assets.px(4)
        n = len(options)
        cw = (track.w - 2 * pad_x - (n - 1) * gap) // n
        ch = track.h - 2 * pad_x
        self.chips = [Rect(track.x + pad_x + i * (cw + gap), track.y + pad_x, cw, ch) for i in range(n)]
        self.cw, self.ch = cw, ch
        self.r = ch // 2
        self.ind_pad = assets.button_pad("accent")
        self.ghost_pad = assets.px(6)

        self.track_img = assets.track(track.w, track.h, track.h // 2)
        self.track_item = canvas.create_image(track.x, track.y, anchor="nw", image=self.track_img)
        seg_img, _ = assets.segment(cw, ch, self.r, False)
        self.ind_img = seg_img
        self.ind_item = canvas.create_image(0, 0, anchor="nw", image=seg_img)
        # hover 时的幽灵高光（另一枚未选中的胶囊的轮廓）
        self.ghost_img = assets.button("glass", "hover", cw, ch, self.r)
        self.ghost_item = canvas.create_image(0, 0, anchor="nw", image=self.ghost_img, state="hidden")
        # 指针跟随的镜面高光
        self.glare_item = canvas.create_image(track.x, track.y, anchor="nw", state="hidden")
        self.text_items = []
        for i, rect in enumerate(self.chips):
            self.text_items.append(canvas.create_text(rect.cx, rect.cy, text=self.labels[i],
                                                      font=font_normal, fill="#b0bccf", anchor="center"))
        self.current = max(0, self.keys.index(current_key)) if current_key in self.keys else 0
        self.pos = float(self.chips[self.current].x)
        self._place_indicator()
        self._apply_texts()

    # ---- 绘制
    def _place_indicator(self):
        self.cv.coords(self.ind_item, self.pos - self.ind_pad, self.chips[0].y - self.ind_pad)
        self.cv.tag_raise(self.ind_item, self.track_item)
        self.cv.tag_raise(self.ghost_item, self.ind_item)
        if self.cv.itemcget(self.glare_item, "state") != "hidden":
            self.cv.tag_raise(self.glare_item, self.ghost_item)

    def _ind_center(self):
        return self.pos + self.cw / 2

    def _apply_texts(self, anim_progress=None):
        if not self.enabled:
            for i, item in enumerate(self.text_items):
                if self._last_colors[i] != _DISABLED:
                    self.cv.itemconfigure(item, fill="#6e7a92")
                    self._last_colors[i] = _DISABLED
                if self._last_bold[i] is not False:
                    self.cv.itemconfigure(item, font=self.font_normal)
                    self._last_bold[i] = False
            return
        icx = self._ind_center()
        for i, rect in enumerate(self.chips):
            dist = abs(rect.cx - icx)
            k = clamp(1.0 - dist / (self.cw * 0.86))
            color = mix_rgb(_UNSEL, _SEL, k)
            bold = k > 0.5
            if self._last_colors[i] != color:
                self.cv.itemconfigure(self.text_items[i], fill="#%02x%02x%02x" % color)
                self._last_colors[i] = color
            if self._last_bold[i] != bold:
                self.cv.itemconfigure(self.text_items[i], font=self.font_bold if bold else self.font_normal)
                self._last_bold[i] = bold

    def _show_ghost(self):
        if not self.enabled or self._hover_idx is None or self._hover_idx == self.current:
            self.cv.itemconfigure(self.ghost_item, state="hidden")
            return
        rect = self.chips[self._hover_idx]
        self.cv.coords(self.ghost_item, rect.x - self.ghost_pad, rect.y - self.ghost_pad)
        self.cv.itemconfigure(self.ghost_item, state="normal")
        self.cv.tag_raise(self.ghost_item, self.ind_item)

    def _show_glare(self):
        """指针悬停在未选中的选项上时，胶囊上出现跟随指针的镜面高光。"""
        hide = (not self.enabled or REDUCE_MOTION or self._hover_idx is None
                or self._hover_idx == self.current or self._hover_idx == self._pressed_idx)
        if hide:
            if self._glare_kind is not None:
                self.cv.itemconfigure(self.glare_item, state="hidden")
                self._glare_kind = None
            return
        rect = self.chips[self._hover_idx]
        x, y = self._hover_pos
        ix = (x - rect.x) / max(1, rect.w)
        iy = (y - rect.y) / max(1, rect.h)
        key = (self._hover_idx, round(clamp(ix, 0.1, 0.9), 2), round(clamp(iy, 0.25, 0.75), 2))
        if key != self._glare_kind:
            self._glare_kind = key
            photo = self.a.glare(rect.w, rect.h, self.r, ix, iy, 0.64)
            self.cv.itemconfigure(self.glare_item, image=photo)
        self.cv.coords(self.glare_item, rect.x, rect.y)
        self.cv.itemconfigure(self.glare_item, state="normal")
        self.cv.tag_raise(self.glare_item, self.ghost_item)

    def _refresh_indicator_image(self):
        img, pad = self.a.segment(self.cw, self.ch, self.r, disabled=not self.enabled)
        self.ind_pad = pad
        self.cv.itemconfigure(self.ind_item, image=img)
        self._place_indicator()

    # ---- 动画：阻尼弹簧（轻微过冲回弹），像液滴滑过去后停稳
    def _animate_to_index(self, idx, animate=True):
        target_x = float(self.chips[idx].x)
        self.current = idx
        self._show_ghost()
        self._show_glare()
        if self._job:
            try:
                self.cv.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        start_x = self.pos
        dist = target_x - start_x
        if not animate or abs(dist) < 1 or REDUCE_MOTION:
            self.pos = target_x
            self._place_indicator()
            self._apply_texts()
            return
        # 距离越远，弹簧稍微放慢一点
        w0 = 2.0 * math.pi / (0.24 if abs(dist) <= self.cw * 1.2 else 0.30)
        k = w0 * w0
        c = 2.0 * 0.74 * w0
        x, v = float(start_x), 0.0
        last = [time.perf_counter()]

        def step():
            now = time.perf_counter()
            dt = min(0.030, max(0.002, now - last[0]))
            last[0] = now
            h = dt / 3.0
            nonlocal x, v
            for _ in range(3):
                a = -k * (x - target_x) - c * v
                v += a * h
                x += v * h
            self.pos = x
            self._place_indicator()
            self._apply_texts()
            if abs(x - target_x) < 0.12 and abs(v) < 1.2:
                self.pos = target_x
                self._place_indicator()
                self._apply_texts()
                self._job = None
                return
            self._job = self.cv.after(15, step)

        self._job = self.cv.after(1, step)

    def cancel_animation(self):
        if self._job:
            try:
                self.cv.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def set_current_key(self, key, animate=True):
        if key not in self.keys:
            return
        idx = self.keys.index(key)
        if idx == self.current and self._job is None:
            return
        self._animate_to_index(idx, animate=animate)

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self.enabled:
            return
        self.enabled = enabled
        if not enabled:
            self._hover_idx = None
            self._pressed_idx = None
            self._show_ghost()
            self._show_glare()
        self._refresh_indicator_image()
        self._last_colors = [None] * len(self.labels)
        self._last_bold = [None] * len(self.labels)
        self._apply_texts()

    def _index_at(self, x, y):
        for i, r in enumerate(self.chips):
            if r.contains(x, y):
                return i
        return None

    def contains(self, x, y):
        return self.track.contains(x, y) or any(c.contains(x, y) for c in self.chips)

    def set_hover(self, on, x=None, y=None):
        if x is not None and y is not None:
            self._hover_pos = (x, y)
        idx = self._index_at(x, y) if (on and x is not None) else None
        if idx == self._hover_idx:
            self._show_glare()
            return
        self._hover_idx = idx
        self._show_ghost()
        self._show_glare()

    def press(self, x, y):
        if not self.enabled:
            return
        self._pressed_idx = self._index_at(x, y)
        self._show_glare()

    def release(self, x, y):
        if not self.enabled:
            return False
        idx = self._index_at(x, y)
        was = self._pressed_idx
        self._pressed_idx = None
        self._show_glare()
        if was is None or was != idx:
            return False
        if idx != self.current:
            self._animate_to_index(idx)
            if self.on_change:
                self.on_change(self.keys[idx])
            return True
        return False


# ------------------------------------------------------------------ 进度条
class ProgressView:
    def __init__(self, canvas, assets: Assets, rect: Rect):
        self.cv = canvas
        self.a = assets
        self.rect = rect
        self.track_photo = assets.progress_track(rect.w, rect.h)
        self.track_item = canvas.create_image(rect.x, rect.y, anchor="nw", image=self.track_photo)
        self.glow_photo, self.glow_pad = assets.progress_glow(max(assets.px(46), rect.h * 6), rect.h)
        self.ind_item = canvas.create_image(rect.x, rect.y, anchor="nw", image=self.glow_photo, state="hidden")
        self.fill_item = canvas.create_image(rect.x, rect.y, anchor="nw", state="hidden")
        self.fill_photo = None
        self._photo_cache = {}
        self.value = 0.0
        self.target = 0.0
        self.indeterminate = False
        self._job = None
        self._phase = 0.0
        self._fill_w = 0

    def _cancel(self):
        if self._job:
            try:
                self.cv.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def set(self, value=None, indeterminate=False):
        self._cancel()
        self.indeterminate = bool(indeterminate)
        if self.indeterminate:
            self.target = 0.0
            self.cv.itemconfigure(self.fill_item, state="hidden")
            self.cv.itemconfigure(self.ind_item, state="normal")
            self._phase = 0.0
            if REDUCE_MOTION:
                r = self.rect
                gw = self.glow_photo.width() - 2 * self.glow_pad
                self.cv.coords(self.ind_item, r.x + (r.w - gw) / 2 - self.glow_pad, r.y - self.glow_pad)
                return
            self._tick()
            return
        self.cv.itemconfigure(self.ind_item, state="hidden")
        target = 0.0 if value is None else clamp(float(value))
        self.target = target
        if target <= 0.0:
            self.value = 0.0
            self._draw_fill(0.0)
            return
        if target >= 1.0 and self.value >= 0.97:
            self.value = 1.0
            self._draw_fill(1.0)
            return
        if REDUCE_MOTION:
            self.value = target
            self._draw_fill(target)
            return
        # 平滑过渡
        start = self.value
        t0 = time.perf_counter()
        dur = 0.16

        def step():
            t = clamp((time.perf_counter() - t0) / dur)
            e = 1 - (1 - t) ** 2
            self.value = start + (self.target - start) * e
            self._draw_fill(self.value)
            if t < 1.0:
                self._job = self.cv.after(22, step)
            else:
                self.value = self.target
                self._draw_fill(self.value)
                self._job = None

        step()

    def _draw_fill(self, v):
        r = self.rect
        w = int(round(r.w * clamp(v)))
        if w <= 0:
            self.cv.itemconfigure(self.fill_item, state="hidden")
            self._fill_w = 0
            return
        self._fill_w = w
        key = w
        photo = self._photo_cache.get(key)
        if photo is None:
            photo = self.a.progress_fill(w, r.h)
            self._photo_cache[key] = photo
            if len(self._photo_cache) > 48:
                # 丢掉最旧的一半，避免缓存无限增长
                for k in list(self._photo_cache.keys())[:24]:
                    self._photo_cache.pop(k, None)
        self.cv.itemconfigure(self.fill_item, image=photo, state="normal")
        self.cv.coords(self.fill_item, r.x, r.y)

    def _tick(self):
        if not self.indeterminate or REDUCE_MOTION:
            return
        r = self.rect
        gw = self.glow_photo.width() - 2 * self.glow_pad
        span = max(1, r.w - gw)
        self._phase = (self._phase + 0.045) % 1.0
        # 0→1→0 的缓动往返，像液滴一样来回流动
        u = 0.5 - 0.5 * math.cos(self._phase * 2 * math.pi)
        x = r.x + span * u - self.glow_pad
        self.cv.coords(self.ind_item, x, r.y - self.glow_pad)
        self._job = self.cv.after(24, self._tick)


# ------------------------------------------------------------------ 缩略图
class ThumbView:
    def __init__(self, canvas, assets: Assets, rect: Rect):
        self.cv = canvas
        self.a = assets
        self.rect = rect
        self.W = rect.w
        self.H = rect.h
        self.placeholder_photo = assets.thumb_placeholder(rect.w, rect.h)
        self._photo = self.placeholder_photo
        self.item = canvas.create_image(rect.x, rect.y, anchor="nw", image=self._photo)

    def placeholder(self):
        self._photo = self.placeholder_photo
        self.cv.itemconfigure(self.item, image=self._photo)

    def show(self, path):
        try:
            photo = self.a.thumb_from_file(path, self.rect.w, self.rect.h)
            self._photo = photo
            self.cv.itemconfigure(self.item, image=photo)
        except Exception:
            self.placeholder()


# ------------------------------------------------------------------ 清晰度列表
_CODEC_META = {
    "vp9": ("VP9", "#7fa2ff"),
    "vp09": ("VP9", "#7fa2ff"),
    "av01": ("AV1", "#c49bff"),
    "avc1": ("H.264", "#ffb86b"),
    "hev1": ("HEVC", "#7de3d0"),
    "hvc1": ("HEVC", "#7de3d0"),
}


class FormatList:
    """在共享 Canvas 上绘制的玻璃列表；兼容旧接口 set_items / select / _activate。"""

    def __init__(self, canvas, assets: Assets, view: Rect, row_w: int, row_h: int, gap: int,
                 on_pick=None, on_activate=None, s=1.0):
        self.canvas = canvas
        self.a = assets
        self.view = view
        self.row_w = row_w
        self.row_h = row_h
        self.gap = gap
        self.on_pick = on_pick
        self.on_activate = on_activate
        self.s = s
        self.items: list[dict] = []
        self.selected = -1
        self.top = 0
        self.hover_idx = -1
        self.enabled = True
        self._items = []
        self._empty_items = []
        self._row_pad = assets.px(10)
        self._reveal_job = None
        self._row_groups = {}
        self._visible_n = max(1, (view.h + gap) // (row_h + gap))
        self._last_click = (0.0, -1)
        self._chip_cache = {}
        self.font_res = assets.font(15, "bold")
        self.font_fps = assets.font(11)
        self.font_chip = assets.font(10)
        self.font_size = assets.font(11)
        self.font_empty = assets.font(12)
        self.font_empty_sub = assets.font(10)
        self._draw_empty()

    # ---- 几何
    def _step(self):
        return self.row_h + self.gap

    def _max_top(self):
        return max(0, len(self.items) - self._visible_n)

    def _row_rect(self, i):
        y = self.view.y + (i - self.top) * self._step()
        return Rect(self.view.x + self.a.px(4), y, self.row_w, self.row_h)

    # ---- 绘制
    def _clear(self, bucket):
        for it in bucket:
            self.canvas.delete(it)
        bucket.clear()

    def _draw_empty(self):
        self._clear(self._empty_items)
        v = self.view
        t1 = self.canvas.create_text(v.cx, v.cy - self.a.px(12), text="解析视频后，这里会列出全部可用的清晰度与帧率",
                                     fill="#aab6cc", font=self.font_empty, anchor="center")
        t2 = self.canvas.create_text(v.cx, v.cy + self.a.px(14), text="粘贴链接即可开始 · 支持 YouTube 与哔哩哔哩",
                                     fill="#77849d", font=self.font_empty_sub, anchor="center")
        self._empty_items += [t1, t2]

    def _redraw(self):
        self._stop_reveal()
        self._clear(self._items)
        self._clear(self._empty_items)
        self._row_groups = {}
        if not self.items:
            self._draw_empty()
            self._draw_scrollbar()
            return
        n = len(self.items)
        self.top = max(0, min(self.top, self._max_top()))
        for i in range(self.top, min(n, self.top + self._visible_n)):
            items = self._draw_row(i)
            self._row_groups[i] = items
            self._items += items
        self._draw_scrollbar()

    def _stop_reveal(self):
        if self._reveal_job:
            try:
                self.canvas.after_cancel(self._reveal_job)
            except Exception:
                pass
            self._reveal_job = None

    def _start_reveal(self):
        """解析完成/切换分P后，清晰度行像玻璃一样错峰上浮显现。"""
        self._stop_reveal()
        if REDUCE_MOTION or not self.items or not self._row_groups:
            return
        order = sorted(self._row_groups.keys())
        dy0 = 10 * self.s
        offsets = {}
        for idx in order:
            for it in self._row_groups[idx]:
                self.canvas.move_item(it, 0, dy0)
            offsets[idx] = dy0
        stagger, dur = 0.045, 0.24
        t0 = time.perf_counter()

        def step():
            t = time.perf_counter() - t0
            done = True
            for k, idx in enumerate(order):
                tl = clamp((t - k * stagger) / dur)
                e = 1.0 - (1.0 - tl) ** 3
                target = (1.0 - e) * dy0
                delta = target - offsets[idx]
                if abs(delta) > 0.01:
                    for it in self._row_groups.get(idx, ()):
                        self.canvas.move_item(it, 0, delta)
                    offsets[idx] = target
                if tl < 1.0:
                    done = False
            if done or t > dur + stagger * len(order) + 0.25:
                for idx in order:
                    rest = offsets[idx]
                    if abs(rest) > 0.01:
                        for it in self._row_groups.get(idx, ()):
                            self.canvas.move_item(it, 0, -rest)
                self._reveal_job = None
                return
            self._reveal_job = self.canvas.after(16, step)

        self._reveal_job = self.canvas.after(16, step)

    def _draw_scrollbar(self):
        v = self.view
        n = len(self.items)
        if n <= self._visible_n:
            return
        x = v.right - self.a.px(2)
        track_h = v.h
        track_top = v.y + self.a.px(4)
        track_h -= self.a.px(8)
        thumb_h = max(self.a.px(34), int(track_h * self._visible_n / n))
        max_top = self._max_top()
        frac = self.top / max_top if max_top else 0
        ty = track_top + int((track_h - thumb_h) * frac)
        # 细玻璃槽 + 亮滑块
        t = self.canvas.create_line(x, track_top, x, track_top + track_h, width=self.a.px(3),
                                    fill="#ffffff", stipple="gray25", capstyle="round")
        th = self.canvas.create_line(x, ty, x, ty + thumb_h, width=self.a.px(4),
                                     fill="#ffc0ce", capstyle="round")
        self._items += [t, th]

    def _chip(self, label, color, w):
        key = (label, color, w)
        if key not in self._chip_cache:
            self._chip_cache[key] = self.a.chip(w, self.a.px(22), color)
        return self._chip_cache[key]

    def _draw_row(self, i):
        c = self.items[i]
        r = self._row_rect(i)
        state = "selected" if i == self.selected else ("hover" if i == self.hover_idx else "normal")
        photo, pad = self.a.row(self.row_w, self.row_h, state)
        bg = self.canvas.create_image(r.x - pad, r.y - pad, anchor="nw", image=photo)
        items = [bg]
        if state == "selected":
            bar = self.canvas.create_line(r.x + self.a.px(8), r.y + self.a.px(11),
                                          r.x + self.a.px(8), r.y + r.h - self.a.px(11),
                                          width=self.a.px(3), fill="#ff8ea6", capstyle="round")
            items.append(bar)
        cy = r.cy
        fg_main = "#ffffff" if state == "selected" else "#eef3fc"
        fg_sub = "#dbe4f6" if state == "selected" else "#aebbd2"
        items.append(self.canvas.create_text(r.x + self.a.px(24), cy, text=f"{c['height']}p",
                                             fill=fg_main, font=self.font_res, anchor="w"))
        items.append(self.canvas.create_text(r.x + self.a.px(106), cy, text=f"{c['fps']} fps",
                                             fill=fg_sub, font=self.font_fps, anchor="w"))
        label, color = _CODEC_META.get(c.get("codec", ""), ((c.get("codec") or "?").upper()[:6], "#c8d2e6"))
        chip_w = self.a.px(62) if len(label) <= 5 else self.a.px(70)
        chip_x = r.x + self.a.px(176)
        chip_photo = self._chip(label, color, chip_w)
        items.append(self.canvas.create_image(chip_x, cy - self.a.px(11), anchor="nw", image=chip_photo))
        items.append(self.canvas.create_text(chip_x + chip_w / 2, cy, text=label, fill=mix_hex(color, "#ffffff", 0.35),
                                             font=self.font_chip, anchor="center"))
        if c.get("hdr"):
            hdr_w = self.a.px(46)
            hdr_x = chip_x + chip_w + self.a.px(8)
            hdr_photo = self._chip("HDR", "#ffb15c", hdr_w)
            items.append(self.canvas.create_image(hdr_x, cy - self.a.px(11), anchor="nw", image=hdr_photo))
            items.append(self.canvas.create_text(hdr_x + hdr_w / 2, cy, text="HDR", fill="#ffd49b",
                                                 font=self.font_chip, anchor="center"))
        items.append(self.canvas.create_text(r.right - self.a.px(18), cy, text=_human_size(c.get("size")),
                                             fill=fg_sub, font=self.font_size, anchor="e"))
        return items

    # ---- 交互
    def set_items(self, combos):
        self.items = list(combos or [])
        self.selected = -1
        self.hover_idx = -1
        self.top = 0
        self._redraw()
        if self.items:
            self.select(0)
            self._start_reveal()

    def _index_at(self, x, y):
        if not self.items:
            return -1
        v = self.view
        if not (v.x <= x <= v.right and v.y <= y <= v.bottom):
            return -1
        visible_row_h = self._visible_n * self._step() - self.gap
        if y > v.y + visible_row_h:
            return -1
        rel = y - v.y
        idx_in_view = int(rel // self._step())
        in_row = (rel % self._step()) <= self.row_h
        if not in_row:
            return -1
        i = self.top + idx_in_view
        return i if 0 <= i < len(self.items) else -1

    def contains(self, x, y):
        return self.view.contains(x, y)

    def set_hover(self, on, x=None, y=None):
        idx = self._index_at(x, y) if (on and x is not None) else -1
        if idx != self.hover_idx:
            self.hover_idx = idx
            self._redraw()

    def press(self, x, y):
        return

    def release(self, x, y):
        idx = self._index_at(x, y)
        if idx < 0:
            return False
        now = time.perf_counter()
        last_t, last_i = self._last_click
        self._last_click = (now, idx)
        if idx == last_i and now - last_t < 0.42:
            self._activate(idx)
            return True
        self.select(idx)
        return True

    def select(self, i):
        if i < 0 or i >= len(self.items):
            return
        if i == self.selected:
            if self.on_pick:
                self.on_pick(self.items[i])
            return
        self.selected = i
        self._redraw()
        if self.on_pick:
            self.on_pick(self.items[i])

    def _activate(self, i):
        self.select(i)
        if self.on_activate:
            self.on_activate(self.items[i])

    def wheel(self, delta, x=None, y=None):
        if not self.items or len(self.items) <= self._visible_n:
            return False
        # delta > 0 向上
        step = -1 if delta > 0 else 1
        new_top = max(0, min(self._max_top(), self.top + step))
        if new_top != self.top:
            self.top = new_top
            self.hover_idx = -1
            self._redraw()
        return True

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)


def _human_size(n):
    if not n:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# ------------------------------------------------------------------ 分P选择器（玻璃下拉）
class GlassSelect:
    """画在 Canvas 上的胶囊下拉；兼容 ttk.Combobox 的常用方法。"""

    def __init__(self, canvas, assets: Assets, rect: Rect, on_select, font=None, root=None):
        self.cv = canvas
        self.a = assets
        self.rect = rect
        self.on_select = on_select
        self.font = font
        self.root = root
        self.values: list[str] = []
        self.index = -1
        self.visible = False
        self.enabled = True
        self.hover = False
        self.pressed = False
        self._bindings = {}
        self._popup = None
        self._popup_job = None
        self._hx, self._hy = rect.cx, rect.cy
        self._glare_kind = None
        self.pad = assets.px(8)
        self.img_item = canvas.create_image(rect.x - self.pad, rect.y - self.pad, anchor="nw", state="hidden")
        self.glare_item = canvas.create_image(rect.x, rect.y, anchor="nw", state="hidden")
        self.txt_item = canvas.create_text(rect.x + assets.px(16), rect.cy, text="", fill=TEXT_SOFT,
                                           font=font, anchor="w", state="hidden")
        self.chev_item = canvas.create_line(0, 0, 0, 0, 0, 0, fill="#c9d3e8", width=max(1, assets.px(1.6)),
                                            state="hidden", capstyle="round", joinstyle="round")
        self._apply()

    # ---- 外观
    def _kind_state(self):
        if not self.enabled:
            return "glass", "disabled"
        if self.visible and self._popup is not None:
            return "accent", "normal"
        if self.pressed:
            return "glass", "pressed"
        return "glass", "hover" if self.hover else "normal"

    def _apply(self):
        kind, state = self._kind_state()
        photo = self.a.button(kind, state, self.rect.w, self.rect.h, self.rect.h // 2, rect=self.rect)
        self.cv.itemconfigure(self.img_item, image=photo)
        self.cv.coords(self.img_item, self.rect.x - self.pad, self.rect.y - self.pad)
        text_color = "#ffffff" if kind == "accent" else ("#7c88a1" if not self.enabled else TEXT_SOFT)
        label = self.values[self.index] if 0 <= self.index < len(self.values) else "选择分P"
        label = _truncate(label, 16)
        self.cv.itemconfigure(self.txt_item, text=f"分P · {label}", fill=text_color)
        cx = self.rect.right - self.a.px(18)
        cy = self.rect.cy
        d = self.a.px(4)
        self.cv.coords(self.chev_item, cx - d, cy - d // 2, cx, cy + d, cx + d, cy - d // 2)
        self.cv.itemconfigure(self.chev_item, fill=text_color)
        st = "normal" if self.visible else "hidden"
        for it in (self.img_item, self.txt_item, self.chev_item):
            self.cv.itemconfigure(it, state=st)
        self._show_glare()

    def _show_glare(self):
        """悬停时指针跟随的镜面高光（胶囊内）。"""
        show = (self.visible and self.enabled and self.hover and not self.pressed
                and self._popup is None and not REDUCE_MOTION)
        if not show:
            if self._glare_kind is not None:
                self.cv.itemconfigure(self.glare_item, state="hidden")
                self._glare_kind = None
            return
        r = self.rect
        ix = clamp((self._hx - r.x) / max(1, r.w), 0.08, 0.92)
        iy = clamp((self._hy - r.y) / max(1, r.h), 0.2, 0.8)
        key = (round(ix, 2), round(iy, 2))
        if key != self._glare_kind:
            self._glare_kind = key
            photo = self.a.glare(r.w, r.h, r.h // 2, ix, iy, 0.74)
            self.cv.itemconfigure(self.glare_item, image=photo)
        self.cv.coords(self.glare_item, r.x, r.y)
        self.cv.itemconfigure(self.glare_item, state="normal")

    # ---- Combobox 兼容接口
    def configure(self, **kw):
        if "values" in kw:
            self.values = list(kw["values"] or [])
            if self.index >= len(self.values):
                self.index = len(self.values) - 1 if self.values else -1
        if "state" in kw:
            self.enabled = kw["state"] != "disabled"
            self.hover = False
            self.pressed = False
        self._apply()

    def current(self, new=None):
        if new is not None:
            if 0 <= new < len(self.values):
                self.index = new
                self._apply()
            return None
        return self.index

    def set(self, val):
        if val in self.values:
            self.index = self.values.index(val)
        elif not self.values:
            self.index = -1
        self._apply()

    def get(self):
        return self.values[self.index] if 0 <= self.index < len(self.values) else ""

    def bind(self, event, fn):
        self._bindings[event] = fn

    def pack(self, *a, **kw):
        self.visible = True
        self._apply()

    def pack_forget(self):
        self.visible = False
        self._close_popup()
        self._apply()

    def winfo_ismapped(self):
        return self.visible

    def set_visible(self, visible):
        if self.visible != visible:
            self.visible = visible
            if not visible:
                self._close_popup()
            self._apply()

    # ---- 交互
    def contains(self, x, y):
        return self.visible and self.rect.contains(x, y)

    def set_hover(self, on, x=None, y=None):
        if not self.enabled:
            return
        if x is not None and y is not None:
            self._hx, self._hy = x, y
        if on != self.hover:
            self.hover = on
            self._apply()
        else:
            self._show_glare()

    def press(self, x, y):
        if self.visible and self.enabled:
            self.pressed = True
            self._hx, self._hy = x, y
            self._apply()

    def release(self, x, y):
        was = self.pressed
        self.pressed = False
        self._apply()
        if was and self.contains(x, y):
            if self._popup is not None:
                self._close_popup()
            else:
                self._open_popup()
            return True
        return False

    def _cancel_popup_job(self):
        if self._popup_job:
            try:
                self.root.after_cancel(self._popup_job)
            except Exception:
                pass
            self._popup_job = None

    def _on_popup_hidden(self, top):
        """Qt.Popup 被系统关闭（Esc / 点击外部）时清理状态。"""
        if self._popup is not None and self._popup[0] is top:
            self._cancel_popup_job()
            self._popup = None
            try:
                top.deleteLater()
            except Exception:
                pass
            self._apply()

    def _open_popup(self):
        if not self.values or self.root is None or self._popup is not None:
            return
        root = self.root
        n = len(self.values)
        w = max(self.rect.w, self.a.px(300))
        ih = self.a.px(34)
        pad_y = self.a.px(8)
        h = pad_y * 2 + n * ih
        px = root.winfo_rootx() + self.rect.x + self.rect.w - w
        py = root.winfo_rooty() + self.rect.bottom + self.a.px(6)
        anim = not REDUCE_MOTION
        start_h = min(h, pad_y * 2 + ih) if anim else h
        top = _PopupCanvas(self, w, h)
        top.resize(w, start_h)
        top.move(px, py)
        top.create_image(0, 0, anchor="nw", image=self.a.popup_panel(w, h))
        rows = []
        for i, label in enumerate(self.values):
            y = pad_y + i * ih
            txt = top.create_text(self.a.px(16), y + ih / 2, text=_truncate(label, 30), fill=TEXT_SOFT,
                                  font=self.font, anchor="w")
            mark = top.create_oval(w - self.a.px(26), y + ih / 2 - self.a.px(4),
                                   w - self.a.px(26) + self.a.px(8), y + ih / 2 + self.a.px(4),
                                   fill="", outline="")
            if i == self.index:
                top.itemconfigure(txt, fill="#ffffff", font=(self.a.fam, 11, "bold"))
                top.itemconfigure(mark, fill="#ff7f9a", outline="")
            rows.append((y, txt, mark))

        def on_motion(e):
            idx = int((e.y - pad_y) // ih)
            for j, (yy, txt, mark) in enumerate(rows):
                if j == idx and j != self.index:
                    top.itemconfigure(txt, fill="#ffffff")
                elif j != self.index:
                    top.itemconfigure(txt, fill=TEXT_SOFT)

        def on_press(e):
            idx = int((e.y - pad_y) // ih)
            if 0 <= idx < len(self.values):
                self.index = idx
                self._close_popup()
                self._apply()
                if self.on_select:
                    self.on_select(idx)
                cb = self._bindings.get("<<ComboboxSelected>>")
                if cb:
                    cb(None)

        top.on_motion = on_motion
        top.on_press = on_press
        self._popup = (top, None)
        top.show()
        top.raise_()
        self._apply()
        if anim and h > start_h:
            t0 = time.perf_counter()
            dur = 0.18

            def _grow():
                if self._popup is None or self._popup[0] is not top:
                    return
                t = clamp((time.perf_counter() - t0) / dur)
                e = 1.0 - (1.0 - t) ** 3
                ch = int(round(start_h + (h - start_h) * e))
                try:
                    top.resize(w, ch)
                    top.move(px, py)
                except Exception:
                    return
                if t < 1.0:
                    self._popup_job = self.root.after(15, _grow)
                else:
                    self._popup_job = None

            self._popup_job = self.root.after(15, _grow)

    def _close_popup(self):
        self._cancel_popup_job()
        if self._popup is not None:
            top, _ = self._popup
            self._popup = None
            try:
                top.hide()
                top.deleteLater()
            except Exception:
                pass
            self._apply()


class _PopupCanvas(QtCanvas):
    """分P弹窗用的无边框顶层透明画布（Qt.Popup，点击外部 / Esc 会自动关闭）。"""

    def __init__(self, owner: GlassSelect, w: int, h: int):
        super().__init__(popup=True, width=w, height=h, scheduler=owner.cv._sched)
        self._owner = owner

    def hideEvent(self, e):
        super().hideEvent(e)
        self._owner._on_popup_hidden(self)


def _truncate(text, n):
    text = text or ""
    return text if len(text) <= n else text[: n - 1] + "…"
