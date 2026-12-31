"""Testes do provedor gratuito de imagens Pollinations (sem rede real)."""
from __future__ import annotations

import json

import httpx
import pytest

from app.config import Settings
from app.providers import pollinations as pollinations_module
from app.providers import build_providers
from app.providers.base import ProviderError, TASK_IMAGE
from app.providers.pollinations import PollinationsProvider, _parse_size
from app.services.chat import QUOTA_MESSAGE
from conftest import FAKE_JPEG, FAKE_PNG, FakeProvider


class FakeResponse:
    def __init__(self, status_code=200, *, content=b"", headers=None, json_data=None):
        self.status_code = status_code
        self.content = content
        self.headers = dict(headers or {})
        self._json = json_data
        if json_data is not None:
            self.headers.setdefault("content-type", "application/json")
            self.text = json.dumps(json_data)
        else:
            self.text = content.decode("utf-8", "replace")

    def json(self):
        if self._json is None:
            raise ValueError("sem JSON")
        return self._json


class FakeHttpxModule:
    """Substitui o módulo httpx apenas dentro de app.providers.pollinations."""

    TimeoutException = httpx.TimeoutException
    HTTPError = httpx.HTTPError
    Timeout = httpx.Timeout

    def __init__(self, outcome, calls):
        self._outcome = outcome
        self._calls = calls

    def Client(self, *args, **kwargs):  # noqa: N802 - imita httpx.Client
        module, calls = self, self._calls

        class _Client:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def get(self, url, params=None, headers=None):
                calls.append({"url": url, "params": params, "headers": headers, "client_kwargs": kwargs})
                if isinstance(module._outcome, BaseException):
                    raise module._outcome
                return module._outcome

        return _Client()


def patch_http(monkeypatch, outcome):
    calls: list[dict] = []
    monkeypatch.setattr(pollinations_module, "httpx", FakeHttpxModule(outcome, calls))
    return calls


# ------------------------------------------------------------------ configuração / capacidades
def test_provider_capabilities_and_defaults():
    provider = PollinationsProvider()
    assert provider.name == "pollinations"
    assert provider.configured is True
    assert provider.supports("chat") is False
    assert provider.supports(TASK_IMAGE) is True
    assert provider.image_model == "flux"
    models = provider.list_models()
    assert [(m.id, m.task, m.provider) for m in models] == [("flux", TASK_IMAGE, "pollinations")]

    disabled = PollinationsProvider(enabled=False)
    assert disabled.configured is False
    assert disabled.supports(TASK_IMAGE) is False
    with pytest.raises(ProviderError) as exc:
        disabled.generate_image("um gato")
    assert exc.value.code == "config"


def test_parse_size_limits():
    assert _parse_size("1024x1024") == (1024, 1024)
    assert _parse_size("512X768") == (512, 768)
    assert _parse_size("100x100") == (256, 256)
    assert _parse_size("4000x4000") == (1536, 1536)
    assert _parse_size("inválido") == (1024, 1024)


def test_build_providers_registers_pollinations_last_for_images_only():
    settings = Settings()  # sem provedores de chave: só o Pollinations fica utilizável
    providers = build_providers(settings)
    names = [p.name for p in providers]
    assert names[-1] == "pollinations"
    poll = providers[-1]
    assert poll.supports("chat") is False and poll.supports(TASK_IMAGE) is True
    assert [p.name for p in providers if p.supports("chat")] == []

    off = build_providers(Settings(pollinations_enabled=False))[-1]
    assert off.configured is False and off.supports(TASK_IMAGE) is False


# ------------------------------------------------------------------ geração
def test_generate_image_success(monkeypatch):
    response = FakeResponse(200, content=FAKE_JPEG, headers={"content-type": "image/jpeg"})
    calls = patch_http(monkeypatch, response)
    provider = PollinationsProvider(image_model="flux", image_size="768x1024")

    result = provider.generate_image("um farol ao pôr do sol")
    assert result.data == FAKE_JPEG
    assert result.mime == "image/jpeg"
    assert result.model == "flux"
    assert result.measured is False
    assert len(calls) == 1
    url = calls[0]["url"]
    assert url.startswith("https://image.pollinations.ai/prompt/")
    assert "um%20farol%20ao%20p%C3%B4r%20do%20sol" in url
    assert calls[0]["params"] == {"width": "768", "height": "1024", "model": "flux", "nologo": "true"}
    assert calls[0]["headers"]["Accept"].startswith("image/")


def test_generate_image_png_and_custom_model(monkeypatch):
    patch_http(monkeypatch, FakeResponse(200, content=FAKE_PNG, headers={"content-type": "image/png"}))
    result = PollinationsProvider().generate_image("abc", model="outro-modelo")
    assert result.mime == "image/png" and result.model == "outro-modelo"


def test_free_limit_402_maps_to_quota_with_retry_hint(monkeypatch):
    body = {
        "status": 402, "success": False,
        "error": {"code": "FREE_LIMIT", "message": "Free limit reached: 1 image every 45 seconds per network. Retry after 40s"},
    }
    patch_http(monkeypatch, FakeResponse(402, json_data=body))
    with pytest.raises(ProviderError) as exc:
        PollinationsProvider().generate_image("um gato")
    err = exc.value
    assert err.code == "quota"
    assert err.retry_after == 40.0
    assert err.http_status == 402
    assert "45 segundos" in err.message
    # a mensagem do provedor não é repassada crua ao usuário
    assert "http" not in err.message.lower()


def test_error_mapping(monkeypatch):
    def run(outcome):
        patch_http(monkeypatch, outcome)
        with pytest.raises(ProviderError) as exc:
            PollinationsProvider().generate_image("teste")
        return exc.value

    err = run(FakeResponse(401, json_data={"error": {"message": "A valid API key is required"}}))
    assert err.code == "auth" and err.http_status == 401

    err = run(FakeResponse(404, json_data={"error": {"message": "model not found"}}))
    assert err.code == "model_not_found"

    err = run(FakeResponse(400, json_data={"error": {"message": "prompt blocked by content policy"}}))
    assert err.code == "content_policy"

    err = run(FakeResponse(400, json_data={"error": {"message": "bad request"}}))
    assert err.code == "invalid"

    err = run(FakeResponse(503, content=b"Service Unavailable", headers={"content-type": "text/plain"}))
    assert err.code == "unavailable" and err.http_status == 503

    err = run(FakeResponse(200, content=b"isto nao e imagem", headers={"content-type": "text/html"}))
    assert err.code == "no_image"

    err = run(httpx.ReadTimeout("timeout"))
    assert err.code == "timeout"

    err = run(httpx.ConnectError("sem rede"))
    assert err.code == "unavailable" and "conexão" in err.message


# ------------------------------------------------------------------ integração com a API
def test_image_api_uses_pollinations_as_fallback(make_client, monkeypatch):
    gemini = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", image_model="gemini-img")
    gemini.image_script = [ProviderError("quota", "Cota do Gemini esgotada: o plano gratuito atual permite 0 requisições para este modelo.", retry_after=3600.0, http_status=429)]
    pollinations = PollinationsProvider(image_model="flux")
    patch_http(monkeypatch, FakeResponse(200, content=FAKE_JPEG, headers={"content-type": "image/jpeg"}))
    client = make_client([gemini, pollinations])

    res = client.post("/api/images", json={"prompt": "Um farol ao pôr do sol"})
    assert res.status_code == 200, res.text
    image = res.json()["image"]
    assert image["provider"] == "pollinations" and image["model"] == "flux"
    assert image["mime"] == "image/jpeg" and image["size_bytes"] == len(FAKE_JPEG)
    assert image["fallback_used"] is True
    assert [(a["provider"], a["status"], a["code"]) for a in image["attempts"]] == [
        ("gemini", "error", "quota"),
        ("pollinations", "ok", None),
    ]
    assert client.get(image["url"]).content == FAKE_JPEG

    status = client.get("/api/status").json()
    poll_view = next(p for p in status["providers"] if p["name"] == "pollinations")
    assert poll_view["configured_chat"] is False and poll_view["configured_image"] is True
    assert poll_view["tasks"]["image"]["state"] == "ok"
    # um provedor de imagem em espera (Gemini) e outro disponível (Pollinations): serviço parcial, mas pronto
    assert status["services"]["image"] == {"configured": True, "ready": True, "state": "degraded"}
    assert [p["name"] for p in status["providers"] if p["configured_image"]] == ["gemini", "pollinations"]
    models = client.get("/api/models").json()
    assert ("pollinations", "flux") in [(m["provider"], m["model"]) for m in models["image"]]


def test_image_api_free_limit_returns_specific_error(make_client, monkeypatch):
    gemini = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", image_model="gemini-img")
    gemini.image_script = [
        ProviderError("quota", "Cota do Gemini esgotada.", retry_after=3600.0, http_status=429),
        ProviderError("quota", "não deveria ser chamado de novo (em espera)", http_status=429),
    ]
    pollinations = PollinationsProvider(image_model="flux")
    body = {"status": 402, "success": False, "error": {"code": "FREE_LIMIT", "message": "Free limit reached: 1 image every 45 seconds per network. Retry after 40s"}}
    patch_http(monkeypatch, FakeResponse(402, json_data=body))
    client = make_client([gemini, pollinations])

    res = client.post("/api/images", json={"prompt": "Um gato astronauta"})
    assert res.status_code == 429
    err = res.json()["error"]
    assert err["code"] == "image_quota_exhausted"
    assert "imagem" in err["message"].lower() and "cota" in err["message"].lower()
    assert err["message"] != QUOTA_MESSAGE
    assert err["retry_after"] == 40.0
    assert "retry-after" in res.headers
    # nenhuma imagem ou uso registrado quando a geração falha
    assert client.get("/api/images").json()["images"] == []
    assert client.get("/api/status").json()["usage"]["requests"]["client"]["image"] == 0

    # chamada seguinte: Pollinations em espera (cooldown) e Gemini também → nenhum provedor é chamado
    res2 = client.post("/api/images", json={"prompt": "Outro gato astronauta"})
    assert res2.status_code == 429
    assert res2.json()["error"]["code"] == "image_quota_exhausted"
    assert len(gemini.calls) == 1  # Gemini não foi chamado duas vezes
