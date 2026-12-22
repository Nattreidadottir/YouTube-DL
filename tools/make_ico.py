#!/usr/bin/env python3
"""从 icon.png 生成 Windows .ico（多尺寸 PNG 负载）。"""

import struct
import subprocess
import sys
import tempfile
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)


def main():
    root = Path(__file__).resolve().parent.parent
    src = root / "app" / "assets" / "icon.png"
    out = root / "app" / "assets" / "icon.ico"
    if not src.exists():
        print("missing", src)
        return 1
    blobs = []
    with tempfile.TemporaryDirectory() as tmp:
        for size in SIZES:
            png = Path(tmp) / f"{size}.png"
            subprocess.run(["sips", "-z", str(size), str(size), str(src), "--out", str(png)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            blobs.append((size, png.read_bytes()))

    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for size, blob in blobs:
        w = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(blob), offset)
        data += blob
        offset += len(blob)
    out.write_bytes(header + entries + data)
    print("ico written", out, out.stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
