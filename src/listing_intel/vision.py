"""Minimal multimodal client for GLM-5.3 Flash (OpenAI-compatible chat API).

No SDK, no requests: one urllib POST per call, bounded retries, on-disk cache,
and token accounting from the response ``usage`` block. The API key is read from
the environment, scoped to the provider, and never logged.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://api.z.ai/api/paas/v4"
DEFAULT_MODEL = "glm-5.3-flash"
API_KEY_ENV = ("ZAI_API_KEY", "GLM_API_KEY", "ZHIPU_API_KEY", "NVIDIA_API_KEY")

#: Which environment variables may hold the key for each provider. A key is never
#: sent to a host it was not meant for: a Z.ai token must not leak to NVIDIA.
PROVIDER_KEY_ENV: dict[str, tuple[str, ...]] = {
    "zai": ("ZAI_API_KEY", "GLM_API_KEY", "ZHIPU_API_KEY"),
    "nvidia": ("NVIDIA_API_KEY",),
}

#: Base URL and model id per provider. Same model, different hosting: the NVIDIA
#: trial endpoint serves the same weights under a vendor prefix and defaults to
#: ``reasoning_effort: max``, which spends output tokens before answering.
PROVIDERS: dict[str, tuple[str, str]] = {
    "zai": (DEFAULT_BASE_URL, DEFAULT_MODEL),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "z-ai/glm-5.3-flash"),
}

#: Extra request fields a provider needs to stay cheap and answer directly.
#: NVIDIA defaults to ``reasoning_effort: max``; ``clear_thinking`` is documented in
#: the model card but rejected by the endpoint as an unsupported parameter.
PROVIDER_EXTRAS: dict[str, dict[str, Any]] = {
    "zai": {},
    "nvidia": {"reasoning_effort": "low"},
}

#: Empirical from the photo pilot: ~3,700 vision tokens per 1600x1067 JPEG.
TOKENS_PER_IMAGE = 3700

_MAGIC = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"RIFF", "image/webp"),
    (b"GIF8", "image/gif"),
)


class VisionError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body[:2000]


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    images: int = 0
    estimated: bool = False

    def add(self, other: Usage) -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens
        self.images += other.images
        self.estimated = self.estimated or other.estimated

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "images": self.images,
            "estimated": self.estimated,
        }


@dataclass
class ChatResult:
    text: str
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    cached: bool = False
    latency_ms: int = 0
    attempts: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "usage": self.usage.to_dict(),
            "model": self.model,
            "cached": self.cached,
            "latency_ms": self.latency_ms,
        }


def _first_env(names: Sequence[str]) -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value.strip()
    return ""


def api_key_from_env(provider: str = "zai") -> str:
    """Read the key for one provider only, so no token crosses hosts."""
    if provider not in PROVIDER_KEY_ENV:
        known = ", ".join(sorted(PROVIDER_KEY_ENV))
        raise VisionError(f"unknown provider {provider!r}: known are {known}")
    names = PROVIDER_KEY_ENV[provider]
    for name in names:
        value = os.environ.get(name)
        if value:
            return value.strip()
    raise VisionError(
        f"no API key for provider {provider!r}: set {' or '.join(names)} in the environment",
        status=None,
    )


def estimate_tokens(text: str, images: int = 0) -> int:
    return int(len(text) / 4) + images * TOKENS_PER_IMAGE


def _mime(data: bytes) -> str:
    for magic, mime in _MAGIC:
        if data.startswith(magic):
            return mime
    return "image/jpeg"


def _as_bytes(image: str | Path | bytes) -> tuple[bytes, str]:
    if isinstance(image, bytes):
        return image, _mime(image)
    path = Path(image)
    data = path.read_bytes()
    return data, _mime(data)


def _data_uri(image: str | Path | bytes) -> str:
    data, mime = _as_bytes(image)
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


class VisionClient:
    """Chat client with a deliberately small surface.

    ``describe_images`` is the only method the enrichment stage needs; anything
    with the same signature can replace it in tests.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 180.0,
        max_retries: int = 3,
        pause: float = 0.0,
        cache_dir: str | Path | None = None,
        temperature: float = 0.2,
        extra: dict[str, Any] | None = None,
    ) -> None:
        # None means "look in the environment"; an explicit empty string means the
        # caller already decided there is no key for this provider.
        self.api_key = _first_env(API_KEY_ENV) if api_key is None else api_key.strip()
        self.model = model or os.environ.get("LISTING_INTEL_MODEL") or DEFAULT_MODEL
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self.pause = max(0.0, pause)
        self.temperature = temperature
        self.extra = dict(extra or {})
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def for_provider(
        cls,
        provider: str = "zai",
        api_key: str | None = None,
        **kwargs: Any,
    ) -> VisionClient:
        """Build a client for a named provider, with its model id and extras."""
        try:
            base_url, model = PROVIDERS[provider]
        except KeyError:
            known = ", ".join(sorted(PROVIDERS))
            raise VisionError(f"unknown provider {provider!r}: known are {known}") from None
        base_url = kwargs.pop("base_url", None) or base_url
        model = kwargs.pop("model", None) or model
        if api_key is None:
            api_key = _first_env(PROVIDER_KEY_ENV.get(provider, ()))
        merged = dict(PROVIDER_EXTRAS.get(provider, {}))
        merged.update(kwargs.pop("extra", None) or {})
        return cls(api_key=api_key, model=model, base_url=base_url, extra=merged, **kwargs)

    # ----- public -------------------------------------------------------

    def chat(
        self,
        messages: list[dict[str, Any]],
        max_tokens: int = 3000,
        temperature: float | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": self.temperature if temperature is None else temperature,
        }
        for key, value in self.extra.items():
            payload.setdefault(key, value)
        key = self._cache_key(payload)
        cached = self._cache_read(key)
        if cached:
            return cached

        started = time.monotonic()
        data, attempts = self._post(payload)
        latency = int((time.monotonic() - started) * 1000)
        text = _extract_text(data)
        usage = _extract_usage(data, payload, text)
        result = ChatResult(text=text, usage=usage, model=self.model, latency_ms=latency, attempts=attempts)
        self._cache_write(key, result)
        if self.pause:
            time.sleep(self.pause)
        return result

    def describe_images(
        self,
        images: Sequence[str | Path | bytes],
        prompt: str,
        system: str | None = None,
        max_tokens: int = 3000,
    ) -> ChatResult:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for image in images:
            content.append({"type": "image_url", "image_url": {"url": _data_uri(image)}})
        messages: list[dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": content})
        return self.chat(messages, max_tokens=max_tokens)

    # ----- transport ----------------------------------------------------

    def _post(self, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
        if not self.api_key:
            raise VisionError("no API key: pass api_key= or set the provider key variable", status=None)
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
            },
        )
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 2):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8")), attempt
            except urllib.error.HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")
                if error.code in (408, 409, 425, 429) or error.code >= 500:
                    last_error = VisionError(f"HTTP {error.code}", status=error.code, body=detail)
                    if attempt <= self.max_retries:
                        _sleep(attempt, error.headers.get("Retry-After"))
                        continue
                    break
                raise VisionError(f"HTTP {error.code}: {_shorten(detail)}", status=error.code, body=detail) from None
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
                last_error = VisionError(f"transport error: {error}")
                if attempt <= self.max_retries:
                    _sleep(attempt, None)
                    continue
                break
        raise last_error or VisionError("request failed")

    # ----- cache --------------------------------------------------------

    def _cache_key(self, payload: dict[str, Any]) -> str:
        digest = hashlib.sha256()
        digest.update(self.model.encode("utf-8"))
        digest.update(self.base_url.encode("utf-8"))
        # A different temperature, budget or extra field can produce a different
        # answer, so it must not hit an existing cache entry.
        for key in ("temperature", "max_tokens"):
            digest.update(f"{key}={payload.get(key)}".encode())
        digest.update(json.dumps(self.extra, sort_keys=True, default=str).encode("utf-8"))
        for message in payload["messages"]:
            content = message.get("content")
            if isinstance(content, str):
                digest.update(content.encode("utf-8"))
                continue
            for part in content:
                if part.get("type") == "text":
                    digest.update(part.get("text", "").encode("utf-8"))
                else:
                    url = part.get("image_url", {}).get("url", "")
                    digest.update(hashlib.sha256(url.encode("utf-8")).digest())
        return digest.hexdigest()

    def _cache_read(self, key: str) -> ChatResult | None:
        if not self.cache_dir:
            return None
        path = self.cache_dir / f"{key}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        usage = Usage(**data.get("usage", {}))
        return ChatResult(text=data.get("text", ""), usage=usage, model=self.model, cached=True)

    def _cache_write(self, key: str, result: ChatResult) -> None:
        if not self.cache_dir:
            return
        path = self.cache_dir / f"{key}.json"
        path.write_text(
            json.dumps({"text": result.text, "usage": result.usage.to_dict()}, ensure_ascii=False),
            encoding="utf-8",
        )


def _sleep(attempt: int, retry_after: str | None) -> None:
    delay = 1.0 * (2 ** (attempt - 1))
    if retry_after:
        try:
            delay = max(delay, float(retry_after))
        except ValueError:
            pass
    time.sleep(min(delay, 30.0))


def _shorten(text: str, limit: int = 300) -> str:
    text = " ".join(text.split())
    return text[:limit] + ("..." if len(text) > limit else "")


def _extract_text(data: dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices:
        raise VisionError("response has no choices", body=json.dumps(data)[:1000])
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    if message.get("reasoning_content"):
        # The answer is returned apart from the thinking; empty content here means
        # the budget ran out while reasoning, not that the model said nothing.
        finish = choices[0].get("finish_reason") or "unknown"
        raise VisionError(
            f"empty answer with reasoning present (finish_reason={finish}): raise max_tokens "
            "or lower reasoning_effort",
            body=json.dumps(data)[:1000],
        )
    return ""


def _prompt_text(messages: Sequence[dict[str, Any]]) -> str:
    """Only the text parts: image payloads are base64 and must not be counted."""
    chunks: list[str] = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            chunks.append(content)
            continue
        for part in content or []:
            if isinstance(part, dict) and part.get("type") == "text":
                chunks.append(part.get("text", ""))
    return "".join(chunks)


def _extract_usage(data: dict[str, Any], payload: dict[str, Any], text: str) -> Usage:
    raw = data.get("usage") or {}
    images = sum(
        1
        for message in payload["messages"]
        for part in (message.get("content") or [])
        if isinstance(part, dict) and part.get("type") == "image_url"
    )
    if raw:
        prompt = int(raw.get("prompt_tokens", 0) or 0)
        completion = int(raw.get("completion_tokens", 0) or 0)
        total = int(raw.get("total_tokens", 0) or 0) or prompt + completion
        return Usage(prompt, completion, total, images, estimated=False)
    prompt = estimate_tokens(_prompt_text(payload["messages"]), 0) + images * TOKENS_PER_IMAGE
    completion = estimate_tokens(text)
    return Usage(prompt, completion, prompt + completion, images, estimated=True)
