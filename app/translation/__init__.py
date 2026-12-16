from __future__ import annotations

from app.config import Settings
from app.translation.base import TranslationError, Translator
from app.translation.cache import CachedTranslator
from app.translation.deepl import DeepLTranslator

__all__ = ["CachedTranslator", "TranslationError", "Translator", "build_translator"]


def build_translator(settings: Settings) -> Translator | None:
    """설정에 맞는 번역 엔진을 만든다. 키가 없으면 None (원문만 보여준다)."""
    if settings.deepl_api_key:
        return CachedTranslator(DeepLTranslator(settings.deepl_api_key))
    return None
