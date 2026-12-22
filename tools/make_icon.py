#!/usr/bin/env python3
"""生成应用图标：深色圆角底 + 红色播放卡 + H.265 字样。"""

import math
import struct
import subprocess
import sys
import zlib
from pathlib import Path

S = 1024
SS = 2  # 超采样倍数


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def lerp(a, b, t):
    return a + (b - a) * t


def rounded_rect_sd(x, y, cx, cy, hw, hh, r):
    qx = abs(x - cx) - (hw - r)
    qy = abs(y - cy) - (hh - r)
    ax, ay = max(qx, 0.0), max(qy, 0.0)
    return math.hypot(ax, ay) + min(max(qx, qy), 0.0) - r


def coverage(sd):
    # 1px 抗锯齿
    return clamp(0.5 - sd, 0.0, 1.0)


def blend(dst, src, alpha):
    """dst/src: (r,g,b,a) 0..1"""
    sa = src[3] * alpha
    out_a = sa + dst[3] * (1 - sa)
    if out_a <= 0:
        return (0, 0, 0, 0)
    out = tuple(
        (src[i] * sa + dst[i] * dst[3] * (1 - sa)) / out_a for i in range(3)
    ) + (out_a,)
    return out


def render():
    width = height = S
    px = bytearray(width * height * 4)

    # 背景圆角方块
    bg_top = (0x1c, 0x23, 0x33)
    bg_bot = (0x09, 0x0b, 0x10)
    for y in range(height):
        t = y / (height - 1)
        base = tuple(int(lerp(bg_top[i], bg_bot[i], t)) for i in range(3))
        for x in range(width):
            sd = rounded_rect_sd(x + 0.5, y + 0.5, S / 2, S / 2, 462, 462, 220)
            a = coverage(sd)
            if a <= 0:
                continue
            i = (y * width + x) * 4
            px[i:i + 4] = bytes((*base, int(a * 255)))

    # 顶部内高光
    for y in range(120, 260):
        for x in range(140, 884):
            sd = rounded_rect_sd(x + 0.5, y + 0.5, S / 2, S / 2, 462, 462, 220)
            if abs(sd) < 1.2:
                i = (y * width + x) * 4
                a = 0.10 * (1 - abs(y - 160) / 140)
                if a > 0:
                    px[i] = min(255, int(px[i] + 255 * a))
                    px[i + 1] = min(255, int(px[i + 1] + 255 * a))
                    px[i + 2] = min(255, int(px[i + 2] + 255 * a))

    # 红色播放卡
    card_cx, card_cy = 512, 400
    card_hw, card_hh, card_r = 250, 180, 92
    c_top = (0xff, 0x51, 0x6b)
    c_bot = (0xc2, 0x00, 0x24)
    for y in range(180, 640):
        t = (y - 220) / 360
        t = clamp(t)
        col = tuple(int(lerp(c_top[i], c_bot[i], t)) for i in range(3))
        for x in range(220, 810):
            sd = rounded_rect_sd(x + 0.5, y + 0.5, card_cx, card_cy, card_hw, card_hh, card_r)
            a = coverage(sd)
            if a <= 0:
                continue
            i = (y * width + x) * 4
            dst = (px[i] / 255, px[i + 1] / 255, px[i + 2] / 255, px[i + 3] / 255)
            out = blend(dst, (*[c / 255 for c in col], 1.0), a)
            px[i:i + 4] = bytes(tuple(int(c * 255) for c in out))

    # 播放三角
    tri = [(448, 312), (448, 488), (614, 400)]
    for y in range(300, 500):
        for x in range(430, 630):
            # 重心坐标判断 + 1px 边缘羽化
            def edge(p1, p2):
                return (x + 0.5 - p1[0]) * (p2[1] - p1[1]) - (y + 0.5 - p1[1]) * (p2[0] - p1[0])

            e0 = edge(tri[0], tri[1])
            e1 = edge(tri[1], tri[2])
            e2 = edge(tri[2], tri[0])
            if e0 >= 0 and e1 >= 0 and e2 >= 0:
                i = (y * width + x) * 4
                # 轻微投影
                px[i:i + 4] = bytes((255, 255, 255, 255))

    # 轻微阴影：播放卡下方
    for y in range(560, 660):
        for x in range(300, 725):
            d = (y - 600) / 55
            a = max(0.0, 0.16 * (1 - d)) if 0 < d < 1 else 0
            if a:
                i = (y * width + x) * 4
                px[i + 3] = min(255, int(px[i + 3] + 255 * a * 0.35))

    # 输出 PNG
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(px[y * width * 4:(y + 1) * width * 4])

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    return png


def add_text(png_path: Path, ffmpeg: Path):
    out = png_path.with_name("icon_text.png")
    cmd = [
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(png_path),
        "-vf", "drawtext=fontfile=/System/Library/Fonts/SFNS.ttf:text='H.265':"
               "fontcolor=0xE7EDF7:fontsize=96:x=(w-text_w)/2:y=690",
        "-frames:v", "1", str(out),
    ]
    subprocess.run(cmd, check=True)
    return out


def main():
    root = Path(__file__).resolve().parent.parent
    assets = root / "app" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    base = assets / "icon_base.png"
    base.write_bytes(render())
    ffmpeg = root / "bin" / "ffmpeg"
    final = add_text(base, ffmpeg)
    icon = assets / "icon.png"
    icon.write_bytes(final.read_bytes())
    base.unlink(missing_ok=True)
    final.unlink(missing_ok=True)

    iconset = assets / "icon.iconset"
    iconset.mkdir(exist_ok=True)
    for size in (16, 32, 128, 256, 512):
        subprocess.run(["sips", "-z", str(size), str(size), str(icon),
                        "--out", str(iconset / f"icon_{size}x{size}.png")],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["sips", "-z", str(size * 2), str(size * 2), str(icon),
                        "--out", str(iconset / f"icon_{size}x{size}@2x.png")],
                       check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o",
                    str(assets / "icon.icns")], check=True)
    print("icon written", assets / "icon.icns")


if __name__ == "__main__":
    sys.exit(main())
