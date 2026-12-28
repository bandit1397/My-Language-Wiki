from __future__ import annotations

from ..db.dictionary import Dictionary
from . import chinese, english, japanese
from .base import Analysis

_ENGINES = {"ja": japanese.analyze, "zh": chinese.analyze, "en": english.analyze}


def analyze(sentence: str, language: str, words: Dictionary) -> Analysis:
    """한 문장을 분석한다. 한국어 등 지원하지 않는 언어는 ValueError."""
    if language not in _ENGINES:
        raise ValueError(language)
    return _ENGINES[language](sentence[:1000], words)
