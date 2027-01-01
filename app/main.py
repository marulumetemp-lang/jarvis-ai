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
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import STATIC_DIR, Settings, utc_day_start
from .db import Database
from .providers import build_providers
from .providers.router import ModelRouter
from .schemas import ChatRequest, ConversationPatch, ImageRequest, LoginRequest, SupportRequest, UploadRequest
from .security import (
    CLIENT_COOKIE,
    SESSION_COOKIE,
    AppError,
    InFlightGuard,
    SlidingWindowLimiter,
    access_state,
    client_id_from_cookie,
    is_https,
    is_valid_email,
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
from .services.images import handle_image, image_to_public, resolve_image_path
from .services.uploads import resolve_upload_path, save_upload

logger = logging.getLogger("jarvis")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
        "font-src 'self'; connect-src 'self'; media-src 'self' blob:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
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

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init()
        for warning in settings.warnings:
            logger.warning(warning)
        configured = [p.name for p in provider_list if p.configured]
        logger.info("JARVIS AI iniciado. Provedores configurados: %s", ", ".join(configured) or "nenhum")
        yield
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

    # ------------------------------------------------------------------ middleware
    @app.middleware("http")
    async def jarvis_middleware(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            # Upload de imagem tem limite próprio (base64); as demais rotas continuam pequenas.
            body_limit = settings.max_request_body_bytes
            if path == "/api/uploads":
                body_limit = max(body_limit, settings.max_upload_body_bytes)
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
        if new_cookie:
            response.set_cookie(
                CLIENT_COOKIE, new_cookie, max_age=365 * 24 * 3600, path="/",
                httponly=True, samesite="lax", secure=is_https(request),
            )
        _apply_security_headers(response)
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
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
        }
        if not state["required"] and not state["authenticated"]:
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
        if settings.open_access or not settings.access_code:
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
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=is_https(request))
        payload = _auth_payload(request)
        if not settings.open_access:
            payload["authenticated"] = False
        return payload

    # ------------------------------------------------------------------ status / modelos
    @app.get("/api/status", dependencies=[Depends(require_access)])
    async def status(request: Request):
        client_id = request.state.client_id
        now = time.time()
        day_start = utc_day_start(now)
        chat_summary, image_summary = db.usage_summary(day_start)
        state = access_state(request)
        return {
            "app": {"name": "JARVIS AI", "owner": settings.owner_name, "version": "1.0.0", "server_time": iso(now)},
            "access": {
                "required": bool(state["required"]), "authenticated": bool(state["authenticated"]),
                "local_mode": bool(state["local_mode"]), "open_access": bool(state.get("open_access")),
            },
            "providers": router.providers_status(),
            "services": {"chat": router.task_status("chat"), "image": router.task_status("image")},
            "limits": {
                "rate_limit_per_minute": settings.rate_limit_per_minute,
                "image_rate_limit_per_minute": settings.image_rate_limit_per_minute,
                "daily_requests_per_user": settings.daily_requests_per_user,
                "daily_requests_global": settings.daily_requests_global,
                "daily_image_requests_per_user": settings.daily_image_requests_per_user,
                "daily_image_requests_global": settings.daily_image_requests_global,
                "daily_support_per_hour": settings.daily_support_per_hour,
                "max_input_chars": settings.max_input_chars,
                "max_image_prompt_chars": settings.max_image_prompt_chars,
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
                    },
                    "global": {
                        "chat": db.count_requests_global("chat", day_start),
                        "image": db.count_requests_global("image", day_start),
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
                    f"Mensagem registrada no servidor (protocolo #{ticket_id}), mas o envio de e-mail ainda não está "
                    "configurado. O proprietário precisa configurar SMTP_HOST, SMTP_USER, SMTP_PASSWORD e "
                    "SUPPORT_TO_EMAIL para receber os avisos por e-mail."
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

    return app
