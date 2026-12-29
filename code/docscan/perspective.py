# -*- coding: utf-8 -*-
"""模块 C：透视变换（四对点求单应矩阵 → 重采样为正视矩形）。"""
import cv2
import numpy as np


def target_size(corners):
    """由四个角点计算目标矩形尺寸。

    开题约定：宽取上、下两边长度的最大值，高取左、右两边长度的最大值，
    这样投影后不会把文字拉扁。
    """
    tl, tr, br, bl = np.asarray(corners, dtype=np.float32)
    width_top = np.linalg.norm(tr - tl)
    width_bottom = np.linalg.norm(br - bl)
    height_left = np.linalg.norm(bl - tl)
    height_right = np.linalg.norm(br - tr)
    width = int(round(max(width_top, width_bottom)))
    height = int(round(max(height_left, height_right)))
    return max(width, 1), max(height, 1)


def compute_homography(corners, width, height):
    """由源四边形四角与目标矩形四角求解 3×3 单应矩阵 H。"""
    src = np.asarray(corners, dtype=np.float32).reshape(4, 2)
    dst = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
        dtype=np.float32,
    )
    return cv2.getPerspectiveTransform(src, dst)


def warp_by_corners(image, corners, width=None, height=None, border_mode=cv2.BORDER_REPLICATE):
    """按四个角点把图像透视矫正为正视图，返回 (warped, H, (w, h))。"""
    if width is None or height is None:
        width, height = target_size(corners)
    H = compute_homography(corners, width, height)
    warped = cv2.warpPerspective(
        image, H, (int(width), int(height)),
        flags=cv2.INTER_CUBIC, borderMode=border_mode,
    )
    return warped, H, (int(width), int(height))


def warp_points(points, H):
    """用单应矩阵 H 变换点集，返回 N×2 坐标。"""
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 1, 2)
    out = cv2.perspectiveTransform(pts, H)
    return out.reshape(-1, 2)