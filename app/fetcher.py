"""등록된 링크의 HTML을 안전하게 가져온다.

- 요청 전마다(리다이렉트 포함) 호스트의 DNS 결과가 공인 IP인지 확인한다 (SSRF 방지).
- 시간, 크기, 리다이렉트 횟수를 제한한다.
- HTML 문서만 받는다.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.url_validation import InvalidUrlError, normalize_url

MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
USER_AGENT = "line-translator/0.1 (+https://github.com/fuirian/line-translator)"
HTML_TYPES = ("text/html", "application/xhtml+xml")
# 사이트가 봇·데이터센터 접속을 막을 때 주로 주는 응답
BLOCKED_STATUSES = (401, 403, 429, 503)

Resolver = Callable[[str], Awaitable[list[str]]]


class FetchError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


@dataclass(frozen=True)
class FetchedPage:
    url: str
    html: str


async def resolve_host(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def _ensure_public_host(host: str, resolver: Resolver) -> None:
    try:
        addresses = await resolver(host)
    except OSError as exc:
        raise FetchError("사이트 주소를 찾을 수 없어요.") from exc
    if not addresses:
        raise FetchError("사이트 주소를 찾을 수 없어요.")
    for addr in addresses:
        if not ipaddress.ip_address(addr.split("%")[0]).is_global:
            raise FetchError("내부 주소로 연결되는 링크는 가져올 수 없어요.")


async def fetch_html(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    resolver: Resolver = resolve_host,
) -> FetchedPage:
    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    try:
        return await _fetch(url, client, resolver)
    finally:
        if own_client:
            await client.aclose()


async def _fetch(url: str, client: httpx.AsyncClient, resolver: Resolver) -> FetchedPage:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        try:
            current = normalize_url(current)
        except InvalidUrlError as exc:
            raise FetchError(str(exc)) from exc
        await _ensure_public_host(urlsplit(current).hostname or "", resolver)

        try:
            async with client.stream("GET", current, follow_redirects=False) as res:
                if res.is_redirect:
                    location = res.headers.get("location")
                    if not location:
                        raise FetchError("페이지를 가져오지 못했어요.")
                    current = urljoin(current, location)
                    continue
                if res.status_code in BLOCKED_STATUSES:
                    raise FetchError(
                        f"이 사이트가 우리 서버의 접속을 막고 있어요. (HTTP {res.status_code})"
                    )
                if res.status_code >= 400:
                    raise FetchError(f"페이지를 가져오지 못했어요. (HTTP {res.status_code})")

                content_type = res.headers.get("content-type", "").split(";")[0].strip().lower()
                if content_type and content_type not in HTML_TYPES:
                    raise FetchError("웹 페이지(HTML)가 아닌 링크예요.")

                body = bytearray()
                async for chunk in res.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise FetchError("페이지가 너무 커서 가져올 수 없어요.")
                encoding = res.charset_encoding or "utf-8"
                return FetchedPage(url=current, html=bytes(body).decode(encoding, "replace"))
        except httpx.TimeoutException as exc:
            raise FetchError("페이지가 너무 오래 응답하지 않아요.") from exc
        except httpx.HTTPError as exc:
            raise FetchError("페이지를 가져오지 못했어요.") from exc

    raise FetchError("리다이렉트가 너무 많아요.")
