"""환경 변수 설정. 로컬에서는 .env 파일에서 읽는다 (.env는 커밋하지 않는다)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

# docker-compose.yml의 로컬 PostgreSQL
DEFAULT_DATABASE_URL = "postgresql+psycopg://translator:translator@localhost:5432/translator"


@dataclass(frozen=True)
class Settings:
    target_lang: str = "ko"
    azure_translator_key: str | None = None
    azure_translator_region: str | None = None
    deepl_api_key: str | None = None
    google_translate_api_key: str | None = None
    azure_speech_key: str | None = None
    azure_speech_region: str | None = None
    admin_emails: frozenset[str] = frozenset()
    quota_token_sha256: str | None = None
    database_url: str = DEFAULT_DATABASE_URL


def _env(name: str) -> str | None:
    return (os.getenv(name) or "").strip() or None


def get_settings() -> Settings:
    return Settings(
        target_lang=(_env("TRANSLATION_TARGET_LANG") or "ko").lower(),
        azure_translator_key=_env("AZURE_TRANSLATOR_KEY"),
        azure_translator_region=_env("AZURE_TRANSLATOR_REGION"),
        deepl_api_key=_env("DEEPL_API_KEY"),
        google_translate_api_key=_env("GOOGLE_TRANSLATE_API_KEY"),
        azure_speech_key=_env("AZURE_SPEECH_KEY"),
        azure_speech_region=_env("AZURE_SPEECH_REGION"),
        admin_emails=_parse_emails(_env("ADMIN_EMAILS")),
        quota_token_sha256=_env("QUOTA_TOKEN_SHA256"),
        database_url=_normalize_db_url(_env("DATABASE_URL") or DEFAULT_DATABASE_URL),
    )


def _parse_emails(value: str | None) -> frozenset[str]:
    """쉼표로 나눈 이메일. 가입할 때처럼 소문자로 맞춘다."""
    return frozenset(e.strip().lower() for e in (value or "").split(",") if e.strip())


def _normalize_db_url(url: str) -> str:
    """Neon·Render 등이 주는 postgres:// 주소를 psycopg 드라이버 주소로 바꾼다."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url
