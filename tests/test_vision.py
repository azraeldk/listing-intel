from __future__ import annotations

import json

import pytest

from listing_intel import vision
from listing_intel.vision import (
    PROVIDERS,
    VisionClient,
    VisionError,
    _extract_text,
)


def test_zai_is_the_default_provider() -> None:
    assert PROVIDERS["zai"] == ("https://api.z.ai/api/paas/v4", "glm-5.3-flash")


def test_nvidia_preset_points_at_the_vendor_prefixed_model() -> None:
    client = VisionClient.for_provider("nvidia", api_key="k")
    assert client.base_url == "https://integrate.api.nvidia.com/v1"
    assert client.model == "z-ai/glm-5.3-flash"


def test_nvidia_preset_lowers_reasoning_effort() -> None:
    client = VisionClient.for_provider("nvidia", api_key="k")
    assert client.extra == {"reasoning_effort": "low"}


def test_zai_preset_adds_no_extra_fields() -> None:
    client = VisionClient.for_provider("zai", api_key="k")
    assert client.extra == {}
    assert client.model == "glm-5.3-flash"


def test_unknown_provider_names_the_known_ones() -> None:
    with pytest.raises(VisionError, match="known are nvidia, zai"):
        VisionClient.for_provider("openai", api_key="k")


def test_explicit_kwargs_override_the_preset() -> None:
    client = VisionClient.for_provider("nvidia", api_key="k", model="z-ai/other")
    assert client.model == "z-ai/other"
    assert client.base_url == "https://integrate.api.nvidia.com/v1"


def test_extra_reaches_the_request_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
                }
            ).encode()

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse()

    monkeypatch.setattr(vision.urllib.request, "urlopen", fake_urlopen)
    client = VisionClient.for_provider("nvidia", api_key="k")
    result = client.chat([{"role": "user", "content": "hi"}])

    assert result.text == "ok"
    assert captured["body"]["reasoning_effort"] == "low"
    assert "clear_thinking" not in captured["body"]
    assert captured["body"]["model"] == "z-ai/glm-5.3-flash"


def test_nvidia_key_is_accepted_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in vision.API_KEY_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    assert vision.api_key_from_env("nvidia") == "nvapi-test"


def test_keys_do_not_cross_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in vision.API_KEY_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ZAI_API_KEY", "zai-test")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    assert vision.api_key_from_env("zai") == "zai-test"
    assert vision.api_key_from_env("nvidia") == "nvapi-test"
    # A Z.ai token must never be offered to the NVIDIA host.
    assert VisionClient.for_provider("nvidia").api_key == "nvapi-test"


def test_missing_provider_key_is_not_borrowed_from_another(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in vision.API_KEY_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ZAI_API_KEY", "zai-test")
    with pytest.raises(VisionError, match="no API key for provider 'nvidia'"):
        vision.api_key_from_env("nvidia")
    assert VisionClient.for_provider("nvidia").api_key == ""


def test_explicit_key_wins_over_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "from-env")
    assert VisionClient.for_provider("nvidia", api_key="explicit").api_key == "explicit"


def test_cache_key_separates_hosts_budgets_and_extras() -> None:
    messages = [{"role": "user", "content": "hi"}]
    base = VisionClient.for_provider("zai", api_key="k")
    other_host = VisionClient(api_key="k", base_url="https://example.com/v1")
    other_extra = VisionClient.for_provider("nvidia", api_key="k")

    def key(client, max_tokens=3000):
        payload = {"model": client.model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.2}
        for name, value in client.extra.items():
            payload[name] = value
        return client._cache_key(payload)

    assert key(base) != key(other_host)
    assert key(base) != key(other_extra)
    assert key(base, 3000) != key(base, 100)


def test_usage_fallback_does_not_serialize_base64(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self) -> bytes:
            # No ``usage`` block: the client has to estimate.
            return json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse()

    monkeypatch.setattr(vision.urllib.request, "urlopen", fake_urlopen)
    client = VisionClient(api_key="k")
    big_image = "data:image/jpeg;base64," + "A" * 400_000
    result = client.chat(
        [{"role": "user", "content": [{"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {"url": big_image}}]}]
    )
    assert result.usage.estimated is True
    # 400k base64 characters would be ~100k "tokens" if the payload were serialized.
    assert result.usage.prompt_tokens < 10_000


def test_no_sleep_after_the_last_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error

    calls: list[int] = []

    def fake_urlopen(request, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)

    slept: list[tuple] = []
    monkeypatch.setattr(vision.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(vision, "_sleep", lambda attempt, retry_after: slept.append((attempt, retry_after)))

    client = VisionClient(api_key="k", max_retries=1)
    with pytest.raises(VisionError):
        client.chat([{"role": "user", "content": "hi"}])

    assert len(calls) == 2  # first try plus one retry
    assert len(slept) == 1  # no pause before giving up


def test_empty_answer_with_reasoning_is_reported_as_truncation() -> None:
    data = {
        "choices": [
            {
                "message": {"content": None, "reasoning_content": "thinking..."},
                "finish_reason": "length",
            }
        ]
    }
    with pytest.raises(VisionError, match="finish_reason=length"):
        _extract_text(data)


def test_plain_empty_answer_stays_empty() -> None:
    assert _extract_text({"choices": [{"message": {"content": ""}}]}) == ""
