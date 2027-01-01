"""Testes da geração de vídeos (CLōD · LTX 2.5) — totalmente offline (HTTP simulado)."""
from __future__ import annotations

import asyncio
import base64
import sqlite3
import subprocess
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import clod_video
from app.services.clod_video import ClodVideoError
from app.services.videos import (
    STORY_FRAME_MAX_BYTES,
    build_story_prompt,
    extract_last_frame,
    sanitize_start_frame,
    sniff_video_mime,
)
from conftest import FakeProvider

FAKE_MP4 = b"\x00\x00\x00\x20ftypisom" + b"\x00" * 64
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 120
STORY_ID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


def jpeg_data_uri(extra: int = 0) -> str:
    raw = FAKE_JPEG + b"\x11" * extra
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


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
        "last_job_id": None, "frame_calls": 0, "frame_ok": True,
        "fetched_keys": [], "downloaded_keys": [],
    }

    async def fake_submit(settings, *, prompt, idempotency_key, image=None, api_key=None, timeout=45.0):
        state["submitted"].append({
            "prompt": prompt, "idempotency_key": idempotency_key,
            "model": settings.clod_video_model, "seconds": settings.clod_video_seconds,
            "image": image, "api_key": api_key,
        })
        if state["submit_error"]:
            raise state["submit_error"]
        return {"id": "video_job_teste", "status": "queued", "progress": 0, "seconds": "5"}

    def fake_extract(source, target, timeout=25.0):
        state["frame_calls"] += 1
        if not state["frame_ok"]:
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(FAKE_JPEG)
        return True

    async def fake_fetch(settings, job_id, *, api_key=None, timeout=30.0):
        state["fetch_calls"] += 1
        state["last_job_id"] = job_id
        state["fetched_keys"].append(api_key)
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

    async def fake_download(settings, job_id, *, api_key=None, timeout=180.0):
        state["downloads"] += 1
        state["last_job_id"] = job_id
        state["downloaded_keys"].append(api_key)
        return state["download_bytes"]

    monkeypatch.setattr("app.services.clod_video.submit_video", fake_submit)
    monkeypatch.setattr("app.services.clod_video.fetch_video", fake_fetch)
    monkeypatch.setattr("app.services.clod_video.download_video", fake_download)
    monkeypatch.setattr("app.services.videos.extract_last_frame", fake_extract)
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
        assert done["frame_url"] == f"/api/videos/{video['id']}/frame"

        # O trabalho foi enviado com idempotência, modelo gratuito e 5 segundos.
        assert len(clod_stub["submitted"]) == 1
        submitted = clod_stub["submitted"][0]
        assert submitted == {
            "prompt": prompt, "idempotency_key": video["id"],
            "model": "clod/ltx-2p5", "seconds": 5, "image": None, "api_key": None,
        }
        assert clod_stub["fetched_keys"] and set(clod_stub["fetched_keys"]) == {None}
        assert clod_stub["downloaded_keys"] == [None]
        assert clod_stub["fetch_calls"] >= 2
        assert clod_stub["downloads"] == 1
        assert clod_stub["frame_calls"] == 1

        # Último quadro em JPEG servido pela própria API (para continuar a história).
        frame_file = settings.video_frames_dir / f"{video['id']}.jpg"
        assert frame_file.read_bytes() == FAKE_JPEG
        frame_res = client.get(done["frame_url"])
        assert frame_res.status_code == 200
        assert frame_res.headers["content-type"].startswith("image/jpeg")
        assert frame_res.headers["cache-control"] == "private, max-age=3600"
        assert frame_res.content == FAKE_JPEG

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
        assert (settings.video_frames_dir / f"{video_id}.jpg").is_file()

        # Outro visitante (sem o cookie deste cliente) não enxerga nem apaga o vídeo.
        saved_cookie = client.cookies.get("jarvis_client")
        assert saved_cookie
        client.cookies.clear()
        assert client.get(f"/api/videos/{video_id}").status_code == 404
        assert client.get(f"/api/videos/{video_id}/file").status_code == 404
        assert client.get(f"/api/videos/{video_id}/frame").status_code == 404
        assert client.delete(f"/api/videos/{video_id}").status_code == 404
        assert client.get("/api/videos").json()["videos"] == []

        client.cookies.clear()
        client.cookies.set("jarvis_client", saved_cookie)
        deleted = client.delete(f"/api/videos/{video_id}")
        assert deleted.status_code == 200 and deleted.json() == {"deleted": True}
        assert not (settings.videos_dir / f"{video_id}.mp4").exists()
        assert not (settings.video_frames_dir / f"{video_id}.jpg").exists()
        assert client.get(f"/api/videos/{video_id}").status_code == 404
        assert client.get(f"/api/videos/{video_id}/file").status_code == 404
        assert client.get(f"/api/videos/{video_id}/frame").status_code == 404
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
        assert status["services"]["video"]["own_key_supported"] is True
        assert status["services"]["video"]["state"] == "not_configured"
        assert status["video"]["enabled"] is False
        assert status["video"]["own_key_supported"] is True
        assert status["video"]["model"] == "clod/ltx-2p5"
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


def test_server_free_exhausted_marks_status_and_skips_clod_until_next_day(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["submit_error"] = ClodVideoError("free_exhausted", clod_video.FREE_EXHAUSTED_MESSAGE)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.111", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Praia ao pôr do sol com ondas calmas"})
        assert created.status_code == 200, created.text
        failed = wait_video(client, created.json()["video"]["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "free_exhausted"
        status = client.get("/api/status").json()
        video = status["video"]
        assert video["server_exhausted_today"] is True
        assert video["remaining_global"] == 0 and video["remaining_user"] == 0
        assert video["global_today"] == 0  # reserva devolvida
        assert status["services"]["video"]["state"] == "degraded"
        # Não chama o CLōD de novo enquanto a cota grátis do servidor estiver esgotada no dia.
        submitted_before = len(clod_stub["submitted"])
        again = client.post("/api/videos", json={"prompt": "Outra cena na praia"})
        assert again.status_code == 429
        assert again.json()["error"]["code"] == "free_exhausted"
        assert len(clod_stub["submitted"]) == submitted_before
        # A marca vale só para o dia UTC atual.
        svc = client.app.state.video_service
        assert svc.usage(None, now=time.time() + 86400)["server_exhausted_today"] is False
        # A chave própria continua funcionando mesmo com a cota do servidor esgotada.
        clod_stub["submit_error"] = None
        own = client.post(
            "/api/videos", json={"prompt": "Cena com a chave do usuário"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert own.status_code == 200, own.text
        done = wait_video(client, own.json()["video"]["id"])
        assert done["status"] == "ok"
        # O sucesso com a chave própria não libera a cota do servidor.
        video_after = client.get("/api/status").json()["video"]
        assert video_after["server_exhausted_today"] is True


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
        cases = (
            ("post", "/api/videos", {"prompt": "teste de acesso"}),
            ("post", "/api/videos/clod/validate", {"api_key": "x" * 32}),
            ("get", "/api/videos", None), ("get", "/api/videos/abc", None),
            ("get", "/api/videos/abc/file", None), ("get", "/api/videos/abc/frame", None),
            ("delete", "/api/videos/abc", None),
        )
        for method, path, payload in cases:
            kwargs = {"json": payload} if payload is not None else {}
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
    assert exhausted.code == "free_exhausted"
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


# ------------------------------------------------------------------ histórias em cenas

def _story_payload(**overrides) -> dict:
    story = {"id": STORY_ID, "title": "O barco de papel", "scene_number": 1}
    story.update(overrides)
    return story


def test_story_continuation_uses_last_frame_and_previous_scene(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    frame = jpeg_data_uri()
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.90", 5000)) as client:
        first_prompt = "Um barco de papel navega por um lago calmo ao nascer do sol"
        first = client.post("/api/videos", json={"prompt": first_prompt, "story": _story_payload(
            scene_number=1, start_frame=frame, previous_scene="não deve entrar na cena 1",
        )})
        assert first.status_code == 200, first.text
        v1 = first.json()["video"]
        assert v1["story_id"] == STORY_ID and v1["story_title"] == "O barco de papel"
        assert v1["scene_number"] == 1 and v1["continued"] is False
        done1 = wait_video(client, v1["id"])
        assert done1["status"] == "ok"
        assert done1["frame_url"] == f"/api/videos/{v1['id']}/frame"
        # Cena 1 é o início da história: o quadro inicial enviado é ignorado.
        assert clod_stub["submitted"][0]["prompt"] == first_prompt
        assert clod_stub["submitted"][0]["image"] is None

        second_prompt = "Uma criança recolhe o barco na margem enquanto o sol termina de nascer"
        second = client.post("/api/videos", json={"prompt": second_prompt, "story": _story_payload(
            scene_number=2, start_frame=frame, previous_scene=first_prompt,
        )})
        assert second.status_code == 200, second.text
        v2 = second.json()["video"]
        assert v2["scene_number"] == 2 and v2["continued"] is True
        assert v2["prompt"] == second_prompt  # o prompt exibido continua sendo o do usuário
        done2 = wait_video(client, v2["id"])
        assert done2["status"] == "ok"

        sent = clod_stub["submitted"][1]
        assert sent["image"] == frame  # data URI validado e reenviado ao CLōD como quadro inicial
        assert sent["idempotency_key"] == v2["id"]
        assert sent["prompt"].startswith("Continue the same story seamlessly from the provided starting frame")
        assert second_prompt in sent["prompt"]
        assert f"Previous scene: {first_prompt}" in sent["prompt"]
        assert "não deve entrar na cena 1" not in sent["prompt"]

        listed = client.get("/api/videos").json()["videos"]
        assert [v["id"] for v in listed] == [v2["id"], v1["id"]]
        assert all(v["story_id"] == STORY_ID and v["story_title"] == "O barco de papel" for v in listed)
        status = client.get("/api/status").json()
        assert status["video"]["user_today"] == 2 and status["video"]["remaining_user"] == 1


def test_story_text_only_continuation_without_valid_frame(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    bad_frame = "data:image/jpeg;base64," + base64.b64encode(b"isto-nao-e-jpeg" * 10).decode("ascii")
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.91", 5000)) as client:
        first = client.post("/api/videos", json={
            "prompt": "Um farol em um penhasco rochoso", "story": _story_payload(scene_number=1),
        })
        assert first.status_code == 200, first.text
        assert wait_video(client, first.json()["video"]["id"])["status"] == "ok"

        second = client.post("/api/videos", json={
            "prompt": "A luz do farol acende ao anoitecer",
            "story": _story_payload(
                scene_number=2, start_frame=bad_frame, previous_scene="Um farol em um penhasco rochoso",
            ),
        })
        assert second.status_code == 200, second.text
        assert second.json()["video"]["continued"] is True
        assert wait_video(client, second.json()["video"]["id"])["status"] == "ok"

        sent = clod_stub["submitted"][1]
        assert sent["image"] is None
        assert sent["prompt"].startswith("Continue the same story seamlessly from the previous scene")
        assert "A luz do farol acende ao anoitecer" in sent["prompt"]
        assert "Previous scene: Um farol em um penhasco rochoso" in sent["prompt"]


def test_story_scene_number_auto_increments_and_failure_does_not_count(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    story = {"id": STORY_ID, "title": "Minha história"}
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.92", 5000)) as client:
        first = client.post("/api/videos", json={"prompt": "Primeira cena da história", "story": story})
        assert first.status_code == 200, first.text
        v1 = first.json()["video"]
        assert v1["scene_number"] == 1 and v1["continued"] is False
        assert wait_video(client, v1["id"])["status"] == "ok"

        clod_stub["submit_error"] = ClodVideoError("unavailable", "instável")
        failed = client.post("/api/videos", json={"prompt": "Segunda cena que falha", "story": story})
        assert failed.status_code == 200, failed.text
        vf = failed.json()["video"]
        assert vf["scene_number"] == 2 and vf["continued"] is True
        failed_done = wait_video(client, vf["id"])
        assert failed_done["status"] == "failed"
        assert failed_done["scene_number"] == 2 and failed_done["continued"] is True

        clod_stub["submit_error"] = None
        retry = client.post("/api/videos", json={"prompt": "Segunda cena concluída", "story": story})
        assert retry.status_code == 200, retry.text
        vr = retry.json()["video"]
        assert vr["scene_number"] == 2 and vr["continued"] is True
        assert wait_video(client, vr["id"])["status"] == "ok"
        assert clod_stub["submitted"][-1]["prompt"].startswith("Continue the same story seamlessly")


def test_story_validation_and_body_limits(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.93", 5000)) as client:
        bad_id = client.post("/api/videos", json={
            "prompt": "Cena qualquer válida", "story": {"id": "curto", "title": "História"},
        })
        assert bad_id.status_code == 422 and bad_id.json()["error"]["code"] == "validation_error"

        empty_title = client.post("/api/videos", json={
            "prompt": "Cena qualquer válida", "story": {"id": STORY_ID, "title": "   ", "scene_number": 1},
        })
        assert empty_title.status_code == 422 and empty_title.json()["error"]["code"] == "validation_error"

        bad_number = client.post("/api/videos", json={
            "prompt": "Cena qualquer válida", "story": {"id": STORY_ID, "title": "História", "scene_number": 1000},
        })
        assert bad_number.status_code == 422 and bad_number.json()["error"]["code"] == "validation_error"

        # Acima do limite do campo (mas abaixo do limite do corpo JSON): 422.
        long_frame = "data:image/jpeg;base64," + "A" * 530_000
        too_big_field = client.post("/api/videos", json={
            "prompt": "Cena qualquer válida",
            "story": {"id": STORY_ID, "title": "História", "scene_number": 2, "start_frame": long_frame},
        })
        assert too_big_field.status_code == 422 and too_big_field.json()["error"]["code"] == "validation_error"

        # Acima do limite do corpo de POST /api/videos: 413 antes de ler o JSON.
        too_big_body = client.post("/api/videos", json={
            "prompt": "Cena qualquer válida", "story": {"id": STORY_ID, "title": "História", "start_frame": "x" * 700_000},
        })
        assert too_big_body.status_code == 413 and too_big_body.json()["error"]["code"] == "payload_too_large"

        assert client.get("/api/status").json()["video"]["global_today"] == 0
        assert clod_stub["submitted"] == []

        # Título comprido é aceito e reduzido ao limite da história.
        ok = client.post("/api/videos", json={
            "prompt": "Cena inicial com título longo",
            "story": {"id": STORY_ID, "title": "T" * 100},
        })
        assert ok.status_code == 200, ok.text
        video = ok.json()["video"]
        assert video["story_title"] == "T" * 80
        assert wait_video(client, video["id"])["status"] == "ok"


def test_story_frame_extraction_failure_keeps_video_ok(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["frame_ok"] = False
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.94", 5000)) as client:
        created = client.post("/api/videos", json={"prompt": "Cena sem quadro extraído", "story": _story_payload()})
        assert created.status_code == 200, created.text
        video_id = created.json()["video"]["id"]
        done = wait_video(client, video_id)
        assert done["status"] == "ok"
        assert done["frame_url"] == f"/api/videos/{video_id}/frame"
        missing = client.get(done["frame_url"])
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "frame_not_found"
        assert not (settings.video_frames_dir / f"{video_id}.jpg").exists()
        assert len(client.get("/api/videos").json()["videos"]) == 1


def test_sanitize_start_frame_accepts_valid_images_and_rejects_garbage():
    raw_jpeg = FAKE_JPEG + b"\x22" * 40
    encoded_jpeg = base64.b64encode(raw_jpeg).decode("ascii")
    assert sanitize_start_frame("data:image/jpeg;base64," + encoded_jpeg) == "data:image/jpeg;base64," + encoded_jpeg
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 120
    assert sanitize_start_frame("data:image/png;base64," + base64.b64encode(png).decode()).startswith("data:image/png;base64,")
    webp = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 120
    assert sanitize_start_frame("data:image/webp;base64," + base64.b64encode(webp).decode()).startswith("data:image/webp;base64,")
    # Os magic bytes precisam bater com o tipo declarado.
    assert sanitize_start_frame("data:image/png;base64," + encoded_jpeg) is None
    assert sanitize_start_frame("data:image/jpeg;base64," + base64.b64encode(png).decode()) is None
    assert sanitize_start_frame("data:image/gif;base64," + encoded_jpeg) is None
    assert sanitize_start_frame("https://exemplo.com/frame.jpg") is None
    assert sanitize_start_frame("data:image/jpeg;base64,...") is None
    assert sanitize_start_frame("data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"\x00" * 10).decode()) is None
    assert sanitize_start_frame("data:image/jpeg;base64," + "A" * 600_000) is None
    assert sanitize_start_frame(None) is None and sanitize_start_frame(123) is None
    messy = "  DATA:IMAGE/JPEG;BASE64," + encoded_jpeg
    assert sanitize_start_frame(messy) == "data:image/jpeg;base64," + encoded_jpeg


def test_build_story_prompt_variants_and_truncation():
    with_frame = build_story_prompt("Próxima cena", previous_scene="Cena anterior", has_frame=True)
    assert with_frame == (
        "Continue the same story seamlessly from the provided starting frame, keeping the same "
        "characters, location and visual style. What happens next: Próxima cena Previous scene: Cena anterior"
    )
    without_frame = build_story_prompt("Próxima cena", previous_scene=None, has_frame=False)
    assert "from the previous scene" in without_frame and "Previous scene" not in without_frame
    long_prompt = build_story_prompt("x" * 3000, previous_scene="y" * 3000, has_frame=True)
    assert len(long_prompt) <= 2000


def test_clod_submit_video_sends_image_when_present(monkeypatch, tmp_path):
    calls = []

    class FakeAsyncClient:
        def __init__(self, timeout=None):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append({"url": url, "json": json, "headers": headers})
            return httpx.Response(200, json={"id": "job_1", "status": "queued"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(clod_video.httpx, "AsyncClient", FakeAsyncClient)
    settings = make_settings(tmp_path)
    image = jpeg_data_uri()
    job = asyncio.run(clod_video.submit_video(settings, prompt="Continue", idempotency_key="chave-1", image=image))
    assert job["id"] == "job_1"
    sent = calls[0]
    assert sent["url"] == "https://api.clod.example/v1/videos"
    assert sent["json"] == {"model": "clod/ltx-2p5", "prompt": "Continue", "seconds": 5, "image": image}
    assert sent["headers"]["Authorization"] == "Bearer clod-chave-de-teste"
    assert sent["headers"]["Idempotency-Key"] == "chave-1"
    asyncio.run(clod_video.submit_video(settings, prompt="Sem quadro", idempotency_key="chave-2"))
    assert "image" not in calls[1]["json"]
    assert calls[1]["headers"]["Authorization"] == "Bearer clod-chave-de-teste"

    user_key = "clod-chave-do-usuario-1234567890-abcdef"
    asyncio.run(clod_video.submit_video(
        settings, prompt="Com a chave do usuário", idempotency_key="chave-3", api_key=user_key,
    ))
    assert calls[2]["headers"]["Authorization"] == f"Bearer {user_key}"
    assert calls[2]["headers"]["Idempotency-Key"] == "chave-3"
    assert user_key not in str(calls[2]["json"])


def test_extract_last_frame_real_ffmpeg(tmp_path):
    imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")
    try:
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pytest.skip("ffmpeg indisponível")
    source = tmp_path / "clip.mp4"
    made = subprocess.run(
        [exe, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
         "-i", "color=c=blue:s=640x360:d=0.6:r=24", "-c:v", "libx264",
         "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(source)],
        capture_output=True, timeout=60, check=False,
    )
    if made.returncode != 0 or not source.is_file():
        pytest.skip("não foi possível gerar o vídeo de teste com o ffmpeg")
    target = tmp_path / "frames" / "last.jpg"
    assert extract_last_frame(source, target) is True
    data = target.read_bytes()
    assert data[:3] == b"\xff\xd8\xff"
    assert 64 <= len(data) <= STORY_FRAME_MAX_BYTES
    assert not list(target.parent.glob("*.tmp*"))

    bad = tmp_path / "quebrado.mp4"
    bad.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"\x00" * 64)
    broken_target = tmp_path / "frames" / "broken.jpg"
    assert extract_last_frame(bad, broken_target) is False
    assert not broken_target.exists()


def test_database_migrates_story_columns(tmp_path):
    from app.db import Database

    path = tmp_path / "data" / "jarvis.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE videos (
                id TEXT PRIMARY KEY, client_id TEXT NOT NULL, prompt TEXT NOT NULL,
                provider TEXT, model TEXT, job_id TEXT, seconds INTEGER, file_name TEXT,
                mime TEXT, size_bytes INTEGER, width INTEGER, height INTEGER,
                duration_seconds REAL, progress INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
                error_code TEXT, error_message TEXT, created_at REAL NOT NULL,
                updated_at REAL NOT NULL, completed_at REAL, latency_ms INTEGER
            )
            """
        )
    db = Database(path)
    with sqlite3.connect(path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
    assert {"story_id", "story_title", "scene_number", "continued", "request_id"} <= columns
    row = db.add_video(
        client_id="cli", prompt="cena", provider="clod", model="clod/ltx-2p5", seconds=5,
        story_id=STORY_ID, story_title="Minha história", scene_number=1, continued=False,
    )
    stored = db.get_video(row["id"])
    assert stored["story_id"] == STORY_ID and stored["story_title"] == "Minha história"
    assert stored["scene_number"] == 1 and stored["continued"] == 0


# ------------------------------------------------------------------ conta CLōD do próprio usuário

USER_KEY = "clod-chave-do-usuario-1234567890-abcdefghijklmnopqrstuvwxyz"


def test_normalize_api_key():
    assert clod_video.normalize_api_key("  " + USER_KEY + "\n") == USER_KEY
    assert clod_video.normalize_api_key("curta") is None
    assert clod_video.normalize_api_key("x" * 1025) is None
    assert clod_video.normalize_api_key("chave com espaco interno 1234567890") is None
    assert clod_video.normalize_api_key("chave\ncom\nquebra-1234567890") is None
    assert clod_video.normalize_api_key(None) is None
    assert clod_video.normalize_api_key(123) is None


def test_video_with_user_key_uses_own_key_and_separate_quota(tmp_path, clod_stub):
    settings = make_settings(tmp_path, daily_video_requests_per_user=1, daily_video_requests_global=1)
    headers = {"X-Clod-Key": USER_KEY}
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.100", 5000)) as client:
        first = client.post("/api/videos", json={"prompt": "Primeiro vídeo com a cota do servidor"})
        assert first.status_code == 200, first.text
        assert wait_video(client, first.json()["video"]["id"])["status"] == "ok"
        assert clod_stub["submitted"][-1]["api_key"] is None
        assert clod_stub["downloaded_keys"] == [None]

        # A cota do servidor esgotou, mas a chave própria tem a própria cota diária.
        own = client.post(
            "/api/videos", json={"prompt": "Vídeo com a minha conta CLōD"}, headers=headers
        )
        assert own.status_code == 200, own.text
        video = own.json()["video"]
        assert wait_video(client, video["id"])["status"] == "ok"
        assert clod_stub["submitted"][-1]["api_key"] == USER_KEY
        assert clod_stub["fetched_keys"][0] is None
        assert clod_stub["fetched_keys"][-1] == USER_KEY
        assert clod_stub["downloaded_keys"] == [None, USER_KEY]

        status = client.get("/api/status").json()
        v = status["video"]
        assert v["user_today"] == 1 and v["remaining_user"] == 0
        assert v["global_today"] == 1 and v["remaining_global"] == 0
        assert v["own_today"] == 1 and v["own_remaining"] == 0
        usage = status["usage"]["requests"]
        assert usage["client"]["video"] == 1 and usage["client"]["video_own"] == 1
        assert usage["global"]["video"] == 1 and usage["global"]["video_own"] == 1

        # A cota própria também respeita o limite diário por usuário.
        again = client.post(
            "/api/videos", json={"prompt": "Outro vídeo com a mesma chave hoje"}, headers=headers
        )
        assert again.status_code == 429
        assert again.json()["error"]["code"] == "daily_video_limit_user"
        assert len(clod_stub["submitted"]) == 2

        # Outro visitante sem chave própria continua bloqueado pela cota global do servidor.
        client.cookies.clear()
        blocked = client.post("/api/videos", json={"prompt": "Outro visitante sem chave própria"})
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "daily_video_limit_global"
        assert len(clod_stub["submitted"]) == 2


def test_video_with_user_key_never_persists_or_logs_key(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    headers = {"X-Clod-Key": USER_KEY}
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.101", 5000)) as client:
        created = client.post(
            "/api/videos", json={"prompt": "Cena com chave só em memória"}, headers=headers
        )
        assert created.status_code == 200, created.text
        video_id = created.json()["video"]["id"]
        done = wait_video(client, video_id)
        assert done["status"] == "ok"
        assert clod_stub["submitted"][-1]["api_key"] == USER_KEY

        # Nenhuma resposta HTTP da API devolve a chave.
        for res in (
            created, client.get(f"/api/videos/{video_id}"), client.get("/api/videos"),
            client.get("/api/status"),
        ):
            assert USER_KEY not in res.text

        # Nenhuma tabela do SQLite (vídeos, eventos, pedidos, uso) guardou a chave.
        with sqlite3.connect(settings.db_path) as conn:
            tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            for table in tables:
                for row in conn.execute(f'SELECT * FROM "{table}"'):
                    joined = " ".join(str(col) for col in row if col is not None)
                    assert USER_KEY not in joined, table
        db = client.app.state.db
        assert db.count_requests_global("video_own", 0) == 1
        assert db.count_requests_global("video", 0) == 0


def test_video_with_user_key_invalid_format_rejected(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.102", 5000)) as client:
        for bad in ("curta", "x" * 1025, "chave com espacos internos 1234567890"):
            res = client.post(
                "/api/videos", json={"prompt": "Cena válida para testar chave"},
                headers={"X-Clod-Key": bad},
            )
            assert res.status_code == 400, (bad, res.text)
            assert res.json()["error"]["code"] == "invalid_clod_key"
            assert bad not in res.text
        assert clod_stub["submitted"] == []
        status = client.get("/api/status").json()
        assert status["video"]["user_today"] == 0 and status["video"]["own_today"] == 0
        assert status["video"]["global_today"] == 0


def test_video_with_user_key_auth_failure_keeps_server_status_ok(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["submit_error"] = ClodVideoError(
        "auth", clod_video.USER_KEY_AUTH_MESSAGE, http_status=401, detail="401 invalid_api_key",
    )
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.103", 5000)) as client:
        created = client.post(
            "/api/videos", json={"prompt": "Cena com chave recusada"}, headers={"X-Clod-Key": USER_KEY}
        )
        assert created.status_code == 200, created.text
        failed = wait_video(client, created.json()["video"]["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "auth"
        assert "sua conta CLōD" in failed["error"]["message"]
        assert "app.clod.io/user/api-keys" in failed["error"]["message"]
        assert clod_stub["submitted"][-1]["api_key"] == USER_KEY
        assert USER_KEY not in str(failed)

        status = client.get("/api/status").json()
        assert status["video"]["own_today"] == 0 and status["video"]["own_remaining"] == 3
        assert status["video"]["global_today"] == 0 and status["video"]["remaining_global"] == 3
        # Falha da chave do próprio usuário não marca o serviço do servidor como degradado.
        assert status["services"]["video"]["state"] == "ok"


def test_video_own_key_works_without_server_key(tmp_path, clod_stub):
    settings = make_settings(tmp_path, clod_api_key="")
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.104", 5000)) as client:
        status = client.get("/api/status").json()
        assert status["video"]["enabled"] is False
        assert status["video"]["own_key_supported"] is True
        assert status["video"]["model"] == "clod/ltx-2p5"
        assert status["services"]["video"]["configured"] is False
        assert status["services"]["video"]["own_key_supported"] is True

        blocked = client.post("/api/videos", json={"prompt": "Sem chave do servidor e sem a minha"})
        assert blocked.status_code == 503
        assert blocked.json()["error"]["code"] == "video_not_configured"
        assert "CLOD_API_KEY" in blocked.json()["error"]["message"]

        own = client.post(
            "/api/videos", json={"prompt": "Vídeo usando só a minha conta CLōD"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert own.status_code == 200, own.text
        assert wait_video(client, own.json()["video"]["id"])["status"] == "ok"
        assert clod_stub["submitted"][-1]["api_key"] == USER_KEY


def test_validate_clod_key_endpoint_and_errors(monkeypatch, tmp_path):
    settings = make_settings(tmp_path)
    calls = []

    async def fake_validate(settings_arg, key, *, timeout=15.0):
        calls.append({"base_url": settings_arg.clod_base_url, "key": key})
        if key == "clod-chave-rejeitada-1234567890":
            return False
        if key == "clod-chave-instavel-1234567890":
            raise ClodVideoError("unavailable", "fora do ar")
        if key == "clod-chave-restrita-1234567890":
            raise ClodVideoError(
                "key_restricted",
                "A sua chave CLōD não tem permissão para gerar vídeos (chave somente leitura ou de faturamento).",
                http_status=403,
            )
        if key == "clod-chave-limitada-1234567890":
            raise ClodVideoError("rate_limited", "calma", retry_after=12.0)
        return True

    monkeypatch.setattr("app.services.clod_video.validate_api_key", fake_validate)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.105", 5000)) as client:
        ok = client.post("/api/videos/clod/validate", json={"api_key": USER_KEY})
        assert ok.status_code == 200 and ok.json()["valid"] is True
        assert calls[0]["key"] == USER_KEY
        assert calls[0]["base_url"] == settings.clod_base_url

        bad = client.post("/api/videos/clod/validate", json={"api_key": "clod-chave-rejeitada-1234567890"})
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "clod_key_rejected"
        assert "app.clod.io/user/api-keys" in bad.json()["error"]["message"]

        unstable = client.post("/api/videos/clod/validate", json={"api_key": "clod-chave-instavel-1234567890"})
        assert unstable.status_code == 503
        assert unstable.json()["error"]["code"] == "clod_validation_unavailable"

        restricted = client.post(
            "/api/videos/clod/validate", json={"api_key": "clod-chave-restrita-1234567890"}
        )
        assert restricted.status_code == 400
        assert restricted.json()["error"]["code"] == "clod_key_restricted"
        assert "somente leitura ou de faturamento" in restricted.json()["error"]["message"]

        limited = client.post("/api/videos/clod/validate", json={"api_key": "clod-chave-limitada-1234567890"})
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert limited.json()["error"]["retry_after"] == 12.0

        short = client.post("/api/videos/clod/validate", json={"api_key": "curta"})
        assert short.status_code == 400 and short.json()["error"]["code"] == "invalid_clod_key"
        spaced = client.post("/api/videos/clod/validate", json={"api_key": "chave com espaco interno 1234567890"})
        assert spaced.status_code == 400 and spaced.json()["error"]["code"] == "invalid_clod_key"
        assert len(calls) == 5  # formato inválido nem chega ao CLōD

        for res in (ok, bad, unstable, restricted, limited, short, spaced):
            assert USER_KEY not in res.text
        status = client.get("/api/status").json()
        assert status["video"]["user_today"] == 0 and status["video"]["own_today"] == 0
        assert status["video"]["global_today"] == 0


def test_validate_clod_key_rate_limited(monkeypatch, tmp_path):
    settings = make_settings(tmp_path)

    async def fake_validate(settings_arg, key, *, timeout=15.0):
        return True

    monkeypatch.setattr("app.services.clod_video.validate_api_key", fake_validate)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.106", 5000)) as client:
        for _ in range(6):
            res = client.post("/api/videos/clod/validate", json={"api_key": USER_KEY})
            assert res.status_code == 200
        blocked = client.post("/api/videos/clod/validate", json={"api_key": USER_KEY})
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "rate_limited"


def test_clod_validate_api_key_real_client(monkeypatch, tmp_path):
    settings = make_settings(tmp_path)
    url = settings.clod_base_url + "/videos?limit=1"
    calls = []
    queue = [
        httpx.Response(200, json={"object": "list", "data": []}, request=httpx.Request("GET", url)),
        httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "invalid"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(403, json={"error": {"code": "insufficient_scope", "message": "preset"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(403, json={"error": {"code": "ip_not_allowed", "message": "ip"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(402, json={"error": {"code": "budget_exceeded", "message": "sandbox key"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(403, json={"error": {"code": "balance_unavailable", "message": "try later"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(402, json={"error": {"code": "insufficient_quota",
                                            "message": "Your free videos for today are used up"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(429, json={"error": {"code": "free_requests_exhausted", "message": "used up"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(429, json={"error": {"code": "rate_limit_exceeded", "message": "slow down"}},
                       headers={"retry-after": "9"}, request=httpx.Request("GET", url)),
        httpx.Response(500, json={"error": {"code": "internal_error", "message": "oops"}},
                       request=httpx.Request("GET", url)),
        httpx.Response(200, json={"unexpected": True}, request=httpx.Request("GET", url)),
    ]

    class FakeAsyncClient:
        def __init__(self, timeout=None):
            self.timeout = timeout
            self.response = queue.pop(0)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, request_url, headers=None):
            calls.append({"url": request_url, "headers": headers})
            return self.response

    monkeypatch.setattr(clod_video.httpx, "AsyncClient", FakeAsyncClient)
    # Formato inválido é recusado localmente, sem chamar o CLōD.
    assert asyncio.run(clod_video.validate_api_key(settings, "curta")) is False
    assert calls == []

    assert asyncio.run(clod_video.validate_api_key(settings, USER_KEY)) is True
    assert calls[0] == {"url": url, "headers": {"Authorization": f"Bearer {USER_KEY}"}}
    assert calls[0]["url"] == "https://api.clod.example/v1/videos?limit=1"

    assert asyncio.run(clod_video.validate_api_key(settings, USER_KEY)) is False

    with pytest.raises(ClodVideoError) as scope:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert scope.value.code == "key_restricted"
    assert "preset API ou Full" in scope.value.message
    assert USER_KEY not in scope.value.message and USER_KEY not in (scope.value.detail or "")

    with pytest.raises(ClodVideoError) as ip_restricted:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert ip_restricted.value.code == "key_restricted"
    assert "IPs permitidos" in ip_restricted.value.message

    # Chave sandbox ($0) é recusada com o motivo real, não como "chave inválida".
    with pytest.raises(ClodVideoError) as sandbox:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert sandbox.value.code == "key_restricted"
    assert "sandbox" in sandbox.value.message

    # Falha temporária ao ler o saldo não vira erro de chave: o usuário pode tentar de novo.
    with pytest.raises(ClodVideoError) as balance:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert balance.value.code == "unavailable"
    assert "saldo" in balance.value.message
    assert USER_KEY not in (balance.value.detail or "")

    # Cota grátis do dia esgotada não invalida a chave: a geração mostra a mensagem própria.
    assert asyncio.run(clod_video.validate_api_key(settings, USER_KEY)) is True
    assert asyncio.run(clod_video.validate_api_key(settings, USER_KEY)) is True

    with pytest.raises(ClodVideoError) as limited:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert limited.value.code == "rate_limited" and limited.value.retry_after == 9.0
    assert USER_KEY not in (limited.value.detail or "")

    with pytest.raises(ClodVideoError) as down:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert down.value.code == "unavailable"
    assert USER_KEY not in (down.value.detail or "")

    with pytest.raises(ClodVideoError) as weird:
        asyncio.run(clod_video.validate_api_key(settings, USER_KEY))
    assert weird.value.code == "unavailable"
    assert USER_KEY not in str(weird.value)


def test_clod_error_with_user_key_has_specific_message_and_redacts_key():
    secret = USER_KEY
    res = _response(401, {"error": {"code": "invalid_api_key", "message": f"bad key {secret}"}})
    err = clod_video._error_from_response(res, own_key=True, secret=secret)
    assert err.code == "auth"
    assert "sua conta CLōD" in err.message
    assert secret not in (err.detail or "")

    fallback = _response(403, {"error": {"message": f"denied {secret}"}})
    err2 = clod_video._error_from_response(fallback, own_key=True, secret=secret)
    assert err2.code == "auth" and "sua conta CLōD" in err2.message
    assert secret not in (err2.detail or "")

    server = _response(401, {"error": {"code": "invalid_api_key", "message": "bad"}})
    err3 = clod_video._error_from_response(server)
    assert "credencial" in err3.message


def test_reserve_request_without_global_limit_is_separate(tmp_path):
    from app.db import Database

    db = Database(tmp_path / "data" / "jarvis.db")
    db.init()
    since = time.time() - 10
    ok, _, _ = db.reserve_request("cli-a", "video", since=since, per_user_limit=1, global_limit=1)
    assert ok
    blocked, reason, _ = db.reserve_request("cli-b", "video", since=since, per_user_limit=3, global_limit=1)
    assert not blocked and reason == "global"
    own_ok, _, _ = db.reserve_request("cli-b", "video_own", since=since, per_user_limit=1, global_limit=None)
    assert own_ok
    own_blocked, reason2, _ = db.reserve_request("cli-b", "video_own", since=since, per_user_limit=1, global_limit=None)
    assert not own_blocked and reason2 == "user"
    assert db.count_requests("cli-b", "video_own", since) == 1
    assert db.count_requests_global("video", since) == 1
    assert db.count_requests_global("video_own", since) == 1


def test_clod_real_free_limit_402_maps_to_daily_quota_message():
    # A API real do CLōD responde 402 insufficient_quota com esta mensagem quando os
    # 3 vídeos grátis do dia da conta acabaram (em vez do 429 free_requests_exhausted).
    payload = {
        "error": {
            "code": "insufficient_quota",
            "type": "insufficient_quota",
            "message": (
                "Your free videos for today are used up (they reset at midnight UTC). "
                "Insufficient balance for this video (estimated cost $0.2000). Add credit to keep generating."
            ),
        }
    }
    server = clod_video._error_from_response(_response(402, payload))
    assert server.code == "free_exhausted"
    assert "meia-noite (UTC)" in server.message
    assert "sem créditos" not in server.message
    assert "Add credit" not in server.message and "$0.2000" not in server.message
    assert server.retry_after is not None and 0 < server.retry_after <= 86400

    own = clod_video._error_from_response(_response(402, payload), own_key=True, secret=USER_KEY)
    assert own.code == "free_exhausted"
    assert "sua conta CLōD" in own.message and "meia-noite (UTC)" in own.message
    assert "3 vídeos" in own.message and "outra chave na mesma conta" in own.message
    # O Retry-After do CLōD, quando presente, é respeitado.
    with_header = clod_video._error_from_response(_response(402, payload, {"retry-after": "3600"}))
    assert with_header.retry_after == 3600.0
    # 402 insufficient_quota por saldo (sem falar de vídeos grátis) mantém a mensagem de créditos.
    balance = clod_video._error_from_response(_response(
        402, {"error": {"code": "insufficient_quota", "message": "Insufficient balance for this video"}},
    ))
    assert balance.code == "quota" and "sem créditos" in balance.message
    own_balance = clod_video._error_from_response(
        _response(402, {"error": {"code": "insufficient_quota", "message": "Insufficient balance for this video"}}),
        own_key=True,
    )
    assert own_balance.code == "quota" and "sua conta CLōD" in own_balance.message
    # Sem a menção a vídeos grátis, a mensagem cobre os dois casos (cota grátis do dia esgotada
    # ou conta sem créditos), orienta o usuário e mostra o texto original do CLōD.
    assert "por usuário CLōD" in own_balance.message
    assert "outro e-mail/login" in own_balance.message and "app.clod.io" in own_balance.message
    assert 'Detalhe informado pelo CLōD: "Insufficient balance for this video"' in own_balance.message
    # A mensagem do servidor (sem chave própria) continua sem o texto original do provedor.
    assert "Detalhe informado pelo CLōD" not in balance.message


def test_clod_free_limit_detection_accepts_variants_without_confusing_other_errors():
    variants = [
        "Free video limit reached",
        "You've reached the limit of 3 free videos per day",
        "Daily free video allowance exhausted",
        "Your free videos have been used up",
        "Out of free videos for today",
        "Today's free video allowance is unavailable because you used it",
    ]
    for text in variants:
        err = clod_video._error_from_response(_response(
            402, {"error": {"code": "insufficient_quota", "message": text}},
        ))
        assert err.code == "free_exhausted", (text, err.code, err.message)
    # Cota grátis indisponível, verificação humana, capacidade e limite de requisições
    # continuam com os códigos próprios — não viram "cota grátis esgotada".
    unavailable = clod_video._error_from_response(_response(
        402, {"error": {"code": "free_allowance_unavailable",
                        "message": "Free video allowance is not available for this team right now"}},
    ))
    assert unavailable.code == "quota" and "não estão disponíveis" in unavailable.message
    human = clod_video._error_from_response(_response(
        402, {"error": {"code": "human_check_required",
                        "message": "Free video quota requires a human check"}},
    ))
    assert human.code == "quota" and "verificação única" in human.message
    # Mesmo com texto que pareça limite, o código específico do CLōD tem prioridade.
    unavailable_quota = clod_video._error_from_response(_response(
        402, {"error": {"code": "free_allowance_unavailable",
                        "message": "Free video quota is not available right now"}},
    ))
    assert unavailable_quota.code == "quota" and "não estão disponíveis" in unavailable_quota.message
    capacity = clod_video._error_from_response(_response(
        503, {"error": {"code": "model_at_capacity", "message": "The model has no free capacity for video"}},
    ))
    assert capacity.code == "unavailable" and "sobrecarregado" in capacity.message
    rate = clod_video._error_from_response(_response(
        429, {"error": {"code": "rate_limit_exceeded", "message": "Too many requests from your free video key"}},
    ))
    assert rate.code == "rate_limited"


def test_own_key_insufficient_quota_detail_is_redacted_and_endpoint_refunds_slot(tmp_path, clod_stub):
    from pathlib import Path

    raw = (
        "Insufficient balance for this video (estimated cost $0.2000). "
        f"Add credit to keep generating. key={USER_KEY}"
    )
    err = clod_video._error_from_response(_response(402, {
        "error": {"code": "insufficient_quota", "message": raw},
    }), own_key=True, secret=USER_KEY)
    assert err.code == "quota"
    assert USER_KEY not in err.message and USER_KEY not in (err.detail or "")
    assert "Add credit to keep generating" in err.message
    assert "3 vídeos grátis por dia por usuário CLōD" in err.message

    settings = make_settings(tmp_path)
    clod_stub["submit_error"] = err
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.112", 5000)) as client:
        created = client.post(
            "/api/videos", json={"prompt": "Cena com conta nova sem cota grátis ou créditos"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert created.status_code == 200, created.text
        failed = wait_video(client, created.json()["video"]["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "quota"
        message = failed["error"]["message"]
        assert "sua conta CLōD" in message and "por usuário CLōD" in message
        assert "Detalhe informado pelo CLōD" in message and "Insufficient balance" in message
        assert "outro e-mail/login" in message and "app.clod.io" in message
        assert USER_KEY not in str(failed)
        status = client.get("/api/status").json()
        assert status["video"]["own_today"] == 0 and status["video"]["own_remaining"] == 3
        assert status["services"]["video"]["state"] == "ok"
    # Só "free_exhausted" marca a conta como esgotada no dia; "quota" mantém o botão
    # disponível para tentar de novo depois de adicionar créditos ou trocar de conta CLōD.
    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "err.code === 'quota'" not in js


def test_clod_own_key_specific_permission_and_budget_errors():
    cases = {
        "insufficient_scope": ("auth", "não tem permissão"),
        "model_not_allowed": ("auth", "modelo de vídeo"),
        "ip_not_allowed": ("auth", "IPs permitidos"),
        "budget_exceeded": ("quota", "sandbox"),
        "apikey_budget_exceeded": ("quota", "orçamento"),
        "project_budget_exceeded": ("quota", "orçamento"),
        "free_allowance_unavailable": ("quota", "sua conta CLōD"),
        "human_check_required": ("quota", "verificação única"),
    }
    for code, (expected_code, expected_text) in cases.items():
        res = _response(403 if expected_code == "auth" else 402, {
            "error": {"code": code, "message": f"raw message with {USER_KEY}"},
        })
        err = clod_video._error_from_response(res, own_key=True, secret=USER_KEY)
        assert err.code == expected_code, code
        assert expected_text in err.message, (code, err.message)
        assert USER_KEY not in err.message and USER_KEY not in (err.detail or ""), code
        assert "raw message" not in err.message
    # Sem chave própria, os mesmos códigos continuam com as mensagens do servidor.
    server_scope = clod_video._error_from_response(_response(403, {"error": {"code": "insufficient_scope"}}))
    assert server_scope.code == "auth" and "credencial" in server_scope.message


def test_video_with_user_key_quota_exhausted_from_real_api_refunds_slot_and_keeps_server_ok(tmp_path, clod_stub):
    settings = make_settings(tmp_path)
    clod_stub["submit_error"] = clod_video._error_from_response(_response(402, {
        "error": {
            "code": "insufficient_quota",
            "message": "Your free videos for today are used up (they reset at midnight UTC). Insufficient balance for this video.",
        },
    }), own_key=True, secret=USER_KEY)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.107", 5000)) as client:
        created = client.post(
            "/api/videos", json={"prompt": "Cena com a cota grátis do dia já usada"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert created.status_code == 200, created.text
        failed = wait_video(client, created.json()["video"]["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "free_exhausted"
        assert "sua conta CLōD" in failed["error"]["message"]
        assert "meia-noite (UTC)" in failed["error"]["message"]
        assert USER_KEY not in str(failed)
        status = client.get("/api/status").json()
        assert status["video"]["own_today"] == 0 and status["video"]["own_remaining"] == 3
        assert status["video"]["global_today"] == 0
        assert status["services"]["video"]["state"] == "ok"


def test_video_own_quota_is_per_key_and_new_key_is_not_blocked_by_old_key(tmp_path, clod_stub):
    settings = make_settings(tmp_path, daily_video_requests_per_user=1, daily_video_requests_global=1)
    other_key = "clod-outra-conta-0987654321-abcdefghijklmnopqrstuvwxyz-zyxwvutsrq"
    third_key = "clod-terceira-chave-1122334455-abcdefghijklmnopqrstuvwxyz-qwerty"
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.108", 5000)) as client:
        first = client.post(
            "/api/videos", json={"prompt": "Vídeo com a primeira chave"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert first.status_code == 200, first.text
        assert wait_video(client, first.json()["video"]["id"])["status"] == "ok"

        blocked = client.post(
            "/api/videos", json={"prompt": "Outro vídeo com a mesma chave"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert blocked.status_code == 429
        err = blocked.json()["error"]
        assert err["code"] == "daily_video_limit_user"
        assert "Esta chave" in err["message"] and "outra chave na mesma conta" in err["message"]
        assert len(clod_stub["submitted"]) == 1

        # Chave nova de outra conta CLōD não herda o contador local da chave anterior
        # (quem limita a cota real da conta é o próprio CLōD).
        second = client.post(
            "/api/videos", json={"prompt": "Vídeo com a segunda chave"},
            headers={"X-Clod-Key": other_key},
        )
        assert second.status_code == 200, second.text
        assert wait_video(client, second.json()["video"]["id"])["status"] == "ok"
        assert clod_stub["submitted"][-1]["api_key"] == other_key

        status = client.get("/api/status").json()
        assert status["video"]["own_today"] == 2
        with sqlite3.connect(settings.db_path) as conn:
            rows = conn.execute("SELECT scope FROM api_requests WHERE kind = 'video_own'").fetchall()
            blob = " ".join(str(row[0]) for row in rows)
        assert {row[0] for row in rows} == {
            clod_video.api_key_fingerprint(USER_KEY, settings.secret_key),
            clod_video.api_key_fingerprint(other_key, settings.secret_key),
        }
        assert all(len(str(row[0])) == 32 for row in rows)
        assert USER_KEY not in blob and other_key not in blob

        # Chave nova da MESMA conta CLōD: em vez de ser barrada pelo contador local,
        # a tentativa chega ao CLōD, que recusa a cota grátis da conta e devolve o erro certo.
        clod_stub["submit_error"] = clod_video._error_from_response(_response(402, {
            "error": {
                "code": "insufficient_quota",
                "message": (
                    "Your free videos for today are used up (they reset at midnight UTC). "
                    "Insufficient balance for this video."
                ),
            },
        }), own_key=True, secret=third_key)
        third = client.post(
            "/api/videos", json={"prompt": "Vídeo com a terceira chave"},
            headers={"X-Clod-Key": third_key},
        )
        assert third.status_code == 200, third.text
        failed = wait_video(client, third.json()["video"]["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "free_exhausted"
        assert "sua conta CLōD" in failed["error"]["message"]
        assert "por usuário CLōD" in failed["error"]["message"]
        assert "outro e-mail/login" in failed["error"]["message"]
        assert "outra chave na mesma conta" in failed["error"]["message"]
        assert clod_stub["submitted"][-1]["api_key"] == third_key
        assert third_key not in str(failed)
        # A vaga reservada é devolvida quando o CLōD recusa a cota.
        assert client.get("/api/status").json()["video"]["own_today"] == 2


def test_frontend_own_key_uses_free_exhausted_and_not_local_own_remaining():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "app.js").read_text(encoding="utf-8")
    # Só a cota grátis esgotada marca a conta como esgotada no dia; erros de orçamento/saldo não.
    assert "err.code === 'free_exhausted'" in js
    assert "err.code === 'quota'" not in js
    # O contador local agregado de /api/status não bloqueia a geração com chave própria.
    assert ".own_remaining" not in js
    # A marca de esgotado usa v2 e a marca v1 (gravada pela versão antiga em qualquer erro de cota)
    # é removida ao carregar a conexão, para não manter um bloqueio falso após a atualização.
    assert "jarvis.clodExhausted.v2:" in js
    assert "jarvis.clodExhausted.v1:" in js
    assert "removeItem(CLOD_EXHAUSTED_LEGACY_PREFIX" in js
    # A cota grátis do servidor esgotada no CLōD também fica marcada no dia (backend + navegador)
    # para o painel não mostrar "3 de 3 restante(s)" após o SQLite efêmero do Render reiniciar.
    assert "jarvis.serverVideoExhausted.v1:" in js
    assert "server_exhausted_today" in js
    assert "setServerExhausted(true)" in js
    assert "Cota grátis de hoje do servidor esgotada no CLōD" in js
    # Com o servidor esgotado no dia, não mostrar "ao gerar novamente, uma nova tentativa é feita".
    assert "!own && !serverExhausted && svc && svc.state === 'degraded'" in js
    # A cota grátis é por usuário CLōD (login), não por chave, e a orientação cita outra conta
    # (outro e-mail/login) ou créditos no CLōD.
    html = (Path(__file__).resolve().parents[1] / "static" / "index.html").read_text(encoding="utf-8")
    assert "por usuário CLōD" in js and "outro e-mail/login" in js
    assert "3 vídeos grátis por dia por usuário CLōD" in html
    assert "outro e-mail/login" in html


def test_video_tab_shows_unavailable_notice_until_reactivated():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / "static" / "index.html").read_text(encoding="utf-8")
    # A aba Vídeos mostra só o aviso; o estúdio completo fica no HTML (para reativar depois)
    # dentro de #videoStudio com hidden, sem perder a lógica já existente do frontend.
    assert 'id="videoUnavailable"' in html
    assert "Esta aba não está disponível" in html
    assert "o Daniel irá avisar vocês" in html
    assert 'id="videoStudio" hidden' in html
    assert html.index('id="videoUnavailable"') < html.index('id="videoStudio" hidden')
    assert html.index('id="videoStudio" hidden') < html.index('id="videoForm"')
    css = (root / "static" / "css" / "style.css").read_text(encoding="utf-8")
    assert ".video-unavailable" in css


def test_interrupted_video_refunds_reserved_quota_after_restart(tmp_path, clod_stub):
    from app.config import utc_day_start
    from app.security import client_id_from_cookie

    settings = make_settings(tmp_path, daily_video_requests_per_user=1)
    scope = clod_video.api_key_fingerprint(USER_KEY, settings.secret_key)
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.109", 5000)) as client:
        client.get("/api/status")
        client_cookie = client.cookies.get("jarvis_client")
        client_id = client_id_from_cookie(client_cookie, settings.secret_key)
        assert client_id and client_cookie
        db = client.app.state.db
        ok, _, reservation_id = db.reserve_request(
            client_id, "video_own", since=utc_day_start(),
            per_user_limit=1, global_limit=None, scope=scope,
        )
        assert ok and reservation_id is not None
        stuck = db.add_video(
            client_id=client_id, prompt="Cena interrompida pelo reinício", provider="clod",
            model="clod/ltx-2p5", seconds=5, status="processing", request_id=reservation_id,
        )
        assert db.count_requests(client_id, "video_own", utc_day_start(), scope=scope) == 1
    # O novo processo marca o vídeo como interrompido e devolve a reserva ligada a ele.
    with TestClient(create_app(settings, fake_providers()), client=("203.0.113.109", 5000)) as client2:
        client2.cookies.set("jarvis_client", client_cookie)
        db2 = client2.app.state.db
        interrupted = db2.get_video(stuck["id"])
        assert interrupted["status"] == "failed" and interrupted["error_code"] == "interrupted"
        assert db2.count_requests(client_id, "video_own", utc_day_start(), scope=scope) == 0

        # A vaga devolvida pode ser usada de novo com a mesma chave no mesmo dia.
        retry = client2.post(
            "/api/videos", json={"prompt": "Nova tentativa depois do reinício"},
            headers={"X-Clod-Key": USER_KEY},
        )
        assert retry.status_code == 200, retry.text
        assert wait_video(client2, retry.json()["video"]["id"])["status"] == "ok"


def test_reserve_request_scope_separates_quota_per_key(tmp_path):
    from app.db import Database

    db = Database(tmp_path / "data" / "jarvis.db")
    since = time.time() - 10
    ok_a, _, _ = db.reserve_request(
        "cli", "video_own", since=since, per_user_limit=1, global_limit=None, scope="chave-a"
    )
    assert ok_a
    blocked_a, reason_a, _ = db.reserve_request(
        "cli", "video_own", since=since, per_user_limit=1, global_limit=None, scope="chave-a"
    )
    assert not blocked_a and reason_a == "user"
    ok_b, _, _ = db.reserve_request(
        "cli", "video_own", since=since, per_user_limit=1, global_limit=None, scope="chave-b"
    )
    assert ok_b
    assert db.count_requests("cli", "video_own", since, scope="chave-a") == 1
    assert db.count_requests("cli", "video_own", since, scope="chave-b") == 1
    assert db.count_requests("cli", "video_own", since) == 2
    assert db.count_requests_global("video_own", since) == 2
    # A chave em si nunca é usada como escopo/identificador no banco.
    assert clod_video.api_key_fingerprint(USER_KEY, "s" * 48) != USER_KEY
    assert len(clod_video.api_key_fingerprint(USER_KEY, "s" * 48)) == 32


def test_legacy_api_requests_scope_migration_keeps_old_rows_out_of_new_key_quota(tmp_path):
    from app.db import Database

    path = tmp_path / "data" / "jarvis.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE api_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "client_id TEXT NOT NULL, kind TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        conn.execute(
            "INSERT INTO api_requests (client_id, kind, created_at) VALUES (?, ?, ?)",
            ("cli", "video_own", time.time()),
        )
    db = Database(path)
    with sqlite3.connect(path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(api_requests)")}
    assert "scope" in columns
    # A reserva antiga (sem escopo) continua no uso geral, mas não bloqueia uma chave nova.
    assert db.count_requests("cli", "video_own", 0) == 1
    assert db.count_requests("cli", "video_own", 0, scope="chave-nova") == 0
    ok, _, _ = db.reserve_request(
        "cli", "video_own", since=0, per_user_limit=1, global_limit=None, scope="chave-nova"
    )
    assert ok
