# -*- coding: utf-8 -*-
"""构建文档扫描测试集（测试图 + 四角/文本真值）。

按开题设定的三类场景生成 50 张测试图：
  正常光照 normal (18)、弱光/阴影 shadow (16)、杂乱背景 clutter (16)。
每张图由 5 种版式之一（中文论文页、英文论文页、课堂笔记、实习证明、报销单）
经透视畸变、旋转、背景、阴影、噪声与 JPEG 压缩后生成，并保存真值四角、干净页面与文本。

用法:
    python scripts/make_dataset.py --out ../data/testset --n 50 --seed 20261220
"""
import argparse
import json
import math
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PAGE_W, PAGE_H = 900, 1270
FONT_DIR = r"C:\Windows\Fonts"

_CN_SENTENCES = [
    "文档图像在拍摄过程中容易受到透视畸变、倾斜和光照不均等因素的影响。",
    "边缘检测是图像处理中的基本问题之一，其目的是提取图像中亮度变化明显的像素集合。",
    "高斯滤波可以在保留主要结构的同时抑制高频噪声，为后续梯度计算提供稳定的输入。",
    "Canny算子通过非极大值抑制和双阈值连接，得到单像素宽且连续的边缘。",
    "轮廓提取之后，需要利用多边形逼近将密集的边界点简化为少量顶点。",
    "几何校验能够有效剔除不符合文档形状先验的候选轮廓。",
    "透视变换描述了两个平面之间的投影映射关系，可由四对对应点唯一确定。",
    "单应矩阵共有八个自由度，通常将最后一个元素归一化为常数。",
    "为了保持文档的原始宽高比，目标图像的宽取上下两边长度的最大值。",
    "光照不均可以建模为缓慢变化的背景分量与理想反射率的乘积。",
    "形态学闭运算能够填充文字笔画之间的暗区，从而估计出纸张表面的光照分布。",
    "将原图除以背景估计图，可以在保留字符细节的同时消除阴影的影响。",
    "自适应阈值根据像素邻域的统计量确定阈值，适合处理局部亮度变化的文档。",
    "实验结果表明，所提方法在正常光照条件下具有较高的四角检测成功率。",
    "对于背景杂乱的场景，颜色通道增强与几何校验能够明显提高检测的鲁棒性。",
    "当自动检测失败时，系统回退到人工选点模式，由用户依次点击四个角点。",
    "二值化后的图像可用于光学字符识别，从而把纸质文档转换为可检索的文本。",
    "文档矫正系统的输出包括正视图、二值图以及四个角点在原图中的坐标。",
    "在弱光环境下，图像噪声增加，梯度幅值降低，边缘可能出现断裂。",
    "本文方法完全基于传统图像处理技术，不依赖训练数据，各步骤均可解释。",
    "算法首先对输入图像进行灰度化和高斯平滑，然后提取边缘并寻找轮廓。",
    "测试集覆盖正常光照、弱光阴影和杂乱背景三类典型拍摄场景。",
    "评价指标包括四角检测成功率、矫正可用率、字符准确率与单张处理耗时。",
    "实验在普通笔记本电脑上完成，输入图像统一缩放至长边一千二百八十像素。",
    "通过消融实验可以分别评估去阴影与自适应二值化对识别精度的贡献。",
    "图像几何变换可以分为平移、旋转、缩放、仿射变换和透视变换等类型。",
    "形态学操作以结构元素为基础，常用的基本运算包括腐蚀、膨胀、开运算与闭运算。",
    "在实际应用中，拍摄角度、纸张摆放和桌面颜色都会影响算法的稳定性。",
]

_EN_SENTENCES = [
    "Document images captured by mobile phones often suffer from perspective distortion and uneven illumination.",
    "Edge detection aims to locate pixels where the image brightness changes sharply.",
    "A Gaussian filter suppresses high frequency noise before the gradient is computed.",
    "The Canny detector produces thin and connected edges through non maximum suppression and hysteresis thresholding.",
    "The largest external contour usually corresponds to the boundary of the paper sheet.",
    "Polygonal approximation reduces a dense boundary to a small number of vertices.",
    "Geometric verification rejects candidate contours whose shape violates the document prior.",
    "A homography defines a projective mapping between two planes and has eight degrees of freedom.",
    "Four pairs of corresponding points are sufficient to solve for the homography matrix.",
    "The output size is determined by the maximum length of opposite sides to avoid stretching.",
    "Uneven lighting can be modeled as the product of a smooth illumination field and the surface reflectance.",
    "Morphological closing with a large kernel estimates the background illumination of the paper.",
    "Dividing the input image by the estimated background removes shadows while preserving strokes.",
    "Adaptive thresholding computes a local threshold for each pixel and handles non uniform lighting well.",
    "Experimental results show that the proposed pipeline achieves a high corner detection success rate.",
    "When automatic detection fails, the system falls back to manual selection of four corner points.",
    "The binarized image is passed to an optical character recognition engine for text extraction.",
    "The system outputs a rectified front view, a binary image and the coordinates of four corners.",
    "The test set covers three typical scenarios including normal lighting, shadows and cluttered backgrounds.",
    "Evaluation metrics include corner success rate, rectification usability, character accuracy and processing time.",
    "In this section we describe the preprocessing steps and the parameter settings used in all experiments.",
    "The rectified image is normalized by the estimated background so that shadows become almost invisible.",
    "Quantitative comparisons demonstrate that the complete pipeline improves character accuracy by over ten points.",
    "Future work will consider curved pages and a fully automatic quality assessment module.",
]

_TITLES_CN = [
    "基于边缘检测的文档图像分割方法研究",
    "传统图像处理在文档矫正中的应用",
    "基于形态学的光照不均校正方法",
    "数字图像去噪算法的比较研究",
    "基于透视变换的票据图像矫正",
]


def _font(name, size):
    path = os.path.join(FONT_DIR, name)
    return ImageFont.truetype(path, size)


def _new_page():
    return Image.new("RGB", (PAGE_W, PAGE_H), (251, 250, 246))


def _wrap(draw, text, font, max_width):
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=font) <= max_width:
            cur += ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def _draw_paragraph(draw, x, y, text, font, max_width=760, line_h=40, fill=(28, 28, 28), indent=0):
    if indent:
        draw.text((x + indent, y), "", font=font, fill=fill)
    lines = _wrap(draw, text, font, max_width - indent)
    for i, ln in enumerate(lines):
        draw.text((x + (indent if i == 0 else 0), y), ln, font=font, fill=fill)
        y += line_h
    return y


def _pick_sentences(rng, pool, k):
    idx = rng.choice(len(pool), size=k, replace=False)
    return [pool[i] for i in idx]


def page_zh_paper(rng):
    img = _new_page()
    d = ImageDraw.Draw(img)
    f_title = _font("simhei.ttf", 34)
    f_auth = _font("simsun.ttc", 19)
    f_body = _font("simsun.ttc", 22)
    f_head = _font("simhei.ttf", 25)
    y = 86
    title = str(rng.choice(_TITLES_CN))
    d.text((PAGE_W / 2, y), title, font=f_title, anchor="ma", fill=(20, 20, 20))
    y += 62
    authors = "中南大学自动化学院  智能2402  " + str(rng.choice(["李奕初  刘康龙", "张明  王雪", "陈晨  赵阳"]))
    d.text((PAGE_W / 2, y), authors, font=f_auth, anchor="ma", fill=(70, 70, 70))
    y += 52
    texts = [title, authors]
    sent = _pick_sentences(rng, _CN_SENTENCES, 10)
    abs_txt = "摘  要：" + "".join(sent[:2])
    y = _draw_paragraph(d, 70, y, abs_txt, f_body, 760, 38, indent=0)
    texts.append(abs_txt)
    y += 14
    keys = "关键词：文档图像  透视变换  边缘检测  自适应阈值"
    y = _draw_paragraph(d, 70, y, keys, f_body, 760, 38)
    texts.append(keys)
    y += 18
    d.text((70, y), "1  引言", font=f_head, fill=(20, 20, 20))
    texts.append("1  引言")
    y += 44
    p1 = "".join(sent[2:5])
    y = _draw_paragraph(d, 70, y, p1, f_body, 760, 40, indent=44)
    texts.append(p1)
    y += 12
    d.text((70, y), "2  方法原理", font=f_head, fill=(20, 20, 20))
    texts.append("2  方法原理")
    y += 44
    p2 = "".join(sent[5:9])
    y = _draw_paragraph(d, 70, y, p2, f_body, 760, 40, indent=44)
    texts.append(p2)
    y += 10
    if y < 1080:
        p3 = "".join(sent[9:10])
        y = _draw_paragraph(d, 70, y, p3, f_body, 760, 40, indent=44)
        texts.append(p3)
    return img, "\n".join(texts)


def page_en_paper(rng):
    img = _new_page()
    d = ImageDraw.Draw(img)
    f_title = _font("timesbd.ttf", 27)
    f_auth = _font("times.ttf", 20)
    f_body = _font("times.ttf", 22)
    f_head = _font("timesbd.ttf", 24)
    en_titles = [
        "Document Image Rectification via Perspective Transform",
        "Shadow Removal and Adaptive Binarization for Documents",
        "A Classical Pipeline for Mobile Document Enhancement",
    ]
    title = str(rng.choice(en_titles))
    y = 88
    d.text((PAGE_W / 2, y), title, font=f_title, anchor="ma", fill=(20, 20, 20))
    y += 74
    auth = "School of Automation, Central South University"
    d.text((PAGE_W / 2, y), auth, font=f_auth, anchor="ma", fill=(70, 70, 70))
    y += 58
    texts = [title, auth]
    sent = _pick_sentences(rng, _EN_SENTENCES, 11)
    abs_txt = "Abstract. " + " ".join(sent[:3])
    y = _draw_paragraph(d, 66, y, abs_txt, f_body, 768, 36)
    texts.append(abs_txt)
    y += 16
    d.text((66, y), "1. Introduction", font=f_head, fill=(20, 20, 20))
    texts.append("1. Introduction")
    y += 44
    p1 = " ".join(sent[3:7])
    y = _draw_paragraph(d, 66, y, p1, f_body, 768, 36, indent=40)
    texts.append(p1)
    y += 14
    d.text((66, y), "2. Proposed Pipeline", font=f_head, fill=(20, 20, 20))
    texts.append("2. Proposed Pipeline")
    y += 44
    p2 = " ".join(sent[7:11])
    y = _draw_paragraph(d, 66, y, p2, f_body, 768, 36, indent=40)
    texts.append(p2)
    return img, "\n".join(texts)


def page_note(rng):
    img = _new_page()
    d = ImageDraw.Draw(img)
    f_title = _font("simhei.ttf", 36)
    f_sub = _font("simsun.ttc", 21)
    f_head = _font("simhei.ttf", 25)
    f_body = _font("simsun.ttc", 23)
    f_times = _font("times.ttf", 24)
    y = 80
    d.text((PAGE_W / 2, y), "课  堂  笔  记", font=f_title, anchor="ma", fill=(20, 20, 20))
    y += 66
    sub = "姓名：李奕初        学号：8207241825        日期：2026 年 11 月 18 日"
    d.text((70, y), sub, font=f_sub, fill=(65, 65, 65))
    texts = ["课  堂  笔  记", sub]
    y += 58
    d.line((70, y, PAGE_W - 70, y), fill=(120, 120, 120), width=2)
    y += 26
    d.text((70, y), "一、边缘检测的基本步骤", font=f_head, fill=(20, 20, 20))
    texts.append("一、边缘检测的基本步骤")
    y += 46
    sent = _pick_sentences(rng, _CN_SENTENCES, 8)
    for i in range(3):
        line = f"{i + 1}. {sent[i]}"
        y = _draw_paragraph(d, 70, y, line, f_body, 760, 38)
        texts.append(line)
    y += 8
    f1 = "G(x, y) = sqrt(Gx^2 + Gy^2)"
    f2 = "theta = arctan(Gy / Gx)"
    for fml in (f1, f2):
        d.text((PAGE_W / 2, y), fml, font=f_times, anchor="ma", fill=(20, 20, 20))
        texts.append(fml)
        y += 46
    y += 6
    d.text((70, y), "二、透视变换", font=f_head, fill=(20, 20, 20))
    texts.append("二、透视变换")
    y += 46
    line4 = f"4. {sent[3]}"
    y = _draw_paragraph(d, 70, y, line4, f_body, 760, 38)
    texts.append(line4)
    f3 = "[x', y', w']^T = H * [x, y, 1]^T"
    d.text((PAGE_W / 2, y + 4), f3, font=f_times, anchor="ma", fill=(20, 20, 20))
    texts.append(f3)
    y += 56
    line5 = f"5. {sent[4]}"
    y = _draw_paragraph(d, 70, y, line5, f_body, 760, 38)
    texts.append(line5)
    line6 = f"6. {sent[5]}"
    y = _draw_paragraph(d, 70, y, line6, f_body, 760, 38)
    texts.append(line6)
    y += 14
    d.text((70, y), "三、课后思考", font=f_head, fill=(20, 20, 20))
    texts.append("三、课后思考")
    y += 46
    for i, s in enumerate(sent[6:8]):
        line = f"({i + 1}) {s}"
        y = _draw_paragraph(d, 70, y, line, f_body, 760, 38)
        texts.append(line)
    return img, "\n".join(texts)


def page_form(rng):
    img = _new_page()
    d = ImageDraw.Draw(img)
    f_title = _font("simhei.ttf", 46)
    f_body = _font("simsun.ttc", 25)
    f_small = _font("simsun.ttc", 21)
    y = 120
    d.text((PAGE_W / 2, y), "实  习  证  明", font=f_title, anchor="ma", fill=(20, 20, 20))
    y += 100
    texts = ["实  习  证  明"]
    name = str(rng.choice(["张明", "王雪", "陈晨", "赵阳"]))
    month = int(rng.integers(1, 9))
    paras = [
        f"兹证明 {name} 同学系中南大学自动化学院人工智能专业本科生，",
        f"于 2026 年 {month} 月至 2026 年 {month + 1} 月在我单位参加生产实习。",
        "实习期间，该同学工作认真负责，能够按时完成各项任务，",
        "表现出良好的专业素养和团队协作精神。",
        "特此证明。",
    ]
    for i, p in enumerate(paras):
        d.text((86, y), p, font=f_body, fill=(25, 25, 25))
        texts.append(p)
        y += 58
    y += 70
    d.text((520, y), "中南大学自动化学院", font=f_body, fill=(25, 25, 25))
    texts.append("中南大学自动化学院")
    y += 54
    d.text((520, y), "2026 年 12 月 20 日", font=f_body, fill=(25, 25, 25))
    texts.append("2026 年 12 月 20 日")
    # 红色公章
    cx, cy, r = 620, y + 40, 86
    red = (206, 44, 44)
    for w in (5, 2):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=red, width=w)
    star = []
    for k in range(10):
        ang = -math.pi / 2 + k * math.pi / 5
        rad = 20 if k % 2 == 0 else 9
        star.append((cx + rad * math.cos(ang), cy - 8 + rad * math.sin(ang)))
    d.polygon(star, fill=red)
    d.text((cx, cy + 34), "实习专用章", font=f_small, anchor="mm", fill=red)
    texts.append("实习专用章")
    return img, "\n".join(texts)


def page_table(rng):
    img = _new_page()
    d = ImageDraw.Draw(img)
    f_title = _font("simhei.ttf", 40)
    f_info = _font("simsun.ttc", 22)
    f_cell = _font("simsun.ttc", 21)
    f_head = _font("simhei.ttf", 21)
    y = 84
    d.text((PAGE_W / 2, y), "差 旅 费 报 销 单", font=f_title, anchor="ma", fill=(20, 20, 20))
    y += 74
    info = f"报销人：{rng.choice(['李华', '刘洋', '周婷'])}        部门：研发部        日期：2026-11-{int(rng.integers(10, 28))}"
    d.text((70, y), info, font=f_info, fill=(30, 30, 30))
    y += 46
    cols = [110, 230, 110, 110, 110, 110]
    heads = ["日期", "出差事由", "交通费", "住宿费", "餐费", "合计"]
    x0, row_h = 70, 62
    x = x0
    for i, h in enumerate(heads):
        d.rectangle((x, y, x + cols[i], y + row_h), outline=(30, 30, 30), width=2)
        d.text((x + cols[i] / 2, y + row_h / 2), h, font=f_head, anchor="mm", fill=(20, 20, 20))
        x += cols[i]
    rows = [
        ("11-02", "项目调研", "86", "0", "45"),
        ("11-05", "学术会议", "240", "380", "120"),
        ("11-09", "设备采购", "64", "0", "38"),
        ("11-13", "合作交流", "128", "0", "66"),
        ("11-18", "现场测试", "96", "260", "52"),
        ("11-22", "资料收集", "42", "0", "30"),
    ]
    for r, row in enumerate(rows):
        y += row_h
        total = int(row[2]) + int(row[3]) + int(row[4])
        vals = [row[0], row[1], row[2], row[3], row[4], str(total)]
        x = x0
        for i, v in enumerate(vals):
            d.rectangle((x, y, x + cols[i], y + row_h), outline=(40, 40, 40), width=1)
            d.text((x + cols[i] / 2, y + row_h / 2), v, font=f_cell, anchor="mm", fill=(25, 25, 25))
            x += cols[i]
    y += row_h
    x = x0
    d.rectangle((x, y, x + cols[0] + cols[1], y + row_h), outline=(30, 30, 30), width=2)
    d.text((x + (cols[0] + cols[1]) / 2, y + row_h / 2), "合计金额（元）", font=f_head, anchor="mm", fill=(20, 20, 20))
    x += cols[0] + cols[1]
    d.rectangle((x, y, x + sum(cols[2:]), y + row_h), outline=(30, 30, 30), width=2)
    d.text((x + sum(cols[2:]) / 2, y + row_h / 2), "壹仟柒佰伍拾壹元整", font=f_cell, anchor="mm", fill=(20, 20, 20))
    y += row_h + 60
    tail = "备注：以上费用均附有正式发票，经手人签字：__________"
    d.text((70, y), tail, font=f_info, fill=(30, 30, 30))
    return img, "差旅费报销单\n" + info + "\n" + tail


LAYOUTS = {
    "zh_paper": page_zh_paper,
    "en_paper": page_en_paper,
    "note": page_note,
    "form": page_form,
    "table": page_table,
}


# ----------------------------------------------------------------------------
# 场景生成
# ----------------------------------------------------------------------------
def _bgr(rgb):
    return np.array([rgb[2], rgb[1], rgb[0]], dtype=np.float32)


def _make_background(rng, w, h, scene, avoid_mask=None):
    palettes = {
        "normal": [(198, 180, 152), (168, 143, 112), (206, 200, 188), (148, 128, 104), (182, 172, 158)],
        "shadow": [(198, 180, 152), (172, 148, 118), (204, 198, 186), (156, 136, 112)],
        "clutter": [(204, 190, 166), (214, 208, 196), (190, 176, 156), (224, 220, 210), (176, 162, 142)],
    }
    rgb = np.array(palettes[scene][int(rng.integers(0, len(palettes[scene])))], dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = rng.uniform(0, 2 * np.pi)
    t = np.cos(ang) * xx / w + np.sin(ang) * yy / h
    t = (t - t.min()) / (t.max() - t.min() + 1e-6)
    grad = rng.uniform(0.86, 1.10)
    base = rgb[None, None, :] * (grad * (1 - t) + (1.0 / grad) * t)[..., None]
    # 木纹/织物纹理
    if rng.random() < 0.85:
        freq = rng.uniform(0.010, 0.030) if scene != "clutter" else rng.uniform(0.02, 0.06)
        amp = rng.uniform(3.5, 8.0) if scene != "clutter" else rng.uniform(5.0, 12.0)
        phase = rng.uniform(0, 6.28)
        stripes = np.sin((xx * np.cos(ang) + yy * np.sin(ang)) * freq + phase
                         + 2.2 * np.sin(yy * 0.006 + xx * 0.003))
        base = base + stripes[..., None] * amp * np.array([1.0, 0.86, 0.68], dtype=np.float32)
    # 轻微暗角
    r2 = ((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2
    base = base * (1 - rng.uniform(0.03, 0.09) * r2)[..., None]
    base = base + rng.normal(0, rng.uniform(2.0, 4.5), (h, w, 1)).astype(np.float32)
    bg = np.clip(base, 0, 255).astype(np.uint8)
    bg = bg[:, :, ::-1].copy()  # RGB -> BGR
    if scene == "clutter":
        bg = _draw_clutter(rng, bg, avoid_mask)
    return bg


def _draw_clutter(rng, bg, avoid_mask=None):
    """在背景上绘制文具、书本、便签等干扰物。

    为避免干扰物与文档边界粘连（导致文档边界被“合并”成物体外轮廓，
    真值角点不再对应可见边界），所有干扰物必须与文档区域保持至少
    ``margin`` 像素间距，且不使用与纸张接近的浅白色。
    """
    h, w = bg.shape[:2]
    colors = [(190, 60, 50), (48, 84, 160), (230, 180, 40), (60, 140, 90), (40, 40, 46),
              (210, 120, 50), (120, 70, 150), (150, 60, 80), (70, 110, 130), (200, 90, 60)]
    overlay = bg.copy()
    n_obj = int(rng.integers(5, 10))
    margin = 20
    if avoid_mask is not None:
        avoid = cv2.dilate(avoid_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margin + 1, 2 * margin + 1)))
    else:
        avoid = None
    placed = 0
    for _ in range(n_obj * 6):
        if placed >= n_obj:
            break
        kind = int(rng.integers(0, 4))
        color = colors[int(rng.integers(0, len(colors)))]
        color = (color[2], color[1], color[0])
        cx = float(rng.choice([rng.uniform(0.02, 0.24), rng.uniform(0.76, 0.98)])) * w
        cy = rng.uniform(0.06, 0.94) * h
        tmp = overlay.copy()
        if kind == 0:  # 书本/笔记本
            bw = rng.uniform(110, 260); bh = rng.uniform(150, 360)
            ang = rng.uniform(-25, 25)
            box = cv2.boxPoints(((cx, cy), (bw, bh), ang)).astype(np.int32)
            cv2.fillConvexPoly(tmp, box, color)
            inner = cv2.boxPoints(((cx, cy), (bw * 0.86, bh * 0.9), ang)).astype(np.int32)
            cv2.polylines(tmp, [inner], True, tuple(int(c * 0.75) for c in color), 2)
        elif kind == 1:  # 笔
            L = rng.uniform(220, 420)
            ang = rng.uniform(0, math.pi)
            p1 = (int(cx - L * math.cos(ang)), int(cy - L * math.sin(ang)))
            p2 = (int(cx + L * math.cos(ang)), int(cy + L * math.sin(ang)))
            cv2.line(tmp, p1, p2, color, int(rng.integers(7, 13)), cv2.LINE_AA)
            cv2.circle(tmp, p2, 6, (30, 30, 30), -1)
        elif kind == 2:  # 便签
            s = rng.uniform(90, 180)
            ang = rng.uniform(-30, 30)
            box = cv2.boxPoints(((cx, cy), (s, s), ang)).astype(np.int32)
            cv2.fillConvexPoly(tmp, box, color)
            inner = cv2.boxPoints(((cx, cy), (s * 0.8, s * 0.8), ang)).astype(np.int32)
            cv2.polylines(tmp, [inner], True, tuple(int(c * 0.78) for c in color), 2)
        else:  # 杯子/圆形物体
            r = int(rng.uniform(45, 95))
            cv2.circle(tmp, (int(cx), int(cy)), r, color, -1)
            cv2.circle(tmp, (int(cx), int(cy)), int(r * 0.72), tuple(min(255, int(c * 1.15)) for c in color), -1)
        if avoid is not None:
            diff = cv2.absdiff(tmp, overlay).max(axis=2) > 0
            if np.any(diff & (avoid > 0)):
                continue
        overlay = tmp
        placed += 1
    # 随机纹理线条（桌垫纹理）
    for _ in range(int(rng.integers(4, 10))):
        y = int(rng.integers(0, h)); x1 = int(rng.integers(0, w // 2)); x2 = int(rng.integers(w // 2, w))
        col = int(rng.integers(70, 200))
        cv2.line(overlay, (x1, y), (x2, y), (col, col, col), 1, cv2.LINE_AA)
    # 轻微模糊，接近手持拍摄的景深效果
    overlay = cv2.GaussianBlur(overlay, (0, 0), rng.uniform(0.6, 1.4))
    return overlay


def _interior_angles(pts):
    angs = []
    for i in range(4):
        p0 = pts[(i - 1) % 4]; p1 = pts[i]; p2 = pts[(i + 1) % 4]
        v1 = p0 - p1; v2 = p2 - p1
        c = np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9)
        angs.append(math.degrees(math.acos(np.clip(c, -1, 1))))
    return angs


def _sample_quad(rng, w, h, scene):
    best = None
    for _ in range(400):
        if scene == "clutter":
            ph = rng.uniform(0.58, 0.78) * h
        else:
            ph = rng.uniform(0.70, 0.86) * h
        pw = ph * (PAGE_W / PAGE_H) * rng.uniform(0.96, 1.04)
        topf = rng.uniform(0.74, 1.0); botf = rng.uniform(0.74, 1.0)
        if rng.random() < 0.5:
            topf = 1.0
        else:
            botf = 1.0
        hw_t = pw / 2 * topf; hw_b = pw / 2 * botf
        pts = np.array([[-hw_t, -ph / 2], [hw_t, -ph / 2], [hw_b, ph / 2], [-hw_b, ph / 2]], dtype=np.float32)
        theta = math.radians(rng.uniform(-15, 15))
        R = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]], dtype=np.float32)
        pts = pts @ R.T
        pts += rng.normal(0, 0.010 * pw, pts.shape).astype(np.float32)
        cx = w / 2 + rng.uniform(-0.05, 0.05) * w
        cy = h / 2 + rng.uniform(-0.04, 0.04) * h
        pts = pts + np.array([cx, cy], dtype=np.float32)
        if pts[:, 0].min() < 12 or pts[:, 1].min() < 12 or pts[:, 0].max() > w - 12 or pts[:, 1].max() > h - 12:
            continue
        if not cv2.isContourConvex(pts.reshape(-1, 1, 2)):
            continue
        area = cv2.contourArea(pts)
        ratio = area / (w * h)
        lo, hi = (0.26, 0.55) if scene == "clutter" else (0.38, 0.68)
        if not (lo <= ratio <= hi):
            continue
        angs = _interior_angles(pts)
        if min(angs) < 55 or max(angs) > 125:
            continue
        best = pts
        break
    if best is None:
        raise RuntimeError("failed to sample quad")
    return best


def _make_illumination(rng, w, h):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = rng.uniform(0, 2 * np.pi)
    t = np.cos(ang) * xx / w + np.sin(ang) * yy / h
    t = (t - t.min()) / (t.max() - t.min() + 1e-6)
    gmin = rng.uniform(0.42, 0.66)
    illum = 1 - (1 - gmin) * t
    for _ in range(int(rng.integers(1, 3))):
        cx = rng.uniform(0.15, 0.85) * w; cy = rng.uniform(0.15, 0.85) * h
        bw = rng.uniform(90, 210); bl = rng.uniform(520, 1150)
        ang2 = rng.uniform(0, np.pi)
        mask = np.zeros((h, w), np.float32)
        box = cv2.boxPoints(((cx, cy), (bl, bw), math.degrees(ang2))).astype(np.int32)
        cv2.fillConvexPoly(mask, box, 1.0)
        mask = cv2.GaussianBlur(mask, (0, 0), rng.uniform(24, 42))
        illum *= (1 - rng.uniform(0.20, 0.40) * mask)
    # 一团柔和的手机/手部投影
    if rng.random() < 0.8:
        mask = np.zeros((h, w), np.float32)
        cx = rng.uniform(0.2, 0.8) * w; cy = rng.uniform(0.7, 0.95) * h
        cv2.ellipse(mask, (int(cx), int(cy)), (int(rng.uniform(220, 380)), int(rng.uniform(150, 260))),
                    rng.uniform(-20, 20), 0, 360, 1.0, -1)
        mask = cv2.GaussianBlur(mask, (0, 0), rng.uniform(35, 55))
        illum *= (1 - rng.uniform(0.18, 0.32) * mask)
    return np.clip(illum, 0.28, 1.0)


def compose_photo(page_bgr_rgb, quad, scene, rng, w=1200, h=1600, blur=None, sigma=None, quality=None):
    """把 RGB 干净页面按 quad 贴合到桌面背景上，返回 BGR uint8 图像。"""
    page_bgr = page_bgr_rgb[:, :, ::-1].astype(np.float32)
    ph, pw = page_bgr.shape[:2]
    quad_px = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(quad_px, quad.astype(np.int32), 255)
    bg = _make_background(rng, w, h, scene, avoid_mask=quad_px).astype(np.float32)
    src = np.float32([[0, 0], [pw - 1, 0], [pw - 1, ph - 1], [0, ph - 1]])
    Hm = cv2.getPerspectiveTransform(src, quad.astype(np.float32))
    warped = cv2.warpPerspective(page_bgr, Hm, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    mask = cv2.warpPerspective(np.full((ph, pw), 255, np.uint8), Hm, (w, h), flags=cv2.INTER_LINEAR)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 0.7)[..., None]
    # 纸张投影
    shadow = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 9.0)
    Mshift = np.float32([[1, 0, 9], [0, 1, 11]])
    shadow = cv2.warpAffine(shadow, Mshift, (w, h))
    bg = bg * (1 - 0.25 * shadow[..., None])
    gain = rng.uniform(0.95, 1.02)
    img = bg * (1 - alpha) + warped * gain * alpha
    if scene == "shadow":
        img = img * _make_illumination(rng, w, h)[..., None]
    else:
        # 正常光照下也有轻微光照渐变
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        ang = rng.uniform(0, 2 * np.pi)
        t = (np.cos(ang) * xx / w + np.sin(ang) * yy / h)
        t = (t - t.min()) / (t.max() - t.min() + 1e-6)
        img = img * (1 - rng.uniform(0.06, 0.16) * t)[..., None]
    if blur is None:
        blur = rng.uniform(0.25, 0.75)
    img = cv2.GaussianBlur(img, (0, 0), blur)
    if sigma is None:
        sigma = rng.uniform(2.0, 4.5)
    img = img + rng.normal(0, sigma, img.shape).astype(np.float32)
    img = np.clip(img, 0, 255).astype(np.uint8)
    if quality is None:
        quality = int(rng.integers(74, 92))
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    assert ok
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "data", "testset"))
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--w", type=int, default=1200)
    ap.add_argument("--h", type=int, default=1600)
    args = ap.parse_args()
    out_dir = os.path.abspath(args.out)
    img_dir = os.path.join(out_dir, "images")
    clean_dir = os.path.join(out_dir, "clean")
    os.makedirs(img_dir, exist_ok=True)
    os.makedirs(clean_dir, exist_ok=True)
    rng = np.random.default_rng(args.seed)

    plan = [("normal", 18), ("shadow", 16), ("clutter", 16)]
    layouts = ["zh_paper", "en_paper", "note", "form", "table"]
    records = []
    for scene, count in plan:
        order = list(layouts)
        seq = [order[i % len(order)] for i in range(count)]
        rng.shuffle(seq)
        for i, layout in enumerate(seq):
            sid = f"{scene}_{i + 1:02d}"
            page, text = LAYOUTS[layout](rng)
            clean_path = os.path.join(clean_dir, sid + ".png")
            page.save(clean_path)
            page_rgb = np.array(page)
            quad = _sample_quad(rng, args.w, args.h, scene)
            photo = compose_photo(page_rgb, quad, scene, rng, args.w, args.h)
            photo_path = os.path.join(img_dir, sid + ".jpg")
            ok, buf = cv2.imencode(".jpg", photo, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
            assert ok
            buf.tofile(photo_path)
            records.append({
                "id": sid,
                "scene": scene,
                "layout": layout,
                "ocr_eval": layout != "table",
                "image": f"images/{sid}.jpg",
                "clean": f"clean/{sid}.png",
                "width": args.w,
                "height": args.h,
                "corners": [[round(float(x), 2), round(float(y), 2)] for x, y in quad],
                "text": text,
            })
            print(sid, layout, "area_ratio=%.3f" % (cv2.contourArea(quad) / (args.w * args.h)))

    with open(os.path.join(out_dir, "gt.json"), "w", encoding="utf-8") as f:
        json.dump({"seed": args.seed, "size": [args.w, args.h], "samples": records}, f, ensure_ascii=False, indent=1)
    print("saved", len(records), "samples to", out_dir)


if __name__ == "__main__":
    main()