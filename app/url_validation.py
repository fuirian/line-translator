"""사용자가 등록한 링크를 검증한다.

여기서는 형식과 명백히 위험한 주소(localhost, 사설 IP 등)만 걸러낸다.
실제로 페이지를 가져올 때는 DNS 결과까지 다시 검사해야 한다 (SSRF 방지).
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

MAX_URL_LENGTH = 2048
ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain"}
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal")


class InvalidUrlError(ValueError):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


def normalize_url(raw: str) -> str:
    """입력값을 정리하고 검증한 뒤, 저장할 URL을 돌려준다.

    스킴이 없으면 https:// 를 붙인다.
    """
    url = (raw or "").strip()
    if not url:
        raise InvalidUrlError("링크를 입력해 주세요.")
    if len(url) > MAX_URL_LENGTH:
        raise InvalidUrlError("링크가 너무 길어요.")
    if any(ch.isspace() for ch in url):
        raise InvalidUrlError("링크에 공백이 들어 있어요.")

    if "://" not in url:
        url = "https://" + url

    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise InvalidUrlError("http 또는 https 링크만 등록할 수 있어요.")

    host = (parts.hostname or "").lower()
    if not host:
        raise InvalidUrlError("올바른 링크 형식이 아니에요.")
    if parts.username or parts.password:
        raise InvalidUrlError("아이디나 비밀번호가 들어간 링크는 등록할 수 없어요.")

    _reject_internal_host(host)

    try:
        _ = parts.port  # 잘못된 포트면 ValueError
    except ValueError as exc:
        raise InvalidUrlError("올바른 링크 형식이 아니에요.") from exc

    return parts._replace(scheme=parts.scheme.lower(), fragment="").geturl()


def _reject_internal_host(host: str) -> None:
    if host in BLOCKED_HOSTNAMES or host.endswith(BLOCKED_SUFFIXES):
        raise InvalidUrlError("내부 주소는 등록할 수 없어요.")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            raise InvalidUrlError("올바른 링크 형식이 아니에요.") from None
        return

    if not ip.is_global:
        raise InvalidUrlError("내부 주소는 등록할 수 없어요.")
