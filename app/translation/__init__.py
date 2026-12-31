from __future__ import annotations

from app.config import Settings
from app.translation.azure import AzureTranslator
from app.translation.base import Translated, TranslationError, Translator
from app.translation.deepl import DeepLTranslator
from app.translation.fallback import FallbackTranslator, translate_detailed
from app.translation.google import GoogleTranslator
from app.usage import Meter

__all__ = [
    "FallbackTranslator",
    "Translated",
    "TranslationError",
    "Translator",
    "build_translator",
    "translate_detailed",
]

# 키가 있는 엔진만, 이 순서대로 쓴다: 한도가 가장 큰 Azure가 기본이고 나머지는 예비.
ENGINE_ORDER = ("azure", "deepl", "google")


def build_translator(settings: Settings, meter: Meter | None = None) -> Translator | None:
    """설정된 키로 번역 엔진을 만든다. 키가 하나도 없으면 None (원문만 보여준다).

    번역 결과를 사용자끼리 공유하는 캐시는 두지 않는다 (번역본 재배포 문제).
    같은 링크 안에서 번역한 문장은 링크에 저장해 다시 번역하지 않는다.
    """
    available: dict[str, Translator] = {}
    if settings.azure_translator_key:
        available["azure"] = AzureTranslator(
            settings.azure_translator_key, settings.azure_translator_region, meter=meter
        )
    if settings.deepl_api_key:
        available["deepl"] = DeepLTranslator(settings.deepl_api_key, meter=meter)
    if settings.google_translate_api_key:
        available["google"] = GoogleTranslator(settings.google_translate_api_key, meter=meter)

    engines = [available[name] for name in ENGINE_ORDER if name in available]
    if not engines:
        return None
    return FallbackTranslator(engines)
