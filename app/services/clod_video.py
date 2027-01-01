"""Cliente HTTP do serviço de vídeo CLōD (API compatível com OpenAI, modelo gratuito LTX 2.5).

A chave de API fica somente no servidor (variável de ambiente CLOD_API_KEY) e nunca é
registrada em logs nem devolvida ao navegador. A API é assíncrona: o envio cria um
trabalho, o acompanhamento consulta o estado e o arquivo MP4 é baixado ao final.
"""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import quote

import httpx

from ..config import Settings
from ..security import sanitize_text

PROVIDER_NAME = "clod"
PROVIDER_DISPLAY = "CLōD"

# Mensagens seguras para o usuário final, por código de erro devolvido pela API.
_ERROR_MAP: dict[str, tuple[str, str]] = {
    "invalid_api_key": ("auth", "O serviço de vídeo recusou a credencial configurada no servidor."),
    "insufficient_quota": (
        "quota",
        "A conta do serviço de vídeo está sem créditos para gerar vídeos agora. "
        "Tente novamente quando a cota gratuita renovar.",
    ),
    "budget_exceeded": ("quota", "O serviço de vídeo não tem saldo disponível para gerar vídeos agora."),
    "free_allowance_unavailable": (
        "quota",
        "Os vídeos grátis não estão disponíveis para a conta do serviço de vídeo neste momento.",
    ),
    "human_check_required": (
        "quota",
        "O serviço de vídeo precisa de uma verificação única da conta antes de liberar os vídeos grátis.",
    ),
    "free_requests_exhausted": (
        "quota",
        "Os vídeos grátis de hoje já foram usados. O limite é renovado à meia-noite (UTC).",
    ),
    "rate_limit_exceeded": (
        "rate_limited",
        "Muitas solicitações ao serviço de vídeo em pouco tempo. Aguarde alguns instantes e tente novamente.",
    ),
    "model_at_capacity": ("unavailable", "O serviço de vídeo está sobrecarregado agora. Tente novamente em instantes."),
    "content_policy_violation": (
        "content_policy",
        "A descrição foi recusada pelas regras de conteúdo do serviço de vídeo. Ajuste o texto e tente novamente.",
    ),
    "prompt_too_long": ("invalid", "A descrição do vídeo é muito longa para o serviço de vídeo."),
}

_DEFAULT_QUOTA_MESSAGE = "A conta do serviço de vídeo está sem créditos para gerar vídeos agora."


class ClodVideoError(Exception):
    """Falha normalizada do serviço de vídeo (mensagem segura para o usuário)."""

    def __init__(self, code: str, message: str, *, retry_after: float | None = None,
                 http_status: int | None = None, detail: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.http_status = http_status
        self.detail = detail


def _parse_json(res: httpx.Response) -> Any:
    try:
        return res.json()
    except (ValueError, json.JSONDecodeError):
        return None


def _retry_after(res: httpx.Response) -> float | None:
    raw = res.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


def _error_from_response(res: httpx.Response) -> ClodVideoError:
    body = _parse_json(res)
    error: dict[str, Any] = {}
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        error = body["error"]
    elif isinstance(body, dict) and body.get("detail"):
        error = {"message": str(body.get("detail"))}
    raw_code = str(error.get("code") or "")
    raw_message = str(error.get("message") or "")
    detail = sanitize_text(f"{res.status_code} {raw_code}: {raw_message}", 240)
    retry_after = _retry_after(res)
    if raw_code in _ERROR_MAP:
        code, message = _ERROR_MAP[raw_code]
        if raw_code == "free_requests_exhausted" and retry_after is None:
            retry_after = max(1.0, 86400.0 - (time.time() % 86400.0))
        return ClodVideoError(code, message, retry_after=retry_after, http_status=res.status_code, detail=detail)
    lowered = raw_message.lower()
    if "content_policy" in raw_code or "content policy" in lowered or "safety" in lowered:
        code, message = _ERROR_MAP["content_policy_violation"]
        return ClodVideoError(code, message, http_status=res.status_code, detail=detail)
    if res.status_code in (401, 403):
        return ClodVideoError("auth", _ERROR_MAP["invalid_api_key"][1], http_status=res.status_code, detail=detail)
    if res.status_code == 402:
        return ClodVideoError("quota", _DEFAULT_QUOTA_MESSAGE, http_status=res.status_code, detail=detail)
    if res.status_code == 429:
        return ClodVideoError(
            "rate_limited",
            "O serviço de vídeo limitou as solicitações agora. Aguarde alguns instantes e tente novamente.",
            retry_after=retry_after or 30.0, http_status=res.status_code, detail=detail,
        )
    if res.status_code >= 500:
        return ClodVideoError(
            "unavailable", "O serviço de vídeo está indisponível agora. Tente novamente em instantes.",
            http_status=res.status_code, detail=detail,
        )
    return ClodVideoError(
        "invalid", "O serviço de vídeo recusou a solicitação. Ajuste a descrição e tente novamente.",
        http_status=res.status_code, detail=detail,
    )


def _auth_headers(settings: Settings, *, idempotency_key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {settings.clod_api_key}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


async def submit_video(
    settings: Settings, *, prompt: str, idempotency_key: str,
    image: str | None = None, timeout: float = 45.0,
) -> dict[str, Any]:
    """Cria o trabalho de geração de vídeo e devolve o objeto do trabalho.

    ``image`` é opcional (quadro inicial em data URI ou URL) e ativa o modo
    imagem-para-vídeo do LTX 2.5, usado para continuar a história a partir do
    último quadro da cena anterior.
    """
    url = settings.clod_base_url.rstrip("/") + "/videos"
    payload: dict[str, Any] = {
        "model": settings.clod_video_model,
        "prompt": prompt,
        "seconds": int(settings.clod_video_seconds),
    }
    if image:
        payload["image"] = image
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.post(
                url, json=payload, headers={**_auth_headers(settings, idempotency_key=idempotency_key),
                                            "Content-Type": "application/json"},
            )
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo demorou para responder ao enviar a solicitação. Tente novamente.",
            detail="timeout ao enviar o vídeo",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível conectar ao serviço de vídeo. Tente novamente.",
            detail=sanitize_text(str(exc), 160),
        ) from exc
    if res.status_code >= 400:
        raise _error_from_response(res)
    data = _parse_json(res)
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not data["id"].strip():
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo respondeu de forma inesperada. Tente novamente.",
            http_status=res.status_code, detail="resposta sem id de vídeo",
        )
    return data


async def fetch_video(settings: Settings, job_id: str, timeout: float = 30.0) -> dict[str, Any]:
    """Consulta o estado atual do trabalho de vídeo."""
    url = settings.clod_base_url.rstrip("/") + "/videos/" + quote(job_id, safe="")
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(url, headers=_auth_headers(settings))
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo demorou para responder. Tentando novamente…",
            detail="timeout ao consultar o vídeo",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível conectar ao serviço de vídeo. Tentando novamente…",
            detail=sanitize_text(str(exc), 160),
        ) from exc
    if res.status_code >= 400:
        if res.status_code == 404:
            raise ClodVideoError(
                "not_found", "O vídeo não foi encontrado no serviço de vídeo.",
                http_status=404, detail="trabalho não encontrado",
            )
        raise _error_from_response(res)
    data = _parse_json(res)
    if not isinstance(data, dict):
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo respondeu de forma inesperada. Tentando novamente…",
            http_status=res.status_code, detail="resposta inválida ao consultar o vídeo",
        )
    return data


async def download_video(settings: Settings, job_id: str, timeout: float = 180.0) -> bytes:
    """Baixa o arquivo do vídeo concluído (rota autenticada; não depende do link assinado de 24 h)."""
    url = settings.clod_base_url.rstrip("/") + "/videos/" + quote(job_id, safe="") + "/content"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(url, headers=_auth_headers(settings))
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo demorou para entregar o arquivo. Tente novamente.",
            detail="timeout ao baixar o vídeo",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível baixar o vídeo do serviço de vídeo. Tente novamente.",
            detail=sanitize_text(str(exc), 160),
        ) from exc
    if res.status_code >= 400:
        raise _error_from_response(res)
    return res.content
