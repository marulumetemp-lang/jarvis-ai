"""Testes ao vivo (opcionais): usam a chave real do .env e gastam cota do provedor.

Execute com:
    PowerShell:  $env:RUN_LIVE_TESTS="1"; python -m pytest -q tests/test_live.py
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.chat import QUOTA_MESSAGE

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_TESTS", "") != "1",
    reason="Testes ao vivo desativados. Defina RUN_LIVE_TESTS=1 para executá-los.",
)


@pytest.fixture
def live_client():
    settings = Settings.from_env()
    settings.data_dir = Path(tempfile.mkdtemp(prefix="jarvis_live_test_"))
    settings.ensure_dirs()
    app = create_app(settings)
    with TestClient(app) as client:
        if settings.open_access:
            status = client.get("/api/auth/status").json()
            assert status["authenticated"] is True
        else:
            res = client.post("/api/auth/login", json={"code": settings.access_code})
            assert res.status_code == 200, "Defina JARVIS_ACCESS_CODE (ou JARVIS_OPEN_ACCESS=true) no .env."
        yield client, settings


def test_live_models_and_chat(live_client):
    client, settings = live_client
    if not settings.gemini_api_key and not settings.openai_api_key and not settings.groq_api_key:
        pytest.skip("Nenhum provedor real configurado no .env")

    models = client.get("/api/models")
    assert models.status_code == 200
    assert isinstance(models.json().get("chat"), list)

    res = client.post("/api/chat", json={"message": "Olá, JARVIS! Responda em uma frase curta quem é você."})
    if res.status_code == 429 and res.json()["error"]["code"] == "quota_exhausted":
        assert res.json()["error"]["message"] == QUOTA_MESSAGE
        pytest.skip("Todos os provedores configurados estão sem cota no momento.")
    assert res.status_code == 200, res.text[:400]
    data = res.json()
    assistant = data["assistant_message"]
    assert assistant["content"].strip()
    assert assistant["provider"]
    # uso medido só é exibido quando o provedor informou
    if assistant["usage"] is not None:
        assert assistant["usage"]["measured"] is True
        assert assistant["usage"]["total_tokens"] > 0
    else:
        assert assistant["usage"] is None


def test_live_image_returns_real_image_or_specific_error(live_client):
    client, settings = live_client
    if not settings.gemini_api_key and not settings.openai_api_key and not settings.pollinations_enabled:
        pytest.skip("Nenhum provedor de imagem potencialmente configurado.")

    res = client.post("/api/images", json={"prompt": "Um robô simpático acenando, ilustração digital limpa"})
    if res.status_code == 200:
        image = res.json()["image"]
        assert image["provider"] in ("gemini", "openai", "custom", "pollinations")
        assert image["mime"] in ("image/png", "image/jpeg", "image/webp")
        file_res = client.get(image["url"])
        assert file_res.status_code == 200
        assert file_res.content[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"RIFF")
        # com a chave gratuita do Google, o Gemini não tem cota de imagem e o Pollinations gratuito assume
        if image["provider"] == "pollinations":
            assert image["fallback_used"] is True
    else:
        # ex.: limite gratuito do Pollinations (1 imagem a cada 45s por rede) ou indisponibilidade
        assert res.status_code in (429, 503), res.text[:400]
        err = res.json()["error"]
        assert err["code"] in ("image_quota_exhausted", "image_unavailable", "image_auth_failed", "image_not_configured")
        assert "imagem" in err["message"].lower()
