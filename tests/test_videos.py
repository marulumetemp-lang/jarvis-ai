"""Testes da geração de vídeos (CLōD · LTX 2.5) — totalmente offline (HTTP simulado)."""
from __future__ import annotations

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import clod_video
from app.services.clod_video import ClodVideoError
from app.services.videos import sniff_video_mime
from conftest import FakeProvider

FAKE_MP4 = b"\x00\x00\x00\x20ftypisom" + b"\x00" * 64


def make_settings(tmp_path, **overrides) -> Settings:
    base = dict(
        access_code="",
        open_access=True,
        secret_key="s" * 48,
        data_dir=tmp_path / "data",
        clod_api_key="clod-chave-de-teste",
        clod_base_url="https://api.clod.example/v1",
        clod_video_model="clod/ltx-2p5",
        clod_video_seconds=5,
        video_timeout_seconds=5.0,
        video_poll_interval_seconds=0.01,
        video_rate_limit_per_minute=30,
        daily_video_requests_per_user=3,
        daily_video_requests_global=3,
        max_retries_per_candidate=0,
        retry_delay_seconds=0.0,
        rate_limit_per_minute=50,
        max_inflight_per_client=2,
    )
    base.update(overrides)
    return Settings(**base)


def fake_providers():
    return [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake")]


@pytest.fixture
def clod_stub(monkeypatch):
    """Substitui as chamadas HTTP ao CLōD e registra o que foi enviado."""
    state: dict = {
        "submitted": [], "downloads": 0, "submit_error": None, "download_bytes": FAKE_MP4,
        "poll_sequence": ["in_progress", "completed"], "poll_errors": [], "fetch_calls": 0,
        "last_job_id": None,
    }

    async def fake_submit(settings, *, prompt, idempotency_key, timeout=45.0):
        state["submitted"].append({
            "prompt": prompt, "idempotency_key": idempotency_key,
            "model": settings.clod_video_model, "seconds": settings.clod_video_seconds,
        })
        if state["submit_error"]:
            raise state["submit_error"]
        return {"id": "video_job_teste", "status": "queued", "progress": 0, "seconds": "5"}

    async def fake_fetch(settings, job_id, timeout=30.0):
        state["fetch_calls"] += 1
        state["last_job_id"] = job_id
        if state["poll_errors"]:
            raise state["poll_errors"].pop(0)
        seq = state["poll_sequence"]
        status = seq.pop(0) if len(seq) > 1 else seq[0]
        if status == "failed":
            return {"id": job_id, "status": "failed", "error": {"code": "render_error", "message": "falha interna"}}
        if status == "completed":
            return {
                "id": job_id, "status": "completed", "progress": 100, "seconds": "5",
                "output_width": 1280, "output_height": 704, "cost": 0, "charged": True,
            }
        return {"id": job_id, "status": "in_progress", "progress": 50}

    async def fake_download(settings, job_id, timeout=180.0):
        state["downloads"] += 1
        state["last_job_id"] = job_id
        return state["download_bytes"]

    monkeypatch.setattr("app.services.clod_video.submit_video", fake_submit)
    monkeypatch.setattr("app.services.clod_video.fetch_video", fake_fetch)
    monkeypatch.setattr("app.services.clod_video.download_video", fake_download)
    return state


def wait_video(client: TestClient, video_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    body = None
    while time.time() < deadline:
        res = client.get(f"/api/videos/{video_id}")
        assert res.status_code == 200, res.text
        body = res.json()["video"]
        if body["status"] in ("ok", "failed"):
            return body
        time.sleep(0.02)
    raise AssertionError(f"vídeo não terminou a tempo: {body}")


def test_video_generation_flow_file_list_and_status(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    prompt = "Um barco de papel vermelho em um lago calmo ao nascer do sol"
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.70", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": prompt})
        assert created.status_code == 200, created.text
        video = created.json()["video"]
        assert video["status"] == "queued"
        assert video["seconds"] == 5
        assert video["prompt"] == prompt
        assert video["id"] and "url" not in video

        done = wait_video(client, video["id"])
        assert done["status"] == "ok"
        assert done["url"] == f"/api/videos/{video['id']}/file"
        assert done["width"] == 1280 and done["height"] == 704
        assert done["seconds"] == 5
        assert done["size_bytes"] == len(FAKE_MP4)
        assert done["prompt"] == prompt

        # O trabalho foi enviado com idempotência, modelo gratuito e 5 segundos.
        assert len(clod_stub["submitted"]) == 1
        submitted = clod_stub["submitted"][0]
        assert submitted == {
            "prompt": prompt, "idempotency_key": video["id"],
            "model": "clod/ltx-2p5", "seconds": 5,
        }
        assert clod_stub["fetch_calls"] >= 2
        assert clod_stub["downloads"] == 1

        # Arquivo servido pela própria API, com download opcional.
        file_res = client.get(done["url"])
        assert file_res.status_code == 200
        assert file_res.headers["content-type"].startswith("video/mp4")
        assert file_res.headers["cache-control"] == "private, max-age=3600"
        assert file_res.content == FAKE_MP4
        inline = file_res.headers["content-disposition"]
        assert inline.startswith("inline;")
        download = client.get(done["url"] + "?download=1")
        assert download.status_code == 200
        assert download.headers["content-disposition"].startswith("attachment;")

        listed = client.get("/api/videos").json()["videos"]
        assert [v["id"] for v in listed] == [video["id"]]
        assert listed[0]["status"] == "ok"

        status = client.get("/api/status").json()
        assert status["services"]["video"]["configured"] is True
        assert status["services"]["video"]["ready"] is True
        assert status["services"]["video"]["state"] == "ok"
        assert status["services"]["video"]["model"] == "clod/ltx-2p5"
        assert status["video"]["enabled"] is True
        assert status["video"]["provider_name"] == "CLōD"
        assert status["video"]["global_today"] == 1 and status["video"]["user_today"] == 1
        assert status["video"]["remaining_global"] == 2 and status["video"]["remaining_user"] == 2
        assert status["video"]["resets_at_utc"]
        assert status["usage"]["requests"]["client"]["video"] == 1
        assert status["usage"]["requests"]["global"]["video"] == 1
        assert status["limits"]["daily_video_requests_per_user"] == 3
        assert status["limits"]["daily_video_requests_global"] == 3
        assert status["limits"]["max_video_prompt_chars"] == 1000


def test_video_delete_and_ownership(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.71", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Onda quebrando na praia ao pôr do sol"})
        assert created.status_code == 200
        video_id = created.json()["video"]["id"]
        done = wait_video(client, video_id)
        assert done["status"] == "ok"
        assert (settings.videos_dir / f"{video_id}.mp4").is_file()

        # Outro visitante (sem o cookie deste cliente) não enxerga nem apaga o vídeo.
        saved_cookie = client.cookies.get("jarvis_client")
        assert saved_cookie
        client.cookies.clear()
        assert client.get(f"/api/videos/{video_id}").status_code == 404
        assert client.get(f"/api/videos/{video_id}/file").status_code == 404
        assert client.delete(f"/api/videos/{video_id}").status_code == 404
        assert client.get("/api/videos").json()["videos"] == []

        client.cookies.clear()
        client.cookies.set("jarvis_client", saved_cookie)
        deleted = client.delete(f"/api/videos/{video_id}")
        assert deleted.status_code == 200 and deleted.json() == {"deleted": True}
        assert not (settings.videos_dir / f"{video_id}.mp4").exists()
        assert client.get(f"/api/videos/{video_id}").status_code == 404
        assert client.get(f"/api/videos/{video_id}/file").status_code == 404
        assert client.delete(f"/api/videos/{video_id}").status_code == 404


def test_video_daily_limit_per_user(tmp_path, clod_stub):
    settings = make_settings(tmp_path, daily_video_requests_per_user=1, daily_video_requests_global=5)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.72", 5000)) as client:
        first = client.post("/api/videos", json={"prompt": "Nuvens passando sobre montanhas"})
        assert first.status_code == 200, first.text
        assert wait_video(client, first.json()["video"]["id"])["status"] == "ok"

        second = client.post("/api/videos", json={"prompt": "Segundo vídeo do mesmo usuário"})
        assert second.status_code == 429
        err = second.json()["error"]
        assert err["code"] == "daily_video_limit_user"
        assert "limite diário" in err["message"] and "meia-noite" in err["message"]
        assert len(clod_stub["submitted"]) == 1  # nem chegou a chamar o serviço de vídeo
        status = client.get("/api/status").json()
        assert status["video"]["user_today"] == 1 and status["video"]["remaining_user"] == 0
        assert status["video"]["remaining_global"] == 4


def test_video_daily_limit_global_blocks_other_users(tmp_path, clod_stub):
    settings = make_settings(tmp_path, daily_video_requests_per_user=5, daily_video_requests_global=1)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.73", 5000)) as client:
        first = client.post("/api/videos", json={"prompt": "Floresta com neblina ao amanhecer"})
        assert first.status_code == 200, first.text
        assert wait_video(client, first.json()["video"]["id"])["status"] == "ok"

        client.cookies.clear()  # outro visitante (novo cookie de cliente)
        second = client.post("/api/videos", json={"prompt": "Tentativa de outro visitante hoje"})
        assert second.status_code == 429
        err = second.json()["error"]
        assert err["code"] == "daily_video_limit_global"
        assert "limite diário de 1 vídeos grátis do servidor" in err["message"]
        assert len(clod_stub["submitted"]) == 1
        status = client.get("/api/status").json()
        assert status["video"]["global_today"] == 1 and status["video"]["remaining_global"] == 0
        assert status["video"]["user_today"] == 0


def test_video_not_configured(tmp_path):
    settings = make_settings(tmp_path, clod_api_key="")
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.74", 5000)) as client:
        res = client.post("/api/videos", json={"prompt": "Um vídeo qualquer para testar"})
        assert res.status_code == 503
        assert res.json()["error"]["code"] == "video_not_configured"
        assert "CLOD_API_KEY" in res.json()["error"]["message"]
        assert client.get("/api/videos").json()["videos"] == []
        status = client.get("/api/status").json()
        assert status["services"]["video"]["configured"] is False
        assert status["services"]["video"]["state"] == "not_configured"
        assert status["video"]["enabled"] is False
        assert status["video"]["model"] is None
        assert status["limits"]["daily_video_requests_global"] == 3


def test_video_prompt_validation(tmp_path, clod_stub):
    settings = make_settings(tmp_path, max_video_prompt_chars=40)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.75", 5000)) as client:
        short = client.post("/api/videos", json={"prompt": "ab"})
        assert short.status_code == 422
        assert short.json()["error"]["code"] == "prompt_too_short"

        long = client.post("/api/videos", json={"prompt": "x" * 41})
        assert long.status_code == 422
        assert long.json()["error"]["code"] == "prompt_too_long"
        assert "40" in long.json()["error"]["message"]

        empty = client.post("/api/videos", json={"prompt": "   "})
        assert empty.status_code == 422
        assert empty.json()["error"]["code"] == "validation_error"

        assert client.get("/api/status").json()["video"]["global_today"] == 0
        assert clod_stub["submitted"] == []


def test_video_submit_quota_error_releases_reservation(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["submit_error"] = ClodVideoError(
        "quota", "Os vídeos grátis de hoje já foram usados. O limite é renovado à meia-noite (UTC).",
        retry_after=100.0,
    )
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.76", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Cidade à noite com luzes refletidas"})
        assert created.status_code == 200, created.text
        video_id = created.json()["video"]["id"]
        failed = wait_video(client, video_id)
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "quota"
        assert "meia-noite" in failed["error"]["message"]
        assert "url" not in failed

        # A falha devolve a vaga diária e não deixa o vídeo na lista nem no arquivo.
        status = client.get("/api/status").json()
        assert status["video"]["global_today"] == 0 and status["video"]["remaining_global"] == 3
        assert status["services"]["video"]["state"] == "degraded"
        assert client.get("/api/videos").json()["videos"] == []
        assert client.get(f"/api/videos/{video_id}/file").status_code == 404
        assert not (settings.videos_dir / f"{video_id}.mp4").exists()

        # Com o serviço normalizado, uma nova tentativa funciona.
        clod_stub["submit_error"] = None
        retry = client.post("/api/videos", json={"prompt": "Cidade à noite com luzes refletidas"})
        assert retry.status_code == 200
        assert wait_video(client, retry.json()["video"]["id"])["status"] == "ok"
        assert client.get("/api/status").json()["services"]["video"]["state"] == "ok"


def test_video_failed_job_releases_reservation(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["poll_sequence"] = ["failed"]
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.77", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Um gato pulando em câmera lenta"})
        assert created.status_code == 200
        failed = wait_video(client, created.json()["video"]["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "generation_failed"
        assert "não conseguiu concluir" in failed["error"]["message"]
        assert "render_error" not in failed["error"]["message"]  # detalhe técnico não vaza
        assert clod_stub["downloads"] == 0
        status = client.get("/api/status").json()
        assert status["video"]["global_today"] == 0
        assert client.get("/api/videos").json()["videos"] == []


def test_video_invalid_download_is_rejected(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["download_bytes"] = b"isto-nao-e-um-video-valido" * 4
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.78", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Pôr do sol no mar com ondas suaves"})
        assert created.status_code == 200
        video_id = created.json()["video"]["id"]
        failed = wait_video(client, video_id)
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "invalid_video"
        assert not (settings.videos_dir / f"{video_id}.mp4").exists()
        assert client.get("/api/status").json()["video"]["global_today"] == 0


def test_video_transient_poll_errors_are_retried(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["poll_sequence"] = ["completed"]
    clod_stub["poll_errors"] = [
        ClodVideoError("unavailable", "instável"),
        ClodVideoError("rate_limited", "calma"),
    ]
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.79", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Cachoeira em floresta tropical"})
        assert created.status_code == 200
        done = wait_video(client, created.json()["video"]["id"])
        assert done["status"] == "ok"
        assert clod_stub["fetch_calls"] == 3
        assert clod_stub["downloads"] == 1


def test_video_timeout_marks_failed_and_releases_reservation(tmp_path, clod_stub):
    settings = make_settings(tmp_path, video_timeout_seconds=0.2, video_poll_interval_seconds=0.02)
    clod_stub["poll_sequence"] = ["in_progress"]
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.80", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Vídeo que nunca fica pronto no teste"})
        assert created.status_code == 200
        failed = wait_video(client, created.json()["video"]["id"], timeout=5.0)
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "timeout"
        status = client.get("/api/status").json()
        assert status["video"]["global_today"] == 0
        assert status["services"]["video"]["state"] == "degraded"


def test_video_requires_access_when_google_login_required(tmp_path, clod_stub):
    settings = make_settings(
        tmp_path, open_access=False, google_login_required=True,
        google_client_id="cid-teste.apps.googleusercontent.com", google_client_secret="segredo-teste",
    )
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.81", 5000)) as client:
        for method, path in (
            ("post", "/api/videos"), ("get", "/api/videos"), ("get", "/api/videos/abc"),
            ("get", "/api/videos/abc/file"), ("delete", "/api/videos/abc"),
        ):
            kwargs = {"json": {"prompt": "teste de acesso"}} if method == "post" else {}
            res = getattr(client, method)(path, **kwargs)
            assert res.status_code == 401, (method, path, res.text)
        assert clod_stub["submitted"] == []


def test_interrupted_videos_are_failed_on_startup(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.82", 5000)) as client:
        # Simula um vídeo que ficou preso em processamento quando o servidor anterior parou.
        db = client.app.state.db
        row = db.add_video(
            client_id="a" * 32, prompt="preso", provider="clod", model="clod/ltx-2p5",
            seconds=5, status="processing",
        )
        db.update_video(row["id"], job_id="video_job_antigo")
    # Novo processo (novo app com o mesmo banco): o vídeo preso vira failed ao iniciar.
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.82", 5000)) as client2:
        stuck = client2.app.state.db.get_video(row["id"])
        assert stuck["status"] == "failed"
        assert stuck["error_code"] == "interrupted"
        assert "reiniciado" in stuck["error_message"]


def _response(status: int, payload: dict, headers: dict | None = None) -> httpx.Response:
    request = httpx.Request("POST", "https://api.clod.io/v1/videos")
    return httpx.Response(status, json=payload, headers=headers or {}, request=request)


def test_clod_error_mapping_is_safe_and_in_portuguese():
    exhausted = clod_video._error_from_response(_response(
        429, {"error": {"code": "free_requests_exhausted", "message": "daily free allowance used up"}},
        {"retry-after": "120"},
    ))
    assert exhausted.code == "quota"
    assert "meia-noite" in exhausted.message and exhausted.retry_after == 120.0

    no_header = clod_video._error_from_response(_response(
        429, {"error": {"code": "free_requests_exhausted", "message": "daily free allowance used up"}},
    ))
    assert no_header.retry_after is not None and no_header.retry_after > 0

    auth = clod_video._error_from_response(_response(
        401, {"error": {"code": "invalid_api_key", "message": "bad key Bearer super-segredo-123456789"}},
    ))
    assert auth.code == "auth" and "credencial" in auth.message
    assert "super-segredo" not in (auth.detail or "")

    capacity = clod_video._error_from_response(_response(
        503, {"error": {"code": "model_at_capacity", "message": "at capacity"}},
    ))
    assert capacity.code == "unavailable" and "sobrecarregado" in capacity.message

    quota = clod_video._error_from_response(_response(
        402, {"error": {"code": "insufficient_quota", "message": "Insufficient balance for this video"}},
    ))
    assert quota.code == "quota"
    assert "Insufficient balance" not in quota.message

    policy = clod_video._error_from_response(_response(
        422, {"error": {"code": "content_policy_violation", "message": "blocked"}},
    ))
    assert policy.code == "content_policy" and "regras de conteúdo" in policy.message

    generic_policy = clod_video._error_from_response(_response(
        400, {"detail": "Request blocked by safety filter"},
    ))
    assert generic_policy.code == "content_policy"


def test_video_file_supports_range_for_player_seeking(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.83", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Ondas do mar em câmera lenta"})
        assert created.status_code == 200
        done = wait_video(client, created.json()["video"]["id"])
        assert done["status"] == "ok"
        partial = client.get(done["url"], headers={"Range": "bytes=0-15"})
        assert partial.status_code == 206
        assert partial.headers["content-range"] == f"bytes 0-15/{len(FAKE_MP4)}"
        assert partial.content == FAKE_MP4[:16]


def test_reserve_and_remove_specific_request(tmp_path):
    from app.db import Database

    db = Database(tmp_path / "data" / "jarvis.db")
    db.init()
    since = time.time() - 10
    ok1, _, id1 = db.reserve_request("cli-a", "video", since=since, per_user_limit=2, global_limit=2)
    ok2, _, id2 = db.reserve_request("cli-a", "video", since=since, per_user_limit=2, global_limit=2)
    assert ok1 and ok2 and id1 != id2
    blocked, reason, no_id = db.reserve_request("cli-b", "video", since=since, per_user_limit=2, global_limit=2)
    assert not blocked and reason == "global" and no_id is None
    # Remover a reserva mais antiga não afeta a reserva posterior do mesmo cliente.
    db.remove_request(id1, "cli-b")  # cliente errado: não remove nada
    assert db.count_requests_global("video", since) == 2
    db.remove_request(id1, "cli-a")
    assert db.count_requests_global("video", since) == 1
    assert db.count_requests("cli-a", "video", since) == 1
    ok3, _, _ = db.reserve_request("cli-b", "video", since=since, per_user_limit=2, global_limit=2)
    assert ok3


def test_sniff_video_mime():
    assert sniff_video_mime(FAKE_MP4) == ("video/mp4", ".mp4")
    assert sniff_video_mime(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40) is None
    assert sniff_video_mime(b"") is None
    assert sniff_video_mime(b"\x00\x00\x00\x20ftyp") is None  # curto demais


def test_video_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "dados"))
    monkeypatch.setenv("CLOD_API_KEY", "clod-chave-teste")
    monkeypatch.setenv("CLOD_BASE_URL", "https://api.clod.example/v1/")
    monkeypatch.setenv("CLOD_VIDEO_MODEL", "clod/ltx-2p5")
    monkeypatch.setenv("CLOD_VIDEO_SECONDS", "5")
    monkeypatch.setenv("VIDEO_TIMEOUT_SECONDS", "240")
    monkeypatch.setenv("VIDEO_POLL_INTERVAL_SECONDS", "3")
    monkeypatch.setenv("VIDEO_RATE_LIMIT_PER_MINUTE", "2")
    monkeypatch.setenv("DAILY_VIDEO_REQUESTS_PER_USER", "2")
    monkeypatch.setenv("DAILY_VIDEO_REQUESTS_GLOBAL", "3")
    monkeypatch.setenv("MAX_VIDEO_PROMPT_CHARS", "900")
    s = Settings.from_env()
    assert s.video_configured is True
    assert s.clod_api_key == "clod-chave-teste"
    assert s.clod_base_url == "https://api.clod.example/v1"
    assert s.clod_video_model == "clod/ltx-2p5"
    assert s.clod_video_seconds == 5
    assert s.video_timeout_seconds == 240.0
    assert s.video_poll_interval_seconds == 3.0
    assert s.video_rate_limit_per_minute == 2
    assert s.daily_video_requests_per_user == 2
    assert s.daily_video_requests_global == 3
    assert s.max_video_prompt_chars == 900
    s.ensure_dirs()
    assert s.videos_dir.is_dir()
    assert "clod-chave-teste" not in " ".join(s.warnings)
