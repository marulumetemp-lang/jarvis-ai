"""Provedores compatíveis com a API OpenAI (OpenAI, Groq, OpenRouter, DeepSeek, personalizado)."""
from __future__ import annotations

import base64
from typing import Any

import httpx

from .base import (
    ERR_AUTH,
    ERR_CONFIG,
    ERR_CONTENT_POLICY,
    ERR_EMPTY_RESPONSE,
    ERR_INVALID,
    ERR_MODEL_NOT_FOUND,
    ERR_NO_IMAGE,
    ERR_QUOTA,
    ERR_TIMEOUT,
    ERR_TRUNCATED,
    ERR_UNAVAILABLE,
    ERR_UNKNOWN,
    TASK_CHAT,
    TASK_IMAGE,
    BaseProvider,
    ChatResult,
    ImageResult,
    ModelOption,
    ProviderError,
    looks_like_timeout,
    parse_retry_after,
    sniff_image_mime,
)

try:
    import openai
    from openai import OpenAI
except Exception:  # pragma: no cover
    openai = None  # type: ignore[assignment]
    OpenAI = None  # type: ignore[assignment]

_EXCLUDE_MODEL_PATTERNS = (
    "whisper", "tts", "embedding", "dall-e", "moderation", "audio", "realtime",
    "transcribe", "rerank", "speech", "image", "sora", "search", "guard",
)
_MAX_LISTED_MODELS = 80


class OpenAICompatProvider(BaseProvider):
    """`supports_image` só é verdadeiro se um modelo de imagem for configurado."""

    supports_chat = True

    def __init__(
        self,
        *,
        name: str,
        display_name: str,
        api_key: str,
        base_url: str,
        chat_model: str,
        image_model: str = "",
        chat_timeout: float = 45.0,
        image_timeout: float = 120.0,
        image_size: str = "1024x1024",
        max_output_tokens: int | None = None,
        supports_vision: bool = True,
    ):
        super().__init__(chat_model=chat_model, image_model=image_model)
        self.name = name
        self.display_name = display_name
        self._api_key = (api_key or "").strip()
        self._base_url = (base_url or "").strip().rstrip("/")
        self._chat_timeout = chat_timeout
        self._image_timeout = image_timeout
        self._image_size = image_size
        self.supports_image = bool(image_model)
        self.supports_vision = bool(supports_vision)
        self._uses_max_completion_tokens = "api.openai.com" in self._base_url
        self._client = None
        self._image_client = None
        if self._api_key and self._base_url and OpenAI is not None:
            self._client = OpenAI(
                api_key=self._api_key, base_url=self._base_url, timeout=chat_timeout, max_retries=0
            )
            if self.supports_image:
                self._image_client = OpenAI(
                    api_key=self._api_key, base_url=self._base_url, timeout=image_timeout, max_retries=0
                )

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self._base_url and self._client is not None)

    # ------------------------------------------------------------ chat
    @staticmethod
    def _message_content(message: dict[str, Any]) -> Any:
        images = message.get("images") or []
        if not images:
            return message.get("content") or ""
        parts: list[dict[str, Any]] = [{"type": "text", "text": message.get("content") or " "}]
        for image in images:
            data = image.get("data")
            if not data:
                continue
            mime = image.get("mime") or "image/jpeg"
            b64 = base64.b64encode(data).decode("ascii")
            parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        return parts

    def chat(self, messages: list[dict[str, Any]], system: str, max_output_tokens: int,
             model: str | None = None) -> ChatResult:
        model_name = (model or self.chat_model).strip()
        if not self.configured or not model_name:
            raise ProviderError(ERR_CONFIG, f"O provedor {self.display_name} não está configurado para chat.")
        payload = [{"role": "system", "content": system}]
        payload += [{"role": m["role"], "content": self._message_content(m)} for m in messages]
        kwargs: dict[str, Any] = {"model": model_name, "messages": payload}
        if self._uses_max_completion_tokens:
            kwargs["max_completion_tokens"] = int(max_output_tokens)
        else:
            kwargs["max_tokens"] = int(max_output_tokens)
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._classify(exc) from exc

        choices = getattr(resp, "choices", None) or []
        if not choices:
            raise ProviderError(ERR_EMPTY_RESPONSE, "O modelo retornou uma resposta vazia.")
        choice = choices[0]
        finish = (getattr(choice, "finish_reason", None) or "").lower()
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None) if message is not None else None
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text", "")))
                else:
                    parts.append(str(getattr(item, "text", "") or ""))
            content = "".join(parts)
        text = (content or "").strip() if isinstance(content, str) else ""
        if not text:
            if finish == "content_filter":
                raise ProviderError(
                    ERR_CONTENT_POLICY,
                    "A resposta foi bloqueada pelas políticas de segurança do provedor. Reformule a pergunta e tente novamente.",
                )
            if finish == "length":
                raise ProviderError(ERR_TRUNCATED, "O modelo atingiu o limite de saída antes de produzir texto.")
            raise ProviderError(ERR_EMPTY_RESPONSE, "O modelo retornou uma resposta vazia.")

        usage = getattr(resp, "usage", None)
        measured = usage is not None and getattr(usage, "total_tokens", None) is not None
        return ChatResult(
            text=text,
            model=str(getattr(resp, "model", None) or model_name),
            prompt_tokens=getattr(usage, "prompt_tokens", None) if measured else None,
            output_tokens=getattr(usage, "completion_tokens", None) if measured else None,
            total_tokens=getattr(usage, "total_tokens", None) if measured else None,
            measured=measured,
        )

    # ------------------------------------------------------------ imagem
    def generate_image(self, prompt: str, model: str | None = None) -> ImageResult:
        model_name = (model or self.image_model).strip()
        if not self.configured or not self.supports_image or self._image_client is None or not model_name:
            raise ProviderError(ERR_CONFIG, f"O provedor {self.display_name} não está configurado para gerar imagens.")
        try:
            resp = self._image_client.images.generate(
                model=model_name, prompt=prompt, n=1, size=self._image_size
            )
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._classify(exc) from exc

        data_items = getattr(resp, "data", None) or []
        if not data_items:
            raise ProviderError(ERR_NO_IMAGE, "O provedor não retornou nenhuma imagem.")
        item = data_items[0]
        raw_bytes: bytes | None = None
        b64 = getattr(item, "b64_json", None)
        url = getattr(item, "url", None)
        try:
            if b64:
                raw_bytes = base64.b64decode(b64)
            elif url:
                with httpx.Client(timeout=self._image_timeout, follow_redirects=True) as client:
                    r = client.get(url)
                    r.raise_for_status()
                    raw_bytes = r.content
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(ERR_UNAVAILABLE, f"Falha ao baixar a imagem gerada pelo provedor {self.display_name}.") from exc
        if not raw_bytes:
            raise ProviderError(ERR_NO_IMAGE, "O provedor não retornou dados de imagem.")
        sniffed = sniff_image_mime(raw_bytes)
        if sniffed is None:
            raise ProviderError(ERR_INVALID, "O provedor retornou dados que não são uma imagem válida.")
        mime, _ext = sniffed

        usage = getattr(resp, "usage", None)
        measured = usage is not None and getattr(usage, "total_tokens", None) is not None
        return ImageResult(
            data=raw_bytes,
            mime=mime,
            model=str(getattr(resp, "model", None) or model_name),
            prompt_tokens=getattr(usage, "input_tokens", None) if measured else None,
            output_tokens=getattr(usage, "output_tokens", None) if measured else None,
            total_tokens=getattr(usage, "total_tokens", None) if measured else None,
            measured=measured,
        )

    # ------------------------------------------------------------ modelos
    def list_models(self) -> list[ModelOption]:
        out: list[ModelOption] = []
        if not self.configured:
            return out
        chat_ids: list[str] = []
        if self.chat_model:
            chat_ids.append(self.chat_model)
        try:
            listed = self._client.models.list()
            for model in listed:
                mid = str(getattr(model, "id", "") or "").strip()
                if not mid or mid in chat_ids:
                    continue
                low = mid.lower()
                if any(pat in low for pat in _EXCLUDE_MODEL_PATTERNS):
                    continue
                chat_ids.append(mid)
                if len(chat_ids) >= _MAX_LISTED_MODELS:
                    break
        except Exception:
            pass  # listagem remota é opcional
        out += [ModelOption(m, TASK_CHAT, self.name) for m in chat_ids]
        if self.supports_image:
            out.append(ModelOption(self.image_model, TASK_IMAGE, self.name))
        return out

    # ------------------------------------------------------------ erros
    def _classify(self, exc: Exception) -> ProviderError:
        text = str(exc)
        low = text.lower()
        status = getattr(exc, "status_code", None)
        if status is None:
            status = getattr(exc, "code", None)
        try:
            status = int(status) if status is not None else None
        except (TypeError, ValueError):
            status = None

        if looks_like_timeout(exc):
            return ProviderError(ERR_TIMEOUT, f"O provedor {self.display_name} não respondeu dentro do tempo limite.")
        if status == 429 or "rate limit" in low or "quota" in low:
            retry_after = None
            response = getattr(exc, "response", None)
            headers = getattr(response, "headers", None) if response is not None else None
            if headers is not None:
                try:
                    ra = headers.get("retry-after")
                    if ra:
                        retry_after = float(ra)
                except (TypeError, ValueError):
                    retry_after = None
            if retry_after is None:
                retry_after = parse_retry_after(text)
            return ProviderError(
                ERR_QUOTA, f"Limite de utilização do provedor {self.display_name} atingido (429).",
                retry_after=retry_after, http_status=429,
            )
        if status in (401, 403):
            return ProviderError(
                ERR_AUTH, f"Falha de autenticação com o provedor {self.display_name}. Verifique a chave de API no servidor.",
                http_status=status,
            )
        if status == 404 or "model_not_found" in low or "does not exist" in low and "model" in low:
            return ProviderError(
                ERR_MODEL_NOT_FOUND, f"O modelo selecionado não está disponível no provedor {self.display_name}.",
                http_status=404,
            )
        if status == 400 or "invalid_request" in low:
            if "api key" in low or "incorrect api key" in low:
                return ProviderError(
                    ERR_AUTH, f"Falha de autenticação com o provedor {self.display_name}. Verifique a chave de API no servidor.",
                    http_status=400,
                )
            if "content" in low and ("policy" in low or "safety" in low):
                return ProviderError(ERR_CONTENT_POLICY, "A solicitação foi bloqueada pelas políticas de segurança do provedor.")
            return ProviderError(ERR_INVALID, f"O provedor {self.display_name} rejeitou a solicitação (requisição inválida).", http_status=400)
        if status == 408:
            return ProviderError(ERR_TIMEOUT, f"O provedor {self.display_name} não respondeu dentro do tempo limite.")
        if status is not None and status >= 500:
            return ProviderError(ERR_UNAVAILABLE, f"O provedor {self.display_name} está temporariamente indisponível.", http_status=status)
        if getattr(openai, "APIConnectionError", None) and isinstance(exc, openai.APIConnectionError):
            return ProviderError(ERR_UNAVAILABLE, f"Não foi possível conectar ao provedor {self.display_name}.")
        return ProviderError(ERR_UNKNOWN, f"Erro inesperado ao consultar o provedor {self.display_name}.", http_status=status)

    def close(self) -> None:
        for client in (self._client, self._image_client):
            try:
                if client is not None:
                    client.close()
            except Exception:  # pragma: no cover
                pass
