# -*- coding: utf-8 -*-
"""模块 B：边缘检测（Canny 四步 + 形态学连接）。"""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class EdgeParams:
    low: float = None            # Canny 低阈值；None 表示按中位数自动估计
    high: float = None           # Canny 高阈值；None 表示按低阈值比例估计
    auto_low_factor: float = 0.45  # 自动阈值：low = auto_low_factor × 中位灰度
    auto_ratio: float = 2.5        # 自动阈值：high = auto_ratio × low（1:2.5，位于 1:2~1:3）
    aperture_size: int = 3
    l2_gradient: bool = True
    dilate_ksize: int = 3          # 形态学膨胀连接断裂边缘；1 表示不做
    dilate_iter: int = 1


def auto_canny_thresholds(gray_blur, low_factor=0.45, ratio=2.5):
    """按图像中位亮度自适应给出双阈值，保持 低:高 = 1:2.5。"""
    med = float(np.median(gray_blur))
    low = float(np.clip(low_factor * med, 15.0, 120.0))
    high = float(np.clip(ratio * low, 40.0, 240.0))
    return low, high


def canny_edges(gray_blur, params: EdgeParams = None, low=None, high=None):
    """Canny 边缘检测：高斯平滑 → 梯度 → 非极大值抑制 → 双阈值连接。

    返回 (edges, low, high)。Canny 内部已完成平滑与 NMS，这里在外层再
    做小核膨胀以连接因噪声或弱对比而断裂的纸张边界。
    """
    params = params or EdgeParams()
    if low is None or high is None:
        low0, high0 = auto_canny_thresholds(gray_blur, params.auto_low_factor, params.auto_ratio)
        low = low0 if low is None else low
        high = high0 if high is None else high
    edges = cv2.Canny(
        gray_blur, float(low), float(high),
        apertureSize=int(params.aperture_size),
        L2gradient=bool(params.l2_gradient),
    )
    if params.dilate_ksize and params.dilate_ksize > 1:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(params.dilate_ksize), int(params.dilate_ksize)))
        edges = cv2.dilate(edges, kernel, iterations=int(params.dilate_iter))
    return edges, float(low), float(high)


def gradient_magnitude(gray_blur):
    """返回 Sobel 梯度幅值图与方向图，用于可视化与参数分析。"""
    gx = cv2.Sobel(gray_blur, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_blur, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    ang = cv2.phase(gx, gy, angleInDegrees=True)
    return mag, ang