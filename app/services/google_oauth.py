"""Login com a conta do Google (OAuth 2.0 + OpenID Connect) — somente backend.

O fluxo é o de código de autorização com PKCE: o navegador é redirecionado ao
Google, volta para /api/auth/google/callback com um código de uso único e o
servidor troca esse código por um token de acesso e pelos dados básicos do
perfil (sub, e-mail, nome e foto). Nenhum token do Google fica no navegador
nem é gravado no banco; o JARVIS emite o próprio cookie de sessão assinado.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from ..security import sign_token, verify_token

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_SCOPES = "openid email profile"
OAUTH_STATE_COOKIE = "jarvis_oauth_state"
OAUTH_STATE_COOKIE_PATH = "/api/auth/google"
OAUTH_STATE_TTL_SECONDS = 600  # 10 minutos para concluir o retorno do Google


class GoogleOAuthError(Exception):
    """Falha no fluxo OAuth com o Google (mensagem segura, sem tokens nem detalhes internos)."""


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_pkce_pair() -> tuple[str, str]:
    """Retorna (code_verifier, code_challenge S256)."""
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def make_oauth_state(
    secret: str, redirect_uri: str, verifier: str, ttl_seconds: int = OAUTH_STATE_TTL_SECONDS
) -> tuple[str, str]:
    """Retorna (state enviado ao Google, valor do cookie assinado).

    O cookie guarda o nonce, o verificador PKCE, a URI de redirecionamento e a
    expiração; o parâmetro ``state`` da URL é apenas o nonce, conferido no retorno.
    """
    nonce = secrets.token_urlsafe(24)
    expires = int(time.time()) + int(ttl_seconds)
    payload = json.dumps({"n": nonce, "v": verifier, "r": redirect_uri, "e": expires}, separators=(",", ":"))
    cookie_value = sign_token("oauth:" + payload, secret)
    return nonce, cookie_value


def read_oauth_state(cookie_value: str | None, secret: str) -> dict[str, Any] | None:
    value = verify_token(cookie_value, secret)
    if not value or not value.startswith("oauth:"):
        return None
    try:
        data = json.loads(value[len("oauth:"):])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        expires = int(data.get("e", 0))
    except (TypeError, ValueError):
        return None
    if expires <= time.time():
        return None
    for key in ("n", "v", "r"):
        if not isinstance(data.get(key), str) or not data.get(key):
            return None
    return data


def build_authorization_url(client_id: str, redirect_uri: str, state: str, code_challenge: str) -> str:
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": GOOGLE_SCOPES,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    })
    return f"{GOOGLE_AUTH_ENDPOINT}?{query}"


async def exchange_code_for_userinfo(
    *, client_id: str, client_secret: str, redirect_uri: str, code: str, code_verifier: str, timeout: float = 15.0
) -> dict[str, Any]:
    """Troca o código de autorização pelos dados básicos do perfil Google."""
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            token_res = await client.post(
                GOOGLE_TOKEN_ENDPOINT,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "code_verifier": code_verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                },
            )
        except httpx.HTTPError as exc:
            raise GoogleOAuthError("Não foi possível conectar ao Google.") from exc
        if token_res.status_code != 200:
            raise GoogleOAuthError("O Google recusou a autorização.")
        try:
            token_data = token_res.json()
        except ValueError as exc:
            raise GoogleOAuthError("Resposta inválida do Google.") from exc
        access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
        if not isinstance(access_token, str) or not access_token:
            raise GoogleOAuthError("O Google não retornou um token de acesso.")

        try:
            info_res = await client.get(
                GOOGLE_USERINFO_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"}
            )
        except httpx.HTTPError as exc:
            raise GoogleOAuthError("Não foi possível conectar ao Google.") from exc
        if info_res.status_code != 200:
            raise GoogleOAuthError("Não foi possível obter o perfil do Google.")
        try:
            info = info_res.json()
        except ValueError as exc:
            raise GoogleOAuthError("Resposta inválida do Google.") from exc

    if not isinstance(info, dict):
        raise GoogleOAuthError("Resposta inválida do Google.")
    sub = info.get("sub")
    email = info.get("email")
    if not isinstance(sub, str) or not sub.strip() or not isinstance(email, str) or "@" not in email:
        raise GoogleOAuthError("Perfil do Google incompleto.")
    if info.get("email_verified") is False:
        raise GoogleOAuthError("O e-mail da conta do Google não está verificado.")
    clean_email = email.strip().lower()[:254]
    name = str(info.get("name") or "").strip()[:120] or clean_email.split("@", 1)[0][:120]
    picture = str(info.get("picture") or "").strip()
    if picture and not picture.startswith("https://"):
        picture = ""
    return {
        "sub": sub.strip()[:255],
        "email": clean_email,
        "name": name,
        "picture": picture[:500],
    }
