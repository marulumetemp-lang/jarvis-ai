"""Provedor Google Gemini usando o SDK oficial google-genai (somente no backend)."""
from __future__ import annotations

import base64
import time
from typing import Any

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
    has_zero_quota,
    looks_like_timeout,
    parse_retry_after,
    sniff_image_mime,
)

try:  # SDK oficial
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types as genai_types
except Exception:  # pragma: no cover - dependência ausente
    genai = None  # type: ignore[assignment]
    genai_errors = None  # type: ignore[assignment]
    genai_types = None  # type: ignore[assignment]

_BLOCK_PATTERNS = ("SAFETY", "PROHIBITED", "BLOCK", "RECITATION", "SPII", "IMAGE_SAFETY", "CONTENT_FILTER")
_CHAT_EXCLUDE = (
    "image", "nano-banana", "imagen", "lyria", "embedding", "deep-research",
    "antigravity", "veo", "tts", "audio", "gemma",
)


def _finish_value(finish: Any) -> str:
    if finish is None:
        return ""
    return str(getattr(finish, "value", finish)).upper()


class GeminiProvider(BaseProvider):
    name = "gemini"
    display_name = "Google Gemini"
    supports_chat = True
    supports_image = True
    supports_vision = True

    def __init__(self, *, api_key: str, chat_model: str, image_model: str,
                 chat_timeout: float = 45.0, image_timeout: float = 120.0):
        super().__init__(chat_model=chat_model, image_model=image_model)
        self._api_key = (api_key or "").strip()
        self._chat_timeout = chat_timeout
        self._image_timeout = image_timeout
        self._chat_client = None
        self._image_client = None
        if self._api_key and genai is not None:
            self._chat_client = self._make_client(self._chat_timeout)
            self._image_client = self._make_client(self._image_timeout)

    @property
    def configured(self) -> bool:
        return bool(self._api_key) and genai is not None and self._chat_client is not None

    def _make_client(self, timeout: float):
        http_options = genai_types.HttpOptions(
            timeout=int(timeout * 1000),
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        )
        return genai.Client(api_key=self._api_key, http_options=http_options)

    @staticmethod
    def _parse_usage(usage: Any) -> dict[str, Any]:
        if usage is None:
            return {"measured": False, "prompt_tokens": None, "output_tokens": None, "total_tokens": None, "thoughts_tokens": None}
        prompt = getattr(usage, "prompt_token_count", None)
        candidates = getattr(usage, "candidates_token_count", None)
        total = getattr(usage, "total_token_count", None)
        thoughts = getattr(usage, "thoughts_token_count", None)
        measured = total is not None or prompt is not None or candidates is not None
        return {
            "measured": measured,
            "prompt_tokens": prompt,
            "output_tokens": candidates,
            "total_tokens": total,
            "thoughts_tokens": thoughts,
        }

    # ------------------------------------------------------------ chat
    @staticmethod
    def _message_parts(message: dict[str, Any]) -> list[Any]:
        parts: list[Any] = []
        text = message.get("content") or ""
        if text:
            parts.append(genai_types.Part.from_text(text=text))
        for image in message.get("images") or []:
            data = image.get("data")
            if not data:
                continue
            mime = image.get("mime") or "image/jpeg"
            parts.append(genai_types.Part.from_bytes(data=data, mime_type=mime))
        if not parts:
            parts.append(genai_types.Part.from_text(text=" "))
        return parts

    def chat(self, messages: list[dict[str, Any]], system: str, max_output_tokens: int,
             model: str | None = None) -> ChatResult:
        model_name = (model or self.chat_model).strip()
        if not self.configured:
            raise ProviderError(ERR_CONFIG, "O provedor Gemini não está configurado.")
        if not model_name:
            raise ProviderError(ERR_CONFIG, "Nenhum modelo de chat do Gemini foi configurado.")
        try:
            contents = [
                genai_types.Content(
                    role="model" if m["role"] == "assistant" else "user",
                    parts=self._message_parts(m),
                )
                for m in messages
            ]
            config = genai_types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=int(max_output_tokens),
            )
            resp = self._chat_client.models.generate_content(
                model=model_name, contents=contents, config=config
            )
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalizado abaixo
            raise self._classify(exc) from exc

        candidates = getattr(resp, "candidates", None) or []
        text_parts: list[str] = []
        finish = ""
        if candidates:
            cand = candidates[0]
            finish = _finish_value(getattr(cand, "finish_reason", None))
            content = getattr(cand, "content", None)
            for part in (getattr(content, "parts", None) or []):
                if getattr(part, "thought", False):
                    continue
                part_text = getattr(part, "text", None)
                if part_text:
                    text_parts.append(part_text)
        text = "".join(text_parts).strip()

        prompt_feedback = getattr(resp, "prompt_feedback", None)
        block_reason = _finish_value(getattr(prompt_feedback, "block_reason", None)) if prompt_feedback else ""

        if not text:
            if any(p in finish for p in _BLOCK_PATTERNS) or (block_reason and block_reason not in ("BLOCK_REASON_UNSPECIFIED", "NONE", "0")):
                raise ProviderError(
                    ERR_CONTENT_POLICY,
                    "A resposta foi bloqueada pelas políticas de segurança do provedor. Reformule a pergunta e tente novamente.",
                )
            if "MAX_TOKENS" in finish:
                raise ProviderError(ERR_TRUNCATED, "O modelo atingiu o limite de saída antes de produzir texto.")
            raise ProviderError(ERR_EMPTY_RESPONSE, "O modelo retornou uma resposta vazia.")

        usage = self._parse_usage(getattr(resp, "usage_metadata", None))
        model_version = getattr(resp, "model_version", None) or model_name
        return ChatResult(text=text, model=str(model_version), **usage)

    # ------------------------------------------------------------ imagem
    def generate_image(self, prompt: str, model: str | None = None) -> ImageResult:
        model_name = (model or self.image_model).strip()
        if not self.configured or not model_name:
            raise ProviderError(ERR_CONFIG, "A geração de imagens pelo Gemini não está configurada.")
        try:
            resp = self._image_client.models.generate_content(model=model_name, contents=prompt)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self._classify(exc) from exc

        candidates = getattr(resp, "candidates", None) or []
        text_seen = ""
        finish = ""
        for cand in candidates:
            finish = _finish_value(getattr(cand, "finish_reason", None)) or finish
            content = getattr(cand, "content", None)
            for part in (getattr(content, "parts", None) or []):
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    raw = inline.data
                    if isinstance(raw, str):
                        raw = base64.b64decode(raw)
                    mime = getattr(inline, "mime_type", None) or ""
                    sniffed = sniff_image_mime(raw)
                    if sniffed is None:
                        # Alguns modelos retornam mime correto mesmo sem magic bytes conhecidos
                        if not mime.startswith("image/"):
                            continue
                        mime, _ext = mime, ""
                    else:
                        mime = sniffed[0] if not mime.startswith("image/") else mime
                    usage = self._parse_usage(getattr(resp, "usage_metadata", None))
                    model_version = getattr(resp, "model_version", None) or model_name
                    return ImageResult(
                        data=raw, mime=mime, model=str(model_version),
                        prompt_tokens=usage["prompt_tokens"], output_tokens=usage["output_tokens"],
                        total_tokens=usage["total_tokens"], measured=usage["measured"],
                    )
                part_text = getattr(part, "text", None)
                if part_text and not getattr(part, "thought", False):
                    text_seen += part_text

        if any(p in finish for p in _BLOCK_PATTERNS):
            raise ProviderError(
                ERR_CONTENT_POLICY,
                "A geração da imagem foi bloqueada pelas políticas de segurança do provedor. Ajuste a descrição e tente novamente.",
            )
        if "MAX_TOKENS" in finish:
            raise ProviderError(ERR_TRUNCATED, "O modelo atingiu o limite de saída antes de gerar a imagem.")
        if text_seen.strip():
            raise ProviderError(
                ERR_NO_IMAGE,
                "O modelo respondeu apenas com texto e não retornou uma imagem.",
            )
        raise ProviderError(ERR_NO_IMAGE, "O modelo não retornou nenhuma imagem.")

    # ------------------------------------------------------------ modelos
    def list_models(self) -> list[ModelOption]:
        if not self.configured:
            return []
        chat: list[str] = []
        image: list[str] = []
        try:
            for model in self._chat_client.models.list():
                name = str(getattr(model, "name", "") or "")
                if name.startswith("models/"):
                    name = name[len("models/"):]
                actions = list(getattr(model, "supported_actions", None) or [])
                if "generateContent" not in actions:
                    continue
                low = name.lower()
                if ("image" in low or "nano-banana" in low) and "embedding" not in low:
                    if name not in image:
                        image.append(name)
                    continue
                if not low.startswith("gemini"):
                    continue
                if any(pat in low for pat in _CHAT_EXCLUDE):
                    continue
                if name not in chat:
                    chat.append(name)
        except Exception:  # listagem remota é opcional; usa os padrões configurados
            pass

        if self.chat_model and self.chat_model not in chat:
            chat.insert(0, self.chat_model)
        else:
            chat.sort()
            if self.chat_model in chat:
                chat.remove(self.chat_model)
                chat.insert(0, self.chat_model)
        if self.image_model and self.image_model not in image:
            image.insert(0, self.image_model)
        else:
            image.sort()
            if self.image_model in image:
                image.remove(self.image_model)
                image.insert(0, self.image_model)

        out = [ModelOption(m, TASK_CHAT, self.name) for m in chat]
        out += [ModelOption(m, TASK_IMAGE, self.name) for m in image]
        return out

    # ------------------------------------------------------------ erros
    def _classify(self, exc: Exception) -> ProviderError:
        text = str(exc)
        low = text.lower()
        code = getattr(exc, "code", None)
        try:
            code = int(code) if code is not None else None
        except (TypeError, ValueError):
            code = None
        if code is None:
            code = getattr(exc, "status_code", None)

        if looks_like_timeout(exc):
            return ProviderError(ERR_TIMEOUT, "O provedor Gemini não respondeu dentro do tempo limite.")
        if code == 429 or "resource_exhausted" in low or "quota" in low and "exceeded" in low:
            retry_after = parse_retry_after(text)
            zero = has_zero_quota(text)
            if zero:
                return ProviderError(
                    ERR_QUOTA,
                    "Cota do Gemini esgotada: o plano gratuito atual permite 0 requisições para este modelo.",
                    retry_after=retry_after, http_status=429,
                )
            return ProviderError(
                ERR_QUOTA, "Limite de utilização do Gemini atingido (429).",
                retry_after=retry_after, http_status=429,
            )
        if code in (401, 403) or "api key" in low and ("invalid" in low or "not valid" in low):
            return ProviderError(ERR_AUTH, "Falha de autenticação com o Gemini (verifique GEMINI_API_KEY no servidor).", http_status=code or 401)
        if code == 404 or "not_found" in low:
            return ProviderError(ERR_MODEL_NOT_FOUND, "O modelo selecionado não está disponível no Gemini.", http_status=404)
        if code == 400 or "invalid_argument" in low:
            if "api key" in low or "api_key" in low:
                return ProviderError(ERR_AUTH, "Falha de autenticação com o Gemini (verifique GEMINI_API_KEY no servidor).", http_status=400)
            return ProviderError(ERR_INVALID, "O Gemini rejeitou a solicitação (requisição inválida).", http_status=400)
        if code == 408 or "deadline" in low:
            return ProviderError(ERR_TIMEOUT, "O provedor Gemini não respondeu dentro do tempo limite.")
        if code is not None and code >= 500 or "unavailable" in low or "overloaded" in low:
            return ProviderError(ERR_UNAVAILABLE, "O Gemini está temporariamente indisponível (sobrecarga ou erro interno).", http_status=code)
        return ProviderError(ERR_UNKNOWN, "Erro inesperado ao consultar o Gemini.", http_status=code)

    def close(self) -> None:
        for client in (self._chat_client, self._image_client):
            try:
                if client is not None:
                    client.close()
            except Exception:  # pragma: no cover
                pass
