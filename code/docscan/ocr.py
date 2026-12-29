# -*- coding: utf-8 -*-
"""OCR 封装：用于统计字符准确率（1 − CER）。

默认引擎为 RapidOCR（PP-OCRv3 轻量模型，ONNX Runtime 离线推理，中英文混排），
同时保留 Tesseract 封装（若本机安装了 tesseract.exe 可切换 engine="tesseract"）。
"""
import os
import shutil

import cv2
import numpy as np

_CANDIDATE_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    os.path.expandvars(r"%USERPROFILE%\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"),
]

_RAPID = {"engine": None, "patched": False}
_RAPID_DEFAULT_THREADS = 2


def find_tesseract():
    """返回可用的 tesseract.exe 路径；找不到返回 None。"""
    env = os.environ.get("TESSERACT_CMD")
    candidates = ([env] if env else []) + [shutil.which("tesseract")] + _CANDIDATE_PATHS
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def available(engine="rapidocr"):
    if engine == "tesseract":
        return find_tesseract() is not None
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _patch_ort_threads():
    """限制 ONNX Runtime 线程数（默认按逻辑核数开线程，在 32 核机器上会造成严重争用）。"""
    if _RAPID["patched"]:
        return
    from rapidocr_onnxruntime import utils as _ru
    orig_is = _ru.InferenceSession

    def _is(*args, **kwargs):
        so = kwargs.get("sess_options")
        if so is not None:
            so.intra_op_num_threads = _RAPID_DEFAULT_THREADS
            so.inter_op_num_threads = 1
        return orig_is(*args, **kwargs)

    _ru.InferenceSession = _is
    _RAPID["patched"] = True


def get_rapid_engine(threads=None):
    """构造并缓存 RapidOCR 引擎。"""
    if _RAPID["engine"] is None:
        _patch_ort_threads()
        from rapidocr_onnxruntime import RapidOCR
        _RAPID["engine"] = RapidOCR()
    return _RAPID["engine"]


def ocr_text_rapid(image):
    """RapidOCR 识别：按检测框顺序拼接文本行。"""
    eng = get_rapid_engine()
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.dtype != np.uint8:
        image = np.clip(image, 0, 255).astype(np.uint8)
    res, _ = eng(np.ascontiguousarray(image))
    if not res:
        return ""
    return "\n".join(str(item[1]) for item in res)


def ocr_text_tesseract(image, lang="chi_sim+eng", psm=3, oem=3):
    """Tesseract 识别（备选引擎）。"""
    import pytesseract
    cmd = find_tesseract()
    if cmd is None:
        raise RuntimeError("未找到 Tesseract 可执行文件，请安装 Tesseract-OCR 或设置环境变量 TESSERACT_CMD")
    pytesseract.pytesseract.tesseract_cmd = cmd
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if image.dtype != "uint8":
        image = image.astype("uint8")
    cfg = f"--oem {int(oem)} --psm {int(psm)} -c preserve_interword_spaces=1"
    return pytesseract.image_to_string(image, lang=lang, config=cfg)


def ocr_text(image, engine="rapidocr", **kwargs):
    """统一 OCR 入口：engine ∈ {"rapidocr", "tesseract"}。"""
    if engine == "rapidocr":
        return ocr_text_rapid(image)
    return ocr_text_tesseract(image, **kwargs)