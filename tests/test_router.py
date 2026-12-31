"""Testes unitários do roteador: fallback limitado, cooldowns, retries e classificação de erros."""
from __future__ import annotations

import asyncio
import time

import pytest

from app.config import Settings
from app.db import Database
from app.providers.base import (
    ModelOption,
    ProviderError,
    TASK_CHAT,
    TASK_IMAGE,
)
from app.providers.router import HealthTracker, ModelRouter, RouterError
from conftest import FakeProvider, chat_ok


def make_settings(tmp_path, **overrides) -> Settings:
    base = dict(
        secret_key="r" * 40, data_dir=tmp_path / "data",
        max_retries_per_candidate=1, retry_delay_seconds=0.0, queue_timeout_seconds=0.05,
    )
    base.update(overrides)
    return Settings(**base)


def make_router(tmp_path, providers, **overrides):
    settings = make_settings(tmp_path, **overrides)
    settings.ensure_dirs()
    db = Database(settings.db_path)
    db.init()
    return ModelRouter(providers, settings, db), db, settings


# ------------------------------------------------------------------ HealthTracker
def test_cooldown_values_are_clamped_and_wildcard_on_auth(tmp_path):
    settings = make_settings(tmp_path)
    h = HealthTracker(settings)

    assert h.record_failure("gemini", TASK_CHAT, "m1", ProviderError("quota", "sem retry")) == 120.0
    assert h.record_failure("gemini", TASK_CHAT, "m1", ProviderError("quota", "curto", retry_after=3.0)) == 20.0
    assert h.record_failure("gemini", TASK_CHAT, "m1", ProviderError("quota", "longo", retry_after=99999.0)) == 3600.0
    assert h.record_failure("gemini", TASK_CHAT, "m1", ProviderError("unavailable", "instável")) == 20.0
    assert h.record_failure("gemini", TASK_CHAT, "m1", ProviderError("no_image", "sem imagem")) == 600.0
    assert h.record_failure("gemini", TASK_CHAT, "m1", ProviderError("model_not_found", "sumiu")) == 1800.0

    # auth usa 900s e bloqueia todos os modelos do provedor na tarefa (wildcard)
    assert h.record_failure("openai", TASK_CHAT, "gpt-a", ProviderError("auth", "chave ruim")) == 900.0
    assert h.cooldown_remaining("openai", TASK_CHAT, "gpt-a") > 800
    assert h.cooldown_remaining("openai", TASK_CHAT, "gpt-b") > 800
    assert h.cooldown_remaining("openai", TASK_IMAGE, "img") == 0.0
    assert h.state("openai", TASK_CHAT, "gpt-b")["state"] == "cooldown"
    assert h.state("openai", TASK_CHAT, "gpt-b")["last_error"]["code"] == "auth"

    # sucesso limpa o cooldown do modelo e o wildcard
    h.record_success("openai", TASK_CHAT, "gpt-a")
    assert h.cooldown_remaining("openai", TASK_CHAT, "gpt-a") == 0.0
    assert h.cooldown_remaining("openai", TASK_CHAT, "gpt-b") == 0.0
    assert h.state("openai", TASK_CHAT, "gpt-a")["state"] == "ok"


# ------------------------------------------------------------------ candidatos
def test_chat_candidates_order_and_uniqueness(tmp_path):
    providers = [
        FakeProvider("gemini", "Google Gemini", chat_model="gemini-chat"),
        FakeProvider("openai", "OpenAI", chat_model="gpt-chat"),
        FakeProvider("groq", "Groq", chat_model="groq-chat"),
    ]
    router, _, _ = make_router(tmp_path, providers)
    assert router.chat_candidates(None) == [
        ("gemini", "gemini-chat"), ("openai", "gpt-chat"), ("groq", "groq-chat"),
    ]
    assert router.chat_candidates(("groq", "groq-chat")) == [
        ("groq", "groq-chat"), ("gemini", "gemini-chat"), ("openai", "gpt-chat"),
    ]
    assert router.chat_candidates(("openai", "outro-modelo")) == [
        ("openai", "outro-modelo"), ("gemini", "gemini-chat"), ("openai", "gpt-chat"), ("groq", "groq-chat"),
    ]


def test_unconfigured_providers_are_ignored(tmp_path):
    off = FakeProvider("openai", "OpenAI", configured=False, chat_model="gpt-chat", image_model="gpt-img")
    chat_only = FakeProvider("groq", "Groq", supports_image=False, chat_model="groq-chat")
    router, _, _ = make_router(tmp_path, [off, chat_only])
    assert router.chat_candidates(None) == [("groq", "groq-chat")]
    assert router.image_candidates() == []
    with pytest.raises(RouterError) as exc:
        asyncio.run(router.run_image("um gato", "c1"))
    assert exc.value.kind == "not_configured"


# ------------------------------------------------------------------ fallback / retries
def test_each_candidate_once_with_single_retry_on_retryable_errors(tmp_path):
    a = FakeProvider("gemini", "Google Gemini", chat_model="a")
    b = FakeProvider("openai", "OpenAI", chat_model="b")
    c = FakeProvider("groq", "Groq", chat_model="c")
    a.chat_script = [
        ProviderError("unavailable", "503"),
        ProviderError("timeout", "lento"),
        chat_ok("não deve ser chamado"),
    ]
    b.chat_script = [
        ProviderError("unavailable", "503"),
        ProviderError("unavailable", "503 de novo"),
        chat_ok("não deve ser chamado"),
    ]
    c.chat_script = [chat_ok("ok do C", model="c")]
    router, db, _ = make_router(tmp_path, [a, b, c])

    outcome = asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "client1"))
    assert outcome.provider == "groq"
    assert outcome.result.text == "ok do C"
    assert outcome.fallback_used is True
    assert [a.name for a in (a, b, c)] == ["gemini", "openai", "groq"]
    assert len(a.calls) == 2 and len(b.calls) == 2 and len(c.calls) == 1  # 1 tentativa + no máximo 1 retry
    attempts = outcome.attempts
    assert [(x.provider, x.status, x.retries, x.code) for x in attempts] == [
        ("gemini", "error", 1, "timeout"),
        ("openai", "error", 1, "unavailable"),
        ("groq", "ok", 0, None),
    ]
    # eventos de erro e uso medido foram registrados
    events = db.recent_events(10)
    assert any(e["provider"] == "gemini" and e["code"] == "timeout" for e in events)
    rows, _ = db.usage_summary(0)
    by_provider = {r["provider"]: r for r in rows}
    assert by_provider["groq"]["ok_requests"] == 1 and by_provider["groq"]["total_tokens"] == chat_ok().total_tokens
    # cada candidato registra uma única tentativa final (o retry interno não duplica o registro)
    assert by_provider["gemini"]["ok_requests"] == 0 and by_provider["gemini"]["failed_attempts"] == 1
    assert by_provider["openai"]["ok_requests"] == 0 and by_provider["openai"]["failed_attempts"] == 1


def test_quota_and_auth_are_not_retried_and_classified(tmp_path):
    a = FakeProvider("gemini", "Google Gemini", chat_model="a")
    b = FakeProvider("openai", "OpenAI", chat_model="b")
    a.chat_script = [ProviderError("quota", "cota", retry_after=100.0), chat_ok("x")]
    b.chat_script = [ProviderError("quota", "cota", retry_after=100.0), chat_ok("y")]
    router, _, _ = make_router(tmp_path, [a, b])

    with pytest.raises(RouterError) as exc:
        asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "c1"))
    assert exc.value.kind == "exhausted"
    assert [x.code for x in exc.value.attempts] == ["quota", "quota"]
    assert len(a.calls) == 1 and len(b.calls) == 1

    # Segunda chamada: ambos em cooldown → nenhum provedor é chamado de novo
    with pytest.raises(RouterError) as exc2:
        asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "c1"))
    assert exc2.value.kind == "exhausted"
    assert [x.status for x in exc2.value.attempts] == ["skipped", "skipped"]
    assert len(a.calls) == 1 and len(b.calls) == 1


def test_error_kind_classification(tmp_path):
    def run(codes_a, codes_b):
        a = FakeProvider("gemini", "Google Gemini", chat_model="a")
        b = FakeProvider("openai", "OpenAI", chat_model="b")
        a.chat_script = [ProviderError(c, "erro") for c in codes_a]
        b.chat_script = [ProviderError(c, "erro") for c in codes_b]
        router, _, _ = make_router(tmp_path / (codes_a[0] + "-" + codes_b[0]), [a, b], max_retries_per_candidate=0)
        with pytest.raises(RouterError) as exc:
            asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "c1"))
        return exc.value.kind

    assert run(["quota"], ["quota"]) == "exhausted"
    assert run(["quota"], ["unavailable"]) == "unavailable"
    assert run(["quota"], ["auth"]) == "unavailable"
    assert run(["auth"], ["model_not_found"]) == "auth"
    assert run(["model_not_found"], ["model_not_found"]) == "auth"
    # "config" é um erro de configuração do provedor: aborta sem fallback (rejected)
    assert run(["config"], ["auth"]) == "rejected"
    assert run(["unavailable"], ["unavailable"]) == "unavailable"


def test_abort_codes_stop_fallback_immediately(tmp_path):
    for code in ("invalid", "content_policy", "config"):
        a = FakeProvider("gemini", "Google Gemini", chat_model="a")
        b = FakeProvider("openai", "OpenAI", chat_model="b")
        a.chat_script = [ProviderError(code, "bloqueado")]
        router, _, _ = make_router(tmp_path / code, [a, b], max_retries_per_candidate=0)
        with pytest.raises(RouterError) as exc:
            asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "c1"))
        assert exc.value.kind == "rejected" and exc.value.error.code == code
        assert b.calls == []


def test_unexpected_exception_is_normalized_and_triggers_fallback(tmp_path):
    a = FakeProvider("gemini", "Google Gemini", chat_model="a")
    b = FakeProvider("openai", "OpenAI", chat_model="b")
    a.chat_script = [RuntimeError("segredo interno AIza1234567890abcdef")]
    router, db, _ = make_router(tmp_path, [a, b])
    outcome = asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, None, "c1"))
    assert outcome.provider == "openai"
    assert outcome.attempts[0].code == "unknown"
    event = db.recent_events(1)[0]
    assert "AIza1234567890abcdef" not in event["message"]
    assert "[REDACTED]" in event["message"]


def test_cooldown_skips_only_affected_model(tmp_path):
    a = FakeProvider("gemini", "Google Gemini", chat_model="default-a")
    # O modelo alternativo falha por cota; o modelo padrão do mesmo provedor responde.
    a.chat_script = [ProviderError("quota", "cota", retry_after=60.0)]
    router, _, _ = make_router(tmp_path, [a])
    first = asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, ("gemini", "alt"), "c1"))
    assert first.provider == "gemini" and first.fallback_used is True
    assert [(x.model, x.status) for x in first.attempts] == [("alt", "error"), ("default-a", "ok")]
    assert router.health.state("gemini", TASK_CHAT, "alt")["state"] == "cooldown"
    assert router.health.state("gemini", TASK_CHAT, "default-a")["state"] == "ok"

    calls_before = len(a.calls)
    second = asyncio.run(router.run_chat([{"role": "user", "content": "oi"}], "sys", 100, ("gemini", "alt"), "c1"))
    assert [(x.model, x.status) for x in second.attempts] == [("alt", "skipped"), ("default-a", "ok")]
    assert len(a.calls) == calls_before + 1  # "alt" não é chamado novamente enquanto está em cooldown


def test_concurrency_limit_marks_attempt_busy(tmp_path):
    class SlowProvider(FakeProvider):
        def chat(self, messages, system, max_output_tokens, model=None):
            time.sleep(0.3)
            return super().chat(messages, system, max_output_tokens, model)

    slow = SlowProvider("gemini", "Google Gemini", chat_model="slow")
    router, _, _ = make_router(tmp_path, [slow], max_concurrency=1, queue_timeout_seconds=0.05)

    async def scenario():
        return await asyncio.gather(
            router.run_chat([{"role": "user", "content": "a"}], "sys", 100, None, "c1"),
            router.run_chat([{"role": "user", "content": "b"}], "sys", 100, None, "c2"),
            return_exceptions=True,
        )

    results = asyncio.run(scenario())
    ok = [r for r in results if not isinstance(r, Exception)]
    errors = [r for r in results if isinstance(r, RouterError)]
    assert len(ok) == 1 and len(errors) == 1
    assert errors[0].kind == "unavailable"
    assert errors[0].attempts[0].status == "skipped" and errors[0].attempts[0].code == "busy"


# ------------------------------------------------------------------ imagens
def test_image_fallback_and_quota(tmp_path):
    a = FakeProvider("gemini", "Google Gemini", chat_model="a-chat", image_model="a-img")
    b = FakeProvider("openai", "OpenAI", chat_model="b-chat", image_model="b-img")
    a.image_script = [ProviderError("quota", "cota de imagem", retry_after=0.0)]
    router, _, _ = make_router(tmp_path, [a, b])
    assert router.image_candidates() == [("gemini", "a-img"), ("openai", "b-img")]

    outcome = asyncio.run(router.run_image("um farol", "c1"))
    assert outcome.provider == "openai" and outcome.result.model == "b-img"
    assert [(x.provider, x.status, x.code) for x in outcome.attempts] == [
        ("gemini", "error", "quota"), ("openai", "ok", None),
    ]
    # Gemini imagem em cooldown (mínimo), mas chat do Gemini não é afetado
    assert router.health.state("gemini", TASK_IMAGE, "a-img")["state"] == "cooldown"
    assert router.health.state("gemini", TASK_CHAT, "a-chat")["state"] == "unknown"

    a2 = FakeProvider("gemini", "Google Gemini", image_model="a-img")
    b2 = FakeProvider("openai", "OpenAI", image_model="b-img")
    a2.image_script = [ProviderError("quota", "cota")]
    b2.image_script = [ProviderError("quota", "cota")]
    router2, _, _ = make_router(tmp_path / "second2", [a2, b2])
    with pytest.raises(RouterError) as exc:
        asyncio.run(router2.run_image("um farol", "c1"))
    assert exc.value.kind == "exhausted"
    assert len(a2.calls) == 1 and len(b2.calls) == 1


# ------------------------------------------------------------------ modelos
def test_list_models_cache_and_fallback_to_defaults(tmp_path):
    class BrokenModels(FakeProvider):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.list_calls = 0

        def list_models(self):
            self.list_calls += 1
            raise RuntimeError("listagem indisponível")

    a = BrokenModels("gemini", "Google Gemini", chat_model="gemini-chat", image_model="gemini-img")
    b = FakeProvider("openai", "OpenAI", chat_model="gpt-chat", supports_image=False)
    b.models = [ModelOption("gpt-chat", TASK_CHAT, "openai"), ModelOption("gpt-chat", TASK_CHAT, "openai")]
    router, _, _ = make_router(tmp_path, [a, b], models_cache_seconds=300.0)

    data = asyncio.run(router.list_models())
    assert a.list_calls == 1
    assert data["primary"] == {"provider": "gemini", "model": "gemini-chat"}
    chat_pairs = [(m["provider"], m["model"]) for m in data["chat"]]
    assert chat_pairs == [("gemini", "gemini-chat"), ("openai", "gpt-chat")]
    assert data["chat"][0]["default"] is True and data["chat"][1]["default"] is True
    assert [m["model"] for m in data["image"]] == ["gemini-img"]
    assert [p["configured_chat"] for p in data["providers"]] == [True, True]
    assert [p["configured_image"] for p in data["providers"]] == [True, False]

    cached = asyncio.run(router.list_models())
    assert a.list_calls == 1 and cached == data


def test_providers_status_and_task_status(tmp_path):
    a = FakeProvider("gemini", "Google Gemini", chat_model="a-chat", image_model="a-img")
    b = FakeProvider("openai", "OpenAI", chat_model="b-chat", supports_image=False)
    router, _, _ = make_router(tmp_path, [a, b])
    assert router.task_status(TASK_CHAT) == {"configured": True, "ready": True, "state": "ok"}
    assert router.task_status(TASK_IMAGE) == {"configured": True, "ready": True, "state": "ok"}
    router.health.record_failure("gemini", TASK_IMAGE, "a-img", ProviderError("quota", "sem cota"))
    assert router.task_status(TASK_IMAGE) == {"configured": True, "ready": False, "state": "cooldown"}
    views = {p["name"]: p for p in router.providers_status()}
    assert views["gemini"]["primary"] is True and views["openai"]["primary"] is False
    assert views["openai"]["tasks"]["image"]["state"] == "disabled"
    assert views["gemini"]["tasks"]["image"]["state"] == "cooldown"
    assert views["gemini"]["tasks"]["image"]["last_error"]["code"] == "quota"
