"""Aplicação FastAPI do JARVIS AI — API, gate de acesso, suporte e arquivos estáticos."""
from __future__ import annotations

import asyncio
import hmac
import logging
import math
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import android_app
from .config import STATIC_DIR, Settings, utc_day_start
from .db import Database
from .providers import build_providers
from .providers.router import ModelRouter
from .schemas import (
    ChatRequest,
    ClodKeyRequest,
    ConversationPatch,
    ImageRequest,
    LoginRequest,
    SupportRequest,
    UploadRequest,
    VideoRequest,
)
from .security import (
    CLIENT_COOKIE,
    SESSION_COOKIE,
    AppError,
    InFlightGuard,
    SlidingWindowLimiter,
    access_state,
    client_id_from_cookie,
    google_user_id_from_session,
    is_https,
    is_valid_email,
    make_google_session_token,
    make_session_token,
    new_client_id,
    normalize_text,
    require_access,
    sanitize_text,
    sign_token,
)
from .services.chat import (
    handle_chat,
    iso,
    message_to_public,
)
from .services.email_service import send_support_email
from .services.google_oauth import (
    OAUTH_STATE_COOKIE,
    OAUTH_STATE_COOKIE_PATH,
    OAUTH_STATE_TTL_SECONDS,
    GoogleOAuthError,
    build_authorization_url,
    exchange_code_for_userinfo,
    make_oauth_state,
    make_pkce_pair,
    read_oauth_state,
)
from .services import clod_video
from .services.clod_video import ClodVideoError
from .services.images import handle_image, image_to_public, resolve_image_path
from .services.uploads import resolve_upload_path, save_upload
from .services.videos import (
    VideoService,
    resolve_frame_path,
    resolve_video_path,
    video_to_public,
)

logger = logging.getLogger("jarvis")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
        "font-src 'self'; connect-src 'self'; media-src 'self' blob:; manifest-src 'self'; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    ),
}


def _apply_security_headers(response: Response) -> None:
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)


def _error_response(exc: AppError) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": exc.code, "message": exc.message}}
    headers: dict[str, str] = {"Cache-Control": "no-store"}
    if exc.retry_after is not None:
        body["error"]["retry_after"] = round(float(exc.retry_after), 1)
        headers["Retry-After"] = str(max(1, int(math.ceil(exc.retry_after))))
    if exc.details is not None:
        body["error"]["details"] = exc.details
    response = JSONResponse(status_code=exc.status_code, content=body, headers=headers)
    _apply_security_headers(response)
    return response


def create_app(settings: Settings | None = None, providers: list | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    provider_list = list(providers) if providers is not None else build_providers(settings)
    router = ModelRouter(provider_list, settings, db)
    limiter = SlidingWindowLimiter()
    inflight = InFlightGuard()
    video_service = VideoService(settings, db, limiter, inflight)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init()
        video_service.mark_interrupted()
        for warning in settings.warnings:
            logger.warning(warning)
        configured = [p.name for p in provider_list if p.configured]
        logger.info("JARVIS AI iniciado. Provedores configurados: %s", ", ".join(configured) or "nenhum")
        yield
        await video_service.shutdown()
        for provider in provider_list:
            try:
                provider.close()
            except Exception:  # pragma: no cover
                pass

    app = FastAPI(
        title="JARVIS AI", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.settings = settings
    app.state.db = db
    app.state.router = router
    app.state.limiter = limiter
    app.state.inflight = inflight
    app.state.video_service = video_service

    # ------------------------------------------------------------------ middleware
    @app.middleware("http")
    async def jarvis_middleware(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            # Upload de imagem e vídeos com quadro inicial de história têm limite próprio
            # (base64); as demais rotas continuam pequenas.
            body_limit = settings.max_request_body_bytes
            if path == "/api/uploads":
                body_limit = max(body_limit, settings.max_upload_body_bytes)
            elif path == "/api/videos":
                body_limit = max(body_limit, settings.max_video_body_bytes)
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    too_big = int(content_length) > body_limit
                except ValueError:
                    too_big = True
                if too_big:
                    return _error_response(AppError(413, "payload_too_large", "Requisição grande demais."))

        client_cookie = request.cookies.get(CLIENT_COOKIE)
        client_id = client_id_from_cookie(client_cookie, settings.secret_key)
        new_cookie = None
        if not client_id:
            client_id = new_client_id()
            new_cookie = sign_token(f"client:{client_id}", settings.secret_key)
        request.state.client_id = client_id

        response = await call_next(request)
        # Endpoints de login/logout podem definir o próprio cookie de cliente (conta Google);
        # nesse caso o middleware não sobrescreve com um cliente anônimo novo.
        endpoint_set_client_cookie = any(
            name.lower() == b"set-cookie" and value.lower().startswith(CLIENT_COOKIE.encode("ascii") + b"=")
            for name, value in response.raw_headers
        )
        if new_cookie and not endpoint_set_client_cookie:
            response.set_cookie(
                CLIENT_COOKIE, new_cookie, max_age=365 * 24 * 3600, path="/",
                httponly=True, samesite="lax", secure=is_https(request),
            )
        _apply_security_headers(response)
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        elif path.startswith("/static/"):
            # Revalidação com ETag a cada acesso: evita que navegadores (principalmente celulares)
            # fiquem presos em versões antigas do JS/CSS após um deploy. As URLs no HTML também
            # levam ?v=... para forçar a troca imediata de cópias já em cache.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    # ------------------------------------------------------------------ handlers de erro
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError):
        return _error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError):
        details = []
        for err in exc.errors()[:8]:
            loc = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
            details.append({"field": loc or "requisição", "message": sanitize_text(err.get("msg", "valor inválido"), 140)})
        response = JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": "Dados inválidos. Verifique os campos enviados.", "details": details}},
        )
        _apply_security_headers(response)
        return response

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            code, message = "not_found", "Recurso não encontrado."
        elif exc.status_code == 405:
            code, message = "method_not_allowed", "Método não permitido."
        else:
            code, message = "http_error", "Requisição inválida."
        response = JSONResponse(status_code=exc.status_code, content={"error": {"code": code, "message": message}})
        _apply_security_headers(response)
        return response

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception):
        logger.error("Erro não tratado em %s %s: %s", request.method, request.url.path, sanitize_text(exc, 300))
        response = JSONResponse(
            status_code=500, content={"error": {"code": "internal_error", "message": "Erro interno no servidor. Tente novamente."}}
        )
        _apply_security_headers(response)
        return response

    # ------------------------------------------------------------------ autenticação / acesso
    def _auth_payload(request: Request) -> dict[str, Any]:
        state = access_state(request)
        payload: dict[str, Any] = {
            "required": bool(state["required"]),
            "authenticated": bool(state["authenticated"]),
            "local_mode": bool(state["local_mode"]),
            "open_access": bool(state.get("open_access")),
            "owner": settings.owner_name,
            "google_login": bool(settings.google_configured),
            "google_login_required": bool(settings.google_login_required),
            "account": state.get("account"),
        }
        if settings.google_login_required and not settings.google_configured:
            payload["message"] = (
                "O login com Google ainda não está configurado neste servidor. "
                "O proprietário precisa definir GOOGLE_CLIENT_ID e GOOGLE_CLIENT_SECRET."
            )
        elif not state["required"] and not state["authenticated"]:
            payload["message"] = (
                "O acesso público ainda não foi liberado. O proprietário precisa definir "
                "JARVIS_ACCESS_CODE ou JARVIS_OPEN_ACCESS=true no servidor."
            )
        return payload

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "service": "jarvis-ai"}

    @app.get("/api/auth/status")
    async def auth_status(request: Request):
        return _auth_payload(request)

    @app.post("/api/auth/login")
    async def auth_login(body: LoginRequest, request: Request, response: Response):
        ip = request.client.host if request.client else "unknown"
        allowed, retry_after = limiter.allow(f"login:{ip}", settings.login_rate_limit_per_10min, 600.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(429, "too_many_attempts", f"Muitas tentativas de acesso. Aguarde {secs} segundo(s) e tente novamente.", retry_after=retry_after)
        if settings.google_login_required or settings.open_access or not settings.access_code:
            raise AppError(400, "access_not_required", "Este servidor não exige código de acesso.")
        candidate = body.code.strip().encode("utf-8")
        if not hmac.compare_digest(candidate, settings.access_code.encode("utf-8")):
            db.log_event(provider=None, task="auth", model=None, level="warning", code="login_failed",
                         message="Tentativa de acesso com código inválido.")
            raise AppError(401, "invalid_code", "Código de acesso inválido.")
        token = make_session_token(settings.session_ttl_seconds, settings.secret_key)
        response.set_cookie(
            SESSION_COOKIE, token, max_age=settings.session_ttl_seconds, path="/",
            httponly=True, samesite="lax", secure=is_https(request),
        )
        payload = _auth_payload(request)
        payload["authenticated"] = True
        return payload

    @app.post("/api/auth/logout")
    async def auth_logout(request: Request, response: Response):
        had_google_session = google_user_id_from_session(request.cookies.get(SESSION_COOKIE), settings.secret_key) is not None
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=is_https(request))
        if had_google_session or settings.google_login_required:
            # Novo cliente anônimo: evita que o próximo visitante deste navegador veja os dados da conta.
            fresh_client = new_client_id()
            response.set_cookie(
                CLIENT_COOKIE, sign_token(f"client:{fresh_client}", settings.secret_key),
                max_age=365 * 24 * 3600, path="/", httponly=True, samesite="lax", secure=is_https(request),
            )
        payload = _auth_payload(request)
        if not settings.open_access or settings.google_login_required:
            payload["authenticated"] = False
        if had_google_session or settings.google_login_required:
            payload["account"] = None
        return payload

    # ------------------------------------------------------------------ login com Google (OAuth 2.0)
    def _google_redirect_uri(request: Request) -> str:
        if settings.google_redirect_uri:
            return settings.google_redirect_uri
        return str(request.base_url).rstrip("/") + "/api/auth/google/callback"

    def _auth_error_redirect(request: Request, error_code: str) -> RedirectResponse:
        response = RedirectResponse(url=f"/?auth_error={error_code}", status_code=302)
        response.delete_cookie(
            OAUTH_STATE_COOKIE, path=OAUTH_STATE_COOKIE_PATH, httponly=True, samesite="lax", secure=is_https(request)
        )
        return response

    @app.get("/api/auth/google/start")
    async def google_login_start(request: Request):
        if not settings.google_configured:
            raise AppError(
                503, "google_not_configured",
                "O login com Google não está configurado neste servidor. "
                "O proprietário precisa definir GOOGLE_CLIENT_ID e GOOGLE_CLIENT_SECRET.",
            )
        ip = request.client.host if request.client else "unknown"
        allowed, retry_after = limiter.allow(f"login:{ip}", settings.login_rate_limit_per_10min, 600.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(
                429, "too_many_attempts",
                f"Muitas tentativas de acesso. Aguarde {secs} segundo(s) e tente novamente.",
                retry_after=retry_after,
            )
        redirect_uri = _google_redirect_uri(request)
        verifier, challenge = make_pkce_pair()
        state, cookie_value = make_oauth_state(settings.secret_key, redirect_uri, verifier)
        target = build_authorization_url(settings.google_client_id, redirect_uri, state, challenge)
        response = RedirectResponse(url=target, status_code=302)
        response.set_cookie(
            OAUTH_STATE_COOKIE, cookie_value, max_age=OAUTH_STATE_TTL_SECONDS, path=OAUTH_STATE_COOKIE_PATH,
            httponly=True, samesite="lax", secure=is_https(request),
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/auth/google/callback")
    async def google_login_callback(request: Request, code: str = "", state: str = "", error: str = ""):
        if not settings.google_configured:
            return _auth_error_redirect(request, "google_not_configured")
        if error:
            return _auth_error_redirect(request, "access_denied" if error == "access_denied" else "google_error")
        saved = read_oauth_state(request.cookies.get(OAUTH_STATE_COOKIE), settings.secret_key)
        if not saved or not state or not hmac.compare_digest(saved["n"], state) or not code:
            return _auth_error_redirect(request, "invalid_state")
        try:
            profile = await exchange_code_for_userinfo(
                client_id=settings.google_client_id, client_secret=settings.google_client_secret,
                redirect_uri=saved["r"], code=code, code_verifier=saved["v"],
            )
        except GoogleOAuthError:
            db.log_event(provider="google", task="auth", model=None, level="warning", code="google_login_failed",
                         message="Falha ao concluir o login com o Google.")
            return _auth_error_redirect(request, "google_error")
        user = db.upsert_google_user(
            google_sub=profile["sub"], email=profile["email"], name=profile["name"], picture=profile["picture"]
        )
        session_token = make_google_session_token(user["id"], settings.session_ttl_seconds, settings.secret_key)
        client_token = sign_token(f"client:{user['client_id']}", settings.secret_key)
        response = RedirectResponse(url="/", status_code=302)
        response.set_cookie(
            SESSION_COOKIE, session_token, max_age=settings.session_ttl_seconds, path="/",
            httponly=True, samesite="lax", secure=is_https(request),
        )
        response.set_cookie(
            CLIENT_COOKIE, client_token, max_age=365 * 24 * 3600, path="/",
            httponly=True, samesite="lax", secure=is_https(request),
        )
        response.delete_cookie(
            OAUTH_STATE_COOKIE, path=OAUTH_STATE_COOKIE_PATH, httponly=True, samesite="lax", secure=is_https(request)
        )
        db.log_event(provider="google", task="auth", model=None, level="info", code="google_login",
                     message="Login com o Google concluído.")
        return response

    # ------------------------------------------------------------------ status / modelos
    @app.get("/api/status", dependencies=[Depends(require_access)])
    async def status(request: Request):
        client_id = request.state.client_id
        now = time.time()
        day_start = utc_day_start(now)
        chat_summary, image_summary = db.usage_summary(day_start)
        state = access_state(request)
        video_usage = video_service.usage(client_id, now)
        return {
            "app": {"name": "JARVIS AI", "owner": settings.owner_name, "version": "1.0.0", "server_time": iso(now)},
            "access": {
                "required": bool(state["required"]), "authenticated": bool(state["authenticated"]),
                "local_mode": bool(state["local_mode"]), "open_access": bool(state.get("open_access")),
                "google_login": bool(settings.google_configured),
                "google_login_required": bool(settings.google_login_required),
                "account": state.get("account"),
            },
            "providers": router.providers_status(),
            "services": {
                "chat": router.task_status("chat"),
                "image": router.task_status("image"),
                "video": video_service.status(),
            },
            "video": {
                "enabled": settings.video_configured,
                "own_key_supported": bool(settings.video_own_key_supported),
                "provider": "clod",
                "provider_name": "CLōD",
                "model": settings.clod_video_model if settings.video_own_key_supported else None,
                "seconds": settings.clod_video_seconds,
                "daily_per_user": video_usage["daily_per_user"],
                "daily_global": video_usage["daily_global"],
                "user_today": video_usage["user_today"],
                "own_today": video_usage["own_today"],
                "global_today": video_usage["global_today"],
                "remaining_user": video_usage["remaining_user"],
                "own_remaining": video_usage["own_remaining"],
                "remaining_global": video_usage["remaining_global"],
                "server_exhausted_today": bool(video_usage.get("server_exhausted_today")),
                "resets_at_utc": video_usage["resets_at_utc"],
            },
            "limits": {
                "rate_limit_per_minute": settings.rate_limit_per_minute,
                "image_rate_limit_per_minute": settings.image_rate_limit_per_minute,
                "video_rate_limit_per_minute": settings.video_rate_limit_per_minute,
                "daily_requests_per_user": settings.daily_requests_per_user,
                "daily_requests_global": settings.daily_requests_global,
                "daily_image_requests_per_user": settings.daily_image_requests_per_user,
                "daily_image_requests_global": settings.daily_image_requests_global,
                "daily_video_requests_per_user": settings.daily_video_requests_per_user,
                "daily_video_requests_global": settings.daily_video_requests_global,
                "daily_support_per_hour": settings.daily_support_per_hour,
                "max_input_chars": settings.max_input_chars,
                "max_image_prompt_chars": settings.max_image_prompt_chars,
                "max_video_prompt_chars": settings.max_video_prompt_chars,
                "max_output_tokens": settings.max_output_tokens,
                "history_max_messages": settings.history_max_messages,
                "history_max_chars": settings.history_max_chars,
                "max_concurrency": settings.max_concurrency,
                "max_upload_bytes": settings.max_upload_bytes,
            },
            "usage": {
                "since_utc": iso(day_start),
                "note": (
                    "Os tokens exibidos são apenas os medidos e informados pelo provedor em cada resposta. "
                    "Quando o provedor não informa o uso, a requisição não entra nas somas de tokens."
                ),
                "by_provider_chat": chat_summary,
                "by_provider_image": image_summary,
                "requests": {
                    "client": {
                        "chat": db.count_requests(client_id, "chat", day_start),
                        "image": db.count_requests(client_id, "image", day_start),
                        "video": db.count_requests(client_id, "video", day_start),
                        "video_own": db.count_requests(client_id, "video_own", day_start),
                    },
                    "global": {
                        "chat": db.count_requests_global("chat", day_start),
                        "image": db.count_requests_global("image", day_start),
                        "video": db.count_requests_global("video", day_start),
                        "video_own": db.count_requests_global("video_own", day_start),
                    },
                },
            },
            "email_configured": settings.email_configured,
        }

    @app.get("/api/models", dependencies=[Depends(require_access)])
    async def models():
        return await router.list_models()

    # ------------------------------------------------------------------ chat
    @app.post("/api/chat", dependencies=[Depends(require_access)])
    async def chat(body: ChatRequest, request: Request):
        return await handle_chat(
            message=body.message, conversation_id=body.conversation_id,
            provider=body.provider, model=body.model,
            client_id=request.state.client_id, db=db, router=router, settings=settings,
            limiter=limiter, inflight=inflight, image_id=body.image_id,
        )

    # ------------------------------------------------------------------ uploads de imagem (visão)
    @app.post("/api/uploads", dependencies=[Depends(require_access)])
    async def create_upload(body: UploadRequest, request: Request):
        client_id = request.state.client_id
        allowed, retry_after = limiter.allow(f"upload:{client_id}", 20, 60.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(
                429, "rate_limited",
                f"Muitos envios de imagem em pouco tempo. Aguarde {secs} segundo(s) e tente novamente.",
                retry_after=retry_after,
            )
        upload = await asyncio.to_thread(
            save_upload,
            db=db, settings=settings, client_id=client_id,
            image_base64=body.image_base64, file_name=body.file_name,
        )
        return {"upload": upload}

    @app.get("/api/uploads/{upload_id}/file", dependencies=[Depends(require_access)])
    async def get_upload_file(upload_id: str, request: Request):
        row = db.get_upload(upload_id)
        path = resolve_upload_path(settings, row) if row else None
        if row is None or row["client_id"] != request.state.client_id or path is None or not path.is_file():
            raise AppError(404, "upload_not_found", "Imagem não encontrada.")
        return FileResponse(
            path, media_type=row.get("mime") or "image/jpeg",
            headers={
                "Cache-Control": "private, max-age=3600",
                "Content-Disposition": f'inline; filename="{path.name}"',
            },
        )

    # ------------------------------------------------------------------ conversas
    def _owned_conversation(conversation_id: str, client_id: str) -> dict[str, Any]:
        conversation = db.get_conversation(conversation_id)
        if conversation is None or conversation["client_id"] != client_id:
            raise AppError(404, "conversation_not_found", "Conversa não encontrada.")
        return conversation

    @app.get("/api/conversations", dependencies=[Depends(require_access)])
    async def list_conversations(request: Request):
        rows = db.list_conversations(request.state.client_id, settings.max_conversations_per_user)
        return {
            "conversations": [
                {
                    "id": r["id"], "title": r["title"], "created_at": r["created_at"],
                    "updated_at": r["updated_at"], "message_count": r.get("message_count", 0),
                }
                for r in rows
            ]
        }

    @app.get("/api/conversations/{conversation_id}", dependencies=[Depends(require_access)])
    async def get_conversation(conversation_id: str, request: Request):
        conversation = _owned_conversation(conversation_id, request.state.client_id)
        messages = [message_to_public(m) for m in db.get_messages(conversation_id) if m["role"] in ("user", "assistant")]
        return {
            "conversation": {
                "id": conversation["id"], "title": conversation["title"],
                "created_at": conversation["created_at"], "updated_at": conversation["updated_at"],
            },
            "messages": messages,
        }

    @app.patch("/api/conversations/{conversation_id}", dependencies=[Depends(require_access)])
    async def rename_conversation(conversation_id: str, body: ConversationPatch, request: Request):
        _owned_conversation(conversation_id, request.state.client_id)
        title = body.title.strip()
        if not title:
            raise AppError(422, "invalid_title", "O título não pode ficar vazio.")
        db.rename_conversation(conversation_id, request.state.client_id, title)
        conversation = db.get_conversation(conversation_id) or {}
        return {"conversation": {"id": conversation_id, "title": title, "updated_at": conversation.get("updated_at")}}

    @app.delete("/api/conversations/{conversation_id}", dependencies=[Depends(require_access)])
    async def delete_conversation(conversation_id: str, request: Request):
        if not db.delete_conversation(conversation_id, request.state.client_id):
            raise AppError(404, "conversation_not_found", "Conversa não encontrada.")
        return {"deleted": True}

    # ------------------------------------------------------------------ imagens
    @app.post("/api/images", dependencies=[Depends(require_access)])
    async def create_image(body: ImageRequest, request: Request):
        image = await handle_image(
            prompt=body.prompt, client_id=request.state.client_id, db=db, router=router,
            settings=settings, limiter=limiter, inflight=inflight,
        )
        return {"image": image}

    @app.get("/api/images", dependencies=[Depends(require_access)])
    async def list_images(request: Request):
        rows = db.list_images(request.state.client_id, limit=24)
        return {"images": [image_to_public(r) for r in rows]}

    @app.get("/api/images/{image_id}/file", dependencies=[Depends(require_access)])
    async def get_image_file(image_id: str, request: Request, download: int = 0):
        row = db.get_image(image_id)
        if row is None or row["client_id"] != request.state.client_id or row["status"] != "ok":
            raise AppError(404, "image_not_found", "Imagem não encontrada.")
        path = resolve_image_path(settings, row)
        if path is None:
            raise AppError(404, "image_not_found", "Imagem não encontrada.")
        disposition = "attachment" if download else "inline"
        return FileResponse(
            path, media_type=row.get("mime") or "image/png",
            headers={"Cache-Control": "private, max-age=3600", "Content-Disposition": f'{disposition}; filename="{path.name}"'},
        )

    @app.delete("/api/images/{image_id}", dependencies=[Depends(require_access)])
    async def delete_image(image_id: str, request: Request):
        row = db.delete_image(image_id, request.state.client_id)
        if row is None:
            raise AppError(404, "image_not_found", "Imagem não encontrada.")
        path = resolve_image_path(settings, row)
        if path is not None:
            try:
                path.unlink()
            except OSError:  # pragma: no cover
                pass
        return {"deleted": True}

    # ------------------------------------------------------------------ vídeos
    @app.post("/api/videos", dependencies=[Depends(require_access)])
    async def create_video(body: VideoRequest, request: Request):
        story = body.story.model_dump() if body.story is not None else None
        # Chave opcional da conta CLōD do próprio usuário (salva no navegador dele).
        # Fica somente em memória nesta requisição/tarefa; nunca é persistida nem logada.
        raw_key = request.headers.get("x-clod-key")
        api_key = None
        if raw_key is not None:
            api_key = clod_video.normalize_api_key(raw_key)
            if api_key is None:
                raise AppError(
                    400, "invalid_clod_key",
                    "A chave da conta CLōD enviada é inválida. Copie a chave completa em "
                    "app.clod.io/user/api-keys e conecte novamente na seção Vídeos.",
                )
        row = video_service.create(
            prompt=body.prompt, client_id=request.state.client_id, story=story, api_key=api_key
        )
        return {"video": video_to_public(row)}

    @app.post("/api/videos/clod/validate", dependencies=[Depends(require_access)])
    async def validate_clod_key(body: ClodKeyRequest, request: Request):
        """Valida a chave da conta CLōD do usuário sem gerar vídeo nem consumir cota."""
        if not settings.video_own_key_supported:
            raise AppError(
                503, "video_not_configured",
                "A conexão de conta CLōD não está disponível neste servidor agora.",
            )
        key = clod_video.normalize_api_key(body.api_key)
        if key is None:
            raise AppError(400, "invalid_clod_key", "Informe uma chave de API válida do CLōD.")
        allowed, retry_after = limiter.allow(f"clod_validate:{request.state.client_id}", 6, 60.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(
                429, "rate_limited",
                f"Muitas tentativas de conectar a conta CLōD. Aguarde {secs} segundo(s) e tente novamente.",
                retry_after=retry_after,
            )
        try:
            valid = await clod_video.validate_api_key(settings, key)
        except ClodVideoError as exc:
            if exc.code == "rate_limited":
                raise AppError(
                    429, "rate_limited",
                    "O CLōD limitou as tentativas agora. Aguarde alguns instantes e tente novamente.",
                    retry_after=exc.retry_after,
                ) from exc
            if exc.code == "key_restricted":
                raise AppError(400, "clod_key_restricted", exc.message) from exc
            raise AppError(
                503, "clod_validation_unavailable",
                "Não foi possível validar a chave no CLōD agora. Tente novamente em instantes.",
            ) from exc
        if not valid:
            raise AppError(
                400, "clod_key_rejected",
                "O CLōD recusou esta chave de API. Confira se você copiou a chave completa em "
                "app.clod.io/user/api-keys e tente novamente.",
            )
        return {"valid": True, "message": "Conta CLōD conectada."}

    @app.get("/api/videos", dependencies=[Depends(require_access)])
    async def list_videos(request: Request):
        rows = video_service.list(request.state.client_id, limit=24)
        return {"videos": [video_to_public(r) for r in rows]}

    @app.get("/api/videos/{video_id}", dependencies=[Depends(require_access)])
    async def get_video(video_id: str, request: Request):
        row = video_service.get(video_id, request.state.client_id)
        return {"video": video_to_public(row)}

    @app.get("/api/videos/{video_id}/file", dependencies=[Depends(require_access)])
    async def get_video_file(video_id: str, request: Request, download: int = 0):
        row = video_service.get(video_id, request.state.client_id)
        if row.get("status") != "ok":
            raise AppError(404, "video_not_found", "Vídeo não encontrado.")
        path = resolve_video_path(settings, row)
        if path is None:
            raise AppError(404, "video_not_found", "Vídeo não encontrado.")
        disposition = "attachment" if download else "inline"
        return FileResponse(
            path, media_type=row.get("mime") or "video/mp4",
            headers={
                "Cache-Control": "private, max-age=3600",
                "Content-Disposition": f'{disposition}; filename="{path.name}"',
            },
        )

    @app.get("/api/videos/{video_id}/frame", dependencies=[Depends(require_access)])
    async def get_video_frame(video_id: str, request: Request):
        """Último quadro do vídeo em JPEG, usado pelo navegador para continuar a história."""
        row = video_service.get(video_id, request.state.client_id)
        if row.get("status") != "ok":
            raise AppError(404, "video_not_found", "Vídeo não encontrado.")
        path = resolve_frame_path(settings, video_id)
        if path is None:
            raise AppError(404, "frame_not_found", "Último quadro não disponível para este vídeo.")
        return FileResponse(
            path, media_type="image/jpeg",
            headers={
                "Cache-Control": "private, max-age=3600",
                "Content-Disposition": f'inline; filename="{path.name}"',
            },
        )

    @app.delete("/api/videos/{video_id}", dependencies=[Depends(require_access)])
    async def delete_video(video_id: str, request: Request):
        video_service.delete(video_id, request.state.client_id)
        return {"deleted": True}

    # ------------------------------------------------------------------ suporte
    @app.post("/api/support", dependencies=[Depends(require_access)])
    async def create_support_ticket(body: SupportRequest, request: Request):
        client_id = request.state.client_id
        subject = normalize_text(body.subject)
        message = normalize_text(body.message)
        email = (body.email or "").strip() or None
        if len(subject) < 3:
            raise AppError(422, "invalid_subject", "Informe um assunto com pelo menos 3 caracteres.")
        if len(message) < 10:
            raise AppError(422, "invalid_message", "Descreva o problema com pelo menos 10 caracteres.")
        if len(message) > 4000:
            raise AppError(422, "message_too_long", "A mensagem de suporte excede o limite de 4000 caracteres.")
        if email and not is_valid_email(email):
            raise AppError(422, "invalid_email", "Informe um e-mail válido ou deixe o campo vazio.")

        allowed, retry_after = limiter.allow(f"support:{client_id}", 2, 60.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(429, "rate_limited", f"Aguarde {secs} segundo(s) para enviar outra mensagem de suporte.", retry_after=retry_after)
        hour_ago = time.time() - 3600
        if db.count_requests(client_id, "support", hour_ago) >= settings.daily_support_per_hour:
            raise AppError(
                429, "support_limit",
                f"Você atingiu o limite de {settings.daily_support_per_hour} mensagens de suporte por hora. Tente novamente mais tarde.",
            )

        ticket = db.add_ticket(client_id=client_id, subject=subject, message=message, email=email,
                               status="stored", email_sent=False)
        ticket_id = ticket["id"]
        db.add_request(client_id, "support")

        if not settings.email_configured:
            return {
                "ticket_id": ticket_id, "status": "stored", "email_sent": False,
                "message": (
                    f"Mensagem registrada no servidor (protocolo #{ticket_id}), mas o envio automático de e-mail "
                    "não está ativo neste servidor. Para falar com a equipe, abra uma issue no GitHub."
                ),
            }

        try:
            sent, error = await asyncio.wait_for(
                asyncio.to_thread(
                    send_support_email, settings, ticket_id=ticket_id, subject=subject, message=message, user_email=email
                ),
                timeout=settings.smtp_timeout_seconds + 5,
            )
        except asyncio.TimeoutError:
            sent, error = False, "timeout ao conectar ao servidor SMTP"
        except Exception as exc:  # noqa: BLE001
            sent, error = False, sanitize_text(f"{type(exc).__name__}: {exc}", 200)

        if sent:
            db.update_ticket(ticket_id, status="sent", email_sent=True)
            return {
                "ticket_id": ticket_id, "status": "sent", "email_sent": True,
                "message": (
                    f"Mensagem enviada para a equipe de suporte (protocolo #{ticket_id}). "
                    "Se você informou um e-mail, a resposta será enviada para ele."
                ),
            }

        db.update_ticket(ticket_id, status="email_failed", email_sent=False, email_error=error)
        db.log_event(provider=None, task="support", model=None, level="error", code="email_failed",
                     message=sanitize_text(error or "falha desconhecida", 240))
        return {
            "ticket_id": ticket_id, "status": "email_failed", "email_sent": False,
            "message": (
                f"Mensagem registrada no servidor (protocolo #{ticket_id}), mas o envio de e-mail falhou. "
                "Verifique as configurações de SMTP no servidor."
            ),
        }

    # ------------------------------------------------------------------ estáticos / SPA
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html", headers={"Cache-Control": "no-cache"})

    @app.get("/privacidade", include_in_schema=False)
    async def privacy():
        return FileResponse(
            STATIC_DIR / "privacidade.html", media_type="text/html", headers={"Cache-Control": "no-cache"}
        )

    # ------------------------------------------------------------------ PWA / app Android (TWA)
    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def web_manifest():
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/.well-known/assetlinks.json", include_in_schema=False)
    async def android_assetlinks():
        # Digital Asset Links: prova que o app Android (com a chave de assinatura
        # configurada) é dono deste domínio; é o que faz o TWA abrir em tela cheia.
        return JSONResponse(
            android_app.assetlinks(),
            media_type="application/json",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/app", include_in_schema=False)
    async def android_app_page():
        template = (STATIC_DIR / "app.html").read_text(encoding="utf-8")
        return HTMLResponse(
            android_app.render_app_page(template, android_app.apk_info()),
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/download/android", include_in_schema=False)
    async def download_android_apk():
        info = android_app.apk_info()
        if info is None:
            raise AppError(404, "apk_not_found", "O aplicativo Android ainda não está disponível para download.")
        return FileResponse(
            info["path"],
            media_type=android_app.APK_MEDIA_TYPE,
            filename=info["filename"],
            headers={"Cache-Control": "no-cache", "X-Checksum-SHA256": info["sha256"]},
        )

    return app
