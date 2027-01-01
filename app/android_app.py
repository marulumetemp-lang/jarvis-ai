"""Aplicativo Android do JARVIS (Trusted Web Activity): metadados, Asset Links e APK.

O app Android é um invólucro TWA gerado pelo Bubblewrap que abre o próprio site
do JARVIS em tela cheia dentro do Chrome. Nada de segredo fica aqui: a impressão
digital abaixo é a do certificado público de assinatura do APK, usada apenas no
Digital Asset Links (``/.well-known/assetlinks.json``) para o Chrome esconder a
barra de endereço. A chave privada de assinatura fica fora do repositório.
"""
from __future__ import annotations

import hashlib
import html
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import STATIC_DIR

ANDROID_PACKAGE_NAME = "com.daniel.jarvisai"
ANDROID_APP_VERSION = "1.0.0"
ANDROID_MIN_SDK = 24  # Android 7.0
ANDROID_APK_FILENAME = f"jarvis-ai-android-{ANDROID_APP_VERSION}.apk"
ANDROID_APK_PATH = STATIC_DIR / "download" / "jarvis-ai-android.apk"
ANDROID_APK_URL = "/download/android"

# Impressão digital SHA-256 do certificado público de assinatura (não é segredo).
# Pode ser sobrescrita por ANDROID_ASSETLINKS_FINGERPRINTS (lista separada por vírgula).
ANDROID_CERT_SHA256 = (
    "B5:74:20:B6:1D:FD:9F:4B:37:21:63:5E:D7:D8:FC:FE:"
    "B8:27:1D:C0:6D:12:77:5D:6D:71:F7:40:53:AE:F9:71"
)

APK_MEDIA_TYPE = "application/vnd.android.package-archive"


def assetlink_fingerprints() -> list[str]:
    """Impressões digitais aceitas no Digital Asset Links (certificado do APK)."""
    raw = os.environ.get("ANDROID_ASSETLINKS_FINGERPRINTS", "").strip()
    values = [part.strip().upper() for part in raw.split(",") if part.strip()]
    return values or [ANDROID_CERT_SHA256]


def assetlinks() -> list[dict[str, Any]]:
    """Conteúdo de ``/.well-known/assetlinks.json`` (Digital Asset Links)."""
    return [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": ANDROID_PACKAGE_NAME,
                "sha256_cert_fingerprints": assetlink_fingerprints(),
            },
        }
    ]


def format_bytes(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB".replace(".", ",")
    if size >= 1024:
        return f"{size / 1024:.0f} KB".replace(".", ",")
    return f"{size} B"


@lru_cache(maxsize=4)
def _file_info(path_str: str, mtime_ns: int, size: int) -> tuple[str, int]:
    # mtime_ns e size entram na chave do cache: o hash é recalculado se o arquivo mudar.
    digest = hashlib.sha256()
    with open(path_str, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest(), size


def apk_info(path: Path | None = None) -> dict[str, Any] | None:
    """Informações públicas do APK (versão, tamanho e SHA-256) ou None se ausente."""
    apk_path = path or ANDROID_APK_PATH
    try:
        stat = apk_path.stat()
    except OSError:
        return None
    if not apk_path.is_file() or stat.st_size <= 0:
        return None
    sha256, size = _file_info(str(apk_path), stat.st_mtime_ns, stat.st_size)
    return {
        "version": ANDROID_APP_VERSION,
        "filename": ANDROID_APK_FILENAME,
        "size": size,
        "size_label": format_bytes(size),
        "sha256": sha256,
        "path": apk_path,
    }


def render_app_page(template: str, info: dict[str, Any] | None) -> str:
    """Preenche a página ``/app`` com os dados reais do APK publicado."""
    values = {
        "{{APK_VERSION}}": html.escape(ANDROID_APP_VERSION),
        "{{APK_SIZE}}": html.escape(info["size_label"] if info else "em breve"),
        "{{APK_SHA256}}": html.escape(info["sha256"] if info else "APK em preparação"),
        "{{APK_FILENAME}}": html.escape(ANDROID_APK_FILENAME),
        "{{ANDROID_PACKAGE}}": html.escape(ANDROID_PACKAGE_NAME),
        "{{ANDROID_MIN_SDK}}": str(ANDROID_MIN_SDK),
        "{{CERT_SHA256}}": html.escape(ANDROID_CERT_SHA256),
        "{{APK_URL}}": ANDROID_APK_URL,
    }
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace(key, value)
    return rendered


def apk_exists() -> bool:
    return apk_info() is not None
