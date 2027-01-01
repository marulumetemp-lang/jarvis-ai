"""Segurança: erros padronizados, cookies assinados, limitação de taxa, sanitização e gate de acesso."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import deque
from typing import Any

from fastapi import Request

# ------------------------------------------------------------------ erros


class AppError(Exception):
    """Erro de aplicação com mensagem segura para o usuário final."""

    def __init__(self, status_code: int, code: str, message: str, *, retry_after: float | None = None,
                 details: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.details = details


# ------------------------------------------------------------------ tokens assinados (HMAC-SHA256)


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def sign_token(value: str, secret: str) -> str:
    payload = _b64e(value.encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
    return f"{payload}.{_b64e(sig)}"


def verify_token(token: str | None, secret: str) -> str | None:
    if not token or "." not in token or len(token) > 512:
        return None
    payload, sig = token.rsplit(".", 1)
    expected = _b64e(hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        return _b64d(payload).decode("utf-8")
    except Exception:
        return None


def new_client_id() -> str:
    return secrets.token_hex(16)


SESSION_COOKIE = "jarvis_session"
CLIENT_COOKIE = "jarvis_client"


def make_session_token(ttl_seconds: int, secret: str) -> str:
    return sign_token(f"access:{int(time.time()) + int(ttl_seconds)}", secret)


def session_is_valid(token: str | None, secret: str) -> bool:
    value = verify_token(token, secret)
    if not value or not value.startswith("access:"):
        return False
    try:
        return int(value.split(":", 1)[1]) > time.time()
    except ValueError:
        return False


def client_id_from_cookie(token: str | None, secret: str) -> str | None:
    value = verify_token(token, secret)
    if not value or not value.startswith("client:"):
        return None
    cid = value.split(":", 1)[1]
    return cid if re.fullmatch(r"[a-f0-9]{32}", cid) else None


def make_google_session_token(user_id: str, ttl_seconds: int, secret: str) -> str:
    return sign_token(f"google:{user_id}:{int(time.time()) + int(ttl_seconds)}", secret)


def google_user_id_from_session(token: str | None, secret: str) -> str | None:
    """Devolve o ID da conta Google da sessão (ou None se ausente, inválida, expirada ou de outro tipo)."""
    value = verify_token(token, secret)
    if not value or not value.startswith("google:"):
        return None
    parts = value.split(":")
    if len(parts) != 3 or not re.fullmatch(r"[a-f0-9]{32}", parts[1]):
        return None
    try:
        expires = int(parts[2])
    except ValueError:
        return None
    return parts[1] if expires > time.time() else None


# ------------------------------------------------------------------ gate de acesso


def is_https(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or proto == "https"


def is_direct_local_request(request: Request) -> bool:
    """Somente loopback e sem cabeçalhos de proxy (evita bypass via proxy reverso local)."""
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        return False
    for header in ("x-forwarded-for", "x-real-ip", "forwarded", "cf-connecting-ip", "true-client-ip"):
        if header in request.headers:
            return False
    return True


def _account_from_request(request: Request) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Devolve (usuário_google, conta_pública) a partir do cookie de sessão, se a conta ainda existir."""
    settings = request.app.state.settings
    db = getattr(request.app.state, "db", None)
    user_id = google_user_id_from_session(request.cookies.get(SESSION_COOKIE), settings.secret_key)
    if not user_id or db is None:
        return None, None
    user = db.get_user(user_id)
    if not user:
        return None, None
    return user, {"name": user.get("name") or "", "email": user.get("email") or ""}


def access_state(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    google_user, account = _account_from_request(request)
    google_login = bool(settings.google_configured)
    if settings.google_login_required:
        # Login com Google obrigatório: vale apenas uma sessão de conta Google existente.
        return {
            "required": True, "authenticated": google_user is not None, "local_mode": False,
            "open_access": False, "google_login": google_login, "account": account,
        }
    if settings.open_access:
        # Acesso público livre: qualquer visitante entra sem código de acesso.
        return {
            "required": False, "authenticated": True, "local_mode": False,
            "open_access": True, "google_login": google_login, "account": account,
        }
    if not settings.access_code:
        return {
            "required": False, "authenticated": is_direct_local_request(request), "local_mode": True,
            "open_access": False, "google_login": google_login, "account": account,
        }
    token = request.cookies.get(SESSION_COOKIE)
    return {
        "required": True, "authenticated": session_is_valid(token, settings.secret_key) or google_user is not None,
        "local_mode": False, "open_access": False, "google_login": google_login, "account": account,
    }


def require_access(request: Request) -> None:
    settings = request.app.state.settings
    state = access_state(request)
    if state["authenticated"]:
        return
    if settings.google_login_required:
        if not settings.google_configured:
            raise AppError(
                503, "google_not_configured",
                "O login com Google ainda não foi configurado neste servidor. "
                "O proprietário precisa definir GOOGLE_CLIENT_ID e GOOGLE_CLIENT_SECRET.",
            )
        raise AppError(401, "unauthorized", "Entre com sua conta do Google para continuar.")
    if not state["required"]:
        raise AppError(
            503, "access_not_configured",
            "O acesso público ainda não foi liberado. O proprietário precisa definir JARVIS_ACCESS_CODE "
            "ou JARVIS_OPEN_ACCESS=true no servidor.",
        )
    raise AppError(401, "unauthorized", "Acesso restrito. Informe o código de acesso para continuar.")


# ------------------------------------------------------------------ limitador de janela deslizante


class SlidingWindowLimiter:
    """Limitador em memória por chave (processo único). Retorna (permitido, retry_after_segundos)."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: float) -> tuple[bool, float]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._events.get(key)
            if dq is None:
                dq = deque()
                self._events[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry = max(0.0, dq[0] + window_seconds - now)
                return False, retry
            dq.append(now)
            # limpeza ocasional de chaves antigas
            if len(self._events) > 5000:
                stale = [k for k, v in self._events.items() if not v or v[-1] <= cutoff]
                for k in stale:
                    self._events.pop(k, None)
            return True, 0.0

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


class InFlightGuard:
    """Controla solicitações simultâneas por cliente (proteção contra abuso)."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def try_acquire(self, client_id: str, max_inflight: int) -> bool:
        with self._lock:
            current = self._counts.get(client_id, 0)
            if current >= max_inflight:
                return False
            self._counts[client_id] = current + 1
            return True

    def release(self, client_id: str) -> None:
        with self._lock:
            current = self._counts.get(client_id, 0)
            if current <= 1:
                self._counts.pop(client_id, None)
            else:
                self._counts[client_id] = current - 1


# ------------------------------------------------------------------ sanitização


_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{10,}"),
    re.compile(r"AQ\.[0-9A-Za-z_\-]{10,}"),
    re.compile(r"sk-[0-9A-Za-z_\-]{10,}"),
    re.compile(r"sk-or-v1-[0-9A-Za-z_\-]{10,}"),
    re.compile(r"gsk_[0-9A-Za-z_\-]{10,}"),
    re.compile(r"(?i)bearer\s+[0-9A-Za-z._\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|authorization|password|secret)\s*[=:]\s*\S+"),
]
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(text: Any, limit: int = 300) -> str:
    """Remove segredos acidentais, caracteres de controle e limita o tamanho."""
    value = str(text or "")
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub("[REDACTED]", value)
    value = _CONTROL_RE.sub(" ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > limit:
        value = value[: limit - 1].rstrip() + "…"
    return value


# ------------------------------------------------------------------ validações simples

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+$")


def is_valid_email(value: str) -> bool:
    return bool(value) and len(value) <= 254 and bool(_EMAIL_RE.fullmatch(value))


def normalize_text(value: str) -> str:
    """Normaliza quebras de linha e remove caracteres de controle (mantém \\n e \\t)."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL_RE.sub("", value).strip()
