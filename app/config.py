"""환경 변수 설정. 로컬에서는 .env 파일에서 읽는다 (.env는 커밋하지 않는다)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    deepl_api_key: str | None
    target_lang: str


def get_settings() -> Settings:
    return Settings(
        deepl_api_key=os.getenv("DEEPL_API_KEY") or None,
        target_lang=(os.getenv("TRANSLATION_TARGET_LANG") or "ko").lower(),
    )
