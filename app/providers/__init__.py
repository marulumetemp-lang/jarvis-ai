"""Construção dos provedores configurados por variáveis de ambiente."""
from __future__ import annotations

from ..config import PROVIDER_DISPLAY, Settings
from .base import BaseProvider
from .gemini import GeminiProvider
from .openai_compat import OpenAICompatProvider
from .pollinations import PollinationsProvider


def build_providers(settings: Settings) -> list[BaseProvider]:
    """Cria todos os provedores conhecidos (configurados ou não) na ordem de prioridade."""
    common = {"chat_timeout": settings.chat_timeout_seconds, "image_timeout": settings.image_timeout_seconds}
    providers: dict[str, BaseProvider] = {
        "gemini": GeminiProvider(
            api_key=settings.gemini_api_key,
            chat_model=settings.gemini_model,
            image_model=settings.gemini_image_model,
            **common,
        ),
        "openai": OpenAICompatProvider(
            name="openai", display_name="OpenAI", api_key=settings.openai_api_key,
            base_url=settings.openai_base_url, chat_model=settings.openai_model,
            image_model=settings.openai_image_model, image_size=settings.image_size,
            supports_vision=settings.openai_vision, **common,
        ),
        "groq": OpenAICompatProvider(
            name="groq", display_name="Groq", api_key=settings.groq_api_key,
            base_url=settings.groq_base_url, chat_model=settings.groq_model,
            image_model=settings.groq_image_model, image_size=settings.image_size,
            supports_vision=settings.openai_vision, **common,
        ),
        "openrouter": OpenAICompatProvider(
            name="openrouter", display_name="OpenRouter", api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url, chat_model=settings.openrouter_model,
            image_model=settings.openrouter_image_model, image_size=settings.image_size,
            supports_vision=settings.openai_vision, **common,
        ),
        "deepseek": OpenAICompatProvider(
            name="deepseek", display_name="DeepSeek", api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url, chat_model=settings.deepseek_model,
            image_model=settings.deepseek_image_model, image_size=settings.image_size,
            supports_vision=settings.openai_vision, **common,
        ),
        "custom": OpenAICompatProvider(
            name="custom", display_name=settings.custom_name or PROVIDER_DISPLAY["custom"],
            api_key=settings.custom_api_key, base_url=settings.custom_base_url,
            chat_model=settings.custom_model, image_model=settings.custom_image_model,
            image_size=settings.image_size, supports_vision=settings.openai_vision, **common,
        ),
        "pollinations": PollinationsProvider(
            enabled=settings.pollinations_enabled,
            image_model=settings.pollinations_image_model,
            base_url=settings.pollinations_base_url,
            image_size=settings.image_size,
            image_timeout=settings.image_timeout_seconds,
        ),
    }
    ordered: list[str] = []
    for name in list(settings.provider_order) + list(providers.keys()):
        if name in providers and name not in ordered:
            ordered.append(name)
    return [providers[name] for name in ordered]
