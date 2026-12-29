# -*- coding: utf-8 -*-
"""模块 A：预处理（缩放 → 灰度化 → 高斯滤波）。"""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class PreprocessParams:
    max_side: int = 1280      # 处理分辨率：长边缩放到 1280（720p 档）
    gauss_ksize: int = 5      # 5×5 高斯核
    gauss_sigma: float = 0.0  # 0 表示由核大小自动推导（σ≈1.1）


def resize_for_processing(image, max_side=1280):
    """把输入图像等比缩放，使长边不超过 max_side；返回 (缩放后图像, 缩放系数)。

    缩放系数 = 处理后尺寸 / 原图尺寸，用于把角点坐标还原到原图坐标系。
    """
    h, w = image.shape[:2]
    scale = min(1.0, float(max_side) / float(max(h, w)))
    if scale < 1.0:
        new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
        resized = cv2.resize(image, new_size, interpolation=cv2.INTER_AREA)
    else:
        resized = image.copy()
    return resized, scale


def to_gray(image):
    """灰度化：去掉颜色信息，只保留亮度。"""
    if image.ndim == 2:
        return image.copy()
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def gaussian_denoise(gray, ksize=5, sigma=0.0):
    """高斯滤波：抑制高频噪声，避免把噪点当成边缘。"""
    k = int(ksize)
    if k % 2 == 0:
        k += 1
    return cv2.GaussianBlur(gray, (k, k), sigma)


def preprocess(image, params: PreprocessParams = None):
    """执行完整预处理，返回字典：resized, scale, gray, blurred。"""
    params = params or PreprocessParams()
    resized, scale = resize_for_processing(image, params.max_side)
    gray = to_gray(resized)
    blurred = gaussian_denoise(gray, params.gauss_ksize, params.gauss_sigma)
    return {"resized": resized, "scale": scale, "gray": gray, "blurred": blurred}