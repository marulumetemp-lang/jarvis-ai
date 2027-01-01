"""Testes de API ponta a ponta com provedores falsos (nenhuma chamada de rede)."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.base import ChatResult, ImageResult, ProviderError
from app.services.chat import QUOTA_MESSAGE
from conftest import FAKE_JPEG, FAKE_PNG, FakeProvider, chat_ok


# ------------------------------------------------------------------ básicos / segurança
def test_health_index_and_security_headers(make_client):
    client = make_client(login=False)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["cache-control"] == "no-store"

    index = client.get("/")
    assert index.status_code == 200
    assert "JARVIS AI — Criado por Daniel" in index.text
    csp = index.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert index.headers["x-frame-options"] == "DENY"
    assert index.headers["referrer-policy"] == "no-referrer"

    css = client.get("/static/css/style.css")
    js = client.get("/static/js/app.js")
    assert css.status_code == 200 and "--red: #e10600" in css.text
    assert js.status_code == 200 and "/api/chat" in js.text
    # nenhuma chave de API no frontend
    assert "AIza" not in js.text and "GEMINI_API_KEY" not in js.text

    # documentação interativa desativada
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    body = client.get("/api/nao-existe").json()
    assert body["error"]["code"] == "not_found"


def test_auth_flow_and_cookies(make_client, settings):
    client = make_client(login=False)

    status = client.get("/api/auth/status")
    assert status.status_code == 200
    assert status.json()["required"] is True
    assert status.json()["authenticated"] is False

    blocked = client.get("/api/status")
    assert blocked.status_code == 401
    assert blocked.json()["error"]["code"] == "unauthorized"
    assert client.get("/api/conversations").status_code == 401
    assert client.post("/api/chat", json={"message": "oi"}).status_code == 401

    wrong = client.post("/api/auth/login", json={"code": "codigo-errado"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_code"
    assert client.get("/api/status").status_code == 401

    right = client.post("/api/auth/login", json={"code": settings.access_code})
    assert right.status_code == 200
    assert right.json()["authenticated"] is True
    assert "jarvis_session" in right.cookies
    cookie_header = right.headers.get("set-cookie", "").lower()
    assert "httponly" in cookie_header and "samesite=lax" in cookie_header

    ok = client.get("/api/status")
    assert ok.status_code == 200
    data = ok.json()
    assert data["app"]["owner"] == "Daniel"
    assert data["limits"]["daily_requests_per_user"] == settings.daily_requests_per_user
    assert data["access"]["authenticated"] is True
    assert data["email_configured"] is False
    assert "medidos" in data["usage"]["note"]

    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert out.json()["authenticated"] is False
    assert client.get("/api/status").status_code == 401


def test_local_mode_requires_direct_loopback_without_proxy_headers(tmp_path):
    settings = Settings(access_code="", secret_key="k" * 48, data_dir=tmp_path / "data")
    providers = [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")]
    with TestClient(create_app(settings, providers), client=("127.0.0.1", 41000)) as local_client:
        assert local_client.get("/api/auth/status").json()["local_mode"] is True
        assert local_client.get("/api/status").status_code == 200
        # login não é necessário (nem permitido) em modo local
        assert local_client.post("/api/auth/login", json={"code": "x"}).status_code == 400
        # cabeçalho de proxy bloqueia o modo local (evita bypass por proxy reverso)
        with_proxy = local_client.get("/api/status", headers={"x-forwarded-for": "203.0.113.7"})
        assert with_proxy.status_code == 503
        assert with_proxy.json()["error"]["code"] == "access_not_configured"
    with TestClient(create_app(settings, providers), client=("203.0.113.10", 41000)) as remote_client:
        assert remote_client.get("/api/status").status_code == 503
        assert remote_client.get("/api/auth/status").json()["authenticated"] is False


def test_open_access_mode_without_code(tmp_path):
    settings = Settings(
        open_access=True, access_code="", secret_key="k" * 48, data_dir=tmp_path / "data",
        max_retries_per_candidate=0, retry_delay_seconds=0.0,
    )
    providers = [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")]
    with TestClient(create_app(settings, providers), client=("203.0.113.20", 5000)) as client:
        auth = client.get("/api/auth/status")
        assert auth.status_code == 200
        body = auth.json()
        assert body["required"] is False and body["authenticated"] is True and body["open_access"] is True
        # qualquer visitante remoto usa a API sem login
        assert client.get("/api/status").status_code == 200
        assert client.get("/api/conversations").status_code == 200
        chat = client.post("/api/chat", json={"message": "Oi, JARVIS"})
        assert chat.status_code == 200
        assert chat.json()["assistant_message"]["provider"] == "gemini"
        # login não é necessário nem permitido
        assert client.post("/api/auth/login", json={"code": "qualquer"}).status_code == 400
        # logout não bloqueia o acesso público
        out = client.post("/api/auth/logout")
        assert out.status_code == 200 and out.json()["authenticated"] is True
        assert client.get("/api/status").status_code == 200


def test_login_rate_limit(tmp_path):
    settings = Settings(access_code="certo", secret_key="k" * 48, data_dir=tmp_path / "data",
                        login_rate_limit_per_10min=3)
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("198.51.100.4", 5000)) as client:
        for _ in range(3):
            assert client.post("/api/auth/login", json={"code": "errado"}).status_code == 401
        blocked = client.post("/api/auth/login", json={"code": "certo"})
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "too_many_attempts"
        assert "retry-after" in blocked.headers


def test_request_body_too_large(make_client):
    client = make_client()
    res = client.post("/api/chat", content=b"x" * 70000, headers={"content-type": "application/json"})
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "payload_too_large"


def test_validation_errors(make_client):
    client = make_client()
    empty = client.post("/api/chat", json={"message": "   "})
    assert empty.status_code == 422
    too_long = client.post("/api/chat", json={"message": "x" * 7000})
    assert too_long.status_code == 422
    assert too_long.json()["error"]["code"] == "message_too_long"
    bad_conv = client.post("/api/chat", json={"message": "oi", "conversation_id": "abc"})
    assert bad_conv.status_code == 422
    assert bad_conv.json()["error"]["code"] == "validation_error"

    img = client.post("/api/images", json={"prompt": "ab"})
    assert img.status_code == 422
    assert img.json()["error"]["code"] == "prompt_too_short"
    img_empty = client.post("/api/images", json={"prompt": ""})
    assert img_empty.status_code == 422

    sup = client.post("/api/support", json={"subject": "ab", "message": "Mensagem suficientemente longa."})
    assert sup.status_code == 422 and sup.json()["error"]["code"] == "invalid_subject"
    sup2 = client.post("/api/support", json={"subject": "Assunto", "message": "curta"})
    assert sup2.status_code == 422 and sup2.json()["error"]["code"] == "invalid_message"
    sup3 = client.post("/api/support", json={"subject": "Assunto", "message": "Mensagem longa o suficiente.", "email": "invalido"})
    assert sup3.status_code == 422 and sup3.json()["error"]["code"] == "validation_error"


# ------------------------------------------------------------------ chat
def test_chat_success_conversations_and_usage(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    client = make_client([provider])

    res = client.post("/api/chat", json={"message": "Olá, JARVIS!"})
    assert res.status_code == 200, res.text
    data = res.json()
    conv = data["conversation"]
    assistant = data["assistant_message"]
    assert len(conv["id"]) == 32
    assert conv["title"] == "Olá, JARVIS!"
    assert data["user_message"]["content"] == "Olá, JARVIS!"
    assert assistant["role"] == "assistant"
    assert assistant["provider"] == "gemini"
    assert assistant["model"] == "gemini-fake"
    assert assistant["fallback_used"] is False
    assert assistant["usage"] == {
        "measured": True, "prompt_tokens": 12, "output_tokens": 8, "total_tokens": 20, "thoughts_tokens": None,
    }
    assert assistant["attempts"][0]["status"] == "ok"

    # segunda mensagem na mesma conversa: o provedor recebe histórico (user + assistant + user)
    res2 = client.post("/api/chat", json={"message": "E agora?", "conversation_id": conv["id"]})
    assert res2.status_code == 200
    assert provider.calls[-1] == ("chat", "gemini-fake", 3)

    listed = client.get("/api/conversations").json()["conversations"]
    assert len(listed) == 1 and listed[0]["id"] == conv["id"] and listed[0]["message_count"] == 4

    detail = client.get(f"/api/conversations/{conv['id']}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["messages"][1]["usage"]["total_tokens"] == 20

    renamed = client.patch(f"/api/conversations/{conv['id']}", json={"title": "Conversa renomeada"})
    assert renamed.status_code == 200
    assert renamed.json()["conversation"]["title"] == "Conversa renomeada"
    assert client.get(f"/api/conversations/{conv['id']}").json()["conversation"]["title"] == "Conversa renomeada"

    status = client.get("/api/status").json()
    assert status["usage"]["requests"]["client"]["chat"] == 2
    assert status["usage"]["requests"]["global"]["chat"] == 2
    rows = status["usage"]["by_provider_chat"]
    assert len(rows) == 1
    row = rows[0]
    assert row["provider"] == "gemini" and row["attempts"] == 2 and row["ok_requests"] == 2
    assert row["measured_attempts"] == 2 and row["total_tokens"] == 40
    assert row["prompt_tokens"] == 24 and row["output_tokens"] == 16
    assert row["ok_without_usage"] == 0
    assert status["providers"][0]["tasks"]["chat"]["state"] == "ok"

    deleted = client.delete(f"/api/conversations/{conv['id']}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert client.get(f"/api/conversations/{conv['id']}").status_code == 404
    assert client.get("/api/conversations").json()["conversations"] == []


def test_unmeasured_usage_is_not_summed(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    provider.chat_script = [chat_ok("Sem metadados de uso.", measured=False), chat_ok("Com uso.", total=33)]
    client = make_client([provider])

    first = client.post("/api/chat", json={"message": "Mensagem sem uso"}).json()
    assert first["assistant_message"]["usage"] is None
    second = client.post("/api/chat", json={"message": "Mensagem com uso"}).json()
    assert second["assistant_message"]["usage"]["measured"] is True

    rows = client.get("/api/status").json()["usage"]["by_provider_chat"]
    row = rows[0]
    assert row["attempts"] == 2 and row["measured_attempts"] == 1
    assert row["ok_without_usage"] == 1
    assert row["total_tokens"] == 33  # somente a resposta medida entra na soma
    assert row["measured_attempts"] == 1 and row["ok_without_usage"] == 1


def test_chat_fallback_between_providers(make_client, two_providers):
    primary, secondary = two_providers
    primary.chat_script = [ProviderError("quota", "Cota do provedor principal esgotada.", retry_after=90.0, http_status=429)]
    client = make_client(two_providers)

    res = client.post("/api/chat", json={"message": "Quem responde?"})
    assert res.status_code == 200
    assistant = res.json()["assistant_message"]
    assert assistant["provider"] == "openai"
    assert assistant["model"] == "gpt-fake"
    assert assistant["fallback_used"] is True
    assert [(a["provider"], a["status"], a["code"]) for a in assistant["attempts"]] == [
        ("gemini", "error", "quota"),
        ("openai", "ok", None),
    ]
    assert len(primary.calls) == 1 and len(secondary.calls) == 1

    status = client.get("/api/status").json()
    gemini = next(p for p in status["providers"] if p["name"] == "gemini")
    openai = next(p for p in status["providers"] if p["name"] == "openai")
    assert gemini["tasks"]["chat"]["state"] == "cooldown"
    assert gemini["tasks"]["chat"]["cooldown_remaining"] > 0
    assert gemini["tasks"]["chat"]["last_error"]["code"] == "quota"
    assert openai["tasks"]["chat"]["state"] == "ok"


def test_all_providers_quota_returns_exact_message_and_skips_cooldown(make_client, two_providers):
    primary, secondary = two_providers
    for p in (primary, secondary):
        p.chat_script = [ProviderError("quota", "Limite atingido.", retry_after=40.0, http_status=429)]
        p.chat_script.append(chat_ok("NÃO DEVERIA SER CHAMADO"))
    client = make_client(two_providers)

    first = client.post("/api/chat", json={"message": "Teste de cota"})
    assert first.status_code == 429
    assert first.json()["error"]["code"] == "quota_exhausted"
    assert first.json()["error"]["message"] == QUOTA_MESSAGE
    assert QUOTA_MESSAGE == (
        "Não foi possível responder porque os serviços de IA disponíveis atingiram seus limites de utilização. "
        "Aguarde a renovação da cota ou configure outro provedor."
    )
    assert "retry-after" in first.headers
    assert len(primary.calls) == 1 and len(secondary.calls) == 1
    # falha não consome cota diária de sucesso
    assert client.get("/api/status").json()["usage"]["requests"]["client"]["chat"] == 0

    second = client.post("/api/chat", json={"message": "Teste de cota de novo"})
    assert second.status_code == 429
    assert second.json()["error"]["message"] == QUOTA_MESSAGE
    # provedores em cooldown são pulados: nenhuma nova chamada, sem alternância infinita
    assert len(primary.calls) == 1 and len(secondary.calls) == 1


def test_retry_once_on_transient_error_then_success(make_client):
    primary = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    secondary = FakeProvider("openai", "OpenAI", chat_model="gpt-fake")
    primary.chat_script = [
        ProviderError("unavailable", "Instabilidade temporária.", http_status=503),
        chat_ok("Resposta após retry", model="gemini-fake"),
    ]
    client = make_client([primary, secondary])

    res = client.post("/api/chat", json={"message": "Tenta de novo"})
    assert res.status_code == 200
    assistant = res.json()["assistant_message"]
    assert assistant["provider"] == "gemini"
    assert assistant["content"] == "Resposta após retry"
    assert assistant["fallback_used"] is False
    assert assistant["attempts"][0]["retries"] == 1
    assert assistant["attempts"][0]["status"] == "ok"
    assert len(primary.calls) == 2 and secondary.calls == []


def test_transient_errors_exhaust_retry_then_fallback(make_client):
    primary = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    secondary = FakeProvider("openai", "OpenAI", chat_model="gpt-fake")
    primary.chat_script = [
        ProviderError("unavailable", "Erro 1", http_status=503),
        ProviderError("unavailable", "Erro 2", http_status=503),
        chat_ok("não deve ser chamado"),
    ]
    client = make_client([primary, secondary])
    res = client.post("/api/chat", json={"message": "Fallback após retry"})
    assert res.status_code == 200
    assistant = res.json()["assistant_message"]
    assert assistant["provider"] == "openai"
    assert assistant["fallback_used"] is True
    assert len(primary.calls) == 2  # no máximo 1 retry no candidato principal
    assert len(secondary.calls) == 1


def test_content_policy_aborts_without_fallback(make_client, two_providers):
    primary, secondary = two_providers
    primary.chat_script = [ProviderError("content_policy", "Mensagem bloqueada por política de conteúdo.")]
    client = make_client(two_providers)
    res = client.post("/api/chat", json={"message": "Texto bloqueado"})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "content_policy"
    assert secondary.calls == []


def test_auth_errors_across_all_providers(make_client, two_providers):
    primary, secondary = two_providers
    primary.chat_script = [ProviderError("auth", "Chave inválida.", http_status=401)]
    secondary.chat_script = [ProviderError("auth", "Chave inválida.", http_status=401)]
    client = make_client(two_providers)
    res = client.post("/api/chat", json={"message": "Oi"})
    assert res.status_code == 503
    err = res.json()["error"]
    assert err["code"] == "provider_auth_failed"
    assert "Chave inválida" not in err["message"]  # mensagem segura, sem vazar detalhes do provedor
    status = client.get("/api/status").json()
    assert status["services"]["chat"]["state"] == "cooldown"


def test_selected_model_and_model_unavailable(make_client, two_providers):
    primary, secondary = two_providers
    client = make_client(two_providers)
    res = client.post("/api/chat", json={"message": "Use o secundário", "provider": "openai", "model": "gpt-custom"})
    assert res.status_code == 200
    assistant = res.json()["assistant_message"]
    assert assistant["provider"] == "openai" and assistant["model"] == "gpt-custom"
    assert secondary.calls[0][:2] == ("chat", "gpt-custom")
    assert primary.calls == []

    bad = client.post("/api/chat", json={"message": "Oi", "provider": "desconhecido", "model": "x"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "model_unavailable"
    partial = client.post("/api/chat", json={"message": "Oi", "provider": "openai"})
    assert partial.status_code == 422 and partial.json()["error"]["code"] == "invalid_model_selection"


def test_image_only_provider_cannot_chat(make_client):
    img_only = FakeProvider("gemini", "Google Gemini", supports_chat=False, image_model="gemini-img")
    client = make_client([img_only])
    res = client.post("/api/chat", json={"message": "Oi"})
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "ai_not_configured"


def test_chat_daily_and_minute_limits(make_client, settings):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    settings.daily_requests_per_user = 1
    client = make_client([provider])
    assert client.post("/api/chat", json={"message": "Primeira"}).status_code == 200
    second = client.post("/api/chat", json={"message": "Segunda"})
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "daily_limit_user"
    assert len(provider.calls) == 1


def test_chat_minute_limit(make_client, settings):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    settings.rate_limit_per_minute = 1
    client = make_client([provider])
    assert client.post("/api/chat", json={"message": "Primeira"}).status_code == 200
    second = client.post("/api/chat", json={"message": "Segunda"})
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"
    assert "retry-after" in second.headers


def test_conversation_ownership_between_clients(make_client, two_providers):
    a = make_client(two_providers)
    sent = a.post("/api/chat", json={"message": "Conversa privada do cliente A"}).json()
    conv_id = sent["conversation"]["id"]

    b = make_client(two_providers)
    assert b.get("/api/conversations").json()["conversations"] == []
    assert b.get(f"/api/conversations/{conv_id}").status_code == 404
    assert b.patch(f"/api/conversations/{conv_id}", json={"title": "Hackeada"}).status_code == 404
    assert b.delete(f"/api/conversations/{conv_id}").status_code == 404
    # o cliente A continua com a conversa intacta
    assert a.get(f"/api/conversations/{conv_id}").status_code == 200


def test_models_endpoint_lists_configured_providers(make_client, two_providers):
    primary, secondary = two_providers
    primary.models = None
    secondary.models = None
    client = make_client(two_providers)
    data = client.get("/api/models").json()
    assert data["primary"] == {"provider": "gemini", "model": "gemini-fake"}
    chat_pairs = [(m["provider"], m["model"]) for m in data["chat"]]
    assert ("gemini", "gemini-fake") in chat_pairs and ("openai", "gpt-fake") in chat_pairs
    image_pairs = [(m["provider"], m["model"]) for m in data["image"]]
    assert ("gemini", "gemini-img") in image_pairs and ("openai", "gpt-img") in image_pairs
    assert data["chat"][0]["default"] is True


# ------------------------------------------------------------------ imagens
def test_image_generation_file_download_ownership_and_delete(make_client, tmp_path):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", image_model="gemini-img")
    client = make_client([provider])

    res = client.post("/api/images", json={"prompt": "Um carro esportivo vermelho em estúdio escuro"})
    assert res.status_code == 200, res.text
    image = res.json()["image"]
    assert image["provider"] == "gemini" and image["model"] == "gemini-img"
    assert image["mime"] == "image/png"
    assert image["size_bytes"] == len(FAKE_PNG)
    assert image["url"] == f"/api/images/{image['id']}/file"
    assert image["fallback_used"] is False
    assert len(image["id"]) == 32

    listed = client.get("/api/images").json()["images"]
    assert len(listed) == 1 and listed[0]["id"] == image["id"]

    file_res = client.get(image["url"])
    assert file_res.status_code == 200
    assert file_res.content == FAKE_PNG
    assert file_res.headers["content-type"] == "image/png"
    assert "inline" in file_res.headers["content-disposition"]

    dl = client.get(image["url"] + "?download=1")
    assert dl.status_code == 200
    assert "attachment" in dl.headers["content-disposition"]

    # outro navegador/cliente não acessa nem exclui a imagem
    other = make_client([provider])
    assert other.get(image["url"]).status_code == 404
    assert other.delete(f"/api/images/{image['id']}").status_code == 404
    assert other.get("/api/images").json()["images"] == []

    status = client.get("/api/status").json()
    assert status["usage"]["requests"]["client"]["image"] == 1
    assert status["usage"]["requests"]["global"]["image"] == 1
    image_rows = status["usage"]["by_provider_image"]
    assert image_rows and image_rows[0]["provider"] == "gemini" and image_rows[0]["ok_requests"] == 1

    deleted = client.delete(f"/api/images/{image['id']}")
    assert deleted.status_code == 200
    assert client.get(image["url"]).status_code == 404
    assert client.get("/api/images").json()["images"] == []
    generated_dir = tmp_path / "data" / "generated"
    assert list(generated_dir.glob("*")) == []


def test_image_fallback_and_jpeg_extension(make_client, tmp_path):
    primary = FakeProvider("gemini", "Google Gemini", image_model="gemini-img")
    secondary = FakeProvider("openai", "OpenAI", image_model="gpt-img")
    primary.image_script = [ProviderError("quota", "Cota de imagem esgotada.", retry_after=60.0, http_status=429)]
    secondary.image_script = [ImageResult(data=FAKE_JPEG, mime="image/jpeg", model="gpt-img")]
    client = make_client([primary, secondary])

    res = client.post("/api/images", json={"prompt": "Paisagem ao pôr do sol"})
    assert res.status_code == 200
    image = res.json()["image"]
    assert image["provider"] == "openai" and image["model"] == "gpt-img"
    assert image["mime"] == "image/jpeg" and image["fallback_used"] is True
    assert [(a["provider"], a["status"], a["code"]) for a in image["attempts"]] == [
        ("gemini", "error", "quota"), ("openai", "ok", None),
    ]
    assert image["url"].endswith("/file")
    files = list((tmp_path / "data" / "generated").glob("*.jpg"))
    assert len(files) == 1
    assert client.get(image["url"]).content == FAKE_JPEG


def test_image_all_quota_specific_error(make_client, two_providers):
    primary, secondary = two_providers
    for p in (primary, secondary):
        p.image_script = [ProviderError("quota", "Limite de imagem.", retry_after=120.0, http_status=429)]
    client = make_client(two_providers)
    res = client.post("/api/images", json={"prompt": "Um gato astronauta"})
    assert res.status_code == 429
    err = res.json()["error"]
    assert err["code"] == "image_quota_exhausted"
    assert "imagem" in err["message"].lower() and "cota" in err["message"].lower()
    assert err["message"] != QUOTA_MESSAGE
    # O valor é calculado a partir do cooldown restante (pode variar alguns décimos).
    assert 115.0 <= err["retry_after"] <= 120.0
    assert len(primary.calls) == 1 and len(secondary.calls) == 1
    # não registra uso de imagem que não foi gerada
    assert client.get("/api/status").json()["usage"]["requests"]["client"]["image"] == 0


def test_image_not_configured_and_invalid_bytes(make_client):
    no_image = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_image=False)
    client = make_client([no_image])
    res = client.post("/api/images", json={"prompt": "Uma imagem qualquer"})
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "image_not_configured"

    bad = FakeProvider("gemini", "Google Gemini", image_model="gemini-img")
    bad.image_script = [ImageResult(data=b"isto nao e uma imagem de verdade", mime="image/png", model="gemini-img")]
    client2 = make_client([bad])
    res2 = client2.post("/api/images", json={"prompt": "Uma imagem inválida"})
    assert res2.status_code == 502
    assert res2.json()["error"]["code"] == "invalid_image"
    assert client2.get("/api/images").json()["images"] == []


# ------------------------------------------------------------------ suporte
def test_support_stored_without_smtp(make_client):
    client = make_client()
    res = client.post("/api/support", json={
        "subject": "Dúvida sobre imagens",
        "message": "As imagens estão retornando erro de cota. Como resolver?",
        "email": "pessoa@exemplo.com",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "stored"
    assert data["email_sent"] is False
    assert "não está ativo" in data["message"]
    assert "GitHub" in data["message"]
    assert "SMTP_" not in data["message"]
    assert "enviada" not in data["message"].lower()
    ticket = client.app.state.db.get_ticket(data["ticket_id"])
    assert ticket["status"] == "stored" and ticket["email_sent"] == 0
    assert ticket["subject"] == "Dúvida sobre imagens"
    assert ticket["email"] == "pessoa@exemplo.com"
    page = Path(__file__).resolve().parents[1].joinpath("static", "index.html").read_text(encoding="utf-8")
    assert 'id="supportGithubHint"' in page and "/marulumetemp-lang/jarvis-ai/issues/new/choose" in page


def _configure_smtp(settings):
    settings.smtp_host = "smtp.exemplo.com"
    settings.smtp_user = "conta@exemplo.com"
    settings.smtp_password = "senha-de-app-falsa"
    settings.smtp_from = "conta@exemplo.com"
    settings.support_to_email = "suporte@exemplo.com"


def test_support_email_sent_only_after_smtp_accepts(make_client, monkeypatch, settings):
    _configure_smtp(settings)
    calls = []

    def fake_send(settings, *, ticket_id, subject, message, user_email):
        calls.append({"ticket_id": ticket_id, "subject": subject, "message": message, "user_email": user_email})
        return True, None

    monkeypatch.setattr("app.main.send_support_email", fake_send)
    client = make_client()
    res = client.post("/api/support", json={
        "subject": "Problema no chat", "message": "O chat retornou erro de cota hoje à tarde.",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "sent" and data["email_sent"] is True
    assert "enviada" in data["message"].lower()
    assert calls and calls[0]["ticket_id"] == data["ticket_id"]
    ticket = client.app.state.db.get_ticket(data["ticket_id"])
    assert ticket["status"] == "sent" and ticket["email_sent"] == 1


def test_support_email_failure_is_not_reported_as_sent(make_client, monkeypatch, settings):
    _configure_smtp(settings)

    def failing_send(settings, **kwargs):
        return False, "SMTPAuthenticationError: credenciais recusadas"

    monkeypatch.setattr("app.main.send_support_email", failing_send)
    client = make_client()
    res = client.post("/api/support", json={
        "subject": "Falha de envio", "message": "Mensagem de teste para falha de SMTP.",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "email_failed" and data["email_sent"] is False
    assert "enviada" not in data["message"].lower()
    assert "falhou" in data["message"].lower()
    ticket = client.app.state.db.get_ticket(data["ticket_id"])
    assert ticket["status"] == "email_failed" and ticket["email_sent"] == 0
    assert "credenciais" in (ticket["email_error"] or "")


def test_support_rate_limit(make_client):
    client = make_client()
    body = {"subject": "Assunto válido", "message": "Mensagem válida para o suporte."}
    assert client.post("/api/support", json=body).status_code == 200
    assert client.post("/api/support", json=body).status_code == 200
    third = client.post("/api/support", json=body)
    assert third.status_code == 429
    assert third.json()["error"]["code"] == "rate_limited"


def test_no_secrets_leak_in_status_and_errors(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    provider.chat_script = [ProviderError("auth", "chave AIzaSEGREDO1234567890 inválida")]
    client = make_client([provider])
    res = client.post("/api/chat", json={"message": "Oi"})
    assert res.status_code == 503
    status = client.get("/api/status")
    serialized = status.text + res.text
    assert "AIzaSEGREDO" not in serialized
    assert "test-code" not in status.text


def test_cooldown_wildcard_skips_other_models_after_auth_error(tmp_path):
    """Após erro de autenticação, qualquer modelo do provedor na mesma tarefa fica em espera."""
    from app.config import Settings as S
    from app.db import Database
    from app.providers.router import ModelRouter

    s = S(secret_key="x" * 32, data_dir=tmp_path / "data", max_retries_per_candidate=0)
    s.ensure_dirs()
    db = Database(s.db_path)
    db.init()
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")
    provider.chat_script = [ProviderError("auth", "Chave inválida.")] + [chat_ok("não deveria")]
    router = ModelRouter([provider], s, db)

    async def scenario():
        try:
            await router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, ("gemini", "outro-modelo"), "c1")
            raise AssertionError("deveria falhar")
        except Exception as exc:  # RouterError
            assert getattr(exc, "kind", None) == "auth"
        calls_after_first = len(provider.calls)
        try:
            await router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "c1")
            raise AssertionError("deveria falhar")
        except Exception as exc:
            assert getattr(exc, "kind", None) == "auth"
        assert len(provider.calls) == calls_after_first == 1  # modelo padrão também foi pulado
        assert router.health.state("gemini", "chat", "gemini-fake")["state"] == "cooldown"

    asyncio.run(scenario())
