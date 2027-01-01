"""Geração de vídeos curtos (CLōD · LTX 2.5) com cota diária gratuita.

O trabalho roda em segundo plano (``asyncio.Task``): o endpoint de criação devolve
imediatamente o vídeo com estado ``queued`` e o frontend acompanha o andamento por
``GET /api/videos/{id}`` até ``ok`` ou ``failed``. Há duas cotas gratuitas de 3
vídeos/dia, renovadas à meia-noite UTC e reservadas de forma atômica antes do envio:

* chave do servidor (``CLOD_API_KEY``): 3 vídeos/dia compartilhados entre os usuários
  (por usuário e global), registrados como ``video``;
* chave do próprio usuário (``api_key`` vinda do cabeçalho ``X-Clod-Key``): 3 vídeos/dia
  na conta CLōD dele, sem consumir a cota compartilhada do servidor, registrados como
  ``video_own``. A chave é usada só em memória nesta tarefa; nunca é persistida. O limite
  local é contado por uma impressão digital HMAC da chave (``scope`` em ``api_requests``),
  então conectar outra chave não herda o contador da anterior; quem limita a cota real do
  usuário CLōD (3/dia por usuário CLōD, mesmo com chaves diferentes) é o próprio CLōD.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import math
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from ..config import (
    Settings,
    VIDEO_STORY_FRAME_MAX_BYTES,
    VIDEO_STORY_FRAME_MAX_CHARS,
    utc_day_start,
)
from ..db import Database
from ..security import AppError, InFlightGuard, SlidingWindowLimiter, normalize_text, sanitize_text
from . import clod_video
from .chat import iso
from .clod_video import ClodVideoError

VIDEO_PROVIDER = clod_video.PROVIDER_NAME
VIDEO_DISPLAY = clod_video.PROVIDER_DISPLAY
VIDEO_MAX_BYTES = 200 * 1024 * 1024
INTERRUPTED_MESSAGE = "A geração do vídeo foi interrompida porque o servidor foi reiniciado. Tente novamente."
STORY_TITLE_MAX = 80
STORY_FRAME_MAX_BYTES = VIDEO_STORY_FRAME_MAX_BYTES
STORY_PREVIOUS_SCENE_MAX = 300
STORY_PROMPT_MAX = 2000
_STORY_ID_RE = re.compile(r"^[a-f0-9]{16,32}$")
_DATA_IMAGE_RE = re.compile(r"^data:image/(jpeg|png|webp);base64$")
_FRAME_ATTEMPTS: tuple[tuple[str | None, str, int], ...] = (
    # (posição a partir do fim, escala máxima, qualidade JPEG)
    ("-1.5", "min(1280,iw)", 5),
    ("-1.5", "min(1280,iw)", 10),
    ("-1.5", "min(960,iw)", 8),
    (None, "min(1280,iw)", 10),
)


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


def frame_path_for(settings: Settings, video_id: str) -> Path:
    """Caminho de destino do último quadro (JPEG) de um vídeo."""
    return settings.video_frames_dir / f"{video_id}.jpg"


def resolve_frame_path(settings: Settings, video_id: str) -> Path | None:
    """Caminho do último quadro já salvo de um vídeo (apenas ids válidos)."""
    if not re.fullmatch(r"[a-f0-9]{32}", str(video_id or "")):
        return None
    base = settings.video_frames_dir.resolve()
    path = (base / f"{video_id}.jpg").resolve()
    if path.parent != base or not path.is_file():
        return None
    return path


def _ffmpeg_binary() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - pacote ausente ou binário indisponível
        return None


def extract_last_frame(source: Path, target: Path, *, timeout: float = 25.0) -> bool:
    """Extrai o último quadro do MP4 como JPEG para continuar a história na próxima cena.

    Usa o ffmpeg estático de ``imageio-ffmpeg``, com largura máxima de 1280 px e qualidade
    reduzida se o arquivo passar do limite aceito pelo backend. Qualquer falha retorna
    ``False`` sem interromper a geração do vídeo (a continuação segue só pelo texto).
    """
    exe = _ffmpeg_binary()
    if not exe or not source.is_file():
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    tmp = target.with_name(f".{target.name}.tmp.jpg")
    try:
        for seek, scale, quality in _FRAME_ATTEMPTS:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                continue
            cmd = [exe, "-hide_banner", "-loglevel", "error", "-y"]
            if seek is not None:
                cmd += ["-sseof", seek]
            cmd += [
                "-i", str(source),
                "-vf", f"scale='{scale}':-2",
                "-frames:v", "400", "-update", "1",
                "-q:v", str(quality), "-f", "image2", "-c:v", "mjpeg",
                str(tmp),
            ]
            try:
                subprocess.run(
                    cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=timeout, check=False,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            try:
                if not (64 <= tmp.stat().st_size <= STORY_FRAME_MAX_BYTES):
                    continue
                with tmp.open("rb") as handle:
                    if handle.read(3) != b"\xff\xd8\xff":
                        continue
                os.replace(tmp, target)
                return True
            except OSError:
                continue
        return False
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def sanitize_start_frame(value: Any) -> str | None:
    """Valida o quadro inicial (data URI JPEG/PNG/WebP) usado para continuar uma história.

    Qualquer valor inválido é descartado: a continuação continua funcionando pelo texto
    da cena anterior, sem expor erro técnico nem repassar dados malformados ao CLōD.
    """
    if not isinstance(value, str) or not value or len(value) > VIDEO_STORY_FRAME_MAX_CHARS:
        return None
    header, sep, raw = value.partition(",")
    if not sep:
        return None
    match = _DATA_IMAGE_RE.fullmatch(header.strip().lower())
    if not match or not raw:
        return None
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return None
    if len(data) < 64 or len(data) > STORY_FRAME_MAX_BYTES:
        return None
    kind = match.group(1)
    if kind == "jpeg" and not data.startswith(b"\xff\xd8\xff"):
        return None
    if kind == "png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    if kind == "webp" and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return None
    return f"data:image/{kind};base64,{base64.b64encode(data).decode('ascii')}"


def build_story_prompt(text: str, *, previous_scene: str | None, has_frame: bool) -> str:
    """Monta a instrução enviada ao modelo para a próxima cena de uma história."""
    if has_frame:
        prefix = (
            "Continue the same story seamlessly from the provided starting frame, keeping the same "
            "characters, location and visual style."
        )
    else:
        prefix = (
            "Continue the same story seamlessly from the previous scene, keeping the same "
            "characters, location and visual style."
        )
    prompt = f"{prefix} What happens next: {text}"
    if previous_scene:
        prompt += f" Previous scene: {previous_scene}"
    return prompt[:STORY_PROMPT_MAX]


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
        "story_id": row.get("story_id"),
        "story_title": row.get("story_title"),
        "scene_number": row.get("scene_number"),
        "continued": bool(row.get("continued")),
    }
    if status == "ok":
        out.update({
            "url": f"/api/videos/{row['id']}/file",
            "frame_url": f"/api/videos/{row['id']}/frame",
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
        # Início do dia UTC em que o CLōD recusou a cota grátis da conta do servidor (None = não).
        # O SQLite do Render Free é apagado a cada deploy/reinício; esta marca em memória evita
        # mostrar "3 de 3 restante(s)" depois que o CLōD já disse que a cota do dia acabou.
        self._server_free_exhausted_day: float | None = None

    # ------------------------------------------------------------ estado / limites
    def _server_free_exhausted(self, now: float | None = None) -> bool:
        return self._server_free_exhausted_day is not None and self._server_free_exhausted_day == utc_day_start(now)

    def usage(self, client_id: str | None, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        day_start = utc_day_start(now)
        per_user = self.settings.daily_video_requests_per_user
        global_limit = self.settings.daily_video_requests_global
        user_today = self.db.count_requests(client_id, "video", day_start) if client_id else 0
        own_today = self.db.count_requests(client_id, "video_own", day_start) if client_id else 0
        global_today = self.db.count_requests_global("video", day_start)
        server_exhausted = self._server_free_exhausted(now)
        return {
            "daily_per_user": per_user,
            "daily_global": global_limit,
            "user_today": user_today,
            "own_today": own_today,
            "global_today": global_today,
            "remaining_user": 0 if server_exhausted else max(0, per_user - user_today),
            "own_remaining": max(0, per_user - own_today),
            "remaining_global": 0 if server_exhausted else max(0, global_limit - global_today),
            "server_exhausted_today": server_exhausted,
            "resets_at_utc": iso(day_start + 86400),
        }

    def status(self) -> dict[str, Any]:
        configured = self.settings.video_configured
        own_key_supported = self.settings.video_own_key_supported
        if not configured:
            state = "not_configured"
        elif self._last_error and self._last_error_at > (self._last_success_at or 0.0):
            state = "degraded"
        else:
            state = "ok"
        return {
            "configured": configured,
            "ready": configured,
            "own_key_supported": own_key_supported,
            "state": state,
            "model": self.settings.clod_video_model if own_key_supported else None,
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
    def _story_context(self, text: str, story: dict[str, Any] | None, client_id: str) -> dict[str, Any] | None:
        """Normaliza o contexto da história e monta o prompt efetivo enviado ao modelo."""
        if not story:
            return None
        story_id = str(story.get("id") or "").strip().lower()
        if not _STORY_ID_RE.fullmatch(story_id):
            raise AppError(422, "invalid_story", "O identificador da história é inválido.")
        title = " ".join(str(story.get("title") or "").split())[:STORY_TITLE_MAX]
        if not title:
            raise AppError(422, "invalid_story", "Informe um título para a história.")
        raw_number = story.get("scene_number")
        if raw_number is None:
            scene_number = self.db.next_scene_number(client_id, story_id)
        else:
            try:
                scene_number = int(raw_number)
            except (TypeError, ValueError):
                scene_number = 0
        if scene_number < 1 or scene_number > 999:
            raise AppError(422, "invalid_story", "O número da cena da história é inválido.")
        continuation = scene_number > 1
        start_frame = sanitize_start_frame(story.get("start_frame")) if continuation else None
        previous_scene = ""
        if continuation:
            previous_scene = " ".join(str(story.get("previous_scene") or "").split())[:STORY_PREVIOUS_SCENE_MAX]
        effective_prompt = (
            build_story_prompt(text, previous_scene=previous_scene, has_frame=bool(start_frame))
            if continuation else text
        )
        return {
            "story_id": story_id, "story_title": title, "scene_number": scene_number,
            "continued": continuation, "start_frame": start_frame, "effective_prompt": effective_prompt,
        }

    def create(self, *, prompt: str, client_id: str, story: dict[str, Any] | None = None,
               api_key: str | None = None) -> dict[str, Any]:
        text = normalize_text(prompt)
        if len(text) < 3:
            raise AppError(422, "prompt_too_short", "Descreva o vídeo com pelo menos 3 caracteres.")
        if len(text) > self.settings.max_video_prompt_chars:
            raise AppError(
                422, "prompt_too_long",
                f"A descrição do vídeo excede o limite de {self.settings.max_video_prompt_chars} caracteres.",
            )
        own_key = api_key is not None
        quota_scope = ""
        if own_key:
            normalized_key = clod_video.normalize_api_key(api_key)
            if normalized_key is None:
                raise AppError(
                    400, "invalid_clod_key",
                    "A chave da conta CLōD enviada é inválida. Copie a chave completa em "
                    "app.clod.io/user/api-keys e conecte novamente na seção Vídeos.",
                )
            api_key = normalized_key
            if not self.settings.video_own_key_supported:
                raise AppError(
                    503, "video_not_configured",
                    "A geração de vídeos com a sua conta CLōD não está disponível neste servidor agora.",
                )
            # A cota local é por chave (impressão digital, nunca a chave): trocar de chave
            # começa um contador novo; o CLōD continua sendo quem limita a conta de verdade.
            quota_scope = clod_video.api_key_fingerprint(api_key, self.settings.secret_key)
        elif not self.settings.video_configured:
            raise AppError(
                503, "video_not_configured",
                "A geração de vídeos ainda não está configurada neste servidor. "
                "O proprietário precisa definir CLOD_API_KEY — ou você pode conectar sua conta CLōD na seção Vídeos.",
            )
        elif self._server_free_exhausted():
            # O CLōD já recusou a cota grátis do dia da conta do servidor; não adianta reservar
            # nem chamar o CLōD de novo. A chave própria do usuário continua funcionando.
            raise AppError(429, "free_exhausted", clod_video.FREE_EXHAUSTED_MESSAGE)
        story_ctx = self._story_context(text, story, client_id)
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
            # A chave própria tem a própria cota diária por usuário e não passa pela cota
            # global do servidor (nem a consome); por isso usa o tipo "video_own".
            reservation_kind = "video_own" if own_key else "video"
            ok, reason, reservation_id = self.db.reserve_request(
                client_id, reservation_kind, since=day_start,
                per_user_limit=self.settings.daily_video_requests_per_user,
                global_limit=None if own_key else self.settings.daily_video_requests_global,
                scope=quota_scope,
            )
            if not ok:
                if reason == "user":
                    if own_key:
                        raise AppError(
                            429, "daily_video_limit_user",
                            f"Esta chave já gerou os {self.settings.daily_video_requests_per_user} vídeos grátis "
                            "de hoje pelo JARVIS. O limite gratuito do CLōD é por usuário CLōD (3 vídeos por dia "
                            "por login): gerar outra chave na mesma conta não renova a cota. Use outra conta CLōD "
                            "(outro e-mail/login) ou aguarde a meia-noite (UTC).",
                        )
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
                story_id=story_ctx["story_id"] if story_ctx else None,
                story_title=story_ctx["story_title"] if story_ctx else None,
                scene_number=story_ctx["scene_number"] if story_ctx else None,
                continued=bool(story_ctx and story_ctx["continued"]),
                request_id=reservation_id,
            )
            effective_prompt = story_ctx["effective_prompt"] if story_ctx else text
            image = story_ctx["start_frame"] if story_ctx else None
            task = asyncio.create_task(
                self._process(row["id"], effective_prompt, client_id, reservation_id, image=image,
                              api_key=api_key)
            )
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
        frame_path = resolve_frame_path(self.settings, video_id)
        self.db.delete_video(video_id, client_id)
        for file_path in (path, frame_path):
            if file_path is not None:
                try:
                    file_path.unlink()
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
              started: float | None = None, own_key: bool = False) -> None:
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
        # Falhas com a chave do próprio usuário (chave recusada, cota pessoal esgotada, etc.)
        # não indicam problema no serviço/chave do servidor: não marcam o serviço como degradado.
        if not own_key:
            if code == "free_exhausted":
                self._server_free_exhausted_day = utc_day_start()
            self._record_error(code, message)

    async def _process(self, video_id: str, prompt: str, client_id: str,
                       reservation_id: int | None, *, image: str | None = None,
                       api_key: str | None = None) -> None:
        started = time.perf_counter()
        own_key = api_key is not None
        try:
            self.db.update_video(video_id, status="processing", progress=2)
            try:
                job = await clod_video.submit_video(
                    self.settings, prompt=prompt, idempotency_key=video_id, image=image,
                    api_key=api_key,
                )
                job_id = str(job.get("id"))
                self.db.update_video(video_id, job_id=job_id, progress=5)
                deadline = time.monotonic() + self.settings.video_timeout_seconds
                transient_errors = 0
                while True:
                    status = str(job.get("status") or "").lower()
                    if status == "completed":
                        data = await clod_video.download_video(self.settings, job_id, api_key=api_key)
                        sniffed = sniff_video_mime(data)
                        if sniffed is None:
                            raise ClodVideoError(
                                "invalid_video",
                                "O serviço de vídeo retornou um arquivo que não é um vídeo válido. Tente novamente.",
                                detail="arquivo MP4 inválido retornado pelo serviço de vídeo",
                            )
                        mime, ext = sniffed
                        self._save_file(video_id, ext, data)
                        # Último quadro para continuar a história na próxima cena (opcional).
                        try:
                            frame_ok = await asyncio.to_thread(
                                extract_last_frame,
                                self.settings.videos_dir / f"{video_id}{ext}",
                                frame_path_for(self.settings, video_id),
                            )
                        except Exception:  # noqa: BLE001 - o quadro nunca invalida o vídeo
                            frame_ok = False
                        if not frame_ok:
                            self.db.log_event(
                                provider=VIDEO_PROVIDER, task="video", model=self.settings.clod_video_model,
                                level="warn", code="story_frame_failed",
                                message="não foi possível extrair o último quadro do vídeo",
                            )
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
                        if not own_key:
                            self._server_free_exhausted_day = None
                        self._record_success()
                        return
                    if status in ("failed", "cancelled", "canceled", "expired"):
                        err = job.get("error") if isinstance(job.get("error"), dict) else {}
                        detail = sanitize_text(
                            clod_video.redact_secret(
                                f"{err.get('code') or status}: {err.get('message') or ''}", api_key
                            ),
                            240,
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
                        job = await clod_video.fetch_video(self.settings, job_id, api_key=api_key)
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
                           detail=exc.detail, started=started, own_key=own_key)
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
            detail = sanitize_text(clod_video.redact_secret(f"{type(exc).__name__}: {exc}", api_key), 240)
            self._fail(
                video_id, client_id, reservation_id, "unexpected",
                "Erro inesperado ao gerar o vídeo. Tente novamente.", detail=detail, started=started,
                own_key=own_key,
            )
        finally:
            self.inflight.release(client_id)
