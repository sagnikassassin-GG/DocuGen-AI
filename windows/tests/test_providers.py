"""Adapter contracts using synthetic, local HTTP responses."""

from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from backend import providers


@pytest.mark.parametrize(
    ("provider", "endpoint"),
    [
        ("openai", "https://api.openai.com/v1/chat/completions"),
        ("ollama", "http://127.0.0.1:11434/api/chat"),
    ],
)
def test_quoted_model_span(monkeypatch, provider, endpoint):
    monkeypatch.setattr(
        providers,
        "settings",
        lambda: SimpleNamespace(
            openai_model="sample",
            ollama_model="sample",
            offline_mode=False,
            openai_api_key=SecretStr("fixture"),
            ollama_base_url="http://127.0.0.1:11434",
        ),
    )
    reply = {"content": "XY-913"}

    @contextmanager
    def local_response(method, url, **kwargs):
        assert (
            method == "POST" and url == endpoint and kwargs["json"]["model"] == "sample"
        )
        assert ("Authorization" in kwargs["headers"]) == (provider == "openai")
        body = (
            {"choices": [{"message": reply}]}
            if provider == "openai"
            else {"message": reply}
        )
        yield httpx.Response(200, json=body, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", local_response)
    source = [{"id": "sample", "body": "Receiving code: XY-913"}]
    assert providers.select_span(provider, "Which code?", source, 3) == {
        "chunk": "sample",
        "quote": "XY-913",
    }
    reply["content"] = "unsupported addition"
    assert providers.select_span(provider, "Which code?", source, 3) is None
