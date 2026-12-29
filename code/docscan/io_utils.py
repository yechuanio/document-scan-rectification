# -*- coding: utf-8 -*-
"""支持中文路径的图像读写工具（OpenCV 在 Windows 下对非 ASCII 路径不友好）。"""
import os

import cv2
import numpy as np


def imread(path, flags=cv2.IMREAD_COLOR):
    """读取图像；路径可包含中文。"""
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, flags)
    if img is None:
        raise FileNotFoundError(f"无法读取图像: {path}")
    return img


def imwrite(path, img, quality=None):
    """写入图像；路径可包含中文。quality 仅对 jpg 生效。"""
    ext = os.path.splitext(path)[1].lower()
    params = []
    if quality is not None and ext in (".jpg", ".jpeg"):
        params = [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        raise IOError(f"无法编码图像: {path}")
    buf.tofile(path)