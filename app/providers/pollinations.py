"""Provedor gratuito de imagens Pollinations (sem chave de API).

Usa o endpoint público ``/prompt/{descrição}`` do image.pollinations.ai, que devolve
uma imagem real gerada por modelo de difusão. A camada anônima impõe limite próprio
(1 imagem a cada 45 segundos por rede) e pode incluir uma pequena marca d'água;
o limite é tratado como erro de cota com o tempo de espera informado pelo serviço.
"""
from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from .base import (
    ERR_AUTH,
    ERR_CONFIG,
    ERR_CONTENT_POLICY,
    ERR_INVALID,
    ERR_MODEL_NOT_FOUND,
    ERR_NO_IMAGE,
    ERR_QUOTA,
    ERR_TIMEOUT,
    ERR_UNAVAILABLE,
    ERR_UNKNOWN,
    TASK_IMAGE,
    BaseProvider,
    ImageResult,
    ProviderError,
    sniff_image_mime,
)

_RETRY_AFTER_TEXT_RE = re.compile(r"retry after\s+(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)
_POLICY_HINTS = ("safety", "nsfw", "policy", "moderation", "blocked", "prohibited", "content filter")
_DEFAULT_SIZE = (1024, 1024)


def _parse_size(value: str) -> tuple[int, int]:
    """Converte 'LARGURAxALTURA' (ex.: 1024x1024) em (largura, altura) dentro de limites seguros."""
    match = re.match(r"^\s*(\d{2,4})\s*[xX×]\s*(\d{2,4})\s*$", value or "")
    if not match:
        return _DEFAULT_SIZE
    width = max(256, min(1536, int(match.group(1))))
    height = max(256, min(1536, int(match.group(2))))
    return width, height


def _parse_retry_after(text: str, header: str | None) -> float | None:
    match = _RETRY_AFTER_TEXT_RE.search(text or "")
    if match:
        seconds = float(match.group(1))
        if seconds > 0:
            return seconds
    if header:
        try:
            seconds = float(header.strip())
            if seconds > 0:
                return seconds
        except ValueError:
            pass
    return None


class PollinationsProvider(BaseProvider):
    name = "pollinations"
    display_name = "Pollinations (gratuito)"
    supports_chat = False
    supports_image = True

    def __init__(self, *, enabled: bool = True, image_model: str = "flux",
                 base_url: str = "https://image.pollinations.ai",
                 image_size: str = "1024x1024", image_timeout: float = 120.0):
        super().__init__(chat_model="", image_model=(image_model or "flux").strip())
        self._enabled = bool(enabled)
        self._base_url = (base_url or "https://image.pollinations.ai").rstrip("/")
        self._size = _parse_size(image_size)
        self._timeout = float(image_timeout)

    @property
    def configured(self) -> bool:
        return self._enabled and bool(self.image_model)

    def generate_image(self, prompt: str, model: str | None = None) -> ImageResult:
        model_name = (model or self.image_model).strip()
        if not self.configured:
            raise ProviderError(ERR_CONFIG, "A geração de imagens pelo Pollinations não está habilitada.")
        if not model_name:
            raise ProviderError(ERR_CONFIG, "Nenhum modelo de imagem do Pollinations foi configurado.")

        url = f"{self._base_url}/prompt/{quote(prompt, safe='')}"
        params = {
            "width": str(self._size[0]),
            "height": str(self._size[1]),
            "model": model_name,
            "nologo": "true",
        }
        headers = {"Accept": "image/*,*/*;q=0.8", "User-Agent": "JARVIS-AI/1.0"}
        try:
            with httpx.Client(timeout=httpx.Timeout(self._timeout, connect=15.0), follow_redirects=True) as client:
                resp = client.get(url, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError(ERR_TIMEOUT, "O Pollinations não respondeu dentro do tempo limite.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(ERR_UNAVAILABLE, "Falha de conexão com o Pollinations.") from exc

        status = resp.status_code
        content_type = (resp.headers.get("content-type") or "").lower()

        if status == 200 and content_type.startswith("image/"):
            data = resp.content
            sniffed = sniff_image_mime(data)
            if sniffed is None:
                raise ProviderError(ERR_NO_IMAGE, "O Pollinations retornou dados que não são uma imagem válida.")
            return ImageResult(data=data, mime=sniffed[0], model=model_name, measured=False,
                               prompt_tokens=None, output_tokens=None, total_tokens=None)

        # Respostas de erro do serviço vêm em JSON: {"success": false, "error": {"code", "message"}}
        payload: dict = {}
        if "json" in content_type:
            try:
                parsed = resp.json()
                if isinstance(parsed, dict):
                    payload = parsed
            except ValueError:
                payload = {}
        error_obj = payload.get("error")
        error_code = ""
        error_message = ""
        if isinstance(error_obj, dict):
            error_code = str(error_obj.get("code") or "")
            error_message = str(error_obj.get("message") or "")
        elif isinstance(error_obj, str):
            error_message = error_obj
        hint_text = " ".join([error_message, error_code, (resp.text or "")[:2000] if "image/" not in content_type else ""])
        low = hint_text.lower()

        if status in (402, 429) or error_code == "FREE_LIMIT" or "free limit" in low:
            retry_after = _parse_retry_after(hint_text, resp.headers.get("retry-after"))
            if "45 seconds" in low or "free_limit" in error_code.lower():
                message = "Limite gratuito do Pollinations atingido: 1 imagem a cada 45 segundos por rede."
            else:
                message = "Limite de utilização do Pollinations atingido."
            raise ProviderError(ERR_QUOTA, message, retry_after=retry_after, http_status=status)

        if status in (401, 403):
            raise ProviderError(
                ERR_AUTH,
                "O Pollinations recusou a solicitação (acesso gratuito bloqueado ou autenticação exigida).",
                http_status=status,
            )
        if status == 404:
            raise ProviderError(ERR_MODEL_NOT_FOUND, "O modelo de imagem selecionado não está disponível no Pollinations.",
                                http_status=404)
        if status == 408:
            raise ProviderError(ERR_TIMEOUT, "O Pollinations não respondeu dentro do tempo limite.", http_status=408)
        if status in (400, 422, 414):
            if any(hint in low for hint in _POLICY_HINTS):
                raise ProviderError(
                    ERR_CONTENT_POLICY,
                    "A geração da imagem foi bloqueada pelas políticas de segurança do provedor. Ajuste a descrição e tente novamente.",
                    http_status=status,
                )
            raise ProviderError(ERR_INVALID, "O Pollinations rejeitou a solicitação (requisição inválida).", http_status=status)
        if status >= 500:
            raise ProviderError(ERR_UNAVAILABLE, "O Pollinations está temporariamente indisponível (erro no servidor).",
                                http_status=status)
        if status == 200:
            raise ProviderError(ERR_NO_IMAGE, "O Pollinations retornou uma resposta que não é uma imagem válida.")
        raise ProviderError(ERR_UNKNOWN, "Erro inesperado ao consultar o Pollinations.", http_status=status)
