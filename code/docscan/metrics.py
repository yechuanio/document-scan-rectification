# -*- coding: utf-8 -*-
"""评价指标：字符准确率（1−CER）、角点误差、SSIM、宽高比误差。"""
import re

import cv2
import numpy as np


def normalize_text(text):
    """OCR 文本归一化：去除所有空白并转小写。"""
    if text is None:
        return ""
    return re.sub(r"\s+", "", text).lower()


def _levenshtein(a, b):
    """编辑距离（Levenshtein），优先使用 rapidfuzz 的 C 实现。"""
    try:
        from rapidfuzz.distance import Levenshtein
        return int(Levenshtein.distance(a, b))
    except Exception:
        if len(a) < len(b):
            a, b = b, a
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            cur = [i]
            for j, cb in enumerate(b, 1):
                cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
            prev = cur
        return prev[-1]


def char_accuracy(pred_text, gt_text):
    """字符准确率 = 1 − CER = 1 − 编辑距离 / 真值字符数。返回 dict。"""
    p = normalize_text(pred_text)
    g = normalize_text(gt_text)
    if len(g) == 0:
        return {"acc": 0.0, "cer": 1.0, "dist": len(p), "gt_len": 0, "pred_len": len(p)}
    dist = _levenshtein(p, g)
    cer = dist / float(len(g))
    return {
        "acc": max(0.0, 1.0 - cer) * 100.0,
        "cer": cer * 100.0,
        "dist": dist,
        "gt_len": len(g),
        "pred_len": len(p),
    }


def corner_errors(pred_corners, gt_corners):
    """逐角点欧氏距离（像素）与归一化误差（除以图像对角线）。"""
    pred = np.asarray(pred_corners, dtype=np.float32).reshape(4, 2)
    gt = np.asarray(gt_corners, dtype=np.float32).reshape(4, 2)
    errs = np.linalg.norm(pred - gt, axis=1)
    return errs


def ssim_gray(a, b, target_h=640):
    """灰度图 SSIM（高斯窗 11×11，σ=1.5），先统一缩放到相同高度。"""
    def prep(img):
        if img.ndim == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = img.shape[:2]
        nh = target_h
        nw = max(1, int(round(w * nh / float(h))))
        return cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA).astype(np.float32)
    x = prep(a)
    y = prep(b)
    if x.shape != y.shape:
        y = cv2.resize(y, (x.shape[1], x.shape[0]))
    C1 = (0.01 * 255) ** 2
    C2 = (0.03 * 255) ** 2
    k = (11, 11)
    mu_x = cv2.GaussianBlur(x, k, 1.5)
    mu_y = cv2.GaussianBlur(y, k, 1.5)
    sigma_x2 = cv2.GaussianBlur(x * x, k, 1.5) - mu_x * mu_x
    sigma_y2 = cv2.GaussianBlur(y * y, k, 1.5) - mu_y * mu_y
    sigma_xy = cv2.GaussianBlur(x * y, k, 1.5) - mu_x * mu_y
    ssim_map = ((2 * mu_x * mu_y + C1) * (2 * sigma_xy + C2)) / \
               ((mu_x ** 2 + mu_y ** 2 + C1) * (sigma_x2 + sigma_y2 + C2))
    return float(ssim_map.mean())


def aspect_ratio_error(width, height, gt_ratio):
    """输出宽高比相对真值的百分比误差。"""
    ratio = float(width) / float(height)
    return abs(ratio - gt_ratio) / gt_ratio * 100.0