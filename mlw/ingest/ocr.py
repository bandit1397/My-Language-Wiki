"""그림에서 글자 읽기 (RapidOCR, CPU). 모델은 함께 배포하며 내려받지 않는다."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ..core import hardware
from ..core.lowmemory import LowMemory
from .extract import ExtractError

KOREAN_MODEL = "korean_PP-OCRv5_rec_mobile.onnx"
NEED_GB = 0.7  # 측정한 최대 사용량은 약 0.4GB
_SURE, _DROP = 0.95, 0.5
_engines = None


class OcrLowMemory(ExtractError, LowMemory):
    """설치 점검은 실패가 아니라 건너뜀으로 적는다."""


def korean_model() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "dictdata"
    return base / "ocr" / KOREAN_MODEL


def _load():
    global _engines
    if _engines is None:
        if hardware.available_ram_gb() < NEED_GB:
            raise OcrLowMemory("메모리가 부족해 글자 인식을 하지 않았습니다. 다른 프로그램을 닫고 다시 시도해 주세요.")
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        from rapidocr import LangRec, OCRVersion, RapidOCR
        base = {"Global.log_level": "error", "Global.text_score": 0.0,
                "EngineConfig.onnxruntime.intra_op_num_threads": max(1, min(4, (os.cpu_count() or 2) - 1))}
        general = RapidOCR(params=base)
        korean = None
        if korean_model().exists():
            korean = RapidOCR(params={**base, "Rec.model_path": str(korean_model()), "Rec.lang_type": LangRec.KOREAN,
                                      "Rec.ocr_version": OCRVersion.PPOCRV5})
        _engines = general, korean
    return _engines


def unload() -> None:
    global _engines
    _engines = None


def recognize(image, cancelled=lambda: False) -> str:
    """영어·일본어·중국어 모델로 읽고, 자신 없는 줄은 한국어 모델로 다시 읽어 더 나은 쪽을 쓴다."""
    import numpy as np
    from rapidocr.utils.process_img import get_rotate_crop_image
    general, korean = _load()
    pixels = np.asarray(image.convert("RGB"))[:, :, ::-1]
    # 한 번에 읽히면 기본 모델이 못 읽은 한국어 줄이 결과에서 사라지므로, 줄을 먼저 찾고 하나씩 읽는다
    found = general(pixels, use_det=True, use_cls=False, use_rec=False)
    if found.boxes is None:
        return ""

    def read(engine, line) -> tuple[str, float]:
        # RapidOCR 은 앞 호출의 설정을 기억하므로 세 값을 늘 모두 준다
        result = engine(line, use_det=False, use_cls=False, use_rec=True)
        return (result.txts[0], float(result.scores[0])) if result.txts else ("", 0.0)

    rows: list[tuple[float, float, float, str]] = []
    for box in found.boxes:
        if cancelled():
            break
        line = np.ascontiguousarray(get_rotate_crop_image(pixels, box.astype(np.float32)))
        text, score = read(general, line)
        if korean is not None and (score < _SURE or not text.strip()):
            again, again_score = read(korean, line)
            if again_score > score or not text.strip():
                text, score = again, again_score
        if score >= _DROP and text.strip():
            rows.append((float(box[:, 1].min()), float(box[:, 1].max()), float(box[:, 0].min()), text.strip()))
    lines: list[list] = []
    for top, bottom, left, text in sorted(rows):
        middle = (top + bottom) / 2
        if lines and lines[-1][0] <= middle <= lines[-1][1] and (bottom - top) < 2 * (lines[-1][1] - lines[-1][0]):
            lines[-1][2].append((left, text))
        else:
            lines.append([top, bottom, [(left, text)]])
    return "\n".join("  ".join(t for _, t in sorted(x[2])) for x in lines)
