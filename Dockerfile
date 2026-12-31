# syntax=docker/dockerfile:1
# JARVIS AI — imagem de produção (um único processo Uvicorn)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY run.py docker-entrypoint.py ./

RUN useradd --create-home --uid 10001 jarvis \
    && mkdir -p /app/data \
    && chown -R jarvis:jarvis /app

# O contêiner inicia como root apenas para ajustar o dono do volume persistente
# (ex.: disco do Render montado em /app/data) e logo reduz privilégios para o
# usuário jarvis antes de executar o servidor. Veja docker-entrypoint.py.
# O SQLite, as imagens geradas e os cookies assinados vivem em /app/data.
# Em produção, monte um volume persistente nesse caminho.
ENV HOST=0.0.0.0 \
    PORT=8000 \
    JARVIS_DATA_DIR=/app/data

EXPOSE 8000
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, sys, urllib.request; port = os.environ.get('PORT', '8000'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["python", "/app/docker-entrypoint.py"]
CMD ["python", "run.py"]
