# -*- coding: utf-8 -*-
"""结题评测脚本：四角检测、矫正可用率、OCR 字符准确率、耗时与消融实验。

用法（在 code 目录下）:
    python scripts/run_eval.py --data ../data/testset --out ../results --ocr
    python scripts/run_eval.py --data ../data/testset --out ../results          # 跳过 OCR（较快）

输出:
    results/metrics_summary.json     全部汇总指标
    results/per_sample.csv           50 张样本的逐项指标
    results/detection_ablation.csv   四角检测策略消融
    results/ocr_per_sample.csv       OCR 逐样本字符准确率（各变体）
    results/ocr_summary.csv          OCR 分场景均值
    results/sensitivity_binary.csv   自适应阈值参数敏感性（OCR）
    results/timings.csv              分阶段耗时
"""
import argparse
import csv
import json
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from docscan.corners import (CornerParams, collect_candidates, detect_corners, order_corners,
                             _build_sources)
from docscan.enhance import EnhanceParams, binarize_adaptive, binarize_otsu, enhance_document
from docscan.edges import EdgeParams, canny_edges
from docscan.io_utils import imread
from docscan.metrics import aspect_ratio_error, char_accuracy, corner_errors, ssim_gray
from docscan.pipeline import ScanParams, process_image

SSIM_THRESHOLD = 0.50      # 矫正可用判定的 SSIM 下限
ASPECT_TOL = 10.0          # 宽高比误差上限（%）


def evaluate_pipeline(gt, root, params):
    rows = []
    samples = gt["samples"]
    diag = float(np.hypot(gt["size"][0], gt["size"][1]))
    clean_ratio = None
    for s in samples:
        img = imread(os.path.join(root, s["image"]))
        clean = imread(os.path.join(root, s["clean"]))
        if clean_ratio is None:
            clean_ratio = clean.shape[1] / float(clean.shape[0])
        r = process_image(img, params=params, return_intermediates=True)
        row = {"id": s["id"], "scene": s["scene"], "layout": s["layout"], "success": bool(r.success),
               "strategy": r.strategy}
        if r.success:
            errs = corner_errors(r.corners_original, s["corners"])
            mean_px, max_px = float(errs.mean()), float(errs.max())
            mean_pct, max_pct = mean_px / diag * 100.0, max_px / diag * 100.0
            accepted = (mean_px <= 0.01 * diag) and (max_px <= 0.02 * diag)
            ar_err = aspect_ratio_error(r.target_size[0], r.target_size[1], clean_ratio)
            ssim_norm = ssim_gray(r.flattened, clean)
            ssim_warp = ssim_gray(r.warped, clean)
            usable = bool(accepted and ar_err <= ASPECT_TOL and ssim_norm >= SSIM_THRESHOLD)
            row.update({"mean_err_px": round(mean_px, 3), "max_err_px": round(max_px, 3),
                        "mean_err_pct": round(mean_pct, 4), "max_err_pct": round(max_pct, 4),
                        "accepted": bool(accepted), "aspect_err_pct": round(ar_err, 3),
                        "ssim_norm": round(ssim_norm, 4), "ssim_warp": round(ssim_warp, 4),
                        "usable": usable,
                        "output_w": r.target_size[0], "output_h": r.target_size[1],
                        "corners": r.corners_original.tolist()})
        else:
            row.update({"mean_err_px": None, "max_err_px": None, "mean_err_pct": None,
                        "max_err_pct": None, "accepted": False, "aspect_err_pct": None,
                        "ssim_norm": None, "ssim_warp": None, "usable": False,
                        "output_w": None, "output_h": None, "corners": None})
        row.update({k: round(float(v), 2) for k, v in r.timings_ms.items()})
        row["bg_kernel"] = r.diagnostics.get("bg_kernel")
        row["n_pool"] = r.diagnostics.get("n_pool")
        row["score"] = r.diagnostics.get("score")
        rows.append(row)
    return rows


def summarize(rows):
    scenes = ["normal", "shadow", "clutter"]
    out = {}
    for sc in scenes + ["all"]:
        sub = [r for r in rows if sc == "all" or r["scene"] == sc]
        n = len(sub)
        det = sum(1 for r in sub if r["success"])
        acc = sum(1 for r in sub if r.get("accepted"))
        usable = sum(1 for r in sub if r.get("usable"))
        err_mean = [r["mean_err_pct"] for r in sub if r.get("mean_err_pct") is not None]
        err_max = [r["max_err_pct"] for r in sub if r.get("max_err_pct") is not None]
        ssim_vals = [r["ssim_norm"] for r in sub if r.get("ssim_norm") is not None]
        ar_vals = [r["aspect_err_pct"] for r in sub if r.get("aspect_err_pct") is not None]
        times = [r["total_ms"] for r in sub if r.get("total_ms") is not None]
        out[sc] = {"n": n, "detected": det, "detect_rate": round(det / n * 100, 2),
                   "accepted": acc, "corner_success_rate": round(acc / n * 100, 2),
                   "usable": usable, "usable_rate": round(usable / n * 100, 2),
                   "mean_err_pct_avg": round(float(np.mean(err_mean)), 4) if err_mean else None,
                   "max_err_pct_avg": round(float(np.mean(err_max)), 4) if err_max else None,
                   "max_err_pct_worst": round(float(np.max(err_max)), 4) if err_max else None,
                   "ssim_avg": round(float(np.mean(ssim_vals)), 4) if ssim_vals else None,
                   "aspect_err_avg": round(float(np.mean(ar_vals)), 3) if ar_vals else None,
                   "time_mean_ms": round(float(np.mean(times)), 2) if times else None,
                   "time_median_ms": round(float(np.median(times)), 2) if times else None,
                   "time_max_ms": round(float(np.max(times)), 2) if times else None}
    return out


def ablation_detection(gt, root, params):
    """单一策略（按面积取首个合法候选）与多源打分融合的对比。"""
    rows = []
    diag = float(np.hypot(gt["size"][0], gt["size"][1]))
    names = ["gray_canny", "gray_canny_low", "color:sat", "color:clahe", "bright_mask"]
    for s in gt["samples"]:
        img = imread(os.path.join(root, s["image"]))
        prep_resized = cv2.resize(img, None, fx=1.0, fy=1.0)  # 占位，实际用 process_image 的预处理
        from docscan.preprocess import preprocess
        prep = preprocess(img, params.preprocess)
        resized, blurred, scale = prep["resized"], prep["blurred"], prep["scale"]
        sources, _ = _build_sources(resized, blurred, params.edges, params.corners)
        row = {"id": s["id"], "scene": s["scene"]}
        for nm in names:
            cands = collect_candidates(sources[nm], blurred.shape, params.corners)
            if not cands:
                row[nm + "_detected"] = False
                row[nm + "_ok"] = False
                continue
            quad = order_corners(cands[0][0]) / scale
            errs = corner_errors(quad, s["corners"])
            ok = (errs.mean() <= 0.01 * diag) and (errs.max() <= 0.02 * diag)
            row[nm + "_detected"] = True
            row[nm + "_ok"] = bool(ok)
        rows.append(row)
    # 汇总
    summary = {}
    for nm in names + ["multi"]:
        summary[nm] = {}
        for sc in ["normal", "shadow", "clutter", "all"]:
            sub = [r for r in rows if sc == "all" or r["scene"] == sc]
            if nm == "multi":
                # multi 的结果由主评测提供，在汇总阶段填入
                continue
            summary[nm][sc] = {"detected": sum(1 for r in sub if r[nm + "_detected"]),
                               "ok": sum(1 for r in sub if r[nm + "_ok"]), "n": len(sub)}
    return rows, summary


def run_ocr_eval(gt, root, params, out_dir, partial_path, variants=None):
    """OCR 字符准确率：逐样本多输入变体。"""
    from docscan.ocr import ocr_text
    if variants is None:
        variants = ["raw_photo", "warped_gray", "otsu_raw", "binary_adaptive", "otsu_norm", "norm_gray"]
    samples = [s for s in gt["samples"] if s.get("ocr_eval", True)]
    done = {}
    if os.path.exists(partial_path):
        try:
            done = {d["id"]: d for d in json.load(open(partial_path, encoding="utf-8"))}
        except Exception:
            done = {}
    for s in samples:
        if s["id"] in done and all(v in done[s["id"]]["acc"] for v in variants):
            continue
        img = imread(os.path.join(root, s["image"]))
        r = process_image(img, params=params, return_intermediates=True)
        enh = enhance_document(r.warped, params.enhance)
        imgs = {
            "raw_photo": img,
            "warped_gray": r.warped,
            "otsu_raw": enh["otsu_raw"],
            "binary_adaptive": enh["binary"],
            "otsu_norm": enh["otsu_norm"],
            "norm_gray": enh["normalized"],
        }
        accs, dists, preds = {}, {}, {}
        for v in variants:
            t = time.time()
            txt = ocr_text(imgs[v])
            a = char_accuracy(txt, s["text"])
            accs[v] = round(a["acc"], 2)
            dists[v] = a["dist"]
            preds[v] = txt[:400]
        done[s["id"]] = {"id": s["id"], "scene": s["scene"], "layout": s["layout"],
                         "gt_len": len(s["text"]), "acc": accs, "dist": dists, "pred_head": preds}
        json.dump(list(done.values()), open(partial_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("[OCR] %s %s acc=%s" % (s["id"], s["layout"], accs), flush=True)
    rows = [done[s["id"]] for s in samples if s["id"] in done]
    # 汇总
    summary = {}
    for v in variants:
        summary[v] = {}
        for sc in ["normal", "shadow", "clutter", "all"]:
            vals = [d["acc"][v] for d in rows if sc == "all" or d["scene"] == sc]
            summary[v][sc] = round(float(np.mean(vals)), 2) if vals else None
    return rows, summary


def sensitivity_binary(gt, root, params, subset_ids):
    """自适应阈值 C 与 blockSize 对 OCR 字符准确率的影响（代表性子集）。"""
    from docscan.ocr import ocr_text
    configs = [("C10_b31", 31, 10.0), ("C15_b31", 31, 15.0), ("C20_b31", 31, 20.0),
               ("C25_b31", 31, 25.0), ("C15_b21", 21, 15.0), ("C15_b41", 41, 15.0), ("C15_b51", 51, 15.0)]
    rows = []
    for s in gt["samples"]:
        if s["id"] not in subset_ids:
            continue
        img = imread(os.path.join(root, s["image"]))
        r = process_image(img, params=params, return_intermediates=True)
        enh = enhance_document(r.warped, params.enhance)
        norm = enh["normalized"]
        row = {"id": s["id"], "scene": s["scene"], "layout": s["layout"]}
        for name, bs, C in configs:
            b = binarize_adaptive(norm, bs, C, preblur=0)
            a = char_accuracy(ocr_text(b), s["text"])["acc"]
            row[name] = round(a, 2)
        rows.append(row)
        print("[SENS] %s %s" % (s["id"], {k: row[k] for k in row if k not in ("id", "scene", "layout")}), flush=True)
    summary = {}
    for name, _, _ in configs:
        vals = [r[name] for r in rows]
        summary[name] = round(float(np.mean(vals)), 2) if vals else None
    return rows, summary


def timing_720p(gt, root, params):
    rows = []
    for s in gt["samples"]:
        img = imread(os.path.join(root, s["image"]))
        # 720p 竖版：高 1280、宽 720
        im720 = cv2.resize(img, (720, 1280), interpolation=cv2.INTER_AREA)
        r = process_image(im720, params=params, return_intermediates=False)
        rows.append({"id": s["id"], "scene": s["scene"], "total_ms": round(float(r.timings_ms["total_ms"]), 2),
                     "success": bool(r.success)})
    return rows


def write_csv(path, rows, fields=None):
    if not rows:
        return
    fields = fields or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in r.items()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(os.path.dirname(__file__), "..", "..", "data", "testset"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "results"))
    ap.add_argument("--ocr", action="store_true", help="运行 OCR 相关评测（较慢）")
    ap.add_argument("--sens", action="store_true", help="运行动态阈值参数敏感性实验（较慢）")
    ap.add_argument("--only-ocr", action="store_true", help="只运行 OCR 评测并合并已有结果")
    args = ap.parse_args()
    root = os.path.abspath(args.data)
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    gt = json.load(open(os.path.join(root, "gt.json"), encoding="utf-8"))
    params = ScanParams()

    summary_path = os.path.join(out_dir, "metrics_summary.json")
    summary = {}
    if os.path.exists(summary_path) and args.only_ocr:
        summary = json.load(open(summary_path, encoding="utf-8"))

    if not args.only_ocr:
        print("== 1. 流水线主评测 ==", flush=True)
        rows = evaluate_pipeline(gt, root, params)
        write_csv(os.path.join(out_dir, "per_sample.csv"), rows)
        summary["pipeline"] = summarize(rows)
        summary["usability_criterion"] = {"ssim_threshold": SSIM_THRESHOLD, "aspect_err_tol_pct": ASPECT_TOL,
                                          "corner_tol": "mean<=1%diag & max<=2%diag"}
        timings = [{k: r[k] for k in ("id", "scene", "preprocess_ms", "edges_ms", "corners_ms", "warp_ms",
                                      "enhance_ms", "total_ms") if k in r} for r in rows]
        write_csv(os.path.join(out_dir, "timings.csv"), timings)

        print("== 2. 四角检测消融 ==", flush=True)
        abl_rows, abl_summary = ablation_detection(gt, root, params)
        multi = summary["pipeline"]["all"]
        for nm in ["gray_canny", "gray_canny_low", "color:sat", "color:clahe", "bright_mask"]:
            abl_summary[nm]["all"] = {"n": multi["n"], "detected": abl_summary[nm]["all"]["detected"],
                                      "ok": abl_summary[nm]["all"]["ok"]}
        abl_summary["multi"] = {sc: {"n": summary["pipeline"][sc]["n"],
                                     "detected": summary["pipeline"][sc]["detected"],
                                     "ok": summary["pipeline"][sc]["accepted"]}
                                for sc in ["normal", "shadow", "clutter", "all"]}
        summary["detection_ablation"] = abl_summary
        write_csv(os.path.join(out_dir, "detection_ablation.csv"), abl_rows)

        print("== 3. 720p 耗时 ==", flush=True)
        t720 = timing_720p(gt, root, params)
        summary["timing_720p"] = {"mean_ms": round(float(np.mean([r["total_ms"] for r in t720])), 2),
                                  "median_ms": round(float(np.median([r["total_ms"] for r in t720])), 2),
                                  "max_ms": round(float(np.max([r["total_ms"] for r in t720])), 2),
                                  "success": sum(1 for r in t720 if r["success"])}
        write_csv(os.path.join(out_dir, "timings_720p.csv"), t720)

    if args.ocr:
        print("== 4. OCR 字符准确率评测 ==", flush=True)
        partial = os.path.join(out_dir, "ocr_partial.json")
        ocr_rows, ocr_summary = run_ocr_eval(gt, root, params, out_dir, partial)
        summary["ocr"] = ocr_summary
        summary["ocr_note"] = "OCR 引擎：RapidOCR (PP-OCRv3, onnxruntime)；字符准确率 = 1 - CER（去空白、转小写后的编辑距离 / 真值字符数）；table 版式不计入 OCR 统计"
        write_csv(os.path.join(out_dir, "ocr_per_sample.csv"),
                  [{"id": d["id"], "scene": d["scene"], "layout": d["layout"], "gt_len": d["gt_len"],
                    **{("acc_" + k): v for k, v in d["acc"].items()},
                    **{("dist_" + k): v for k, v in d["dist"].items()}} for d in ocr_rows])
        write_csv(os.path.join(out_dir, "ocr_summary.csv"),
                  [{"variant": v, **{sc: ocr_summary[v][sc] for sc in ["normal", "shadow", "clutter", "all"]}}
                   for v in ocr_summary])

    if args.sens:
        print("== 5. 二值化参数敏感性 ==", flush=True)
        subset = ["normal_01", "normal_02", "normal_11", "normal_07", "shadow_04", "shadow_01",
                  "shadow_09", "shadow_06", "clutter_05", "clutter_07", "clutter_10", "clutter_11"]
        sens_rows, sens_summary = sensitivity_binary(gt, root, params, subset)
        summary["sensitivity_binary"] = sens_summary
        write_csv(os.path.join(out_dir, "sensitivity_binary.csv"), sens_rows)

    json.dump(summary, open(summary_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summary.get("pipeline", {}), ensure_ascii=False, indent=1))
    print("saved ->", summary_path)


if __name__ == "__main__":
    main()