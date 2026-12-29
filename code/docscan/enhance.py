# -*- coding: utf-8 -*-
"""模块 D：去阴影增强与二值化。

思路（开题）：
    1) 用大核形态学闭运算估计纸张表面的背景光照图 B；
    2) 原图除以 B 做光照归一化（I_norm = I / B × 255），把阴影“压平”；
    3) 在归一化图上做自适应阈值二值化（blockSize≈31，C≈10）。
同时保留 Otsu 全局阈值与“未归一化直接二值化”等对照结果用于消融分析。
"""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class EnhanceParams:
    bg_kernel_ratio: float = 0.045   # 背景估计核大小 = ratio × min(H, W)
    bg_kernel_min: int = 25
    bg_kernel_max: int = 121
    bg_blur_sigma_ratio: float = 0.15  # 背景图平滑 σ = ratio × 核大小
    adaptive_block: int = 31
    adaptive_C: float = 15.0          # 开题初值 10，按参数敏感性实验微调为 15
    adaptive_method: int = cv2.ADAPTIVE_THRESH_GAUSSIAN_C
    preblur_adaptive: int = 0         # 0 表示自适应阈值前不做额外模糊（实测可保留细笔画）


def estimate_background(gray, params: EnhanceParams = None, kernel_size=None):
    """大核形态学闭运算估计背景光照图 B。

    纸张亮、文字暗：闭运算（先膨胀后腐蚀）会填平文字笔画形成的暗坑，
    只保留缓慢变化的光照分量；再做轻微高斯平滑去除核形状带来的纹路。
    """
    params = params or EnhanceParams()
    h, w = gray.shape[:2]
    if kernel_size is None:
        k = int(round(min(h, w) * params.bg_kernel_ratio))
    else:
        k = int(kernel_size)
    k = max(params.bg_kernel_min, min(params.bg_kernel_max, k))
    k = k | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
    sigma = max(3.0, k * params.bg_blur_sigma_ratio)
    bg = cv2.GaussianBlur(bg, (0, 0), sigma)
    return bg, k


def normalize_illumination(gray, bg):
    """光照归一化：I_norm = clip(I / B × 255)。"""
    num = gray.astype(np.float32)
    den = np.maximum(bg.astype(np.float32), 1.0)
    norm = np.clip(num / den * 255.0, 0, 255).astype(np.uint8)
    return norm


def binarize_otsu(gray):
    """Otsu 全局阈值（返回二值图与阈值）。"""
    t, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary, float(t)


def binarize_adaptive(gray, block_size=31, C=10.0, method=cv2.ADAPTIVE_THRESH_GAUSSIAN_C, preblur=3):
    """自适应局部阈值：T(x,y) = 邻域加权平均 − C。"""
    bs = int(block_size)
    if bs % 2 == 0:
        bs += 1
    bs = max(3, bs)
    src = gray
    if preblur and preblur > 1:
        src = cv2.GaussianBlur(gray, (int(preblur), int(preblur)), 0)
    return cv2.adaptiveThreshold(src, 255, method, cv2.THRESH_BINARY, bs, float(C))


def enhance_document(warped_bgr, params: EnhanceParams = None):
    """对矫正后的文档做去阴影与二值化，返回中间结果字典。

    键：
        gray            矫正图灰度
        bg              背景光照估计 B
        kernel          背景估计核大小
        normalized      光照归一化图 I/B
        otsu_raw        未归一化的 Otsu 二值图（对照）
        otsu_norm       归一化后的 Otsu 二值图（对照）
        binary          归一化后的自适应阈值二值图（最终主输出）
    """
    params = params or EnhanceParams()
    gray = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2GRAY) if warped_bgr.ndim == 3 else warped_bgr.copy()
    bg, k = estimate_background(gray, params)
    normalized = normalize_illumination(gray, bg)
    otsu_raw, _ = binarize_otsu(gray)
    otsu_norm, _ = binarize_otsu(normalized)
    binary = binarize_adaptive(
        normalized, params.adaptive_block, params.adaptive_C,
        params.adaptive_method, params.preblur_adaptive,
    )
    return {
        "gray": gray, "bg": bg, "kernel": k, "normalized": normalized,
        "otsu_raw": otsu_raw, "otsu_norm": otsu_norm, "binary": binary,
    }