"""Upload de imagens para análise no chat (validação real por magic bytes e armazenamento local)."""
from __future__ import annotations

import base64
import binascii
import re
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import Settings
from ..db import Database
from ..providers.base import sniff_image_mime
from ..security import AppError

ALLOWED_LABEL = "PNG, JPG ou WEBP"
_DATA_URL_RE = re.compile(r"^data:(image/[a-z0-9.+-]+);base64,(.*)$", re.IGNORECASE | re.DOTALL)
_MAX_AGE_SECONDS = 3 * 24 * 3600


def upload_to_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "file_name": row.get("original_name") or "imagem",
        "mime": row["mime"],
        "size_bytes": row.get("size_bytes"),
        "url": f"/api/uploads/{row['id']}/file",
    }


def upload_message_image(image_id: str | None) -> dict[str, str] | None:
    """Referência pública da imagem anexada a uma mensagem do chat."""
    if not image_id:
        return None
    return {"id": image_id, "url": f"/api/uploads/{image_id}/file"}


def resolve_upload_path(settings: Settings, row: dict[str, Any]) -> Path | None:
    stored = (row.get("stored_name") or "").strip()
    if not stored or "/" in stored or "\\" in stored or ".." in stored:
        return None
    path = settings.uploads_dir / stored
    try:
        if path.resolve().parent != settings.uploads_dir.resolve():
            return None
    except OSError:
        return None
    return path


def decode_upload(image_base64: str) -> bytes:
    raw = (image_base64 or "").strip()
    if raw.lower().startswith("data:"):
        match = _DATA_URL_RE.match(raw)
        if not match:
            raise AppError(422, "invalid_image", f"Não foi possível ler a imagem. Envie um arquivo {ALLOWED_LABEL}.")
        raw = match.group(2)
    raw = "".join(raw.split())
    if not raw:
        raise AppError(422, "invalid_image", f"Não foi possível ler a imagem. Envie um arquivo {ALLOWED_LABEL}.")
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        try:
            # tolera base64 sem o preenchimento final
            return base64.b64decode(raw + "=" * (-len(raw) % 4))
        except Exception as exc:  # noqa: BLE001
            raise AppError(
                422, "invalid_image", f"Não foi possível ler a imagem. Envie um arquivo {ALLOWED_LABEL}."
            ) from exc


def _prune_old_uploads(db: Database, settings: Settings) -> None:
    """Remove uploads com mais de 3 dias e os mais antigos acima do orçamento de disco."""
    removed: list[dict[str, Any]] = []
    try:
        removed.extend(db.prune_uploads(time.time() - _MAX_AGE_SECONDS))
    except Exception:  # noqa: BLE001 - limpeza é best-effort
        pass
    try:
        removed.extend(db.prune_uploads_budget(settings.max_upload_storage_bytes))
    except Exception:  # noqa: BLE001
        pass
    for row in removed:
        path = resolve_upload_path(settings, row)
        if path is not None:
            try:
                path.unlink()
            except OSError:
                pass


def save_upload(
    *, db: Database, settings: Settings, client_id: str, image_base64: str, file_name: str | None
) -> dict[str, Any]:
    data = decode_upload(image_base64)
    if len(data) > settings.max_upload_bytes:
        limit_mb = f"{settings.max_upload_bytes / (1024 * 1024):g}"
        raise AppError(413, "image_too_large", f"A imagem excede o limite de {limit_mb} MB. Envie uma imagem menor.")
    sniffed = sniff_image_mime(data)
    if sniffed is None:
        raise AppError(422, "unsupported_image", f"Formato de imagem não suportado. Envie um arquivo {ALLOWED_LABEL}.")
    mime, ext = sniffed
    upload_id = uuid.uuid4().hex
    stored_name = f"{upload_id}{ext}"
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    (settings.uploads_dir / stored_name).write_bytes(data)
    original_name = (file_name or "").strip() or f"imagem{ext}"
    row = db.add_upload(
        client_id=client_id, original_name=original_name, stored_name=stored_name,
        mime=mime, size_bytes=len(data), upload_id=upload_id,
    )
    _prune_old_uploads(db, settings)
    return upload_to_public(row)
