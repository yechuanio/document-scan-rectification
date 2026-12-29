# -*- coding: utf-8 -*-
"""模块 C（前半）：边缘图 → 外轮廓 → 多边形逼近 → 几何校验 → 候选打分 → 角点排序。

检测流程（对应开题“技术路线”与“风险与应对”）：
    1) 在多种边缘/显著性图上提取外轮廓并做多边形逼近（约 2% 周长容差，带容差阶梯）：
         gray_canny       灰度 Canny（自适应阈值，低对比档 low=0.45×median）
         gray_canny_low   灰度 Canny（低阈值档 low=0.30×median，用于弱对比/阴影边界）
         color:sat        HSV 饱和度通道 Canny（彩色文具/便签干扰下的边界增强）
         color:clahe      CLAHE 局部对比度增强灰度 Canny
         bright_mask      光照归一化亮区掩膜（大核闭运算 + Otsu）
    2) 所有通过几何校验（4 点、凸、面积占比、内角范围、最小边长）的四边形进入候选池；
    3) 对每个候选计算无监督打分：纸张内外亮度对比、纸面白色占比、四条边的边缘支撑率、
       角度规整度、对边平行度、面积先验，取总分最高者作为四角检测结果。
"""
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from .edges import EdgeParams, canny_edges


@dataclass
class CornerParams:
    approx_epsilon: float = 0.02            # 主容差：约 2% 周长
    epsilon_ladder: tuple = (0.02, 0.015, 0.025, 0.035, 0.05)
    candidate_topk: int = 15                # 每个边缘源按面积降序检查的候选轮廓数
    collect_min_area: float = 0.03          # 候选轮廓的最小面积占比
    area_ratio_min: float = 0.08            # 几何校验：面积占比下限
    area_ratio_max: float = 0.92            # 几何校验：面积占比上限
    angle_min: float = 55.0                 # 几何校验：内角下限（度）
    angle_max: float = 125.0                # 几何校验：内角上限（度）
    min_side_ratio: float = 0.12            # 几何校验：最短边 / min(H, W)
    low_factor_second: float = 0.30         # 第二个 Canny 低阈值档（相对中位灰度）
    support_low_factor: float = 0.15        # 边缘支撑图的低阈值档
    use_color: bool = True                  # 是否启用颜色通道（S / CLAHE）
    use_bright_mask: bool = True            # 是否启用亮区掩膜
    # ---- 候选打分权重 ----
    w_contrast: float = 1.2                 # 纸张内部与紧邻外部环带的亮度差
    w_white: float = 1.0                    # 纸面“高亮 + 低饱和”像素占比
    w_edge_cov: float = 1.0                 # 四条边平均边缘支撑率
    w_edge_min: float = 0.5                 # 最弱一边的边缘支撑率
    w_angle: float = -1.0                   # 内角偏离 90° 的均值（负权重）
    w_opp: float = -0.4                     # 对边长度不均衡度（负权重）
    w_area: float = 0.5                     # 面积先验


@dataclass
class CornerResult:
    success: bool
    corners: Optional[np.ndarray] = None       # 4×2，顺序 TL, TR, BR, BL（处理分辨率坐标）
    method: str = "failed"                     # auto / manual / failed
    strategy: str = ""                         # 命中的边缘源，如 multi:gray_canny
    diagnostics: dict = field(default_factory=dict)


def interior_angles(quad):
    """计算凸四边形四个内角（度），顺序与输入顶点一致。"""
    pts = np.asarray(quad, dtype=np.float32).reshape(4, 2)
    angs = []
    for i in range(4):
        p0, p1, p2 = pts[(i - 1) % 4], pts[i], pts[(i + 1) % 4]
        v1, v2 = p0 - p1, p2 - p1
        denom = (np.linalg.norm(v1) * np.linalg.norm(v2)) + 1e-9
        angs.append(float(np.degrees(np.arccos(np.clip(np.dot(v1, v2) / denom, -1.0, 1.0)))))
    return angs


def order_corners(points):
    """角点排序：TL, TR, BR, BL。

    按开题方案：x+y 最小为左上、最大为右下；x−y 最大为右上、最小为左下。
    若出现退化（两点重合），改用绕质心的极角排序（顺时针）。
    """
    pts = np.asarray(points, dtype=np.float32).reshape(4, 2)
    s = pts[:, 0] + pts[:, 1]
    d = pts[:, 0] - pts[:, 1]
    idx = [int(np.argmin(s)), int(np.argmax(d)), int(np.argmax(s)), int(np.argmin(d))]
    if len(set(idx)) < 4:
        c = pts.mean(axis=0)
        ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
        tl = int(np.argmin(pts[:, 0] + pts[:, 1]))
        idx = list(np.argsort((ang - ang[tl]) % (2 * np.pi)))
    return pts[idx].astype(np.float32)


def validate_quad(quad, image_shape, params: CornerParams):
    """几何校验，返回 (是否通过, 指标字典)。"""
    h, w = image_shape[:2]
    pts = np.asarray(quad, dtype=np.float32).reshape(-1, 1, 2)
    metrics = {}
    if len(pts) != 4:
        return False, {"reason": "not_4_points", "n": int(len(pts))}
    quad2 = pts.reshape(4, 2)
    convex = bool(cv2.isContourConvex(pts))
    area = float(cv2.contourArea(pts))
    ratio = area / float(h * w)
    angs = interior_angles(quad2)
    sides = [float(np.linalg.norm(quad2[(i + 1) % 4] - quad2[i])) for i in range(4)]
    min_side = float(np.min(sides) / float(min(h, w)))
    metrics.update({
        "area_ratio": ratio, "convex": convex,
        "angles": [round(a, 1) for a in angs],
        "angle_min": min(angs), "angle_max": max(angs),
        "min_side_ratio": min_side,
    })
    ok = (
        convex
        and params.area_ratio_min <= ratio <= params.area_ratio_max
        and params.angle_min <= min(angs)
        and max(angs) <= params.angle_max
        and min_side >= params.min_side_ratio
    )
    metrics["valid"] = bool(ok)
    return bool(ok), metrics


def quad_from_contour(contour, image_shape, params: CornerParams):
    """对一个轮廓在容差阶梯上做多边形逼近，返回通过几何校验的 (quad, metrics) 或 None。"""
    peri = cv2.arcLength(contour, True)
    if peri <= 0:
        return None
    for eps in params.epsilon_ladder:
        approx = cv2.approxPolyDP(contour, float(eps) * peri, True)
        if len(approx) != 4:
            continue
        quad = approx.reshape(4, 2).astype(np.float32)
        ok, metrics = validate_quad(quad, image_shape, params)
        if ok:
            metrics["epsilon"] = float(eps)
            metrics["contour_area"] = float(cv2.contourArea(contour))
            metrics["perimeter"] = float(peri)
            return quad, metrics
    return None


def collect_candidates(edges, image_shape, params: CornerParams, topk=None, min_area_ratio=None):
    """从二值边缘/掩膜图中提取外轮廓并生成合法候选四边形列表。"""
    topk = topk or params.candidate_topk
    min_area_ratio = params.collect_min_area if min_area_ratio is None else min_area_ratio
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return []
    contours = sorted(contours, key=cv2.contourArea, reverse=True)
    h, w = image_shape[:2]
    min_area = min_area_ratio * h * w
    out = []
    for c in contours[:topk]:
        if cv2.contourArea(c) < min_area:
            break
        got = quad_from_contour(c, image_shape, params)
        if got is not None:
            quad, metrics = got
            out.append((quad, metrics))
    return out


def detect_from_binary(edges_or_mask, image_shape, params: CornerParams, topk=None):
    """单一边缘源基线：按面积降序逐个几何校验，返回首个通过的 (quad, metrics) 或 None。

    主要用于消融实验中的“仅灰度 Canny”等单策略基线。
    """
    cands = collect_candidates(edges_or_mask, image_shape, params, topk=topk)
    if not cands:
        return None
    return cands[0]


# ----------------------------------------------------------------------------
# 候选打分
# ----------------------------------------------------------------------------
def score_quad(quad, gray, sat, edge_support_map, params: CornerParams):
    """对合法候选四边形计算无监督得分，返回 (总分, 特征字典)。"""
    h, w = gray.shape[:2]
    quad = order_corners(quad)
    mask = np.zeros((h, w), np.uint8)
    cv2.fillPoly(mask, [quad.astype(np.int32)], 255)
    area_ratio = float(np.count_nonzero(mask)) / float(h * w)
    er = max(3, int(min(h, w) * 0.015)) | 1
    inner = cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (er, er)))
    if np.count_nonzero(inner) < 100:
        return None, None
    inner_px = inner > 0
    mi = float(gray[inner_px].mean())
    white_frac = float(((gray[inner_px] > 165) & (sat[inner_px] < 80)).mean())
    dil = max(5, int(min(h, w) * 0.05)) | 1
    outer = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dil, dil)))
    band = (outer > 0) & (mask == 0)
    mo = float(gray[band].mean()) if band.any() else 0.0
    contrast = (mi - mo) / 255.0

    covs = []
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        n = max(8, int(np.hypot(*(q - p)) / 3.0))
        t = np.linspace(0.04, 0.96, n)
        pts = p[None, :] + t[:, None] * (q - p)[None, :]
        xs = np.clip(pts[:, 0].round().astype(int), 0, w - 1)
        ys = np.clip(pts[:, 1].round().astype(int), 0, h - 1)
        covs.append(float((edge_support_map[ys, xs] > 0).mean()))
    edge_cov = float(np.mean(covs))
    edge_min = float(np.min(covs))

    angs = interior_angles(quad)
    ang_dev = float(np.mean([abs(a - 90.0) for a in angs])) / 90.0
    sides = [float(np.hypot(*(quad[(i + 1) % 4] - quad[i]))) for i in range(4)]
    opp = abs(sides[0] - sides[2]) / max(sides[0], sides[2]) + abs(sides[1] - sides[3]) / max(sides[1], sides[3])
    area_prior = min(1.0, area_ratio / 0.45)

    total = (params.w_contrast * contrast + params.w_white * white_frac
             + params.w_edge_cov * edge_cov + params.w_edge_min * edge_min
             + params.w_angle * ang_dev + params.w_opp * opp
             + params.w_area * area_prior)
    feats = {
        "score": round(float(total), 4),
        "area_ratio": round(area_ratio, 4),
        "contrast": round(contrast, 4),
        "white_frac": round(white_frac, 4),
        "edge_cov": round(edge_cov, 4),
        "edge_min": round(edge_min, 4),
        "angle_dev": round(ang_dev, 4),
        "opp_ratio": round(opp, 4),
        "area_prior": round(area_prior, 4),
        "mean_inner": round(mi, 2),
        "mean_band": round(mo, 2),
    }
    return float(total), feats


def _build_sources(image, blurred_gray, edge_params: EdgeParams, params: CornerParams):
    """生成多种边缘/显著性图，返回 (sources: {name: binary}, info)。"""
    sources = {}
    info = {}
    e, lo, hi = canny_edges(blurred_gray, edge_params)
    sources["gray_canny"] = e
    info["gray_canny"] = {"low": round(lo, 1), "high": round(hi, 1)}
    ep2 = EdgeParams(low=None, high=None, auto_low_factor=params.low_factor_second,
                     auto_ratio=edge_params.auto_ratio, aperture_size=edge_params.aperture_size,
                     l2_gradient=edge_params.l2_gradient, dilate_ksize=edge_params.dilate_ksize,
                     dilate_iter=edge_params.dilate_iter)
    e2, lo2, hi2 = canny_edges(blurred_gray, ep2)
    sources["gray_canny_low"] = e2
    info["gray_canny_low"] = {"low": round(lo2, 1), "high": round(hi2, 1)}
    if params.use_color and image is not None and image.ndim == 3:
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        sat = hsv[:, :, 1]
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(blurred_gray)
        for nm, ch in (("color:sat", sat), ("color:clahe", clahe)):
            ch_blur = cv2.GaussianBlur(ch, (5, 5), 0)
            e3, lo3, hi3 = canny_edges(ch_blur, edge_params)
            sources[nm] = e3
            info[nm] = {"low": round(lo3, 1), "high": round(hi3, 1)}
    if params.use_bright_mask:
        h, w = blurred_gray.shape[:2]
        k = int(max(21, min(h, w) * 0.08)) | 1
        bg = cv2.morphologyEx(blurred_gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
        norm = cv2.divide(blurred_gray, bg, scale=255)
        _, mask = cv2.threshold(cv2.GaussianBlur(norm, (5, 5), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)), iterations=2)
        sources["bright_mask"] = mask
        info["bright_mask"] = {"kernel": k}
    return sources, info


def detect_corners(image, blurred_gray, edge_params: EdgeParams = None, corner_params: CornerParams = None,
                   precomputed=None):
    """自动检测文档四角：多源候选生成 + 几何校验 + 无监督打分。

    返回 CornerResult；strategy 形如 "multi:gray_canny"。
    """
    edge_params = edge_params or EdgeParams()
    corner_params = corner_params or CornerParams()
    h, w = blurred_gray.shape[:2]
    if image is not None and image.ndim == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        sat = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)[:, :, 1]
    else:
        gray = blurred_gray
        sat = np.zeros_like(blurred_gray)
    diag = {"n_candidates": {}, "source_info": {}, "top": []}

    # 各边缘源
    if precomputed is not None:
        # 调用方已计算主灰度 Canny，仅复用其结果，其余源仍按需生成
        edges0, low, high = precomputed
        sources, info = _build_sources(image, blurred_gray, edge_params, corner_params)
        sources["gray_canny"] = edges0
        info["gray_canny"] = {"low": round(low, 1), "high": round(high, 1)}
    else:
        sources, info = _build_sources(image, blurred_gray, edge_params, corner_params)
    diag["source_info"] = info

    # 边缘支撑图：低阈值 Canny + 3×3 膨胀
    ep_sup = EdgeParams(low=None, high=None, auto_low_factor=corner_params.support_low_factor,
                        auto_ratio=edge_params.auto_ratio, aperture_size=edge_params.aperture_size,
                        l2_gradient=edge_params.l2_gradient, dilate_ksize=3, dilate_iter=1)
    sup, _, _ = canny_edges(blurred_gray, ep_sup)
    sup = cv2.dilate(sup, np.ones((3, 3), np.uint8), iterations=1)

    pool = []
    for name, edges in sources.items():
        cands = collect_candidates(edges, (h, w), corner_params)
        diag["n_candidates"][name] = len(cands)
        for quad, metrics in cands:
            total, feats = score_quad(quad, gray, sat, sup, corner_params)
            if feats is None:
                continue
            pool.append({"source": name, "quad": quad, "metrics": metrics, "features": feats, "score": total})
    if not pool:
        diag["reason"] = "no_valid_quad"
        return CornerResult(False, None, "failed", "", diag)

    pool.sort(key=lambda d: -d["score"])
    best = pool[0]
    diag["top"] = [{"source": p["source"], **p["features"]} for p in pool[:5]]
    diag.update(best["features"])
    diag["area_ratio"] = round(best["metrics"]["area_ratio"], 4)
    diag["angles"] = best["metrics"]["angles"]
    diag["epsilon"] = best["metrics"].get("epsilon")
    diag["n_pool"] = len(pool)
    diag["margin"] = round(best["score"] - pool[1]["score"], 4) if len(pool) > 1 else None
    return CornerResult(True, order_corners(best["quad"]), "auto", f"multi:{best['source']}", diag)


def manual_corners(points_xy):
    """手动选点兜底：直接接受用户点击的四个点并规范顺序。"""
    pts = np.asarray(points_xy, dtype=np.float32).reshape(4, 2)
    return CornerResult(True, order_corners(pts), "manual", "manual", {})