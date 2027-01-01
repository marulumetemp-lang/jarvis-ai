"""Roteador de modelos: seleção, fallback limitado, cooldowns e registro de uso medido."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from ..config import Settings
from ..db import Database
from ..security import sanitize_text
from .base import (
    ERR_AUTH,
    ERR_CONTENT_POLICY,
    ERR_CONFIG,
    ERR_INVALID,
    ERR_MODEL_NOT_FOUND,
    ERR_NO_IMAGE,
    ERR_QUOTA,
    ERR_TIMEOUT,
    ERR_UNAVAILABLE,
    ERR_UNKNOWN,
    TASK_CHAT,
    TASK_IMAGE,
    BaseProvider,
    ChatResult,
    ImageResult,
    ModelOption,
    ProviderError,
)

ABORT_CODES = {ERR_INVALID, ERR_CONTENT_POLICY, ERR_CONFIG}
RETRYABLE_CODES = {ERR_UNAVAILABLE, ERR_TIMEOUT}


@dataclass
class Attempt:
    provider: str
    model: str | None
    task: str
    status: str  # ok | error | skipped
    code: str | None = None
    message: str | None = None
    latency_ms: int | None = None
    retries: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider, "model": self.model, "status": self.status,
            "code": self.code, "message": self.message, "latency_ms": self.latency_ms,
            "retries": self.retries,
        }


@dataclass
class Outcome:
    provider: str
    requested_model: str
    result: ChatResult | ImageResult
    attempts: list[Attempt] = field(default_factory=list)
    latency_ms: int = 0

    @property
    def fallback_used(self) -> bool:
        return len(self.attempts) > 1


class RouterError(Exception):
    """Falha de roteamento. kind: not_configured | exhausted | auth | unavailable | rejected."""

    def __init__(self, kind: str, attempts: list[Attempt] | None = None, error: ProviderError | None = None):
        super().__init__(kind)
        self.kind = kind
        self.attempts = attempts or []
        self.error = error


class HealthTracker:
    """Circuit breaker por (provedor, tarefa, modelo) com estado em memória."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._entries: dict[tuple[str, str, str], dict[str, Any]] = {}

    def _key(self, provider: str, task: str, model: str) -> tuple[str, str, str]:
        return (provider, task, model or "*")

    def cooldown_until(self, provider: str, task: str, model: str) -> float:
        now = time.time()
        until = 0.0
        for key in (self._key(provider, task, model), self._key(provider, task, "*")):
            entry = self._entries.get(key)
            if entry and entry.get("cooldown_until", 0.0) > now:
                until = max(until, entry["cooldown_until"])
        return until

    def cooldown_remaining(self, provider: str, task: str, model: str) -> float:
        until = self.cooldown_until(provider, task, model)
        return max(0.0, until - time.time())

    def last_error(self, provider: str, task: str, model: str) -> dict[str, Any] | None:
        entry = self._entries.get(self._key(provider, task, model))
        if entry and entry.get("last_error_code"):
            return {"code": entry.get("last_error_code"), "message": entry.get("last_error_message")}
        wildcard = self._entries.get(self._key(provider, task, "*"))
        if wildcard and wildcard.get("last_error_code"):
            return {"code": wildcard.get("last_error_code"), "message": wildcard.get("last_error_message")}
        return None

    def _cooldown_for(self, err: ProviderError) -> float:
        s = self.settings
        if err.code == ERR_QUOTA:
            base = err.retry_after if err.retry_after is not None else s.quota_cooldown_seconds
            return max(s.cooldown_min_seconds, min(s.cooldown_max_seconds, float(base)))
        if err.code == ERR_AUTH:
            return max(s.cooldown_min_seconds, min(s.cooldown_max_seconds, s.auth_cooldown_seconds))
        if err.code == ERR_MODEL_NOT_FOUND:
            return max(s.cooldown_min_seconds, min(s.cooldown_max_seconds, s.model_missing_cooldown_seconds))
        if err.code == ERR_NO_IMAGE:
            return max(s.cooldown_min_seconds, min(s.cooldown_max_seconds, s.quota_cooldown_seconds * 5))
        return max(s.cooldown_min_seconds, min(s.cooldown_max_seconds, s.cooldown_min_seconds))

    def record_failure(self, provider: str, task: str, model: str, err: ProviderError) -> float:
        now = time.time()
        seconds = self._cooldown_for(err)
        keys = [self._key(provider, task, model)]
        if err.code == ERR_AUTH:
            keys.append(self._key(provider, task, "*"))
        for key in keys:
            entry = self._entries.setdefault(key, {})
            entry["cooldown_until"] = max(entry.get("cooldown_until", 0.0), now + seconds)
            entry["last_error_code"] = err.code
            # mensagem exibida no painel de status: nunca guarda segredos/cabeçalhos acidentais
            entry["last_error_message"] = sanitize_text(err.message, 300)
            entry["last_error_at"] = now
            entry["consecutive_failures"] = int(entry.get("consecutive_failures", 0)) + 1
        return seconds

    def record_success(self, provider: str, task: str, model: str) -> None:
        keys = [self._key(provider, task, model)]
        wildcard = self._key(provider, task, "*")
        if wildcard in self._entries:
            keys.append(wildcard)
        for key in keys:
            entry = self._entries.setdefault(key, {})
            entry["cooldown_until"] = 0.0
            entry["last_success_at"] = time.time()
            entry["consecutive_failures"] = 0

    def _merged_entry(self, provider: str, task: str, model: str) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for key in (self._key(provider, task, "*"), self._key(provider, task, model)):
            entry = self._entries.get(key)
            if not entry:
                continue
            if entry.get("last_error_at", 0) > merged.get("last_error_at", 0):
                merged["last_error_at"] = entry["last_error_at"]
                merged["last_error_code"] = entry.get("last_error_code")
                merged["last_error_message"] = entry.get("last_error_message")
            if entry.get("last_success_at"):
                merged["last_success_at"] = max(merged.get("last_success_at", 0), entry["last_success_at"])
            merged["cooldown_until"] = max(merged.get("cooldown_until", 0.0), entry.get("cooldown_until", 0.0))
            merged["consecutive_failures"] = max(merged.get("consecutive_failures", 0), entry.get("consecutive_failures", 0))
        return merged

    def state(self, provider: str, task: str, model: str, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        entry = self._merged_entry(provider, task, model)
        cooldown_until = entry.get("cooldown_until") or 0.0
        last_error = None
        if entry.get("last_error_code"):
            last_error = {
                "code": entry.get("last_error_code"),
                "message": entry.get("last_error_message"),
                "at": entry.get("last_error_at"),
            }
        if cooldown_until > now:
            state = "cooldown"
        elif entry.get("last_error_at") and entry["last_error_at"] > (entry.get("last_success_at") or 0):
            state = "error"
        elif entry.get("last_success_at"):
            state = "ok"
        else:
            state = "unknown"
        return {
            "state": state,
            "cooldown_until": cooldown_until if cooldown_until > now else None,
            "last_error": last_error,
            "last_success_at": entry.get("last_success_at"),
        }

    def snapshot(self) -> dict[tuple[str, str, str], dict[str, Any]]:
        return {k: dict(v) for k, v in self._entries.items()}


def _default_options(provider: BaseProvider) -> list[ModelOption]:
    out: list[ModelOption] = []
    if provider.supports(TASK_CHAT):
        out.append(ModelOption(provider.chat_model, TASK_CHAT, provider.name))
    if provider.supports(TASK_IMAGE):
        out.append(ModelOption(provider.image_model, TASK_IMAGE, provider.name))
    return out


class ModelRouter:
    def __init__(self, providers: list[BaseProvider], settings: Settings, db: Database, health: HealthTracker | None = None):
        self.settings = settings
        self.db = db
        self.providers = {p.name: p for p in providers}
        ordered: list[str] = []
        for name in list(settings.provider_order) + list(self.providers.keys()):
            if name in self.providers and name not in ordered:
                ordered.append(name)
        self.order = ordered
        self.providers_list = [self.providers[name] for name in ordered]
        self.health = health or HealthTracker(settings)
        self._semaphores: dict[tuple[int, str], asyncio.Semaphore] = {}
        self._models_cache: dict[str, Any] | None = None
        self._models_cache_at = 0.0
        self._models_lock = asyncio.Lock()

    # ------------------------------------------------------------ semáforos
    def _semaphore(self, provider: str) -> asyncio.Semaphore:
        loop_id = id(asyncio.get_running_loop())
        key = (loop_id, provider)
        sem = self._semaphores.get(key)
        if sem is None:
            # limpeza de loops antigos
            for k in [k for k in self._semaphores if k[0] != loop_id]:
                self._semaphores.pop(k, None)
            sem = asyncio.Semaphore(self.settings.max_concurrency)
            self._semaphores[key] = sem
        return sem

    # ------------------------------------------------------------ candidatos
    def chat_candidates(self, selected: tuple[str, str] | None = None) -> list[tuple[str, str]]:
        defaults = [(p.name, p.chat_model) for p in self.providers_list if p.supports(TASK_CHAT)]
        candidates: list[tuple[str, str]] = []
        if selected:
            provider = self.providers.get(selected[0])
            if provider is not None and provider.supports(TASK_CHAT) and selected[1]:
                candidates.append((selected[0], selected[1]))
        candidates.extend(defaults)
        seen: set[tuple[str, str]] = set()
        unique: list[tuple[str, str]] = []
        for item in candidates:
            if item not in seen:
                seen.add(item)
                unique.append(item)
        return unique

    def image_candidates(self) -> list[tuple[str, str]]:
        return [(p.name, p.image_model) for p in self.providers_list if p.supports(TASK_IMAGE)]

    # ------------------------------------------------------------ execução com fallback
    async def _execute(
        self,
        *,
        task: str,
        candidates: list[tuple[str, str]],
        client_id: str,
        invoke: Callable[[BaseProvider, str], Awaitable[Any]],
    ) -> Outcome:
        attempts: list[Attempt] = []
        if not candidates:
            raise RouterError("not_configured", attempts)

        for pname, model in candidates:
            provider = self.providers[pname]
            if self.health.cooldown_remaining(pname, task, model) > 0:
                last = self.health.last_error(pname, task, model) or {}
                attempts.append(Attempt(
                    pname, model, task, "skipped",
                    code=last.get("code") or ERR_QUOTA,
                    message="Provedor em intervalo de espera após falha recente.",
                ))
                continue

            sem = self._semaphore(pname)
            try:
                await asyncio.wait_for(sem.acquire(), timeout=self.settings.queue_timeout_seconds)
            except asyncio.TimeoutError:
                attempts.append(Attempt(
                    pname, model, task, "skipped", code="busy",
                    message="Provedor ocupado: limite de concorrência do servidor atingido.",
                ))
                continue

            try:
                retries = 0
                while True:
                    t0 = time.perf_counter()
                    try:
                        result = await invoke(provider, model)
                    except ProviderError as err:
                        latency = int((time.perf_counter() - t0) * 1000)
                        self.db.log_event(provider=pname, task=task, model=model, level="error",
                                          code=err.code, message=err.message)
                        if err.code in RETRYABLE_CODES and retries < self.settings.max_retries_per_candidate:
                            retries += 1
                            await asyncio.sleep(self.settings.retry_delay_seconds)
                            continue
                        self.health.record_failure(pname, task, model, err)
                        self.db.record_usage(client_id=client_id, provider=pname, model=model, task=task,
                                             status="error", error_code=err.code, latency_ms=latency)
                        attempts.append(Attempt(pname, model, task, "error", code=err.code,
                                                message=err.message, latency_ms=latency, retries=retries))
                        if err.code in ABORT_CODES:
                            raise RouterError("rejected", attempts, error=err) from err
                        break
                    except RouterError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - falha inesperada vira erro normalizado
                        latency = int((time.perf_counter() - t0) * 1000)
                        detail = sanitize_text(f"{type(exc).__name__}: {exc}", 240)
                        self.db.log_event(provider=pname, task=task, model=model, level="error",
                                          code=ERR_UNKNOWN, message=detail)
                        err = ProviderError(ERR_UNKNOWN, "Erro inesperado ao consultar o provedor.")
                        self.health.record_failure(pname, task, model, err)
                        self.db.record_usage(client_id=client_id, provider=pname, model=model, task=task,
                                             status="error", error_code=ERR_UNKNOWN, latency_ms=latency)
                        attempts.append(Attempt(pname, model, task, "error", code=ERR_UNKNOWN,
                                                message=err.message, latency_ms=latency, retries=retries))
                        break
                    else:
                        latency = int((time.perf_counter() - t0) * 1000)
                        self.health.record_success(pname, task, model)
                        measured = bool(getattr(result, "measured", False))
                        resolved_model = getattr(result, "model", None) or model
                        self.db.record_usage(
                            client_id=client_id, provider=pname, model=resolved_model, task=task, status="ok",
                            prompt_tokens=getattr(result, "prompt_tokens", None) if measured else None,
                            output_tokens=getattr(result, "output_tokens", None) if measured else None,
                            total_tokens=getattr(result, "total_tokens", None) if measured else None,
                            latency_ms=latency,
                        )
                        attempts.append(Attempt(pname, model, task, "ok", latency_ms=latency, retries=retries))
                        return Outcome(provider=pname, requested_model=model, result=result,
                                       attempts=attempts, latency_ms=latency)
            finally:
                sem.release()

        codes = [a.code for a in attempts]
        if codes and all(c == ERR_QUOTA for c in codes):
            raise RouterError("exhausted", attempts)
        if codes and all(c in (ERR_AUTH, ERR_MODEL_NOT_FOUND, ERR_CONFIG) for c in codes):
            raise RouterError("auth", attempts)
        raise RouterError("unavailable", attempts)

    async def run_chat(
        self,
        messages: list[dict[str, Any]],
        system: str,
        max_output_tokens: int,
        selected: tuple[str, str] | None,
        client_id: str,
        requires_vision: bool = False,
    ) -> Outcome:
        candidates = self.chat_candidates(selected)
        if requires_vision:
            # Só tenta provedores cujo modelo de chat aceita imagens (visão real).
            candidates = [
                (name, model) for name, model in candidates
                if getattr(self.providers.get(name), "supports_vision", False)
            ]
            if not candidates:
                raise RouterError("vision_not_configured")

        async def invoke(provider: BaseProvider, model: str) -> ChatResult:
            return await asyncio.to_thread(provider.chat, messages, system, max_output_tokens, model)

        return await self._execute(task=TASK_CHAT, candidates=candidates, client_id=client_id, invoke=invoke)

    async def run_image(self, prompt: str, client_id: str) -> Outcome:
        candidates = self.image_candidates()

        async def invoke(provider: BaseProvider, model: str) -> ImageResult:
            return await asyncio.to_thread(provider.generate_image, prompt, model)

        return await self._execute(task=TASK_IMAGE, candidates=candidates, client_id=client_id, invoke=invoke)

    # ------------------------------------------------------------ modelos disponíveis
    async def list_models(self, force: bool = False) -> dict[str, Any]:
        async with self._models_lock:
            now = time.monotonic()
            if not force and self._models_cache is not None and now - self._models_cache_at < self.settings.models_cache_seconds:
                return self._models_cache

            async def collect(provider: BaseProvider) -> list[ModelOption]:
                if not provider.configured:
                    return []
                try:
                    options = await asyncio.wait_for(
                        asyncio.to_thread(provider.list_models), timeout=self.settings.model_list_timeout_seconds
                    )
                    return options or _default_options(provider)
                except Exception:
                    return _default_options(provider)

            collected = await asyncio.gather(*[collect(p) for p in self.providers_list])

            chat_models: list[dict[str, Any]] = []
            image_models: list[dict[str, Any]] = []
            for provider, options in zip(self.providers_list, collected):
                seen: set[str] = set()
                chat_opts = [o for o in options if o.task == TASK_CHAT and o.id]
                image_opts = [o for o in options if o.task == TASK_IMAGE and o.id]
                # garante o modelo padrão configurado primeiro
                chat_ids = [o.id for o in chat_opts if not (o.id in seen or seen.add(o.id))]
                if provider.supports(TASK_CHAT):
                    if provider.chat_model in chat_ids:
                        chat_ids.remove(provider.chat_model)
                    chat_ids.insert(0, provider.chat_model)
                for model_id in chat_ids:
                    chat_models.append({
                        "provider": provider.name, "provider_name": provider.display_name,
                        "model": model_id, "group": provider.display_name,
                        "default": model_id == provider.chat_model and provider.supports(TASK_CHAT),
                    })
                seen.clear()
                image_ids = [o.id for o in image_opts if not (o.id in seen or seen.add(o.id))]
                for model_id in image_ids:
                    image_models.append({
                        "provider": provider.name, "provider_name": provider.display_name,
                        "model": model_id, "group": provider.display_name,
                        "default": model_id == provider.image_model,
                    })

            primary = next((p for p in self.providers_list if p.supports(TASK_CHAT)), None)
            payload = {
                "chat": chat_models,
                "image": image_models,
                "primary": ({"provider": primary.name, "model": primary.chat_model} if primary else None),
                "providers": [
                    {"name": p.name, "display_name": p.display_name, "configured_chat": p.supports(TASK_CHAT),
                     "configured_image": p.supports(TASK_IMAGE)}
                    for p in self.providers_list
                ],
            }
            self._models_cache = payload
            self._models_cache_at = now
            return payload

    # ------------------------------------------------------------ estado dos serviços
    def _task_view(self, provider: BaseProvider, task: str, now: float) -> dict[str, Any]:
        if not provider.supports(task):
            return {
                "model": None, "state": "disabled", "cooldown_until": None, "cooldown_remaining": 0,
                "last_error": None, "last_success_at": None, "additional_models_in_cooldown": [],
            }
        model = provider.model_for(task)
        st = self.health.state(provider.name, task, model, now)
        others = []
        for (pr, tk, md), entry in self.health.snapshot().items():
            if pr == provider.name and tk == task and md not in (model, "*") and entry.get("cooldown_until", 0) > now:
                others.append({"model": md, "cooldown_until": entry["cooldown_until"],
                               "error_code": entry.get("last_error_code")})
        return {
            "model": model,
            "state": st["state"],
            "cooldown_until": st["cooldown_until"],
            "cooldown_remaining": round(max(0.0, (st["cooldown_until"] or 0) - now), 1) if st["cooldown_until"] else 0,
            "last_error": st["last_error"],
            "last_success_at": st["last_success_at"],
            "additional_models_in_cooldown": others,
        }

    def providers_status(self) -> list[dict[str, Any]]:
        now = time.time()
        primary_chat = next((p.name for p in self.providers_list if p.supports(TASK_CHAT)), None)
        out = []
        for p in self.providers_list:
            out.append({
                "name": p.name,
                "display_name": p.display_name,
                "configured_chat": p.supports(TASK_CHAT),
                "configured_image": p.supports(TASK_IMAGE),
                "primary": p.name == primary_chat,
                "tasks": {
                    TASK_CHAT: self._task_view(p, TASK_CHAT, now),
                    TASK_IMAGE: self._task_view(p, TASK_IMAGE, now),
                },
            })
        return out

    def task_status(self, task: str) -> dict[str, Any]:
        now = time.time()
        candidates = [p for p in self.providers_list if p.supports(task)]
        if not candidates:
            return {"configured": False, "ready": False, "state": "not_configured"}
        states = [self.health.state(p.name, task, p.model_for(task), now)["state"] for p in candidates]
        ready = any(s != "cooldown" for s in states)
        if not ready:
            state = "cooldown"
        elif all(s in ("ok", "unknown") for s in states):
            state = "ok"
        else:
            state = "degraded"
        return {"configured": True, "ready": ready, "state": state}
