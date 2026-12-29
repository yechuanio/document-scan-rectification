# -*- coding: utf-8 -*-
"""单张图片演示：自动检测四角 -> 透视校正 -> 去阴影 -> 二值化，并保存中间结果。

用法（在 code 目录下）:
    python scripts/demo_single.py --image ../data/testset/images/shadow_02.jpg --out ../demo_output
    python scripts/demo_single.py --image my_photo.jpg --manual 120,200 980,240 1100,1500 60,1450 --out ../demo_output
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import cv2  # noqa: E402

from docscan import process_image  # noqa: E402
from docscan.io_utils import imread  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True, help="输入照片路径")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "demo_output"))
    ap.add_argument("--manual", nargs=4, default=None, metavar=("P1", "P2", "P3", "P4"),
                    help="手动四角，格式 x,y（原图坐标，任意顺序），自动检测失败时使用")
    args = ap.parse_args()

    img = imread(args.image)
    manual = None
    if args.manual:
        manual = [[float(v) for v in p.split(",")] for p in args.manual]
    res = process_image(img, manual_points=manual, return_intermediates=True)
    os.makedirs(args.out, exist_ok=True)
    print("success:", res.success, "| method:", res.method, "| strategy:", res.strategy)
    if not res.success:
        print("自动检测失败，可使用 --manual 传入四个角点")
        return
    print("corners (原图坐标, TL/TR/BR/BL):\n", res.corners_original.astype(int).tolist())
    print("target_size:", res.target_size, "| timings_ms:", {k: round(v, 1) for k, v in res.timings_ms.items()})
    cv2.imencode(".png", res.warped)[1].tofile(os.path.join(args.out, "warped.png"))
    cv2.imencode(".png", res.flattened)[1].tofile(os.path.join(args.out, "normalized.png"))
    cv2.imencode(".png", res.binary)[1].tofile(os.path.join(args.out, "binary.png"))
    print("saved to", os.path.abspath(args.out))


if __name__ == "__main__":
    main()