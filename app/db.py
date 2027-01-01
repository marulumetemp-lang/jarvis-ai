"""Persistência local em SQLite (conversas, mensagens, imagens, uso, eventos, suporte)."""
from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conv_client ON conversations(client_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    created_at REAL NOT NULL,
    prompt_tokens INTEGER,
    output_tokens INTEGER,
    total_tokens INTEGER,
    thoughts_tokens INTEGER,
    latency_ms INTEGER,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    image_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    original_name TEXT,
    stored_name TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_upload_client ON uploads(client_id, created_at DESC);

CREATE TABLE IF NOT EXISTS images (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    prompt TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    file_name TEXT,
    mime TEXT,
    size_bytes INTEGER,
    status TEXT NOT NULL,
    error_code TEXT,
    created_at REAL NOT NULL,
    latency_ms INTEGER
);
CREATE INDEX IF NOT EXISTS idx_img_client ON images(client_id, created_at DESC);

CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    prompt TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    job_id TEXT,
    seconds INTEGER,
    file_name TEXT,
    mime TEXT,
    size_bytes INTEGER,
    width INTEGER,
    height INTEGER,
    duration_seconds REAL,
    progress INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT,
    story_id TEXT,
    story_title TEXT,
    scene_number INTEGER,
    continued INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    completed_at REAL,
    latency_ms INTEGER,
    request_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_video_client ON videos(client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_video_status ON videos(status);

CREATE TABLE IF NOT EXISTS api_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at REAL NOT NULL,
    scope TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_req_client_kind ON api_requests(client_id, kind, created_at);
CREATE INDEX IF NOT EXISTS idx_req_kind_time ON api_requests(kind, created_at);

CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT,
    provider TEXT NOT NULL,
    model TEXT,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    prompt_tokens INTEGER,
    output_tokens INTEGER,
    total_tokens INTEGER,
    latency_ms INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_created ON usage_events(created_at);

CREATE TABLE IF NOT EXISTS service_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT,
    task TEXT,
    model TEXT,
    level TEXT NOT NULL,
    code TEXT,
    message TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_service_created ON service_events(created_at);

CREATE TABLE IF NOT EXISTS support_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT,
    subject TEXT NOT NULL,
    message TEXT NOT NULL,
    email TEXT,
    status TEXT NOT NULL,
    email_sent INTEGER NOT NULL DEFAULT 0,
    email_error TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    google_sub TEXT NOT NULL UNIQUE,
    email TEXT,
    name TEXT,
    picture TEXT,
    client_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    last_login_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
"""


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def init(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            # Migração suave para bancos criados antes do suporte a imagens no chat.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "image_id" not in columns:
                conn.execute("ALTER TABLE messages ADD COLUMN image_id TEXT")
            # Migração suave para bancos criados antes das histórias em cenas nos vídeos.
            video_columns = {row["name"] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
            for name, ddl in (
                ("story_id", "TEXT"),
                ("story_title", "TEXT"),
                ("scene_number", "INTEGER"),
                ("continued", "INTEGER NOT NULL DEFAULT 0"),
                ("request_id", "INTEGER"),
            ):
                if name not in video_columns:
                    conn.execute(f"ALTER TABLE videos ADD COLUMN {name} {ddl}")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_video_story ON videos(client_id, story_id, scene_number)"
            )
            # Migração suave para bancos anteriores ao identificador de cota por chave CLōD.
            request_columns = {row["name"] for row in conn.execute("PRAGMA table_info(api_requests)").fetchall()}
            if "scope" not in request_columns:
                conn.execute("ALTER TABLE api_requests ADD COLUMN scope TEXT NOT NULL DEFAULT ''")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_req_client_kind_scope "
                "ON api_requests(client_id, kind, scope, created_at)"
            )
            conn.commit()

    # ------------------------------------------------------------------ conversas
    def create_conversation(self, client_id: str, title: str) -> dict[str, Any]:
        cid = uuid.uuid4().hex
        now = time.time()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO conversations (id, client_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (cid, client_id, title, now, now),
            )
        return {"id": cid, "client_id": client_id, "title": title, "created_at": now, "updated_at": now}

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        return _row_to_dict(row)

    def list_conversations(self, client_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                FROM conversations c WHERE c.client_id = ?
                ORDER BY c.updated_at DESC LIMIT ?
                """,
                (client_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def touch_conversation(self, conversation_id: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (time.time(), conversation_id))

    def rename_conversation(self, conversation_id: str, client_id: str, title: str) -> bool:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE conversations SET title = ? WHERE id = ? AND client_id = ?",
                (title, conversation_id, client_id),
            )
            return cur.rowcount > 0

    def delete_conversation(self, conversation_id: str, client_id: str) -> bool:
        with closing(self._connect()) as conn, conn:
            owned = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ? AND client_id = ?", (conversation_id, client_id)
            ).fetchone()
            if not owned:
                return False
            conn.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
            conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return True

    def prune_conversations(self, client_id: str, keep: int) -> None:
        """Remove as conversas mais antigas quando o cliente passa do limite."""
        with closing(self._connect()) as conn, conn:
            extra = conn.execute(
                "SELECT id FROM conversations WHERE client_id = ? ORDER BY updated_at DESC LIMIT -1 OFFSET ?",
                (client_id, keep),
            ).fetchall()
            for row in extra:
                conn.execute("DELETE FROM messages WHERE conversation_id = ?", (row["id"],))
                conn.execute("DELETE FROM conversations WHERE id = ?", (row["id"],))

    # ------------------------------------------------------------------ mensagens
    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        thoughts_tokens: int | None = None,
        latency_ms: int | None = None,
        fallback_used: bool = False,
        image_id: str | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, provider, model, created_at,
                    prompt_tokens, output_tokens, total_tokens, thoughts_tokens, latency_ms, fallback_used, image_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id, role, content, provider, model, now,
                    prompt_tokens, output_tokens, total_tokens, thoughts_tokens, latency_ms, int(fallback_used), image_id,
                ),
            )
            msg_id = cur.lastrowid
        return {
            "id": msg_id, "conversation_id": conversation_id, "role": role, "content": content,
            "provider": provider, "model": model, "created_at": now,
            "prompt_tokens": prompt_tokens, "output_tokens": output_tokens, "total_tokens": total_tokens,
            "thoughts_tokens": thoughts_tokens, "latency_ms": latency_ms, "fallback_used": bool(fallback_used),
            "image_id": image_id,
        }

    def get_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id ASC", (conversation_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ cotas / pedidos
    def add_request(self, client_id: str, kind: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO api_requests (client_id, kind, created_at) VALUES (?, ?, ?)",
                (client_id, kind, time.time()),
            )

    def count_requests(self, client_id: str, kind: str, since: float, *, scope: str | None = None) -> int:
        with closing(self._connect()) as conn:
            if scope is None:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM api_requests WHERE client_id = ? AND kind = ? AND created_at >= ?",
                    (client_id, kind, since),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM api_requests "
                    "WHERE client_id = ? AND kind = ? AND scope = ? AND created_at >= ?",
                    (client_id, kind, scope, since),
                ).fetchone()
        return int(row["n"])

    def count_requests_global(self, kind: str, since: float) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM api_requests WHERE kind = ? AND created_at >= ?", (kind, since)
            ).fetchone()
        return int(row["n"])

    def reserve_request(
        self, client_id: str, kind: str, *, since: float, per_user_limit: int,
        global_limit: int | None, scope: str = "",
    ) -> tuple[bool, str, int | None]:
        """Reserva uma vaga da cota diária de forma atômica (evita corrida entre pedidos simultâneos).

        Retorna ``(ok, motivo, id_da_reserva)``; o id permite desfazer exatamente esta reserva
        se a geração falhar, mesmo com outros pedidos do mesmo cliente em andamento.
        ``global_limit=None`` pula a cota global (usado pelos vídeos com a chave CLōD do
        próprio usuário, que não consomem a cota compartilhada do servidor). ``scope`` separa
        a cota por chave CLōD (impressão digital; nunca a chave em si): trocar de chave começa
        um contador novo, e a mesma chave permanece limitada em qualquer navegador.
        """
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                user_count = conn.execute(
                    "SELECT COUNT(*) AS n FROM api_requests "
                    "WHERE client_id = ? AND kind = ? AND scope = ? AND created_at >= ?",
                    (client_id, kind, scope, since),
                ).fetchone()["n"]
                if int(user_count) >= per_user_limit:
                    conn.rollback()
                    return False, "user", None
                if global_limit is not None:
                    global_count = conn.execute(
                        "SELECT COUNT(*) AS n FROM api_requests WHERE kind = ? AND created_at >= ?", (kind, since)
                    ).fetchone()["n"]
                    if int(global_count) >= global_limit:
                        conn.rollback()
                        return False, "global", None
                cur = conn.execute(
                    "INSERT INTO api_requests (client_id, kind, created_at, scope) VALUES (?, ?, ?, ?)",
                    (client_id, kind, time.time(), scope),
                )
                conn.commit()
                return True, "ok", int(cur.lastrowid)
            except Exception:
                conn.rollback()
                raise

    def remove_request(self, request_id: int, client_id: str) -> None:
        """Desfaz uma reserva específica (usado quando a geração falha antes de consumir a cota)."""
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "DELETE FROM api_requests WHERE id = ? AND client_id = ?", (request_id, client_id)
            )

    # ------------------------------------------------------------------ uso / eventos
    def record_usage(
        self,
        *,
        client_id: str,
        provider: str,
        model: str | None,
        task: str,
        status: str,
        error_code: str | None = None,
        prompt_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        latency_ms: int | None = None,
    ) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO usage_events (client_id, provider, model, task, status, error_code,
                    prompt_tokens, output_tokens, total_tokens, latency_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    client_id, provider, model, task, status, error_code,
                    prompt_tokens if total_tokens is not None else None,
                    output_tokens if total_tokens is not None else None,
                    total_tokens, latency_ms, time.time(),
                ),
            )

    def log_event(
        self, *, provider: str | None, task: str | None, model: str | None,
        level: str, code: str | None, message: str | None,
    ) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO service_events (provider, task, model, level, code, message, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (provider, task, model, level, code, (message or "")[:400], time.time()),
            )
            # mantém apenas os 500 eventos mais recentes
            conn.execute(
                "DELETE FROM service_events WHERE id NOT IN (SELECT id FROM service_events ORDER BY id DESC LIMIT 500)"
            )

    def recent_events(self, limit: int = 30) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM service_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def usage_summary(self, since: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Somas de tokens medidas (apenas quando o provedor informou o uso)."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT provider,
                       COUNT(*) AS attempts,
                       SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS ok_requests,
                       SUM(CASE WHEN status != 'ok' THEN 1 ELSE 0 END) AS failed_attempts,
                       SUM(CASE WHEN total_tokens IS NOT NULL THEN 1 ELSE 0 END) AS measured_attempts,
                       SUM(CASE WHEN status = 'ok' AND total_tokens IS NULL THEN 1 ELSE 0 END) AS ok_without_usage,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(output_tokens), 0) AS output_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM usage_events WHERE created_at >= ? AND task = 'chat'
                GROUP BY provider ORDER BY provider
                """,
                (since,),
            ).fetchall()
            image_rows = conn.execute(
                """
                SELECT provider,
                       COUNT(*) AS attempts,
                       SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS ok_requests,
                       SUM(CASE WHEN status != 'ok' THEN 1 ELSE 0 END) AS failed_attempts,
                       SUM(CASE WHEN total_tokens IS NOT NULL THEN 1 ELSE 0 END) AS measured_attempts,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM usage_events WHERE created_at >= ? AND task = 'image'
                GROUP BY provider ORDER BY provider
                """,
                (since,),
            ).fetchall()
        return [dict(r) for r in rows], [dict(r) for r in image_rows]

    # ------------------------------------------------------------------ imagens
    def add_image(
        self, *, client_id: str, prompt: str, provider: str, model: str | None,
        file_name: str | None, mime: str | None, size_bytes: int | None,
        status: str = "ok", error_code: str | None = None, latency_ms: int | None = None,
        image_id: str | None = None,
    ) -> dict[str, Any]:
        image_id = image_id or uuid.uuid4().hex
        now = time.time()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO images (id, client_id, prompt, provider, model, file_name, mime, size_bytes,
                    status, error_code, created_at, latency_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (image_id, client_id, prompt, provider, model, file_name, mime, size_bytes, status, error_code, now, latency_ms),
            )
        return {
            "id": image_id, "client_id": client_id, "prompt": prompt, "provider": provider, "model": model,
            "file_name": file_name, "mime": mime, "size_bytes": size_bytes, "status": status,
            "error_code": error_code, "created_at": now, "latency_ms": latency_ms,
        }

    def get_image(self, image_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        return _row_to_dict(row)

    def list_images(self, client_id: str, limit: int = 24) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM images WHERE client_id = ? AND status = 'ok' ORDER BY created_at DESC LIMIT ?",
                (client_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_image(self, image_id: str, client_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM images WHERE id = ? AND client_id = ?", (image_id, client_id)
            ).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
            return dict(row)

    # ------------------------------------------------------------------ vídeos
    def add_video(
        self, *, client_id: str, prompt: str, provider: str, model: str | None,
        seconds: int | None, status: str = "queued", video_id: str | None = None,
        story_id: str | None = None, story_title: str | None = None,
        scene_number: int | None = None, continued: bool = False,
        request_id: int | None = None,
    ) -> dict[str, Any]:
        video_id = video_id or uuid.uuid4().hex
        now = time.time()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO videos (
                    id, client_id, prompt, provider, model, seconds, status,
                    story_id, story_title, scene_number, continued, created_at, updated_at,
                    request_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (video_id, client_id, prompt, provider, model, seconds, status,
                 story_id, story_title, scene_number, 1 if continued else 0, now, now, request_id),
            )
        return {
            "id": video_id, "client_id": client_id, "prompt": prompt, "provider": provider, "model": model,
            "seconds": seconds, "status": status, "progress": 0, "created_at": now, "updated_at": now,
            "job_id": None, "file_name": None, "mime": None, "size_bytes": None, "width": None,
            "height": None, "duration_seconds": None, "error_code": None, "error_message": None,
            "story_id": story_id, "story_title": story_title, "scene_number": scene_number,
            "continued": bool(continued), "completed_at": None, "latency_ms": None,
            "request_id": request_id,
        }

    def next_scene_number(self, client_id: str, story_id: str) -> int:
        """Próximo número de cena da história (ignora tentativas que falharam)."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(scene_number), 0) AS n FROM videos
                WHERE client_id = ? AND story_id = ? AND status != 'failed'
                """,
                (client_id, story_id),
            ).fetchone()
        return int(row["n"] or 0) + 1

    _VIDEO_UPDATE_FIELDS = frozenset({
        "job_id", "file_name", "mime", "size_bytes", "width", "height", "duration_seconds", "progress",
        "status", "error_code", "error_message", "completed_at", "latency_ms",
    })

    def update_video(self, video_id: str, **fields: Any) -> dict[str, Any] | None:
        updates = {key: value for key, value in fields.items() if key in self._VIDEO_UPDATE_FIELDS}
        updates["updated_at"] = time.time()
        with closing(self._connect()) as conn, conn:
            assignments = ", ".join(f"{key} = ?" for key in updates)
            conn.execute(f"UPDATE videos SET {assignments} WHERE id = ?", [*updates.values(), video_id])
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        return _row_to_dict(row)

    def get_video(self, video_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        return _row_to_dict(row)

    def list_videos(self, client_id: str, limit: int = 24) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM videos WHERE client_id = ? AND status != 'failed' ORDER BY created_at DESC LIMIT ?",
                (client_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_video(self, video_id: str, client_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM videos WHERE id = ? AND client_id = ?", (video_id, client_id)
            ).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))
            return dict(row)

    def fail_unfinished_videos(self, message: str) -> int:
        """Marca vídeos presos em fila/processamento após reinício e devolve as vagas reservadas.

        Um vídeo interrompido por reinício nunca chegou a consumir a cota do CLōD; sem devolver
        a reserva, o usuário ficava com o contador diário cheio mesmo sem ter gerado nada.
        """
        now = time.time()
        with closing(self._connect()) as conn, conn:
            stuck = conn.execute(
                "SELECT id, client_id, request_id FROM videos WHERE status IN ('queued', 'processing')"
            ).fetchall()
            for row in stuck:
                if row["request_id"] is not None:
                    conn.execute(
                        "DELETE FROM api_requests WHERE id = ? AND client_id = ?",
                        (row["request_id"], row["client_id"]),
                    )
            cur = conn.execute(
                """
                UPDATE videos SET status = 'failed', error_code = 'interrupted', error_message = ?,
                    completed_at = ?, updated_at = ?
                WHERE status IN ('queued', 'processing')
                """,
                (message, now, now),
            )
            return int(cur.rowcount or 0)

    # ------------------------------------------------------------------ uploads de imagem (chat com visão)
    def add_upload(
        self, *, client_id: str, original_name: str | None, stored_name: str, mime: str,
        size_bytes: int, upload_id: str | None = None,
    ) -> dict[str, Any]:
        upload_id = upload_id or uuid.uuid4().hex
        now = time.time()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO uploads (id, client_id, original_name, stored_name, mime, size_bytes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (upload_id, client_id, original_name, stored_name, mime, size_bytes, now),
            )
        return {
            "id": upload_id, "client_id": client_id, "original_name": original_name,
            "stored_name": stored_name, "mime": mime, "size_bytes": size_bytes, "created_at": now,
        }

    def get_upload(self, upload_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone()
        return _row_to_dict(row)

    def prune_uploads(self, older_than: float) -> list[dict[str, Any]]:
        """Remove registros de uploads antigos e devolve os removidos (para apagar os arquivos)."""
        with closing(self._connect()) as conn, conn:
            rows = conn.execute("SELECT * FROM uploads WHERE created_at < ?", (older_than,)).fetchall()
            if rows:
                conn.execute("DELETE FROM uploads WHERE created_at < ?", (older_than,))
        return [dict(r) for r in rows]

    def prune_uploads_budget(self, max_bytes: int) -> list[dict[str, Any]]:
        """Mantém os uploads mais recentes dentro de um orçamento total de bytes (disco protegido)."""
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT id, size_bytes FROM uploads ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
            kept = 0
            remove_ids: list[str] = []
            for index, row in enumerate(rows):
                size = int(row["size_bytes"] or 0)
                # o upload mais recente é sempre mantido, mesmo que sozinho passe do orçamento
                if index == 0 or kept + size <= max_bytes:
                    kept += size
                else:
                    remove_ids.append(row["id"])
            if not remove_ids:
                return []
            placeholders = ",".join("?" for _ in remove_ids)
            removed = conn.execute(
                f"SELECT * FROM uploads WHERE id IN ({placeholders})", remove_ids
            ).fetchall()
            conn.execute(f"DELETE FROM uploads WHERE id IN ({placeholders})", remove_ids)
        return [dict(r) for r in removed]

    # ------------------------------------------------------------------ suporte
    def add_ticket(
        self, *, client_id: str, subject: str, message: str, email: str | None,
        status: str, email_sent: bool, email_error: str | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT INTO support_tickets (client_id, subject, message, email, status, email_sent, email_error, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (client_id, subject, message, email, status, int(email_sent), email_error, now),
            )
            ticket_id = cur.lastrowid
        return {
            "id": ticket_id, "subject": subject, "status": status,
            "email_sent": bool(email_sent), "created_at": now,
        }

    def update_ticket(self, ticket_id: int, *, status: str, email_sent: bool, email_error: str | None = None) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE support_tickets SET status = ?, email_sent = ?, email_error = ? WHERE id = ?",
                (status, int(email_sent), email_error, ticket_id),
            )

    def get_ticket(self, ticket_id: int) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM support_tickets WHERE id = ?", (ticket_id,)).fetchone()
        return _row_to_dict(row)

    # ------------------------------------------------------------------ contas (login com Google)
    def upsert_google_user(self, *, google_sub: str, email: str, name: str, picture: str) -> dict[str, Any]:
        """Cria a conta na primeira entrada com o Google ou atualiza os dados básicos do perfil."""
        now = time.time()
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM users WHERE google_sub = ?", (google_sub,)).fetchone()
            if row is None:
                user_id = uuid.uuid4().hex
                client_id = uuid.uuid4().hex
                conn.execute(
                    """
                    INSERT INTO users (id, google_sub, email, name, picture, client_id, created_at, last_login_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, google_sub, email, name, picture, client_id, now, now),
                )
            else:
                user_id = row["id"]
                conn.execute(
                    "UPDATE users SET email = ?, name = ?, picture = ?, last_login_at = ? WHERE id = ?",
                    (email, name, picture, now, user_id),
                )
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(updated)

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_dict(row)

    def count_users(self) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()
        return int(row["n"])
