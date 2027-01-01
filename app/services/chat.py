"""Regras de negócio do chat: histórico reduzido, cotas, limites e mensagens de erro."""
from __future__ import annotations

import math
import time
from typing import Any

from ..config import Settings, utc_day_start
from ..db import Database
from ..providers.router import Attempt, ModelRouter, Outcome, RouterError
from ..security import AppError, InFlightGuard, SlidingWindowLimiter
from .uploads import resolve_upload_path, upload_message_image

# Quantas imagens mais recentes do histórico são reenviadas ao provedor (as demais viram só texto).
MAX_HISTORY_IMAGES = 2

QUOTA_MESSAGE = (
    "Não foi possível responder porque os serviços de IA disponíveis atingiram seus limites de utilização. "
    "Aguarde a renovação da cota ou configure outro provedor."
)


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def make_title(text: str) -> str:
    line = " ".join(text.split())
    if len(line) > 60:
        line = line[:57].rstrip() + "…"
    return line or "Nova conversa"


def build_history(
    messages: list[dict[str, Any]],
    settings: Settings,
    image_loader: Any = None,
) -> list[dict[str, Any]]:
    """Usa apenas as mensagens mais recentes, respeitando limites de quantidade e caracteres.

    `image_loader(image_id)` devolve {"mime": str, "data": bytes} para anexar imagens às
    mensagens do usuário. Apenas as imagens mais recentes são reenviadas (controle de custo).
    """
    picked: list[dict[str, Any]] = []
    total_chars = 0
    for msg in reversed(messages):
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        image_id = msg.get("image_id") if role == "user" else None
        if role not in ("user", "assistant") or (not content and not image_id):
            continue
        if picked and len(picked) >= settings.history_max_messages:
            break
        if picked and total_chars + len(content) > settings.history_max_chars:
            break
        picked.append({"role": role, "content": content, "_image_id": image_id})
        total_chars += len(content)
    picked.reverse()
    # Anexa as imagens das mensagens mais recentes (até MAX_HISTORY_IMAGES)
    if image_loader is not None:
        attached = 0
        for msg in reversed(picked):
            image_id = msg.pop("_image_id", None)
            if not image_id or attached >= MAX_HISTORY_IMAGES:
                continue
            loaded = image_loader(image_id)
            if loaded:
                msg["images"] = [loaded]
                attached += 1
    else:
        for msg in picked:
            msg.pop("_image_id", None)
    # Mescla mensagens consecutivas do mesmo papel (ex.: após uma falha sem resposta)
    merged: list[dict[str, Any]] = []
    for msg in picked:
        if merged and merged[-1]["role"] == msg["role"]:
            prev = merged[-1]
            if prev["content"] and msg["content"]:
                prev["content"] = prev["content"] + "\n\n" + msg["content"]
            elif msg["content"]:
                prev["content"] = msg["content"]
            if msg.get("images"):
                prev.setdefault("images", []).extend(msg["images"])
        else:
            entry: dict[str, Any] = {"role": msg["role"], "content": msg["content"]}
            if msg.get("images"):
                entry["images"] = list(msg["images"])
            merged.append(entry)
    return merged


def message_to_public(msg: dict[str, Any]) -> dict[str, Any]:
    measured = msg.get("total_tokens") is not None
    return {
        "id": msg.get("id"),
        "role": msg.get("role"),
        "content": msg.get("content"),
        "image": upload_message_image(msg.get("image_id")),
        "provider": msg.get("provider"),
        "model": msg.get("model"),
        "created_at": msg.get("created_at"),
        "created_at_iso": iso(msg.get("created_at")),
        "latency_ms": msg.get("latency_ms"),
        "fallback_used": bool(msg.get("fallback_used")),
        "usage": (
            {
                "measured": True,
                "prompt_tokens": msg.get("prompt_tokens"),
                "output_tokens": msg.get("output_tokens"),
                "total_tokens": msg.get("total_tokens"),
                "thoughts_tokens": msg.get("thoughts_tokens"),
            }
            if measured else None
        ),
    }


def attempts_to_public(attempts: list[Attempt]) -> list[dict[str, Any]]:
    return [a.to_dict() for a in attempts]


def _min_remaining(router: ModelRouter, attempts: list[Attempt]) -> float | None:
    remaining = []
    for a in attempts:
        if a.model:
            r = router.health.cooldown_remaining(a.provider, a.task, a.model)
            if r > 0:
                remaining.append(r)
    return min(remaining) if remaining else None


def router_error_to_apperror(exc: RouterError, router: ModelRouter, task: str) -> AppError:
    if exc.kind == "rejected" and exc.error is not None:
        err = exc.error
        if err.code in ("invalid", "content_policy"):
            return AppError(422, err.code, err.message)
        return AppError(503, "provider_error", err.message or "O provedor não pôde processar a solicitação.")

    if task == "image":
        if exc.kind == "not_configured":
            return AppError(
                503, "image_not_configured",
                "Nenhum serviço de geração de imagens está configurado no servidor. "
                "Configure GEMINI_IMAGE_MODEL (com cota disponível) ou OPENAI_API_KEY + OPENAI_IMAGE_MODEL.",
            )
        if exc.kind == "exhausted":
            return AppError(
                429, "image_quota_exhausted",
                "Não foi possível gerar a imagem porque os serviços de geração de imagens configurados "
                "atingiram seus limites de utilização (cota). Aguarde a renovação da cota ou configure outro provedor de imagens.",
                retry_after=_min_remaining(router, exc.attempts),
            )
        if exc.kind == "auth":
            return AppError(
                503, "image_auth_failed",
                "A geração de imagem falhou: os provedores de imagem configurados recusaram a autenticação "
                "ou o modelo de imagem não está disponível. Verifique as chaves e os modelos no servidor.",
            )
        return AppError(
            503, "image_unavailable",
            "A geração de imagem falhou porque os serviços de imagens configurados estão temporariamente "
            "indisponíveis. Tente novamente em instantes.",
        )

    if exc.kind == "vision_not_configured":
        return AppError(
            503, "vision_not_configured",
            "Não foi possível analisar a imagem porque nenhum provedor de IA configurado no servidor aceita imagens. "
            "Configure um provedor com visão (ex.: GEMINI_API_KEY ou OPENAI_API_KEY com um modelo multimodal).",
        )
    if exc.kind == "not_configured":
        return AppError(
            503, "ai_not_configured",
            "Nenhum serviço de IA está configurado no servidor. Configure ao menos um provedor (ex.: GEMINI_API_KEY) no arquivo .env.",
        )
    if exc.kind == "exhausted":
        return AppError(429, "quota_exhausted", QUOTA_MESSAGE, retry_after=_min_remaining(router, exc.attempts))
    if exc.kind == "auth":
        return AppError(
            503, "provider_auth_failed",
            "Não foi possível responder: os provedores configurados falharam na autenticação ou os modelos "
            "configurados não estão disponíveis. Verifique as chaves de API e os modelos no servidor.",
        )
    return AppError(
        503, "providers_unavailable",
        "Não foi possível responder porque os serviços de IA configurados estão temporariamente indisponíveis. "
        "Tente novamente em instantes.",
    )


async def handle_chat(
    *,
    message: str,
    conversation_id: str | None,
    provider: str | None,
    model: str | None,
    client_id: str,
    db: Database,
    router: ModelRouter,
    settings: Settings,
    limiter: SlidingWindowLimiter,
    inflight: InFlightGuard,
    image_id: str | None = None,
) -> dict[str, Any]:
    text = message.strip()
    if not text:
        raise AppError(422, "empty_message", "Digite uma mensagem para o JARVIS.")
    if len(text) > settings.max_input_chars:
        raise AppError(422, "message_too_long", f"A mensagem excede o limite de {settings.max_input_chars} caracteres.")

    # Imagem anexada (opcional): precisa existir, pertencer a este cliente e estar em disco.
    image_upload: dict[str, Any] | None = None
    if image_id:
        image_upload = db.get_upload(image_id)
        image_path = resolve_upload_path(settings, image_upload) if image_upload else None
        if (
            image_upload is None
            or image_upload["client_id"] != client_id
            or image_path is None
            or not image_path.is_file()
        ):
            raise AppError(404, "upload_not_found", "A imagem anexada não foi encontrada. Anexe-a novamente.")
    effective_image_id = image_id if image_upload is not None else None

    if not inflight.try_acquire(client_id, settings.max_inflight_per_client):
        raise AppError(429, "too_many_inflight", "Você já tem uma solicitação em andamento. Aguarde a resposta anterior.")
    try:
        allowed, retry_after = limiter.allow(f"chat:{client_id}", settings.rate_limit_per_minute, 60.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(
                429, "rate_limited",
                f"Muitas mensagens em pouco tempo. Aguarde {secs} segundo(s) e tente novamente.",
                retry_after=retry_after,
            )

        day_start = utc_day_start()
        used_today = db.count_requests(client_id, "chat", day_start)
        if used_today >= settings.daily_requests_per_user:
            raise AppError(
                429, "daily_limit_user",
                f"Você atingiu o limite diário de {settings.daily_requests_per_user} mensagens. "
                "O limite é renovado à meia-noite (UTC).",
            )
        if db.count_requests_global("chat", day_start) >= settings.daily_requests_global:
            raise AppError(
                429, "daily_limit_global",
                "O limite diário global de mensagens do servidor foi atingido. Tente novamente após a renovação (meia-noite UTC).",
            )

        # Validação do modelo selecionado (precisa estar configurado e suportar chat)
        selected: tuple[str, str] | None = None
        if provider is not None or model is not None:
            if not provider or not model:
                raise AppError(422, "invalid_model_selection", "Seleção de modelo inválida.")
            selected_provider = router.providers.get(provider)
            if selected_provider is None or not selected_provider.supports("chat"):
                raise AppError(
                    422, "model_unavailable",
                    "O modelo selecionado não está disponível no servidor. Escolha outra opção nas configurações.",
                )
            selected = (provider, model.strip())

        conversation: dict[str, Any] | None = None
        if conversation_id:
            conversation = db.get_conversation(conversation_id)
            if conversation is None or conversation["client_id"] != client_id:
                raise AppError(404, "conversation_not_found", "Conversa não encontrada.")

        if conversation is None:
            title = make_title(text) if text else "Análise de imagem"
            conversation = db.create_conversation(client_id, title)
            db.prune_conversations(client_id, settings.max_conversations_per_user)

        user_msg = db.add_message(conversation["id"], "user", text, image_id=effective_image_id)

        def load_image(for_image_id: str) -> dict[str, Any] | None:
            row = image_upload if (image_upload and image_upload["id"] == for_image_id) else db.get_upload(for_image_id)
            if row is None or row["client_id"] != client_id:
                return None
            path = resolve_upload_path(settings, row)
            if path is None or not path.is_file():
                return None
            try:
                data = path.read_bytes()
            except OSError:
                return None
            if not data or len(data) > settings.max_upload_bytes:
                return None
            return {"mime": row["mime"], "data": data}

        history = build_history(db.get_messages(conversation["id"]), settings, load_image)
        requires_vision = any(m.get("images") for m in history)

        try:
            outcome: Outcome = await router.run_chat(
                messages=history,
                system=settings.effective_system_prompt(),
                max_output_tokens=settings.max_output_tokens,
                selected=selected,
                client_id=client_id,
                requires_vision=requires_vision,
            )
        except RouterError as exc:
            raise router_error_to_apperror(exc, router, "chat") from exc

        result = outcome.result
        measured = bool(getattr(result, "measured", False))
        usage = {
            "measured": measured,
            "prompt_tokens": result.prompt_tokens if measured else None,
            "output_tokens": result.output_tokens if measured else None,
            "total_tokens": result.total_tokens if measured else None,
            "thoughts_tokens": getattr(result, "thoughts_tokens", None) if measured else None,
        }
        db.add_request(client_id, "chat")
        assistant_msg = db.add_message(
            conversation["id"], "assistant", result.text,
            provider=outcome.provider, model=result.model,
            prompt_tokens=usage["prompt_tokens"], output_tokens=usage["output_tokens"],
            total_tokens=usage["total_tokens"], thoughts_tokens=usage["thoughts_tokens"],
            latency_ms=outcome.latency_ms, fallback_used=outcome.fallback_used,
        )
        db.touch_conversation(conversation["id"])
        conversation = db.get_conversation(conversation["id"]) or conversation

        return {
            "conversation": {
                "id": conversation["id"], "title": conversation["title"],
                "created_at": conversation["created_at"], "updated_at": conversation["updated_at"],
            },
            "user_message": {
                "id": user_msg["id"], "role": "user", "content": user_msg["content"],
                "image": upload_message_image(user_msg.get("image_id")),
                "created_at": user_msg["created_at"], "created_at_iso": iso(user_msg["created_at"]),
            },
            "assistant_message": {
                **message_to_public(assistant_msg),
                "attempts": attempts_to_public(outcome.attempts),
            },
        }
    finally:
        inflight.release(client_id)
