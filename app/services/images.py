"""Regras de negócio da geração de imagens (resultado real, validação e armazenamento local)."""
from __future__ import annotations

import math
import os
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import Settings, utc_day_start
from ..db import Database
from ..providers.base import sniff_image_mime
from ..providers.router import ModelRouter, RouterError
from ..security import AppError, InFlightGuard, SlidingWindowLimiter
from .chat import attempts_to_public, iso, router_error_to_apperror


def image_to_public(row: dict[str, Any], attempts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "prompt": row["prompt"],
        "provider": row.get("provider"),
        "model": row.get("model"),
        "mime": row.get("mime"),
        "size_bytes": row.get("size_bytes"),
        "created_at": row.get("created_at"),
        "created_at_iso": iso(row.get("created_at")),
        "latency_ms": row.get("latency_ms"),
        "url": f"/api/images/{row['id']}/file",
    }
    if attempts is not None:
        out["attempts"] = attempts
        out["fallback_used"] = len(attempts) > 1
    return out


def resolve_image_path(settings: Settings, row: dict[str, Any]) -> Path | None:
    file_name = row.get("file_name")
    if not file_name or "/" in file_name or "\\" in file_name or ".." in file_name:
        return None
    base = settings.generated_dir.resolve()
    path = (base / file_name).resolve()
    if path.parent != base or not path.is_file():
        return None
    return path


async def handle_image(
    *,
    prompt: str,
    client_id: str,
    db: Database,
    router: ModelRouter,
    settings: Settings,
    limiter: SlidingWindowLimiter,
    inflight: InFlightGuard,
) -> dict[str, Any]:
    text = prompt.strip()
    if len(text) < 3:
        raise AppError(422, "prompt_too_short", "Descreva a imagem com pelo menos 3 caracteres.")
    if len(text) > settings.max_image_prompt_chars:
        raise AppError(
            422, "prompt_too_long",
            f"A descrição da imagem excede o limite de {settings.max_image_prompt_chars} caracteres.",
        )

    if not router.image_candidates():
        raise AppError(
            503, "image_not_configured",
            "Nenhum serviço de geração de imagens está configurado no servidor. "
            "Configure GEMINI_IMAGE_MODEL (com cota disponível) ou OPENAI_API_KEY + OPENAI_IMAGE_MODEL.",
        )

    if not inflight.try_acquire(client_id, settings.max_inflight_per_client):
        raise AppError(429, "too_many_inflight", "Você já tem uma solicitação em andamento. Aguarde a anterior terminar.")
    try:
        allowed, retry_after = limiter.allow(f"image:{client_id}", settings.image_rate_limit_per_minute, 60.0)
        if not allowed:
            secs = max(1, math.ceil(retry_after))
            raise AppError(
                429, "rate_limited",
                f"Muitas gerações de imagem em pouco tempo. Aguarde {secs} segundo(s) e tente novamente.",
                retry_after=retry_after,
            )

        day_start = utc_day_start()
        if db.count_requests(client_id, "image", day_start) >= settings.daily_image_requests_per_user:
            raise AppError(
                429, "daily_image_limit_user",
                f"Você atingiu o limite diário de {settings.daily_image_requests_per_user} imagens geradas. "
                "O limite é renovado à meia-noite (UTC).",
            )
        if db.count_requests_global("image", day_start) >= settings.daily_image_requests_global:
            raise AppError(
                429, "daily_image_limit_global",
                "O limite diário global de geração de imagens do servidor foi atingido. Tente novamente após a renovação (meia-noite UTC).",
            )

        started = time.perf_counter()
        try:
            outcome = await router.run_image(text, client_id)
        except RouterError as exc:
            raise router_error_to_apperror(exc, router, "image") from exc
        total_latency = int((time.perf_counter() - started) * 1000)

        result = outcome.result
        sniffed = sniff_image_mime(result.data)
        if sniffed is None:
            raise AppError(
                502, "invalid_image",
                "A geração de imagem falhou: o provedor retornou dados que não são uma imagem válida.",
            )
        mime, ext = sniffed
        image_id = uuid.uuid4().hex
        file_name = f"{image_id}{ext}"
        settings.generated_dir.mkdir(parents=True, exist_ok=True)
        target = settings.generated_dir / file_name
        tmp = settings.generated_dir / f".{image_id}.tmp"
        tmp.write_bytes(result.data)
        os.replace(tmp, target)

        db.add_request(client_id, "image")
        row = db.add_image(
            image_id=image_id, client_id=client_id, prompt=text, provider=outcome.provider, model=result.model,
            file_name=file_name, mime=mime, size_bytes=len(result.data), status="ok",
            latency_ms=total_latency,
        )
        return image_to_public(row, attempts_to_public(outcome.attempts))
    finally:
        inflight.release(client_id)
