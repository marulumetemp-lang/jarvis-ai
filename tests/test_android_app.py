"""Testes do PWA e do aplicativo Android (TWA): manifest, ícones, Asset Links, página /app e APK."""
from __future__ import annotations

import hashlib
import json
import re
import struct

from fastapi.testclient import TestClient

from app import android_app
from app.config import Settings
from app.main import create_app
from conftest import FakeProvider

FINGERPRINT_RE = re.compile(r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "arquivo não é PNG"
    assert data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


def test_manifest_is_valid_pwa_with_icons(make_client):
    client = make_client(login=False)
    res = client.get("/manifest.webmanifest")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/manifest+json")
    manifest = json.loads(res.text)
    assert manifest["name"].startswith("JARVIS AI")
    assert manifest["short_name"] == "JARVIS AI"
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] == "#050506" and manifest["background_color"] == "#050506"
    assert manifest["lang"] == "pt-BR"
    icons = manifest["icons"]
    by_src = {icon["src"]: icon for icon in icons}
    assert by_src["/static/img/icon-192.png"]["sizes"] == "192x192"
    assert by_src["/static/img/icon-512.png"]["sizes"] == "512x512"
    assert by_src["/static/img/icon-maskable-512.png"]["purpose"] == "maskable"
    assert {icon.get("purpose") for icon in icons} >= {"any", "maskable"}
    for icon in icons:
        img = client.get(icon["src"])
        assert img.status_code == 200, icon
        assert img.headers["content-type"].startswith("image/png")
        assert f"{_png_size(img.content)[0]}x{_png_size(img.content)[1]}" == icon["sizes"]
    touch = client.get("/static/img/apple-touch-icon.png")
    assert touch.status_code == 200 and _png_size(touch.content) == (180, 180)


def test_assetlinks_publish_android_package_and_certificate(make_client, monkeypatch):
    client = make_client(login=False)
    monkeypatch.delenv("ANDROID_ASSETLINKS_FINGERPRINTS", raising=False)
    res = client.get("/.well-known/assetlinks.json")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/json")
    data = res.json()
    assert isinstance(data, list) and len(data) == 1
    entry = data[0]
    assert entry["relation"] == ["delegate_permission/common.handle_all_urls"]
    target = entry["target"]
    assert target["namespace"] == "android_app"
    assert target["package_name"] == "com.daniel.jarvisai"
    assert target["sha256_cert_fingerprints"] == [android_app.ANDROID_CERT_SHA256]
    assert all(FINGERPRINT_RE.match(fp) for fp in target["sha256_cert_fingerprints"])
    # Digitais extras (ex.: certificado da Play Store) podem ser adicionadas por ambiente.
    extra = "aa:" + ":".join(["00"] * 31)
    monkeypatch.setenv("ANDROID_ASSETLINKS_FINGERPRINTS", extra + ", " + android_app.ANDROID_CERT_SHA256.lower())
    custom = client.get("/.well-known/assetlinks.json").json()[0]["target"]["sha256_cert_fingerprints"]
    assert custom[0] == extra.upper() and custom[1] == android_app.ANDROID_CERT_SHA256


def test_app_page_is_public_and_follows_csp(make_client):
    client = make_client(login=False)
    res = client.get("/app")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    csp = res.headers["content-security-policy"]
    assert "manifest-src 'self'" in csp
    html = res.text
    assert "Baixar APK" in html and "/download/android" in html
    assert "{{" not in html and "}}" not in html
    assert "Trusted Web Activity" in html and "Bubblewrap" in html
    assert android_app.ANDROID_CERT_SHA256 in html
    assert android_app.ANDROID_PACKAGE_NAME in html
    # Página compatível com a CSP restritiva: sem scripts/estilos inline.
    assert "style=" not in html
    assert "<script>" not in html
    assert "/static/css/app.css?v=" in html
    assert "/static/js/app-page.js?v=" in html
    # A página inicial aponta para o manifest, para o ícone da Apple e para a página do app.
    index = client.get("/")
    assert '<link rel="manifest" href="/manifest.webmanifest">' in index.text
    assert 'rel="apple-touch-icon"' in index.text
    assert 'href="/app"' in index.text
    assert "Baixar app Android" in index.text
    assert "Baixar o app para Android" in index.text


def test_apk_info_handles_missing_empty_and_small_files(tmp_path):
    android_app._file_info.cache_clear()
    assert android_app.apk_info(tmp_path / "nao-existe.apk") is None
    empty = tmp_path / "vazio.apk"
    empty.write_bytes(b"")
    assert android_app.apk_info(empty) is None
    sample = tmp_path / "amostra.apk"
    payload = b"PK\x03\x04conteudo-de-teste"
    sample.write_bytes(payload)
    info = android_app.apk_info(sample)
    assert info is not None
    assert info["sha256"] == hashlib.sha256(payload).hexdigest()
    assert info["size"] == len(payload)
    assert info["filename"] == android_app.ANDROID_APK_FILENAME
    assert info["version"] == "1.0.0"
    assert android_app.format_bytes(1536 * 1024) == "1,5 MB"
    assert android_app.format_bytes(900 * 1024) == "900 KB"
    assert android_app.format_bytes(512) == "512 B"
    template = (android_app.STATIC_DIR / "app.html").read_text(encoding="utf-8")
    missing = android_app.render_app_page(template, None)
    assert "APK em preparação" in missing and "{{" not in missing
    rendered = android_app.render_app_page(template, info)
    assert info["sha256"] in rendered and "{{" not in rendered


def test_apk_route_returns_friendly_404_when_missing(make_client, monkeypatch, tmp_path):
    client = make_client(login=False)
    monkeypatch.setattr(android_app, "ANDROID_APK_PATH", tmp_path / "sem-apk.apk")
    android_app._file_info.cache_clear()
    res = client.get("/download/android")
    assert res.status_code == 404
    body = res.json()
    assert body["error"]["code"] == "apk_not_found"
    assert "ainda não está disponível" in body["error"]["message"]


def test_apk_download_serves_verified_file(make_client):
    client = make_client(login=False)
    apk_path = android_app.ANDROID_APK_PATH
    assert apk_path.is_file(), "o APK do app Android precisa estar em static/download/"
    expected = apk_path.read_bytes()
    assert expected[:4] == b"PK\x03\x04", "APK assinado deve ser um arquivo ZIP"
    android_app._file_info.cache_clear()
    info = android_app.apk_info()
    assert info is not None
    assert info["sha256"] == hashlib.sha256(expected).hexdigest()
    res = client.get("/download/android")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/vnd.android.package-archive"
    assert "attachment" in res.headers["content-disposition"]
    assert android_app.ANDROID_APK_FILENAME in res.headers["content-disposition"]
    assert res.headers["x-checksum-sha256"] == info["sha256"]
    assert res.content == expected
    page = client.get("/app")
    assert info["sha256"] in page.text
    assert info["size_label"] in page.text
    assert info["filename"] in page.text


def test_android_routes_are_public_with_google_login_required(tmp_path):
    settings = Settings(
        access_code="",
        open_access=False,
        secret_key="s" * 48,
        data_dir=tmp_path / "data",
        google_client_id="cid-de-teste.apps.googleusercontent.com",
        google_client_secret="segredo-de-teste",
        google_redirect_uri="https://jarvis.example/api/auth/google/callback",
        google_login_required=True,
        max_retries_per_candidate=0,
        retry_delay_seconds=0.0,
        rate_limit_per_minute=50,
    )
    with TestClient(create_app(settings, providers=[FakeProvider("gemini")]), client=("203.0.113.90", 5000)) as client:
        # A API continua protegida pelo login, mas as páginas públicas do app ficam acessíveis.
        assert client.get("/api/status").status_code == 401
        assert client.get("/manifest.webmanifest").status_code == 200
        assert client.get("/.well-known/assetlinks.json").status_code == 200
        assert client.get("/app").status_code == 200
        apk = client.get("/download/android")
        assert apk.status_code == 200
        assert apk.headers["content-type"] == "application/vnd.android.package-archive"
        assert "no-cache" in apk.headers["cache-control"]
