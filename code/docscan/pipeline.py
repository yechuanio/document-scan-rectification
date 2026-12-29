# -*- coding: utf-8 -*-
"""统一接口：把六个模块串成一条可解释的流水线。

    process_image(image, manual_points=None) -> ScanResult

输入：BGR 图像 + 可选的手动四点（原图坐标）。
输出：是否成功、四角坐标、正视图、去阴影归一化图、二值图、各阶段耗时。
"""
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .corners import CornerParams, detect_corners, order_corners
from .edges import EdgeParams, canny_edges
from .enhance import EnhanceParams, enhance_document
from .perspective import target_size, warp_by_corners
from .preprocess import PreprocessParams, preprocess


@dataclass
class ScanParams:
    preprocess: PreprocessParams = field(default_factory=PreprocessParams)
    edges: EdgeParams = field(default_factory=EdgeParams)
    corners: CornerParams = field(default_factory=CornerParams)
    enhance: EnhanceParams = field(default_factory=EnhanceParams)


@dataclass
class ScanResult:
    success: bool = False
    method: str = "failed"                 # auto / manual / failed
    strategy: str = ""                     # 自动检测命中的策略名
    corners_original: Optional[np.ndarray] = None   # 原图坐标系 4×2（TL,TR,BR,BL）
    corners_processing: Optional[np.ndarray] = None # 处理分辨率 4×2
    warped: Optional[np.ndarray] = None             # 正视图（BGR）
    flattened: Optional[np.ndarray] = None          # 去阴影归一化图（灰度）
    binary: Optional[np.ndarray] = None             # 自适应二值图（主输出）
    binary_otsu: Optional[np.ndarray] = None        # 归一化后 Otsu 二值图（对照）
    background: Optional[np.ndarray] = None         # 背景光照估计 B
    target_size: tuple = None                       # (W, H)
    timings_ms: dict = field(default_factory=dict)
    diagnostics: dict = field(default_factory=dict)


def process_image(image, manual_points=None, params: ScanParams = None, return_intermediates: bool = True):
    """执行完整流水线。

    参数
    ----
    image : np.ndarray, BGR 图像（H×W×3 或灰度）
    manual_points : 可选，原图坐标系下用户点击的 4 个点（任意顺序）
    params : ScanParams，全部可调参数
    return_intermediates : 是否在结果中保留中间图像（评价时设为 False 可省内存）
    """
    params = params or ScanParams()
    timings = {}
    t0 = time.perf_counter()

    # ---- A 预处理 ----
    prep = preprocess(image, params.preprocess)
    resized, scale, blurred = prep["resized"], prep["scale"], prep["blurred"]
    t1 = time.perf_counter()
    timings["preprocess_ms"] = (t1 - t0) * 1000.0

    # ---- B 边缘检测 ----
    edges, low, high = canny_edges(blurred, params.edges)
    t2 = time.perf_counter()
    timings["edges_ms"] = (t2 - t1) * 1000.0

    # ---- C 轮廓 / 四角 ----
    corner_res = detect_corners(
        resized, blurred, params.edges, params.corners,
        precomputed=(edges, low, high),
    )
    t3 = time.perf_counter()
    timings["corners_ms"] = (t3 - t2) * 1000.0

    method, strategy, diag = corner_res.method, corner_res.strategy, dict(corner_res.diagnostics)
    if manual_points is not None:
        pts = np.asarray(manual_points, dtype=np.float32).reshape(4, 2) * float(scale)
        corners_proc = order_corners(pts)
        method, strategy = "manual", "manual"
        diag["manual_override"] = True
    elif corner_res.success:
        corners_proc = corner_res.corners
    else:
        timings["total_ms"] = (time.perf_counter() - t0) * 1000.0
        return ScanResult(False, "failed", "", timings_ms=timings,
                          diagnostics={**diag, "auto_failed": True})

    # ---- C（后半）透视变换 ----
    tw, th = target_size(corners_proc)
    warped, H, _ = warp_by_corners(resized, corners_proc, tw, th)
    t4 = time.perf_counter()
    timings["warp_ms"] = (t4 - t3) * 1000.0

    # ---- D 去阴影 + 二值化 ----
    enh = enhance_document(warped, params.enhance)
    t5 = time.perf_counter()
    timings["enhance_ms"] = (t5 - t4) * 1000.0
    timings["total_ms"] = (t5 - t0) * 1000.0

    result = ScanResult(
        success=True,
        method=method,
        strategy=strategy,
        corners_processing=corners_proc.astype(np.float32),
        corners_original=(corners_proc / float(scale)).astype(np.float32),
        warped=warped if return_intermediates else None,
        flattened=enh["normalized"] if return_intermediates else None,
        binary=enh["binary"] if return_intermediates else None,
        binary_otsu=enh["otsu_norm"] if return_intermediates else None,
        background=enh["bg"] if return_intermediates else None,
        target_size=(tw, th),
        timings_ms=timings,
        diagnostics={
            **diag,
            "scale": float(scale),
            "process_size": (int(resized.shape[1]), int(resized.shape[0])),
            "canny_low": low, "canny_high": high,
            "bg_kernel": enh["kernel"],
            "corners_order": ["TL", "TR", "BR", "BL"],
        },
    )
    return result