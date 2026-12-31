"""Ponto de entrada do JARVIS AI.

Uso local:      python run.py            (http://127.0.0.1:8000)
Produção:       HOST=0.0.0.0 PORT=8000 python run.py
"""
from __future__ import annotations

import os

import uvicorn

from app.main import create_app


def main() -> None:
    host = (os.getenv("HOST") or "127.0.0.1").strip()
    port = int(os.getenv("PORT") or "8000")
    proxy_headers = (os.getenv("PROXY_HEADERS") or "").strip().lower() in ("1", "true", "yes", "on")
    forwarded_allow_ips = (os.getenv("FORWARDED_ALLOW_IPS") or "127.0.0.1").strip()
    app = create_app()
    uvicorn.run(
        app,
        host=host,
        port=port,
        proxy_headers=proxy_headers,
        forwarded_allow_ips=forwarded_allow_ips if proxy_headers else None,
        log_level=(os.getenv("LOG_LEVEL") or "info").strip().lower(),
    )


if __name__ == "__main__":
    main()
