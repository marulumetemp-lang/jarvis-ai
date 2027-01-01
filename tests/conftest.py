"""Fixtures de teste: provedores falsos (sem rede) e cliente FastAPI autenticado."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.providers.base import (  # noqa: E402
    ChatResult,
    ImageResult,
    ProviderError,
    TASK_CHAT,
    TASK_IMAGE,
    BaseProvider,
)

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 40


class FakeProvider(BaseProvider):
    """Provedor roteirizado: cada chamada consome o próximo item do script.

    Itens do script: ChatResult/ImageResult → sucesso; ProviderError → falha;
    qualquer outra Exception → exceção inesperada. Script vazio → sucesso padrão.
    """

    def __init__(
        self,
        name: str,
        display_name: str | None = None,
        *,
        configured: bool = True,
        supports_chat: bool = True,
        supports_image: bool = True,
        supports_vision: bool = False,
        chat_model: str = "fake-chat",
        image_model: str = "fake-image",
    ):
        super().__init__(chat_model=chat_model, image_model=image_model)
        self.name = name
        self.display_name = display_name or name.title()
        self._configured = configured
        self.supports_chat = supports_chat
        self.supports_image = supports_image
        self.supports_vision = supports_vision
        self.chat_script: list = []
        self.image_script: list = []
        self.calls: list[tuple] = []
        self.last_messages: list = []
        self.models: list | None = None

    @property
    def configured(self) -> bool:
        return self._configured

    def chat(self, messages, system, max_output_tokens, model=None):
        self.calls.append(("chat", model, len(messages)))
        self.last_messages = messages
        if self.chat_script:
            item = self.chat_script.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return ChatResult(
            text=f"Resposta de {self.display_name} para: {messages[-1]['content']}",
            model=model or self.chat_model,
            prompt_tokens=12, output_tokens=8, total_tokens=20, measured=True,
        )

    def generate_image(self, prompt, model=None):
        self.calls.append(("image", model))
        if self.image_script:
            item = self.image_script.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return ImageResult(data=FAKE_PNG, mime="image/png", model=model or self.image_model)

    def list_models(self):
        if self.models is not None:
            return self.models
        return super().list_models()


def chat_ok(text: str = "Olá do provedor!", *, model: str = "fake-model", measured: bool = True,
            prompt: int = 11, output: int = 7, total: int = 18, thoughts: int | None = None) -> ChatResult:
    return ChatResult(
        text=text, model=model, prompt_tokens=prompt if measured else None,
        output_tokens=output if measured else None, total_tokens=total if measured else None,
        thoughts_tokens=thoughts if measured else None, measured=measured,
    )


@pytest.fixture
def settings(tmp_path):
    return Settings(
        owner_name="Daniel",
        access_code="test-code",
        secret_key="s" * 48,
        data_dir=tmp_path / "data",
        max_retries_per_candidate=1,
        retry_delay_seconds=0.0,
        quota_cooldown_seconds=30.0,
        cooldown_min_seconds=5.0,
        models_cache_seconds=0.0,
        rate_limit_per_minute=50,
        image_rate_limit_per_minute=30,
        daily_requests_per_user=100,
        daily_requests_global=200,
        daily_image_requests_per_user=50,
        daily_image_requests_global=100,
        max_concurrency=4,
        max_inflight_per_client=2,
        max_output_tokens=512,
        max_input_chars=6000,
        max_image_prompt_chars=800,
        max_conversations_per_user=100,
    )


@pytest.fixture
def make_client(settings):
    """Cria um TestClient com o lifespan ativo; login opcional com o código de teste."""
    opened: list[TestClient] = []

    def _make(providers=None, *, login: bool = True, client_addr=("testclient", 50000), extra_headers=None):
        app = create_app(settings, providers or [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")])
        test_client = TestClient(app, client=client_addr)
        test_client.__enter__()
        opened.append(test_client)
        if extra_headers:
            test_client.headers.update(extra_headers)
        if login:
            res = test_client.post("/api/auth/login", json={"code": settings.access_code})
            assert res.status_code == 200, res.text
        return test_client

    yield _make
    for c in reversed(opened):
        try:
            c.__exit__(None, None, None)
        except Exception:
            pass


@pytest.fixture
def two_providers():
    primary = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", image_model="gemini-img")
    secondary = FakeProvider("openai", "OpenAI", chat_model="gpt-fake", image_model="gpt-img")
    return [primary, secondary]
