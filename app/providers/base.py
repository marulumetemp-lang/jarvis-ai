"""Contratos e utilitários compartilhados pelos provedores de IA."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

TASK_CHAT = "chat"
TASK_IMAGE = "image"

# Códigos de erro padronizados
ERR_QUOTA = "quota"
ERR_UNAVAILABLE = "unavailable"
ERR_TIMEOUT = "timeout"
ERR_AUTH = "auth"
ERR_MODEL_NOT_FOUND = "model_not_found"
ERR_INVALID = "invalid"
ERR_CONTENT_POLICY = "content_policy"
ERR_EMPTY_RESPONSE = "empty_response"
ERR_TRUNCATED = "truncated"
ERR_NO_IMAGE = "no_image"
ERR_CONFIG = "config"
ERR_UNKNOWN = "unknown"


@dataclass
class ChatResult:
    text: str
    model: str
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    thoughts_tokens: int | None = None
    measured: bool = False


@dataclass
class ImageResult:
    data: bytes
    mime: str
    model: str
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    measured: bool = False


@dataclass
class ModelOption:
    id: str
    task: str
    provider: str


class ProviderError(Exception):
    """Erro normalizado de um provedor. `message` é seguro para logs e para o usuário."""

    def __init__(self, code: str, message: str, *, retry_after: float | None = None,
                 http_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.http_status = http_status


@dataclass
class ProviderInfo:
    name: str
    display_name: str
    configured: bool


class BaseProvider:
    name: str = "base"
    display_name: str = "Base"
    supports_chat: bool = True
    supports_image: bool = False
    # Verdadeiro apenas em provedores cujo modelo de chat aceita imagens (visão).
    supports_vision: bool = False

    def __init__(self, *, chat_model: str = "", image_model: str = ""):
        self.chat_model = (chat_model or "").strip()
        self.image_model = (image_model or "").strip()

    # Capacidades reais (configuradas)
    def model_for(self, task: str) -> str:
        if task == TASK_CHAT:
            return self.chat_model
        if task == TASK_IMAGE:
            return self.image_model
        return ""

    def supports(self, task: str) -> bool:
        if not self.configured:
            return False
        if task == TASK_CHAT and not self.supports_chat:
            return False
        if task == TASK_IMAGE and not self.supports_image:
            return False
        return bool(self.model_for(task))

    @property
    def configured(self) -> bool:
        """Verdadeiro somente quando o provedor tem credencial/URL configuradas."""
        return False

    # Interface
    # Cada mensagem é {"role": "user"|"assistant", "content": str, "images": [{"mime": str, "data": bytes}]}
    # ("images" é opcional e só vem em mensagens do usuário com imagem anexada).
    def chat(self, messages: list[dict[str, Any]], system: str, max_output_tokens: int,
             model: str | None = None) -> ChatResult:
        raise ProviderError(ERR_CONFIG, "Este provedor não oferece conversa por texto.")

    def generate_image(self, prompt: str, model: str | None = None) -> ImageResult:
        raise ProviderError(ERR_CONFIG, "Este provedor não oferece geração de imagens.")

    def list_models(self) -> list[ModelOption]:
        out: list[ModelOption] = []
        if self.supports(TASK_CHAT):
            out.append(ModelOption(self.chat_model, TASK_CHAT, self.name))
        if self.supports(TASK_IMAGE):
            out.append(ModelOption(self.image_model, TASK_IMAGE, self.name))
        return out

    def close(self) -> None:  # pragma: no cover - liberação de recursos
        pass


# ------------------------------------------------------------------ utilitários

_RETRY_TEXT_RE = re.compile(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", re.IGNORECASE)
_RETRY_DELAY_RE = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')
_ZERO_QUOTA_RE = re.compile(r"limit:\s*0\b", re.IGNORECASE)


def parse_retry_after(text: str) -> float | None:
    """Extrai a sugestão de espera informada pelo provedor (sem inventar valores)."""
    m = _RETRY_TEXT_RE.search(text or "")
    if m:
        hours = int(m.group(1) or 0)
        minutes = int(m.group(2) or 0)
        seconds = float(m.group(3) or 0)
        total = hours * 3600 + minutes * 60 + seconds
        if total > 0:
            return total
    m = _RETRY_DELAY_RE.search(text or "")
    if m:
        return float(m.group(1))
    return None


def has_zero_quota(text: str) -> bool:
    """Detecta cota zero no plano atual (ex.: 'limit: 0' na mensagem do Google)."""
    return bool(_ZERO_QUOTA_RE.search(text or ""))


def looks_like_timeout(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    return "timeout" in name or "timed out" in text or "timeout" in text


def sniff_image_mime(data: bytes) -> tuple[str, str] | None:
    """Valida os magic bytes e retorna (mime, extensão) ou None se não for imagem suportada."""
    if not data or len(data) < 16:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", ".png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None
