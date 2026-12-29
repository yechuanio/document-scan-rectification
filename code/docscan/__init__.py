# -*- coding: utf-8 -*-
"""docscan: 基于透视变换的文档图像矫正与增强（传统图像处理流水线）。

模块划分与开题报告的六个模块一一对应：
    io_utils     输入输出（支持中文路径）
    preprocess   预处理：缩放、灰度化、高斯滤波
    edges        边缘检测：Canny 双阈值 + 形态学连接
    corners      轮廓提取、多边形逼近、几何校验、角点排序、手动选点兜底
    perspective  透视变换：对边最大值定尺寸、单应矩阵求解与重采样
    enhance      去阴影与二值化：形态学闭运算估计背景、归一化、Otsu / 自适应阈值
    pipeline     统一接口：串联全流程并记录耗时与中间结果
    ocr          Tesseract 封装与字符准确率计算
    metrics      四角误差、SSIM、编辑距离等评价指标
"""
__version__ = "1.0.0"

from .pipeline import ScanParams, ScanResult, process_image  # noqa: F401