#!/usr/bin/env python3
"""Turns what `alphaclip-cocos.exe --alphaclip-shot <file.rgba>` wrote into a PNG (rows top first).

    python -I bindings/cocos/scripts/shot_to_png.py <file.rgba> [<out.png>]

Needs numpy; uses the PNG writer of core/tests/reference.py.
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "tests"))
from reference import write_png  # noqa: E402


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    src = argv[0]
    dst = argv[1] if len(argv) > 1 else os.path.splitext(src)[0] + ".png"
    info = json.load(open(src + ".json", encoding="utf-8"))
    img = np.fromfile(src, dtype=np.uint8).reshape(info["height"], info["width"], 4)
    if info.get("rows_bottom_first"):
        img = img[::-1]
    write_png(dst, np.ascontiguousarray(img[..., :3]))
    print(f"wrote {dst} ({info['width']} x {info['height']}, {info['device']['renderer']})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
