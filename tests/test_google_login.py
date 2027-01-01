"""Testes do login com conta Google (OAuth 2.0) — totalmente offline (troca de token simulada)."""
from __future__ import annotations

import base64
import hashlib
import sqlite3
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import google_oauth
from app.services.google_oauth import (
    GoogleOAuthError,
    build_authorization_url,
    exchange_code_for_userinfo,
    make_oauth_state,
    make_pkce_pair,
    read_oauth_state,
)
from app.security import make_google_session_token, sign_token
from conftest import FakeProvider


def make_settings(tmp_path, **overrides) -> Settings:
    base = dict(
        access_code="",
        open_access=False,
        secret_key="s" * 48,
        data_dir=tmp_path / "data",
        google_client_id="cid-de-teste.apps.googleusercontent.com",
        google_client_secret="GOCSPX-segredo-de-teste",
        google_redirect_uri="https://jarvis.example/api/auth/google/callback",
        google_login_required=True,
        max_retries_per_candidate=0,
        retry_delay_seconds=0.0,
        rate_limit_per_minute=50,
    )
    base.update(overrides)
    return Settings(**base)


def fake_profile(**overrides):
    profile = {
        "sub": "109876543210987654321",
        "email": "ana@example.com",
        "name": "Ana Silva",
        "picture": "https://lh3.googleusercontent.com/a/foto",
    }
    profile.update(overrides)
    return profile


@pytest.fixture
def google_env(monkeypatch):
    """Substitui a troca real de código junto ao Google e registra os argumentos recebidos."""
    state = {"calls": [], "profile": fake_profile(), "error": None}

    async def fake_exchange(**kwargs):
        state["calls"].append(kwargs)
        if state["error"]:
            raise state["error"]
        return dict(state["profile"])

    monkeypatch.setattr("app.main.exchange_code_for_userinfo", fake_exchange)
    return state


def _start_google(client: TestClient):
    res = client.get("/api/auth/google/start", follow_redirects=False)
    assert res.status_code == 302, res.text
    location = res.headers["location"]
    assert location.startswith(google_oauth.GOOGLE_AUTH_ENDPOINT + "?")
    query = parse_qs(urlparse(location).query)
    return res, location, query


def _finish_google(client: TestClient, code: str = "codigo-de-teste"):
    _res, _location, query = _start_google(client)
    state = query["state"][0]
    return client.get(
        "/api/auth/google/callback",
        params={"code": code, "state": state},
        follow_redirects=False,
    )


def test_google_required_gate_and_full_login_flow(tmp_path, google_env):
    settings = make_settings(tmp_path)
    providers = [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")]
    with TestClient(create_app(settings, providers), client=("203.0.113.50", 5000)) as client:
        auth = client.get("/api/auth/status").json()
        assert auth["required"] is True
        assert auth["authenticated"] is False
        assert auth["open_access"] is False
        assert auth["google_login"] is True
        assert auth["google_login_required"] is True
        assert auth["account"] is None

        # Rotas protegidas exigem login (401) e o código de acesso não é aceito nesse modo.
        blocked = client.get("/api/status")
        assert blocked.status_code == 401
        assert blocked.json()["error"]["message"] == "Entre com sua conta do Google para continuar."
        code_login = client.post("/api/auth/login", json={"code": "qualquer"})
        assert code_login.status_code == 400
        assert code_login.json()["error"]["code"] == "access_not_required"

        # Início do fluxo: redireciona ao Google com PKCE S256, state e escopos básicos.
        start_res, _location, query = _start_google(client)
        assert query["client_id"] == [settings.google_client_id]
        assert query["redirect_uri"] == [settings.google_redirect_uri]
        assert query["response_type"] == ["code"]
        assert query["scope"] == ["openid email profile"]
        assert query["code_challenge_method"] == ["S256"]
        assert query["prompt"] == ["select_account"]
        assert len(query["state"][0]) >= 16
        state_cookie = client.cookies.get("jarvis_oauth_state")
        assert state_cookie
        assert "jarvis_oauth_state=" in start_res.headers.get("set-cookie", "")
        assert "httponly" in start_res.headers.get("set-cookie", "").lower()
        assert "path=/api/auth/google" in start_res.headers.get("set-cookie", "").lower()

        callback = client.get(
            "/api/auth/google/callback",
            params={"code": "codigo-de-teste", "state": query["state"][0]},
            follow_redirects=False,
        )
        assert callback.status_code == 302
        assert callback.headers["location"] == "/"

        # A troca recebeu o verificador PKCE que corresponde ao desafio enviado.
        assert len(google_env["calls"]) == 1
        call = google_env["calls"][0]
        assert call["client_id"] == settings.google_client_id
        assert call["client_secret"] == settings.google_client_secret
        assert call["redirect_uri"] == settings.google_redirect_uri
        assert call["code"] == "codigo-de-teste"
        expected_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(call["code_verifier"].encode("ascii")).digest())
            .rstrip(b"=").decode("ascii")
        )
        assert expected_challenge == query["code_challenge"][0]

        # Cookies: sessão Google + cliente da conta; cookie de estado do OAuth é apagado.
        set_cookies = callback.headers.get_list("set-cookie")
        joined = "\n".join(set_cookies).lower()
        assert "jarvis_session=" in joined and "httponly" in joined and "samesite=lax" in joined
        assert "jarvis_client=" in joined
        assert "jarvis_oauth_state=" in joined and "max-age=0" in joined

        # Conta criada no banco e dados do perfil normalizados.
        app = client.app
        users = app.state.db
        assert users.count_users() == 1
        status = client.get("/api/auth/status").json()
        assert status["authenticated"] is True
        assert status["account"] == {"name": "Ana Silva", "email": "ana@example.com"}
        full = client.get("/api/status")
        assert full.status_code == 200
        assert full.json()["access"]["account"] == {"name": "Ana Silva", "email": "ana@example.com"}
        assert full.json()["access"]["google_login_required"] is True

        # O cookie de cliente agora é o cliente estável da conta (conversas vinculadas à conta).
        row = users.get_user(_user_id_from_cookie(client, settings))
        assert row is not None
        assert row["email"] == "ana@example.com"
        assert row["client_id"] in _cookie_client_ids(client, settings)

        # Segundo login com a mesma conta Google reaproveita a conta (não duplica).
        _res, _loc, query2 = _start_google(client)
        second = client.get(
            "/api/auth/google/callback",
            params={"code": "outro-codigo", "state": query2["state"][0]},
            follow_redirects=False,
        )
        assert second.status_code == 302
        assert users.count_users() == 1
        assert _user_id_from_cookie(client, settings) == row["id"]

        # Logout: encerra a sessão, limpa a conta e troca o cliente por um anônimo novo.
        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        body = out.json()
        assert body["authenticated"] is False
        assert body["account"] is None
        assert client.get("/api/status").status_code == 401
        assert client.get("/api/auth/status").json()["authenticated"] is False
        new_client_ids = _cookie_client_ids(client, settings)
        assert row["client_id"] not in new_client_ids


def _user_id_from_cookie(client: TestClient, settings: Settings) -> str:
    from app.security import google_user_id_from_session

    return google_user_id_from_session(client.cookies.get("jarvis_session"), settings.secret_key) or ""


def _cookie_client_ids(client: TestClient, settings: Settings) -> set[str]:
    from app.security import client_id_from_cookie

    found = set()
    for cookie in client.cookies.jar:
        if cookie.name == "jarvis_client":
            cid = client_id_from_cookie(cookie.value, settings.secret_key)
            if cid:
                found.add(cid)
    return found


def test_google_callback_rejects_bad_state_and_handles_errors(tmp_path, google_env):
    settings = make_settings(tmp_path)
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("203.0.113.51", 5000)) as client:
        # sem cookie de estado
        res = client.get("/api/auth/google/callback", params={"code": "x", "state": "y"}, follow_redirects=False)
        assert res.status_code == 302
        assert res.headers["location"] == "/?auth_error=invalid_state"

        # state que não confere com o cookie
        _res, _loc, query = _start_google(client)
        mismatch = client.get(
            "/api/auth/google/callback",
            params={"code": "x", "state": "outro-state"},
            follow_redirects=False,
        )
        assert mismatch.headers["location"] == "/?auth_error=invalid_state"
        assert google_env["calls"] == []

        # usuário negou o acesso no Google
        denied = client.get(
            "/api/auth/google/callback",
            params={"error": "access_denied", "state": "qualquer"},
            follow_redirects=False,
        )
        assert denied.headers["location"] == "/?auth_error=access_denied"

        # outro erro do Google
        other = client.get(
            "/api/auth/google/callback",
            params={"error": "server_error", "state": "qualquer"},
            follow_redirects=False,
        )
        assert other.headers["location"] == "/?auth_error=google_error"

        # falha na troca do código junto ao Google
        google_env["error"] = GoogleOAuthError("O Google recusou a autorização.")
        failed = _finish_google(client)
        assert failed.status_code == 302
        assert failed.headers["location"] == "/?auth_error=google_error"
        assert client.get("/api/auth/status").json()["authenticated"] is False
        assert client.get("/api/status").status_code == 401

        # o cookie de estado foi apagado após a falha
        after = client.get(
            "/api/auth/google/callback",
            params={"code": "x", "state": "y"},
            follow_redirects=False,
        )
        assert after.headers["location"] == "/?auth_error=invalid_state"


def test_google_login_coexists_with_open_access(tmp_path, google_env):
    settings = make_settings(tmp_path, google_login_required=False, open_access=True)
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("203.0.113.52", 5000)) as client:
        auth = client.get("/api/auth/status").json()
        assert auth["required"] is False
        assert auth["authenticated"] is True
        assert auth["open_access"] is True
        assert auth["google_login"] is True
        assert auth["google_login_required"] is False
        assert auth["account"] is None

        callback = _finish_google(client)
        assert callback.status_code == 302 and callback.headers["location"] == "/"
        auth = client.get("/api/auth/status").json()
        assert auth["authenticated"] is True
        assert auth["account"] == {"name": "Ana Silva", "email": "ana@example.com"}
        assert _cookie_client_ids(client, settings)

        # Ao sair, o acesso público continua liberado, mas a conta é desvinculada do navegador.
        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        body = out.json()
        assert body["authenticated"] is True
        assert body["account"] is None
        after = client.get("/api/auth/status").json()
        assert after["account"] is None
        assert after["authenticated"] is True
        assert client.get("/api/status").status_code == 200


def test_google_login_optional_with_access_code(tmp_path, google_env):
    settings = make_settings(tmp_path, google_login_required=False, access_code="codigo-secreto")
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("203.0.113.53", 5000)) as client:
        auth = client.get("/api/auth/status").json()
        assert auth["required"] is True and auth["authenticated"] is False
        assert auth["google_login"] is True and auth["google_login_required"] is False

        # código de acesso continua funcionando
        login = client.post("/api/auth/login", json={"code": "codigo-secreto"})
        assert login.status_code == 200 and login.json()["authenticated"] is True
        assert login.json()["account"] is None
        # e o login com Google também
        logout = client.post("/api/auth/logout")
        assert logout.json()["authenticated"] is False
        callback = _finish_google(client)
        assert callback.status_code == 302
        status = client.get("/api/auth/status").json()
        assert status["authenticated"] is True
        assert status["account"]["email"] == "ana@example.com"


def test_google_required_without_credentials_is_blocked_safely(tmp_path):
    settings = make_settings(tmp_path, google_client_id="", google_client_secret="")
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("203.0.113.54", 5000)) as client:
        auth = client.get("/api/auth/status").json()
        assert auth["required"] is True and auth["authenticated"] is False
        assert auth["google_login"] is False and auth["google_login_required"] is True
        assert "GOOGLE_CLIENT_ID" in auth["message"]
        blocked = client.get("/api/status")
        assert blocked.status_code == 503
        assert blocked.json()["error"]["code"] == "google_not_configured"
        start = client.get("/api/auth/google/start", follow_redirects=False)
        assert start.status_code == 503
        assert start.json()["error"]["code"] == "google_not_configured"
        callback = client.get("/api/auth/google/callback", params={"code": "x", "state": "y"}, follow_redirects=False)
        assert callback.status_code == 302
        assert callback.headers["location"] == "/?auth_error=google_not_configured"


def test_google_start_rate_limited(tmp_path, google_env):
    settings = make_settings(tmp_path, login_rate_limit_per_10min=2)
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("203.0.113.55", 5000)) as client:
        for _ in range(2):
            assert client.get("/api/auth/google/start", follow_redirects=False).status_code == 302
        blocked = client.get("/api/auth/google/start", follow_redirects=False)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "too_many_attempts"
        assert "retry-after" in blocked.headers


def test_google_session_requires_existing_account_and_valid_signature(tmp_path):
    settings = make_settings(tmp_path)
    providers = [FakeProvider("gemini", "Google Gemini")]
    with TestClient(create_app(settings, providers), client=("203.0.113.56", 5000)) as client:
        db = client.app.state.db
        user = db.upsert_google_user(google_sub="sub-x", email="x@example.com", name="X", picture="")
        token = make_google_session_token(user["id"], settings.session_ttl_seconds, settings.secret_key)
        assert token

        # Sessão de outro tipo (código de acesso) não vale como login Google.
        code_token = sign_token(f"code:{int(__import__('time').time()) + 600}", settings.secret_key)
        client.cookies.set("jarvis_session", code_token)
        assert client.get("/api/auth/status").json()["authenticated"] is False

        # Assinatura errada não vale.
        bad = token[:-4] + "AAAA"
        client.cookies.set("jarvis_session", bad)
        assert client.get("/api/auth/status").json()["authenticated"] is False

        # Token válido vale enquanto a conta existir.
        client.cookies.set("jarvis_session", token)
        assert client.get("/api/auth/status").json()["authenticated"] is True
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        assert client.get("/api/auth/status").json()["authenticated"] is False


def test_privacidade_page(tmp_path):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, providers=[FakeProvider("gemini")]), client=("203.0.113.57", 5000)) as client:
        res = client.get("/privacidade")
        assert res.status_code == 200
        assert "Política de privacidade" in res.text
        assert "openid" in res.text and "jarvis_oauth_state" in res.text
        assert "script-src 'self'" in res.headers["content-security-policy"]
        # sem scripts ou estilos inline (compatível com a CSP)
        assert "<script" not in res.text
        assert "style=" not in res.text


def test_static_assets_revalidate_and_bust_mobile_cache(tmp_path):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, providers=[FakeProvider("gemini")]), client=("203.0.113.58", 5000)) as client:
        index = client.get("/")
        assert "/static/js/app.js?v=" in index.text
        assert "/static/css/style.css?v=" in index.text
        privacy = client.get("/privacidade")
        assert "/static/css/style.css?v=" in privacy.text
        # Um deploy novo precisa chegar mesmo em navegadores que guardam cópias antigas em cache.
        js = client.get("/static/js/app.js")
        assert js.status_code == 200 and js.headers["cache-control"] == "no-cache"
        css = client.get("/static/css/style.css")
        assert css.status_code == 200 and css.headers["cache-control"] == "no-cache"
        # A URL versionada continua servindo o mesmo arquivo (query string é ignorada).
        versioned = client.get("/static/js/app.js?v=20270101-2")
        assert versioned.status_code == 200 and versioned.text == js.text


# ------------------------------------------------------------------ unidade: serviço OAuth
def test_pkce_pair_and_oauth_state_helpers():
    verifier, challenge = make_pkce_pair()
    assert len(verifier) >= 43
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    assert challenge == expected

    secret = "k" * 48
    nonce, cookie = make_oauth_state(secret, "https://x/callback", verifier)
    data = read_oauth_state(cookie, secret)
    assert data is not None
    assert data["n"] == nonce and data["v"] == verifier and data["r"] == "https://x/callback"
    # assinatura/segredo errado ou cookie adulterado
    assert read_oauth_state(cookie, "z" * 48) is None
    assert read_oauth_state(cookie + "x", secret) is None
    assert read_oauth_state(None, secret) is None
    # expirado
    _n, expired = make_oauth_state(secret, "https://x/callback", verifier, ttl_seconds=-1)
    assert read_oauth_state(expired, secret) is None

    url = build_authorization_url("cid", "https://x/callback", nonce, challenge)
    query = parse_qs(urlparse(url).query)
    assert query["client_id"] == ["cid"]
    assert query["state"] == [nonce]
    assert query["code_challenge"] == [challenge]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["openid email profile"]


class _FakeResponse:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_exchange_code_for_userinfo_success_and_failures(monkeypatch):
    import asyncio

    import httpx

    state = {"post": [], "get": [], "token_res": _FakeResponse(200, {"access_token": "tok-123"}),
             "info_res": _FakeResponse(200, {"sub": "42", "email": "Bia@Example.com", "name": "Bia", "email_verified": True, "picture": "javascript:alert(1)"})}

    class FakeAsyncClient:
        def __init__(self, timeout=None):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, headers=None):
            state["post"].append((url, data))
            res = state["token_res"]
            if isinstance(res, Exception):
                raise res
            return res

        async def get(self, url, headers=None):
            state["get"].append((url, headers))
            res = state["info_res"]
            if isinstance(res, Exception):
                raise res
            return res

    monkeypatch.setattr(google_oauth.httpx, "AsyncClient", FakeAsyncClient)

    profile = asyncio.run(exchange_code_for_userinfo(
        client_id="cid", client_secret="sec", redirect_uri="https://x/cb", code="abc", code_verifier="ver",
    ))
    assert profile == {"sub": "42", "email": "bia@example.com", "name": "Bia", "picture": ""}
    assert state["post"][0][0] == google_oauth.GOOGLE_TOKEN_ENDPOINT
    assert state["post"][0][1]["grant_type"] == "authorization_code"
    assert state["post"][0][1]["code_verifier"] == "ver"
    assert state["get"][0][0] == google_oauth.GOOGLE_USERINFO_ENDPOINT
    assert state["get"][0][1] == {"Authorization": "Bearer tok-123"}

    # falha de rede na troca
    state["token_res"] = httpx.ConnectError("sem rede")
    with pytest.raises(GoogleOAuthError):
        asyncio.run(exchange_code_for_userinfo(client_id="c", client_secret="s", redirect_uri="r", code="c", code_verifier="v"))

    # token recusado
    state["token_res"] = _FakeResponse(400, {"error": "invalid_grant"})
    with pytest.raises(GoogleOAuthError):
        asyncio.run(exchange_code_for_userinfo(client_id="c", client_secret="s", redirect_uri="r", code="c", code_verifier="v"))

    # resposta sem access_token
    state["token_res"] = _FakeResponse(200, {"token_type": "Bearer"})
    with pytest.raises(GoogleOAuthError):
        asyncio.run(exchange_code_for_userinfo(client_id="c", client_secret="s", redirect_uri="r", code="c", code_verifier="v"))

    # e-mail não verificado é rejeitado
    state["token_res"] = _FakeResponse(200, {"access_token": "tok"})
    state["info_res"] = _FakeResponse(200, {"sub": "42", "email": "bia@example.com", "email_verified": False})
    with pytest.raises(GoogleOAuthError, match="verificado"):
        asyncio.run(exchange_code_for_userinfo(client_id="c", client_secret="s", redirect_uri="r", code="c", code_verifier="v"))

    # perfil sem e-mail é rejeitado
    state["info_res"] = _FakeResponse(200, {"sub": "42"})
    with pytest.raises(GoogleOAuthError):
        asyncio.run(exchange_code_for_userinfo(client_id="c", client_secret="s", redirect_uri="r", code="c", code_verifier="v"))


def test_db_upsert_google_user_keeps_stable_ids(tmp_path):
    from app.db import Database

    db = Database(tmp_path / "data" / "jarvis.db")
    db.init()
    first = db.upsert_google_user(google_sub="sub-1", email="a@example.com", name="A", picture="https://x/a.png")
    second = db.upsert_google_user(google_sub="sub-1", email="novo@example.com", name="A Novo", picture="")
    assert second["id"] == first["id"]
    assert second["client_id"] == first["client_id"]
    assert second["email"] == "novo@example.com"
    assert second["name"] == "A Novo"
    assert db.count_users() == 1
    other = db.upsert_google_user(google_sub="sub-2", email="b@example.com", name="B", picture="")
    assert other["id"] != first["id"]
    assert other["client_id"] != first["client_id"]
    assert db.count_users() == 2
    assert db.get_user(first["id"])["email"] == "novo@example.com"


def test_settings_google_env_parsing(monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid-env")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "sec-env")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://app.example/api/auth/google/callback")
    monkeypatch.setenv("JARVIS_REQUIRE_GOOGLE_LOGIN", "true")
    monkeypatch.setenv("JARVIS_OPEN_ACCESS", "false")
    monkeypatch.setenv("JARVIS_ACCESS_CODE", "")
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    settings = Settings.from_env()
    assert settings.google_client_id == "cid-env"
    assert settings.google_client_secret == "sec-env"
    assert settings.google_redirect_uri == "https://app.example/api/auth/google/callback"
    assert settings.google_login_required is True
    assert settings.google_configured is True
    assert any("JARVIS_REQUIRE_GOOGLE_LOGIN" in w for w in settings.warnings)
    # não vaza segredo nos avisos
    assert all("sec-env" not in w for w in settings.warnings)

    # sem credenciais + login obrigatório → aviso e não configurado
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    bare = Settings.from_env()
    assert bare.google_configured is False
    assert any("GOOGLE_CLIENT_ID" in w for w in bare.warnings)
