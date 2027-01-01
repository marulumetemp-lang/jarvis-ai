"""Geração de vídeos curtos (CLōD · LTX 2.5) com cota diária gratuita.

O trabalho roda em segundo plano (``asyncio.Task``): o endpoint de criação devolve
imediatamente o vídeo com estado ``queued`` e o frontend acompanha o andamento por
``GET /api/videos/{id}`` até ``ok`` ou ``failed``. A cota diária (3 vídeos grátis por
dia no total, na conta CLōD do servidor) é reservada de forma atômica antes do envio.
"""
from __future__ import annotations

import asyncio
import math
import os
import time
from pathlib import Path
from typing import Any

from ..config import Settings, utc_day_start
from ..db import Database
from ..security import AppError, InFlightGuard, SlidingWindowLimiter, normalize_text, sanitize_text
from . import clod_video
from .chat import iso
from .clod_video import ClodVideoError

VIDEO_PROVIDER = clod_video.PROVIDER_NAME
VIDEO_DISPLAY = clod_video.PROVIDER_DISPLAY
VIDEO_MAX_BYTES = 200 * 1024 * 1024
INTERRUPTED_MESSAGE = "A geração do vídeo foi interrompida porque o servidor foi reiniciado. Tente novamente."


def sniff_video_mime(data: bytes) -> tuple[str, str] | None:
    """Valida os magic bytes de um MP4 (caixa ``ftyp``) e retorna (mime, extensão)."""
    if not data or len(data) < 16 or len(data) > VIDEO_MAX_BYTES:
        return None
    if data[4:8] == b"ftyp":
        return "video/mp4", ".mp4"
    return None


def _opt_int(value: Any) -> int | None:
    try:
        number = int(float(value))
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


def resolve_video_path(settings: Settings, row: dict[str, Any]) -> Path | None:
    file_name = row.get("file_name")
    if not file_name or "/" in file_name or "\\" in file_name or ".." in file_name:
        return None
    base = settings.videos_dir.resolve()
    path = (base / file_name).resolve()
    if path.parent != base or not path.is_file():
        return None
    return path


def video_to_public(row: dict[str, Any]) -> dict[str, Any]:
    status = row.get("status") or "queued"
    out: dict[str, Any] = {
        "id": row["id"],
        "prompt": row["prompt"],
        "status": status,
        "provider": row.get("provider") or VIDEO_PROVIDER,
        "model": row.get("model"),
        "seconds": row.get("seconds"),
        "progress": int(row.get("progress") or 0),
        "created_at": row.get("created_at"),
        "created_at_iso": iso(row.get("created_at")),
        "completed_at_iso": iso(row.get("completed_at")) if row.get("completed_at") else None,
        "latency_ms": row.get("latency_ms"),
    }
    if status == "ok":
        out.update({
            "url": f"/api/videos/{row['id']}/file",
            "mime": row.get("mime") or "video/mp4",
            "size_bytes": row.get("size_bytes"),
            "width": row.get("width"),
            "height": row.get("height"),
            "duration_seconds": row.get("duration_seconds") or row.get("seconds"),
        })
    elif status == "failed":
        out["error"] = {
            "code": row.get("error_code") or "generation_failed",
            "message": row.get("error_message") or "Não foi possível gerar o vídeo. Tente novamente.",
        }
    return out


class VideoService:
    def __init__(self, settings: Settings, db: Database, limiter: SlidingWindowLimiter, inflight: InFlightGuard):
        self.settings = settings
        self.db = db
        self.limiter = limiter
        self.inflight = inflight
        self._tasks: set[asyncio.Task[Any]] = set()
        self._last_success_at: float | None = None
        self._last_error: dict[str, Any] | None = None
        self._last_error_at: float = 0.0

    # ------------------------------------------------------------ estado / limites
    def usage(self, client_id: str | None, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        day_start = utc_day_start(now)
        per_user = self.settings.daily_video_requests_per_user
        global_limit = self.settings.daily_video_requests_global
        user_today = self.db.count_requests(client_id, "video", day_start) if client_id else 0
        global_today = self.db.count_requests_global("video", day_start)
        return {
            "daily_per_user": per_user,
            "daily_global": global_limit,
            "user_today": user_today,
            "global_today": global_today,
            "remaining_user": max(0, per_user - user_today),
            "remaining_global": max(0, global_limit - global_today),
            "resets_at_utc": iso(day_start + 86400),
        }

    def status(self) -> dict[str, Any]:
        configured = self.settings.video_configured
        if not configured:
            state = "not_configured"
        elif self._last_error and self._last_error_at > (self._last_success_at or 0.0):
            state = "degraded"
        else:
            state = "ok"
        return {
            "configured": configured,
            "ready": configured,
            "state": state,
            "model": self.settings.clod_video_model if configured else None,
            "seconds": self.settings.clod_video_seconds,
        }

    def _record_success(self) -> None:
        self._last_success_at = time.time()
        self._last_error = None

    def _record_error(self, code: str, message: str) -> None:
        self._last_error = {"code": code, "message": message}
        self._last_error_at = time.time()

    # ------------------------------------------------------------ ciclo de vida
    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def mark_interrupted(self) -> None:
        """Chamado na inicialização: vídeos presos de um processo anterior viram ``failed``."""
        self.db.fail_unfinished_videos(INTERRUPTED_MESSAGE)

    # ------------------------------------------------------------ criação / consulta
    def create(self, *, prompt: str, client_id: str) -> dict[str, Any]:
        text = normalize_text(prompt)
        if len(text) < 3:
            raise AppError(422, "prompt_too_short", "Descreva o vídeo com pelo menos 3 caracteres.")
        if len(text) > self.settings.max_video_prompt_chars:
            raise AppError(
                422, "prompt_too_long",
                f"A descrição do vídeo excede o limite de {self.settings.max_video_prompt_chars} caracteres.",
            )
        if not self.settings.video_configured:
            raise AppError(
                503, "video_not_configured",
                "A geração de vídeos ainda não está configurada neste servidor. "
                "O proprietário precisa definir CLOD_API_KEY.",
            )
        if not self.inflight.try_acquire(client_id, self.settings.max_inflight_per_client):
            raise AppError(
                429, "too_many_inflight", "Você já tem uma solicitação em andamento. Aguarde a anterior terminar."
            )
        reservation_id: int | None = None
        try:
            allowed, retry_after = self.limiter.allow(
                f"video:{client_id}", self.settings.video_rate_limit_per_minute, 60.0
            )
            if not allowed:
                secs = max(1, math.ceil(retry_after))
                raise AppError(
                    429, "rate_limited",
                    f"Muitas gerações de vídeo em pouco tempo. Aguarde {secs} segundo(s) e tente novamente.",
                    retry_after=retry_after,
                )
            day_start = utc_day_start()
            ok, reason, reservation_id = self.db.reserve_request(
                client_id, "video", since=day_start,
                per_user_limit=self.settings.daily_video_requests_per_user,
                global_limit=self.settings.daily_video_requests_global,
            )
            if not ok:
                if reason == "user":
                    raise AppError(
                        429, "daily_video_limit_user",
                        f"Você atingiu o limite diário de {self.settings.daily_video_requests_per_user} vídeos grátis. "
                        "O limite é renovado à meia-noite (UTC).",
                    )
                raise AppError(
                    429, "daily_video_limit_global",
                    f"O limite diário de {self.settings.daily_video_requests_global} vídeos grátis do servidor foi atingido. "
                    "O limite é renovado à meia-noite (UTC).",
                )
            row = self.db.add_video(
                client_id=client_id, prompt=text, provider=VIDEO_PROVIDER,
                model=self.settings.clod_video_model, seconds=self.settings.clod_video_seconds,
            )
            task = asyncio.create_task(self._process(row["id"], text, client_id, reservation_id))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return row
        except BaseException:
            if reservation_id is not None:
                self.db.remove_request(reservation_id, client_id)
            self.inflight.release(client_id)
            raise

    def get(self, video_id: str, client_id: str) -> dict[str, Any]:
        row = self.db.get_video(video_id)
        if row is None or row.get("client_id") != client_id:
            raise AppError(404, "video_not_found", "Vídeo não encontrado.")
        return row

    def list(self, client_id: str, limit: int = 24) -> list[dict[str, Any]]:
        return self.db.list_videos(client_id, limit=limit)

    def delete(self, video_id: str, client_id: str) -> None:
        row = self.get(video_id, client_id)
        if row.get("status") in ("queued", "processing"):
            raise AppError(409, "video_processing", "Aguarde a geração terminar antes de excluir este vídeo.")
        path = resolve_video_path(self.settings, row)
        self.db.delete_video(video_id, client_id)
        if path is not None:
            try:
                path.unlink()
            except OSError:  # pragma: no cover
                pass

    # ------------------------------------------------------------ execução em segundo plano
    def _save_file(self, video_id: str, ext: str, data: bytes) -> None:
        self.settings.videos_dir.mkdir(parents=True, exist_ok=True)
        target = self.settings.videos_dir / f"{video_id}{ext}"
        tmp = self.settings.videos_dir / f".{video_id}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, target)

    def _fail(self, video_id: str, client_id: str, reservation_id: int | None,
              code: str, message: str, *, detail: str | None = None,
              started: float | None = None) -> None:
        latency = int((time.perf_counter() - started) * 1000) if started is not None else None
        self.db.update_video(
            video_id, status="failed", error_code=code, error_message=message,
            completed_at=time.time(), latency_ms=latency,
        )
        # A reserva é liberada: sem saldo na conta CLōD, uma tentativa além da cota grátis
        # é recusada pelo próprio serviço (nunca cobrada). Assim o usuário não perde a vaga
        # diária por uma falha temporária.
        if reservation_id is not None:
            self.db.remove_request(reservation_id, client_id)
        self.db.log_event(
            provider=VIDEO_PROVIDER, task="video", model=self.settings.clod_video_model,
            level="error", code=code, message=sanitize_text(detail or message, 240),
        )
        self.db.record_usage(
            client_id=client_id, provider=VIDEO_PROVIDER, model=self.settings.clod_video_model,
            task="video", status="error", error_code=code, latency_ms=latency,
        )
        self._record_error(code, message)

    async def _process(self, video_id: str, prompt: str, client_id: str,
                       reservation_id: int | None) -> None:
        started = time.perf_counter()
        try:
            self.db.update_video(video_id, status="processing", progress=2)
            try:
                job = await clod_video.submit_video(
                    self.settings, prompt=prompt, idempotency_key=video_id
                )
                job_id = str(job.get("id"))
                self.db.update_video(video_id, job_id=job_id, progress=5)
                deadline = time.monotonic() + self.settings.video_timeout_seconds
                transient_errors = 0
                while True:
                    status = str(job.get("status") or "").lower()
                    if status == "completed":
                        data = await clod_video.download_video(self.settings, job_id)
                        sniffed = sniff_video_mime(data)
                        if sniffed is None:
                            raise ClodVideoError(
                                "invalid_video",
                                "O serviço de vídeo retornou um arquivo que não é um vídeo válido. Tente novamente.",
                                detail="arquivo MP4 inválido retornado pelo serviço de vídeo",
                            )
                        mime, ext = sniffed
                        self._save_file(video_id, ext, data)
                        latency = int((time.perf_counter() - started) * 1000)
                        clip_seconds = _opt_int(job.get("seconds")) or self.settings.clod_video_seconds
                        self.db.update_video(
                            video_id, status="ok", progress=100, mime=mime, file_name=f"{video_id}{ext}",
                            size_bytes=len(data),
                            width=_opt_int(job.get("output_width") or job.get("width")),
                            height=_opt_int(job.get("output_height") or job.get("height")),
                            duration_seconds=float(clip_seconds), latency_ms=latency,
                            completed_at=time.time(), error_code=None, error_message=None,
                        )
                        self.db.record_usage(
                            client_id=client_id, provider=VIDEO_PROVIDER,
                            model=self.settings.clod_video_model, task="video", status="ok",
                            latency_ms=latency,
                        )
                        self._record_success()
                        return
                    if status in ("failed", "cancelled", "canceled", "expired"):
                        err = job.get("error") if isinstance(job.get("error"), dict) else {}
                        detail = sanitize_text(
                            f"{err.get('code') or status}: {err.get('message') or ''}", 240
                        )
                        raise ClodVideoError(
                            "generation_failed",
                            "O serviço de vídeo não conseguiu concluir a geração. Tente novamente.",
                            detail=detail,
                        )
                    progress = _opt_int(job.get("progress"))
                    if progress is not None:
                        self.db.update_video(video_id, progress=max(0, min(99, progress)))
                    if time.monotonic() >= deadline:
                        raise ClodVideoError(
                            "timeout",
                            "A geração do vídeo demorou mais que o esperado e foi interrompida. Tente novamente.",
                            detail="tempo limite aguardando o vídeo ficar pronto",
                        )
                    await asyncio.sleep(self.settings.video_poll_interval_seconds)
                    try:
                        job = await clod_video.fetch_video(self.settings, job_id)
                        transient_errors = 0
                    except ClodVideoError as exc:
                        if exc.code in ("unavailable", "rate_limited") and transient_errors < 4:
                            transient_errors += 1
                            if time.monotonic() >= deadline:
                                raise
                            await asyncio.sleep(
                                min(10.0, self.settings.video_poll_interval_seconds * (transient_errors + 1))
                            )
                            continue
                        raise
            except ClodVideoError as exc:
                self._fail(video_id, client_id, reservation_id, exc.code, exc.message,
                           detail=exc.detail, started=started)
        except asyncio.CancelledError:
            try:
                self.db.update_video(
                    video_id, status="failed", error_code="cancelled", error_message=INTERRUPTED_MESSAGE,
                    completed_at=time.time(),
                )
                if reservation_id is not None:
                    self.db.remove_request(reservation_id, client_id)
            finally:
                raise
        except Exception as exc:  # noqa: BLE001 - falha inesperada vira vídeo com erro claro
            detail = sanitize_text(f"{type(exc).__name__}: {exc}", 240)
            self._fail(
                video_id, client_id, reservation_id, "unexpected",
                "Erro inesperado ao gerar o vídeo. Tente novamente.", detail=detail, started=started,
            )
        finally:
            self.inflight.release(client_id)
