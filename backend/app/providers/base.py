"""
The common interface every AI provider adapter must follow,
plus our own error types so the rest of the gateway never sees raw provider errors.
"""
import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx


# ---------- Normalized data (same shape for every provider) ----------
@dataclass
class NormalizedRequest:
    messages: list[dict]  # [{"role": "user", "content": "..."}]
    max_tokens: int
    temperature: float | None = None


@dataclass
class NormalizedResponse:
    content: str
    input_tokens: int
    output_tokens: int
    finish_reason: str | None


@dataclass
class StreamChunk:
    """One piece of a streamed answer. The usage numbers arrive on the LAST chunk (if the provider sends them)."""

    text: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None


# ---------- Error types ----------
class ProviderError(Exception):
    error_class = "provider_error"
    fallback_ok = True  # may we try ANOTHER provider?
    counts_for_breaker = True  # is this the provider's fault? (counts toward opening its circuit)
    request_sent = True  # did the request (possibly) reach the provider? -> possible charge

    def __init__(self, message: str, upstream_status: int | None = None):
        super().__init__(message)
        self.upstream_status = upstream_status


class ProviderConnectError(ProviderError):
    error_class = "connect_error"
    request_sent = False  # never reached the provider -> no charge possible


class ProviderTimeout(ProviderError):
    error_class = "timeout"  # request was sent; provider MAY have processed and billed it


class ProviderRateLimited(ProviderError):
    error_class = "rate_limited"


class ProviderServerError(ProviderError):
    error_class = "server_error"


class ProviderAuthError(ProviderError):
    error_class = "auth_error"  # OUR provider key is wrong - admin must fix it


class ProviderBadRequest(ProviderError):
    error_class = "bad_request"
    fallback_ok = False  # the request itself is invalid; another provider would fail too
    counts_for_breaker = False  # not the provider's fault


def raise_for_status(resp: httpx.Response) -> None:
    s = resp.status_code
    if s < 400:
        return
    if s in (401, 403):
        raise ProviderAuthError("Provider rejected credentials", s)
    if s == 429:
        raise ProviderRateLimited("Provider rate limit", s)
    if s >= 500:
        raise ProviderServerError("Provider server error", s)
    raise ProviderBadRequest("Provider rejected the request", s)


async def post_json(
    client: httpx.AsyncClient, url: str, payload: dict, headers: dict, timeout_s: float
) -> dict:
    """POST to a provider and translate every failure into OUR error types."""
    try:
        resp = await client.post(
            url,
            json=payload,
            headers=headers,
            timeout=httpx.Timeout(timeout_s, connect=3.0),
        )
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise ProviderConnectError(type(exc).__name__) from exc
    except httpx.TimeoutException as exc:
        raise ProviderTimeout(type(exc).__name__) from exc
    except httpx.HTTPError as exc:
        raise ProviderServerError(type(exc).__name__) from exc

    raise_for_status(resp)
    try:
        return resp.json()
    except ValueError as exc:
        raise ProviderServerError("Provider returned invalid JSON", resp.status_code) from exc


async def stream_lines(
    client: httpx.AsyncClient, url: str, payload: dict, headers: dict, timeout_s: float
) -> AsyncIterator[str]:
    """POST and yield the response line by line (for SSE / NDJSON streams).
    Errors BEFORE the first line are normal ProviderErrors -> the gateway can still fall back.
    The read timeout applies to the gap between chunks, so a stream that stalls is cut off."""
    try:
        async with client.stream(
            "POST", url, json=payload, headers=headers, timeout=httpx.Timeout(timeout_s, connect=3.0)
        ) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                raise_for_status(resp)
            async for line in resp.aiter_lines():
                if line:
                    yield line
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise ProviderConnectError(type(exc).__name__) from exc
    except httpx.TimeoutException as exc:
        raise ProviderTimeout(type(exc).__name__) from exc
    except httpx.HTTPError as exc:
        raise ProviderServerError(type(exc).__name__) from exc


def parse_sse_data(line: str) -> dict | None:
    """'data: {...}' -> dict.  Returns None for comments, 'event:' lines and the final [DONE]."""
    if not line.startswith("data:"):
        return None
    data = line[5:].strip()
    if not data or data == "[DONE]":
        return None
    try:
        return json.loads(data)
    except ValueError as exc:
        raise ProviderServerError("Invalid JSON in stream") from exc


# ---------- The interface ----------
class ProviderAdapter(ABC):
    requires_api_key = False  # OpenAI / Anthropic set this to True

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    @abstractmethod
    async def chat(
        self,
        request: NormalizedRequest,
        *,
        base_url: str,
        provider_model: str,
        api_key: str | None,
        timeout_s: float,
    ) -> NormalizedResponse: ...

    @abstractmethod
    def stream(
        self,
        request: NormalizedRequest,
        *,
        base_url: str,
        provider_model: str,
        api_key: str | None,
        timeout_s: float,
    ) -> AsyncIterator[StreamChunk]: ...
