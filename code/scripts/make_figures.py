# -*- coding: utf-8 -*-
"""生成课程论文插图（全部为程序绘制的示意图或实验结果图）。

用法（在 code 目录下）:
    python scripts/make_figures.py --data ../data/testset --results ../results --out ../figures
"""
import argparse
import csv
import json
import os
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Polygon

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from docscan.corners import collect_candidates, order_corners
from docscan.edges import EdgeParams, canny_edges
from docscan.enhance import enhance_document
from docscan.io_utils import imread
from docscan.pipeline import ScanParams, process_image
from docscan.preprocess import preprocess

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["font.size"] = 9
plt.rcParams["savefig.dpi"] = 220

COLORS = ["#2E6DA4", "#4C9F70", "#E08A3C", "#B5504D", "#7A6FA8", "#4F9DA6"]


def rbox(ax, xy, w, h, text, fc="#EAF1FA", ec="#2E6DA4", fs=9.5, bold=True, tc="#1A1A1A"):
    x, y = xy
    box = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.35,rounding_size=1.2",
                         fc=fc, ec=ec, lw=1.4)
    ax.add_patch(box)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
            fontweight="bold" if bold else "normal", color=tc, linespacing=1.35)
    return (x, y, w, h)


def arrow(ax, p1, p2, color="#333333", lw=1.6, style="-|>", rad=0.0):
    a = FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=13, lw=lw, color=color,
                        connectionstyle=f"arc3,rad={rad}")
    ax.add_patch(a)


# ----------------------------------------------------------------------------
# 图 2-1 透视变换示意
# ----------------------------------------------------------------------------
def fig_perspective(out):
    fig, ax = plt.subplots(figsize=(7.6, 3.4))
    ax.set_xlim(0, 16); ax.set_ylim(0, 7); ax.axis("off")
    # 左：拍摄图像平面（梯形），角点按 TL, TR, BR, BL 编号
    img_quad = np.array([[2.0, 5.3], [6.4, 6.0], [5.8, 1.3], [1.2, 1.9]])
    ax.add_patch(Polygon(img_quad, closed=True, fc="#F3F6FA", ec="#2E6DA4", lw=1.8))
    # 内部文字线示意（随透视倾斜）
    for k in range(4):
        yl = 2.6 + k * 0.72
        ax.plot([2.35 + 0.02 * k, 5.35 - 0.06 * k], [yl, yl + 0.55], color="#9BB3CE", lw=1.2)
    offs = [(-0.35, 0.25), (0.1, 0.3), (0.1, -0.45), (-0.45, -0.4)]
    for i, (px, py) in enumerate(img_quad):
        ax.plot(px, py, "o", ms=6, color="#B5504D")
        ax.text(px + offs[i][0], py + offs[i][1], f"$P_{i + 1}$", fontsize=10, color="#B5504D")
    ax.text(3.7, 0.45, "拍摄图像平面（透视畸变）\n四角 $P_1\\sim P_4$ 按 TL/TR/BR/BL 排列", ha="center", fontsize=9.2)

    # 右：校正后的正视图（矩形，顶点同样按 TL/TR/BR/BL 排列）
    rect = np.array([[10.0, 5.9], [14.6, 5.9], [14.6, 1.5], [10.0, 1.5]])
    ax.add_patch(Polygon(rect, closed=True, fc="#F3F6FA", ec="#4C9F70", lw=1.8))
    for k in range(4):
        y = 2.45 + k * 0.8
        ax.plot([10.6, 14.0], [y, y], color="#8FBF9F", lw=1.3)
    qoff = [(-0.55, 0.15), (0.12, 0.1), (0.12, -0.35), (0.05, -0.55)]
    for i, (px, py) in enumerate(rect):
        ax.plot(px, py, "o", ms=6, color="#B5504D")
        ax.text(px + qoff[i][0], py + qoff[i][1], f"$Q_{i + 1}$", fontsize=10, color="#B5504D")
    ax.text(12.3, 0.45, "校正后正视图（矩形）\n四角 $Q_1\\sim Q_4$", ha="center", fontsize=9.2)

    # 中间箭头 + 公式
    arrow(ax, (6.9, 3.9), (9.4, 3.9), color="#333333", lw=2.0)
    ax.text(8.15, 4.55, "透视变换 $H$\n$x' = (h_{11}x+h_{12}y+h_{13})/w'$\n$y' = (h_{21}x+h_{22}y+h_{23})/w'$",
            ha="center", va="bottom", fontsize=9.2)
    ax.text(8.15, 1.05, "8 个自由度\n4 对点 $\\Rightarrow$ 8 个方程", ha="center", fontsize=9)
    fig.tight_layout(pad=0.2)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 3-1 六模块总体流程
# ----------------------------------------------------------------------------
def fig_overview(out):
    fig, ax = plt.subplots(figsize=(7.6, 3.41))
    ax.set_xlim(0, 100); ax.set_ylim(0, 46); ax.axis("off")
    boxes = [
        ("A  输入", "手机拍摄图像\nBGR 彩色图\n可选：人工四点", "#EAF1FA", "#2E6DA4"),
        ("B  预处理", "灰度化\n高斯滤波 5×5\n长边缩放至 1280", "#EAF6EF", "#4C9F70"),
        ("C  边缘 + 轮廓", "自适应 Canny\n外轮廓提取\n多边形逼近 2% 周长", "#FDF2E3", "#E08A3C"),
        ("D  四角 + 透视", "多源候选 + 几何校验\n无监督打分 + 角点排序\n单应矩阵 H + 透视变换", "#FBECEC", "#B5504D"),
        ("E  去阴影 + 二值化", "大核闭运算估计背景 B\nI/B 光照归一化\n自适应阈值二值化", "#EFECF7", "#7A6FA8"),
        ("F  输出", "正视图 / 去阴影图\n二值图\n四角坐标 + 耗时", "#E8F4F6", "#4F9DA6"),
    ]
    w, h = 27.5, 14.5
    pos = [(2.0, 27.0), (36.25, 27.0), (70.5, 27.0), (70.5, 3.0), (36.25, 3.0), (2.0, 3.0)]
    for (title, sub, fc, ec), (x, y) in zip(boxes, pos):
        rbox(ax, (x, y), w, h, "", fc=fc, ec=ec)
        ax.text(x + w / 2, y + h - 3.2, title, ha="center", va="center", fontsize=10.5,
                fontweight="bold", color=ec)
        ax.text(x + w / 2, y + h / 2 - 2.4, sub, ha="center", va="center", fontsize=8.8, linespacing=1.45)
    # 箭头：A→B→C ; C→D ; D→E→F
    arrow(ax, (29.8, 34.2), (35.6, 34.2))
    arrow(ax, (64.2, 34.2), (70.1, 34.2))
    arrow(ax, (84.2, 26.6), (84.2, 17.8))
    arrow(ax, (70.1, 10.2), (64.2, 10.2))
    arrow(ax, (35.6, 10.2), (29.8, 10.2))
    fig.text(0.5, 0.015, "注：C 与 D 之间为“角点检测”核心；D 的透视变换输出正视图后送入 E。统一接口：process_image(image, manual_points=None)",
             ha="center", va="bottom", fontsize=7.2, color="#555555")
    fig.tight_layout(rect=[0, 0.06, 1, 1], pad=0.2)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 3-2 四角检测算法流程
# ----------------------------------------------------------------------------
def fig_detect_flow(out):
    fig, ax = plt.subplots(figsize=(7.8, 4.3))
    ax.set_xlim(0, 100); ax.set_ylim(0, 56); ax.axis("off")
    rbox(ax, (30, 47), 40, 6.5, "预处理图（灰度 + 5×5 高斯）", fc="#EAF1FA", ec="#2E6DA4", fs=10.0)
    # 五个边缘源
    srcs = ["灰度 Canny\nlow=0.45×中位数", "灰度 Canny\nlow=0.30×中位数", "HSV 饱和度 S\nCanny", "CLAHE 增强灰度\nCanny", "亮区掩膜\n大核闭运算+Otsu"]
    x0, w, gap = 1.5, 18.0, 1.4
    for i, t in enumerate(srcs):
        x = x0 + i * (w + gap)
        rbox(ax, (x, 33.0), w, 9.0, t, fc="#FDF2E3", ec="#E08A3C", fs=9.0)
        arrow(ax, (50 + (x + w / 2 - 50) * 0.12, 46.6), (x + w / 2, 42.4), color="#666666", lw=1.1)
    rbox(ax, (10, 21.6), 80, 7.2, "外轮廓提取 cv2.findContours(RETR_EXTERNAL) → 按面积降序取前 15 个轮廓\n多边形逼近 cv2.approxPolyDP：容差阶梯 0.02 → 0.015 / 0.025 / 0.035 / 0.05 × 周长",
         fc="#EAF6EF", ec="#4C9F70", fs=8.8)
    for i in range(5):
        x = x0 + i * (w + gap) + w / 2
        arrow(ax, (x, 32.6), (x, 29.2), color="#666666", lw=1.1)
    # 左：几何校验 → 右：无监督打分（顺序连接）
    rbox(ax, (6, 10.2), 40, 8.0, "几何校验（任一不满足即剔除）\n4 点 · 凸 · 面积比 0.08~0.92\n内角 55°~125° · 最短边 ≥0.12·min(H,W)",
         fc="#FBECEC", ec="#B5504D", fs=8.8)
    rbox(ax, (54, 10.2), 40, 8.0, "无监督候选打分（取总分最高）\n内外亮度对比 · 纸面白色占比 · 边缘支撑\n内角规整度 · 对边均衡度 · 面积先验",
         fc="#EFECF7", ec="#7A6FA8", fs=8.8)
    arrow(ax, (26, 21.2), (26, 18.6), color="#666666", lw=1.2)
    arrow(ax, (46.3, 14.2), (53.7, 14.2), color="#333333", lw=1.5)
    rbox(ax, (25, 0.8), 50, 6.8, "角点排序 TL/TR/BR/BL → 输出四角（原图坐标）\n或转人工选点兜底",
         fc="#E8F4F6", ec="#4F9DA6", fs=9.0)
    arrow(ax, (74, 10.0), (62.0, 7.3), color="#666666", lw=1.2)
    fig.tight_layout(pad=0.2)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-1 测试集三类场景样例
# ----------------------------------------------------------------------------
def fig_samples(gt, root, out):
    picks = [("normal", ["normal_01", "normal_02", "normal_03"]),
             ("shadow", ["shadow_01", "shadow_02", "shadow_03"]),
             ("clutter", ["clutter_01", "clutter_02", "clutter_03"])]
    scene_cn = {"normal": "正常光照", "shadow": "弱光 / 阴影", "clutter": "杂乱背景"}
    layout_cn = {"zh_paper": "中文论文页", "en_paper": "英文论文页", "note": "课堂笔记", "form": "实习证明", "table": "报销单"}
    smap = {s["id"]: s for s in gt["samples"]}
    fig, axes = plt.subplots(3, 3, figsize=(5.8, 6.79))
    for r, (sc, ids) in enumerate(picks):
        for c, sid in enumerate(ids):
            s = smap[sid]
            img = imread(os.path.join(root, s["image"]))[:, :, ::-1]
            ax = axes[r, c]
            ax.imshow(img)
            ax.set_xticks([]); ax.set_yticks([])
            ax.set_title(f"({chr(97 + r * 3 + c)}) {sid} · {layout_cn[s['layout']]}", fontsize=8)
            if c == 0:
                ax.set_ylabel(scene_cn[sc], fontsize=10, fontweight="bold")
    fig.tight_layout(pad=0.4)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-2 典型样本（杂乱场景 clutter_03）处理中间结果
# ----------------------------------------------------------------------------
def fig_intermediate(gt, root, out, sid="clutter_03"):
    s = [x for x in gt["samples"] if x["id"] == sid][0]
    img = imread(os.path.join(root, s["image"]))
    params = ScanParams()
    prep = preprocess(img, params.preprocess)
    resized, blurred, scale = prep["resized"], prep["blurred"], prep["scale"]
    edges, lo, hi = canny_edges(blurred, params.edges)
    r = process_image(img, params=params, return_intermediates=True)
    fig, axes = plt.subplots(2, 3, figsize=(7.6, 6.47))
    # (a) 原图 + 检测四角
    vis = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).copy()
    corners = r.corners_original.astype(int)
    cv2.polylines(vis, [corners.reshape(-1, 1, 2)], True, (220, 40, 40), 4)
    for (x, y) in corners:
        cv2.circle(vis, (int(x), int(y)), 9, (40, 200, 80), -1)
    axes[0, 0].imshow(vis); axes[0, 0].set_title(f"(a) 原始图像与检测四角（{r.strategy}）", fontsize=8.5)
    # (b) Canny
    axes[0, 1].imshow(255 - edges, cmap="gray"); axes[0, 1].set_title(f"(b) 灰度 Canny 边缘（low={lo:.0f}, high={hi:.0f}）", fontsize=8.5)
    # (c) 候选四边形叠加
    cands = collect_candidates(edges, blurred.shape, params.corners)
    vis2 = resized[:, :, ::-1].copy()
    for k, (quad, _) in enumerate(cands[:4]):
        q = order_corners(quad).astype(int)
        cv2.polylines(vis2, [q.reshape(-1, 1, 2)], True, (255, 165, 0), 2)
    q = order_corners(r.corners_processing).astype(int)
    cv2.polylines(vis2, [q.reshape(-1, 1, 2)], True, (220, 40, 40), 3)
    axes[0, 2].imshow(vis2); axes[0, 2].set_title("(c) 外轮廓候选（橙）与最终四角（红）", fontsize=8.5)
    axes[1, 0].imshow(r.warped[:, :, ::-1]); axes[1, 0].set_title("(d) 透视校正正视图", fontsize=8.5)
    axes[1, 1].imshow(r.flattened, cmap="gray", vmin=0, vmax=255); axes[1, 1].set_title("(e) 去阴影光照归一化图 I/B", fontsize=8.5)
    axes[1, 2].imshow(r.binary, cmap="gray", vmin=0, vmax=255); axes[1, 2].set_title("(f) 自适应阈值二值图", fontsize=8.5)
    for ax in axes.ravel():
        ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout(pad=0.4)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-3 阴影场景去阴影与二值化对比
# ----------------------------------------------------------------------------
def fig_shadow_compare(gt, root, out, sid="shadow_02"):
    s = [x for x in gt["samples"] if x["id"] == sid][0]
    img = imread(os.path.join(root, s["image"]))
    params = ScanParams()
    r = process_image(img, params=params, return_intermediates=True)
    enh = enhance_document(r.warped, params.enhance)
    fig, axes = plt.subplots(2, 3, figsize=(7.6, 6.47))
    axes[0, 0].imshow(enh["gray"], cmap="gray", vmin=0, vmax=255); axes[0, 0].set_title("(a) 透视校正后灰度图（仍含阴影）", fontsize=8.5)
    axes[0, 1].imshow(enh["bg"], cmap="gray", vmin=0, vmax=255); axes[0, 1].set_title(f"(b) 大核闭运算背景估计 B（核={enh['kernel']}）", fontsize=8.5)
    axes[0, 2].imshow(enh["normalized"], cmap="gray", vmin=0, vmax=255); axes[0, 2].set_title("(c) 光照归一化图 I/B（阴影被压平）", fontsize=8.5)
    axes[1, 0].imshow(enh["otsu_raw"], cmap="gray"); axes[1, 0].set_title("(d) 未去阴影直接 Otsu（局部缺失）", fontsize=8.5)
    axes[1, 1].imshow(enh["otsu_norm"], cmap="gray"); axes[1, 1].set_title("(e) 去阴影后 Otsu", fontsize=8.5)
    axes[1, 2].imshow(enh["binary"], cmap="gray"); axes[1, 2].set_title("(f) 去阴影后自适应阈值（最终二值图）", fontsize=8.5)
    for ax in axes.ravel():
        ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout(pad=0.4)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-4 角点误差分布
# ----------------------------------------------------------------------------
def fig_corner_errors(results_dir, out):
    rows = list(csv.DictReader(open(os.path.join(results_dir, "per_sample.csv"), encoding="utf-8-sig")))
    scenes = ["normal", "shadow", "clutter"]
    fig, ax = plt.subplots(figsize=(7.4, 3.2))
    rng = np.random.default_rng(0)
    for i, sc in enumerate(scenes):
        vals = [float(r["mean_err_pct"]) for r in rows if r["scene"] == sc]
        xs = np.full(len(vals), i) + rng.uniform(-0.12, 0.12, len(vals))
        ax.scatter(xs, vals, s=26, color=COLORS[i], alpha=0.85, edgecolor="white", linewidth=0.6,
                   label=f"{ {'normal': '正常光照', 'shadow': '阴影', 'clutter': '杂乱背景'}[sc] }（n={len(vals)}）")
    ax.axhline(1.0, color="#B5504D", ls="--", lw=1.2)
    ax.text(0.01, 1.04, "容差上限 1.0%·diag", transform=ax.transAxes, color="#B5504D", fontsize=8, ha="left", va="bottom")
    ax.set_xticks(range(3)); ax.set_xticklabels(["正常光照", "弱光/阴影", "杂乱背景"])
    ax.set_ylabel("平均角点误差（%·对角线）")
    ax.set_ylim(0, 1.15)
    ax.grid(axis="y", ls=":", alpha=0.5)
    ax.legend(fontsize=7.8, loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=3, frameon=False)
    ax.set_title("50 张测试样本的平均角点定位误差\n（样本均值最大 0.10%，最差单点 0.18%）", fontsize=9.5)
    fig.tight_layout(pad=0.3)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-5 OCR 对比（需要 OCR 结果）
# ----------------------------------------------------------------------------
def fig_ocr(results_dir, out):
    path = os.path.join(results_dir, "ocr_summary.csv")
    if not os.path.exists(path):
        return False
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    smap = {r["variant"]: r for r in rows}
    order = [("raw_photo", "原始照片直接 OCR"), ("warped_gray", "仅透视矫正后 OCR"),
             ("otsu_raw", "矫正后+未去阴影 Otsu"), ("otsu_norm", "去阴影+Otsu 二值图"),
             ("binary_adaptive", "去阴影+自适应二值图"), ("norm_gray", "去阴影归一化图（最终 OCR 输入）")]
    # 若缺少 warped_gray 等则跳过
    order = [(k, v) for k, v in order if k in smap]
    scenes = ["normal", "shadow", "clutter", "all"]
    x = np.arange(len(scenes)); w = 0.8 / len(order)
    fig, ax = plt.subplots(figsize=(8.4, 3.6))
    for i, (k, lab) in enumerate(order):
        vals = [float(smap[k][sc]) for sc in scenes]
        bars = ax.bar(x + (i - (len(order) - 1) / 2) * w, vals, w * 0.92, label=lab, color=COLORS[i % len(COLORS)])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.8, f"{v:.1f}", ha="center", va="bottom", fontsize=6.8, rotation=90)
    ax.set_xticks(x); ax.set_xticklabels(["正常光照", "弱光/阴影", "杂乱背景", "总体（n=41）"])
    ax.set_ylim(0, 112); ax.set_ylabel("字符准确率（%）")
    ax.grid(axis="y", ls=":", alpha=0.5)
    ax.legend(fontsize=6.8, ncol=3, loc="lower center", bbox_to_anchor=(0.5, -0.36), frameon=False)
    fig.tight_layout(pad=0.3)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return True


# ----------------------------------------------------------------------------
# 图 4-6 耗时构成
# ----------------------------------------------------------------------------
def fig_timing(results_dir, summary, out):
    rows = list(csv.DictReader(open(os.path.join(results_dir, "per_sample.csv"), encoding="utf-8-sig")))
    stages = [("preprocess_ms", "预处理"), ("edges_ms", "Canny边缘"), ("corners_ms", "轮廓+四角检测"),
              ("warp_ms", "透视变换"), ("enhance_ms", "去阴影+二值化")]
    photo = [np.mean([float(r[k]) for r in rows]) for k, _ in stages]
    total_photo = np.mean([float(r["total_ms"]) for r in rows])
    t720 = summary.get("timing_720p", {})
    fig, ax = plt.subplots(figsize=(8.4, 2.6))
    labels = ["720p\n(720×1280)", "原始分辨率\n(1200×1600)"]
    left = 0
    for i, (k, lab) in enumerate(stages):
        frac = photo[i] / sum(photo)
        val = total_photo * frac
        ax.barh([1], [val], left=left, color=COLORS[i], label=lab, height=0.5)
        if val > 12:
            ax.text(left + val / 2, 1, f"{val:.0f}", ha="center", va="center", fontsize=7.5, color="white")
        left += val
    ax.text(left + 5, 1, f"合计 {total_photo:.1f} ms", va="center", fontsize=8.5, color="#333333")
    m720 = float(t720.get("mean_ms", 0)); left2 = 0
    for i in range(len(stages)):
        val = m720 * photo[i] / sum(photo)
        ax.barh([0], [val], left=left2, color=COLORS[i], height=0.5)
        left2 += val
    ax.text(left2 + 5, 0, f"合计 {m720:.1f} ms（均值，最大 {float(t720.get('max_ms', 0)):.1f} ms）", va="center", fontsize=8.5, color="#333333")
    ax.set_yticks([0, 1]); ax.set_yticklabels(labels)
    ax.set_xlim(0, max(total_photo, m720) * 1.9)
    ax.set_xlabel("单张处理耗时（ms，各阶段均值堆叠）")
    ax.legend(fontsize=7.0, ncol=5, loc="upper center", bbox_to_anchor=(0.5, 1.24), frameon=False)
    ax.set_ylim(-0.6, 1.6)
    fig.tight_layout(pad=0.3)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-7 检测策略消融
# ----------------------------------------------------------------------------
def fig_ablation(summary, out):
    abl = summary.get("detection_ablation", {})
    names = [("gray_canny", "灰度Canny\n(low=0.45)"), ("gray_canny_low", "灰度Canny\n(low=0.30)"),
             ("color:sat", "饱和度S\nCanny"), ("color:clahe", "CLAHE\nCanny"), ("bright_mask", "亮区掩膜"),
             ("multi", "多源候选\n+打分融合")]
    scenes = ["normal", "shadow", "clutter", "all"]
    labels = {"normal": "正常", "shadow": "阴影", "clutter": "杂乱", "all": "总体"}
    x = np.arange(len(names)); w = 0.2
    fig, ax = plt.subplots(figsize=(8.2, 3.3))
    for i, sc in enumerate(scenes):
        vals = []
        for k, _ in names:
            d = abl.get(k, {}).get(sc, {})
            n = d.get("n", 0) or 1
            vals.append(d.get("ok", 0) / n * 100)
        bars = ax.bar(x + (i - 1.5) * w, vals, w * 0.92, label=labels[sc], color=COLORS[i])
        for b, v in zip(bars, vals):
            if v < 99.9:
                ax.text(b.get_x() + b.get_width() / 2, v + 1.2, f"{v:.0f}", ha="center", fontsize=6.5)
    ax.set_xticks(x); ax.set_xticklabels([n[1] for n in names], fontsize=8)
    ax.set_ylim(0, 112); ax.set_ylabel("容差内成功率（%）")
    ax.grid(axis="y", ls=":", alpha=0.45)
    ax.legend(fontsize=7.5, ncol=4, loc="upper left", frameon=False)
    fig.tight_layout(pad=0.3)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ----------------------------------------------------------------------------
# 图 4-8 自适应阈值参数敏感性
# ----------------------------------------------------------------------------
def fig_sensitivity(results_dir, summary, out):
    s = summary.get("sensitivity_binary")
    if not s:
        return False
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 2.9))
    cs = [10, 15, 20, 25]
    axes[0].plot(cs, [s[f"C{c}_b31"] for c in cs], "o-", color=COLORS[0], lw=1.8)
    for c in cs:
        axes[0].annotate(f"{s[f'C{c}_b31']:.1f}", (c, s[f"C{c}_b31"]), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=7.5)
    axes[0].set_xlabel("自适应阈值常数 C（blockSize=31）"); axes[0].set_ylabel("OCR 字符准确率（%）")
    axes[0].set_xticks(cs); axes[0].grid(ls=":", alpha=0.5); axes[0].set_ylim(0, 100)
    axes[0].set_title("(a) 常数 C 的影响", fontsize=9)
    bs = [21, 31, 41, 51]
    axes[1].plot(bs, [s[f"C15_b{b}"] for b in bs], "s-", color=COLORS[1], lw=1.8)
    for b in bs:
        axes[1].annotate(f"{s[f'C15_b{b}']:.1f}", (b, s[f"C15_b{b}"]), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=7.5)
    axes[1].set_xlabel("邻域块大小 blockSize（C=15）"); axes[1].set_ylabel("OCR 字符准确率（%）")
    axes[1].set_xticks(bs); axes[1].grid(ls=":", alpha=0.5); axes[1].set_ylim(0, 100)
    axes[1].set_title("(b) 邻域块大小的影响", fontsize=9)
    fig.tight_layout(pad=0.3)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(os.path.dirname(__file__), "..", "..", "data", "testset"))
    ap.add_argument("--results", default=os.path.join(os.path.dirname(__file__), "..", "..", "results"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "figures"))
    args = ap.parse_args()
    root = os.path.abspath(args.data); res = os.path.abspath(args.results); out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    gt = json.load(open(os.path.join(root, "gt.json"), encoding="utf-8"))
    summary = json.load(open(os.path.join(res, "metrics_summary.json"), encoding="utf-8"))
    fig_perspective(os.path.join(out, "fig2_1_perspective.png"))
    fig_overview(os.path.join(out, "fig3_1_overview.png"))
    fig_detect_flow(os.path.join(out, "fig3_2_detect_flow.png"))
    fig_samples(gt, root, os.path.join(out, "fig4_1_samples.png"))
    fig_intermediate(gt, root, os.path.join(out, "fig4_2_intermediate.png"))
    fig_shadow_compare(gt, root, os.path.join(out, "fig4_3_shadow_compare.png"))
    fig_corner_errors(res, os.path.join(out, "fig4_4_corner_errors.png"))
    has_ocr = fig_ocr(res, os.path.join(out, "fig4_5_ocr.png"))
    fig_timing(res, summary, os.path.join(out, "fig4_6_timing.png"))
    fig_ablation(summary, os.path.join(out, "fig4_7_ablation.png"))
    has_sens = fig_sensitivity(res, summary, os.path.join(out, "fig4_8_sensitivity.png"))
    print("figures saved to", out, "| ocr fig:", has_ocr, "| sens fig:", has_sens)


if __name__ == "__main__":
    main()