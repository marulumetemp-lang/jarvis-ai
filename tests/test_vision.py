"""Testes do upload de imagens e da análise por visão no chat."""
from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.gemini import GeminiProvider
from app.providers.openai_compat import OpenAICompatProvider
from conftest import FAKE_JPEG, FAKE_PNG, FakeProvider

FAKE_GIF = b"GIF89a" + b"\x00" * 40


def _data_url(data: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def _upload(client: TestClient, data: bytes = FAKE_PNG, mime: str = "image/png", name: str = "foto.png"):
    return client.post("/api/uploads", json={"image_base64": _data_url(data, mime), "file_name": name})


def test_upload_rejects_non_images_and_bad_base64(make_client):
    client = make_client()

    bad_b64 = client.post("/api/uploads", json={"image_base64": "!!!not-base64!!!"})
    assert bad_b64.status_code == 422
    assert bad_b64.json()["error"]["code"] == "invalid_image"

    gif = client.post("/api/uploads", json={"image_base64": _data_url(FAKE_GIF, "image/gif"), "file_name": "a.gif"})
    assert gif.status_code == 422
    assert gif.json()["error"]["code"] == "unsupported_image"

    bad_prefix = client.post("/api/uploads", json={"image_base64": "data:text/plain;base64,aGVsbG8="})
    assert bad_prefix.status_code == 422

    empty = client.post("/api/uploads", json={"image_base64": "aGVsbG8="})
    assert empty.status_code == 422


def test_upload_respects_size_limit(tmp_path):
    settings = Settings(
        access_code="certo", secret_key="k" * 48, data_dir=tmp_path / "data",
        max_upload_bytes=100 * 1024,
    )
    providers = [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=True)]
    with TestClient(create_app(settings, providers)) as client:
        assert client.post("/api/auth/login", json={"code": "certo"}).status_code == 200
        big = FAKE_PNG + b"\x00" * (120 * 1024)
        res = _upload(client, big, name="grande.png")
        assert res.status_code == 413
        assert res.json()["error"]["code"] == "image_too_large"
        assert "imagem menor" in res.json()["error"]["message"]

        # o upload pequeno continua funcionando e o corpo maior que 64 KB é aceito nessa rota
        ok = _upload(client, FAKE_PNG + b"\x00" * (70 * 1024), name="ok.png")
        assert ok.status_code == 200


def test_upload_storage_budget_prunes_oldest(tmp_path):
    settings = Settings(
        access_code="certo", secret_key="k" * 48, data_dir=tmp_path / "data",
        max_upload_storage_bytes=len(FAKE_PNG),
    )
    providers = [FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=True)]
    with TestClient(create_app(settings, providers)) as client:
        assert client.post("/api/auth/login", json={"code": "certo"}).status_code == 200
        first = _upload(client, FAKE_PNG, name="primeira.png").json()["upload"]
        second = _upload(client, FAKE_PNG, name="segunda.png").json()["upload"]
        # o orçamento cabe só no upload mais recente; o mais antigo é removido (registro + arquivo)
        assert client.get(first["url"]).status_code == 404
        assert client.get(second["url"]).status_code == 200
        assert not (settings.uploads_dir / f"{first['id']}.png").exists()
        assert (settings.uploads_dir / f"{second['id']}.png").exists()


def test_upload_and_vision_chat_flow(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=True)
    client = make_client([provider])

    up = _upload(client, FAKE_JPEG, "image/jpeg", "minha-foto.jpg")
    assert up.status_code == 200, up.text
    upload = up.json()["upload"]
    assert len(upload["id"]) == 32
    assert upload["mime"] == "image/jpeg"
    assert upload["file_name"] == "minha-foto.jpg"
    assert upload["size_bytes"] == len(FAKE_JPEG)
    assert upload["url"] == f"/api/uploads/{upload['id']}/file"

    raw = client.get(upload["url"])
    assert raw.status_code == 200
    assert raw.content == FAKE_JPEG
    assert raw.headers["content-type"] == "image/jpeg"
    assert "inline" in raw.headers["content-disposition"]

    res = client.post("/api/chat", json={"message": "O que aparece nesta imagem?", "image_id": upload["id"]})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["user_message"]["image"] == {"id": upload["id"], "url": upload["url"]}
    last = provider.last_messages[-1]
    assert last["role"] == "user"
    assert last["content"] == "O que aparece nesta imagem?"
    assert last["images"] == [{"mime": "image/jpeg", "data": FAKE_JPEG}]

    conv_id = data["conversation"]["id"]
    detail = client.get(f"/api/conversations/{conv_id}").json()
    assert detail["messages"][0]["image"] == {"id": upload["id"], "url": upload["url"]}
    assert detail["messages"][1]["image"] is None

    # pergunta seguinte sem imagem: o histórico reenvia a imagem recente ao provedor
    res2 = client.post("/api/chat", json={"message": "E qual é a cor predominante?", "conversation_id": conv_id})
    assert res2.status_code == 200
    with_images = [m for m in provider.last_messages if m.get("images")]
    assert len(with_images) == 1
    assert with_images[0]["images"][0]["data"] == FAKE_JPEG
    assert provider.last_messages[-1] == {"role": "user", "content": "E qual é a cor predominante?"}


def test_image_upload_is_private_per_client(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=True)
    owner = make_client([provider])
    other = make_client([provider])

    upload = _upload(owner).json()["upload"]
    assert owner.get(upload["url"]).status_code == 200
    assert other.get(upload["url"]).status_code == 404
    denied = other.post("/api/chat", json={"message": "Veja esta imagem", "image_id": upload["id"]})
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "upload_not_found"
    assert provider.calls == []


def test_chat_with_missing_image_id_returns_not_found(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=True)
    client = make_client([provider])
    res = client.post("/api/chat", json={"message": "Analise", "image_id": "a" * 32})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "upload_not_found"
    assert provider.calls == []


def test_image_uses_only_vision_capable_provider(make_client):
    text_only = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=False)
    vision = FakeProvider("openai", "OpenAI", chat_model="gpt-vision", supports_vision=True)
    client = make_client([text_only, vision])

    upload = _upload(client).json()["upload"]
    res = client.post("/api/chat", json={"message": "Descreva a imagem", "image_id": upload["id"]})
    assert res.status_code == 200, res.text
    assistant = res.json()["assistant_message"]
    assert assistant["provider"] == "openai"
    assert assistant["model"] == "gpt-vision"
    assert text_only.calls == []  # provedor sem visão nem é chamado
    assert len(vision.calls) == 1
    assert vision.last_messages[-1]["images"][0]["data"] == FAKE_PNG


def test_image_without_any_vision_provider_returns_clear_error(make_client):
    text_only = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=False)
    client = make_client([text_only])

    upload = _upload(client).json()["upload"]
    res = client.post("/api/chat", json={"message": "Descreva a imagem", "image_id": upload["id"]})
    assert res.status_code == 503
    error = res.json()["error"]
    assert error["code"] == "vision_not_configured"
    assert "aceita imagens" in error["message"]
    assert text_only.calls == []

    # mensagem só de texto continua funcionando normalmente
    ok = client.post("/api/chat", json={"message": "Olá"})
    assert ok.status_code == 200


def test_message_with_image_id_still_validates_text(make_client):
    provider = FakeProvider("gemini", "Google Gemini", chat_model="gemini-fake", supports_vision=True)
    client = make_client([provider])
    upload = _upload(client).json()["upload"]
    res = client.post("/api/chat", json={"message": "   ", "image_id": upload["id"]})
    assert res.status_code == 422


def test_provider_multimodal_payloads():
    messages = [
        {"role": "user", "content": "Antes sem imagem"},
        {"role": "assistant", "content": "Certo"},
        {"role": "user", "content": "Descreva", "images": [{"mime": "image/png", "data": FAKE_PNG}]},
    ]
    # Gemini: texto + parte inline com os bytes reais da imagem
    parts = GeminiProvider._message_parts(messages[-1])
    assert len(parts) == 2
    assert parts[0].text == "Descreva"
    inline = parts[1].inline_data
    assert inline is not None and inline.mime_type == "image/png"
    data = inline.data
    if isinstance(data, str):
        data = base64.b64decode(data)
    assert bytes(data) == FAKE_PNG
    assert len(GeminiProvider._message_parts({"role": "user", "content": "só texto"})) == 1

    # OpenAI-compat: content em partes com data URL para a imagem
    plain = OpenAICompatProvider._message_content(messages[0])
    assert plain == "Antes sem imagem"
    rich = OpenAICompatProvider._message_content(messages[-1])
    assert rich[0] == {"type": "text", "text": "Descreva"}
    url = rich[1]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")
    assert base64.b64decode(url.split(",", 1)[1]) == FAKE_PNG
