"""Cliente HTTP do serviço de vídeo CLōD (API compatível com OpenAI, modelo gratuito LTX 2.5).

A chave do servidor (variável de ambiente ``CLOD_API_KEY``) nunca é registrada em logs
nem devolvida ao navegador. Opcionalmente, cada usuário pode conectar a própria conta
CLōD: a chave dele chega pelo cabeçalho ``X-Clod-Key``, é usada apenas nas chamadas
deste vídeo, em memória, e também nunca é persistida nem registrada em logs. A API é
assíncrona: o envio cria um trabalho, o acompanhamento consulta o estado e o arquivo
MP4 é baixado ao final.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from ..config import CLOD_KEY_MAX_CHARS, CLOD_KEY_MIN_CHARS, Settings
from ..security import sanitize_text

PROVIDER_NAME = "clod"
PROVIDER_DISPLAY = "CLōD"

USER_KEY_AUTH_MESSAGE = (
    "A chave da sua conta CLōD foi recusada. Copie outra chave em app.clod.io/user/api-keys "
    "e conecte novamente na seção Vídeos."
)
FREE_EXHAUSTED_MESSAGE = (
    "Os vídeos grátis de hoje já foram usados. O limite é renovado à meia-noite (UTC)."
)
OWN_KEY_FREE_EXHAUSTED_MESSAGE = (
    "Os vídeos grátis de hoje da sua conta CLōD já foram usados (são 3 vídeos grátis por dia "
    "por usuário CLōD; gerar outra chave na mesma conta não renova a cota). O limite é renovado "
    "à meia-noite (UTC). Para gerar agora, use outra conta CLōD (outro e-mail/login) ou "
    "adicione créditos em app.clod.io."
)
# 402 insufficient_quota sem o texto de "vídeos grátis esgotados": o CLōD recusa a geração
# porque a conta está sem créditos e/ou a cota grátis do dia (por usuário CLōD) não está
# disponível. A mensagem cobre os dois casos e o detalhe original do CLōD é anexado depois.
OWN_KEY_INSUFFICIENT_QUOTA_MESSAGE = (
    "O CLōD recusou a geração: a sua conta CLōD está sem créditos ou os vídeos grátis de hoje "
    "já foram usados (são 3 vídeos grátis por dia por usuário CLōD, renovados à meia-noite UTC; "
    "gerar outra chave na mesma conta não renova a cota). Para gerar agora, use outra conta CLōD "
    "(outro e-mail/login) ou adicione créditos em app.clod.io."
)

# Mensagens específicas quando a chave usada é a da conta CLōD do próprio usuário.
_OWN_KEY_ERROR_MAP: dict[str, tuple[str, str]] = {
    "invalid_api_key": ("auth", USER_KEY_AUTH_MESSAGE),
    "insufficient_scope": (
        "auth",
        "A sua chave CLōD não tem permissão para gerar vídeos (chave somente leitura ou de "
        "faturamento). Gere uma chave com permissão de API (preset API ou Full) em "
        "app.clod.io/user/api-keys.",
    ),
    "model_not_allowed": (
        "auth",
        "A sua chave CLōD não permite usar o modelo de vídeo. Ajuste as restrições da chave em "
        "app.clod.io/user/api-keys ou gere outra chave.",
    ),
    "ip_not_allowed": (
        "auth",
        "A sua chave CLōD tem uma lista de IPs permitidos que não inclui o servidor do JARVIS. "
        "Remova a restrição de IP em app.clod.io/user/api-keys ou gere outra chave.",
    ),
    "budget_exceeded": (
        "quota",
        "A sua chave CLōD está sem orçamento para gerar vídeos agora (chaves sandbox têm "
        "orçamento $0). Gere uma chave comum em app.clod.io/user/api-keys.",
    ),
    "apikey_budget_exceeded": (
        "quota",
        "O orçamento diário ou mensal da sua chave CLōD foi atingido. Ajuste o orçamento em "
        "app.clod.io/user/api-keys ou aguarde a renovação.",
    ),
    "project_budget_exceeded": (
        "quota",
        "O orçamento diário ou mensal do projeto da sua chave CLōD foi atingido. Ajuste o "
        "orçamento em app.clod.io/user/api-keys ou aguarde a renovação.",
    ),
    "free_allowance_unavailable": (
        "quota",
        "Os vídeos grátis não estão disponíveis para a sua conta CLōD neste momento.",
    ),
    "human_check_required": (
        "quota",
        "A sua conta CLōD precisa de uma verificação única antes de liberar os vídeos grátis. "
        "Entre em app.clod.io para concluir.",
    ),
    "insufficient_quota": ("quota", OWN_KEY_INSUFFICIENT_QUOTA_MESSAGE),
    "no_team_context": (
        "auth",
        "A sua conta CLōD ainda não tem um time configurado para usar a API. Entre em "
        "app.clod.io, conclua a configuração da conta e tente conectar a chave novamente.",
    ),
    "team_not_found": (
        "auth",
        "O time vinculado à sua chave CLōD não foi encontrado. Entre em app.clod.io e gere "
        "uma nova chave.",
    ),
    "balance_unavailable": (
        "unavailable",
        "O CLōD não conseguiu consultar o saldo da sua conta agora. Tente novamente em instantes.",
    ),
    "model_not_found": (
        "auth",
        "O modelo de vídeo configurado no JARVIS não está disponível para a sua chave CLōD. "
        "Fale com o proprietário do JARVIS ou use uma chave da conta correta.",
    ),
}

# Mensagens seguras para o usuário final, por código de erro devolvido pela API.
_ERROR_MAP: dict[str, tuple[str, str]] = {
    "invalid_api_key": ("auth", "O serviço de vídeo recusou a credencial configurada no servidor."),
    "insufficient_quota": (
        "quota",
        "A conta do serviço de vídeo está sem créditos para gerar vídeos agora. "
        "Tente novamente quando a cota gratuita renovar.",
    ),
    "budget_exceeded": ("quota", "O serviço de vídeo não tem saldo disponível para gerar vídeos agora."),
    "free_allowance_unavailable": (
        "quota",
        "Os vídeos grátis não estão disponíveis para a conta do serviço de vídeo neste momento.",
    ),
    "human_check_required": (
        "quota",
        "O serviço de vídeo precisa de uma verificação única da conta antes de liberar os vídeos grátis.",
    ),
    "free_requests_exhausted": ("free_exhausted", FREE_EXHAUSTED_MESSAGE),
    "rate_limit_exceeded": (
        "rate_limited",
        "Muitas solicitações ao serviço de vídeo em pouco tempo. Aguarde alguns instantes e tente novamente.",
    ),
    "model_at_capacity": ("unavailable", "O serviço de vídeo está sobrecarregado agora. Tente novamente em instantes."),
    "content_policy_violation": (
        "content_policy",
        "A descrição foi recusada pelas regras de conteúdo do serviço de vídeo. Ajuste o texto e tente novamente.",
    ),
    "prompt_too_long": ("invalid", "A descrição do vídeo é muito longa para o serviço de vídeo."),
}

_DEFAULT_QUOTA_MESSAGE = "A conta do serviço de vídeo está sem créditos para gerar vídeos agora."


class ClodVideoError(Exception):
    """Falha normalizada do serviço de vídeo (mensagem segura para o usuário)."""

    def __init__(self, code: str, message: str, *, retry_after: float | None = None,
                 http_status: int | None = None, detail: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.http_status = http_status
        self.detail = detail


def normalize_api_key(value: Any) -> str | None:
    """Valida o formato da chave de API do CLōD (texto visível, sem espaços internos)."""
    if not isinstance(value, str):
        return None
    key = value.strip()
    if not (CLOD_KEY_MIN_CHARS <= len(key) <= CLOD_KEY_MAX_CHARS):
        return None
    if not all(0x21 <= ord(ch) <= 0x7E for ch in key):
        return None
    return key


def api_key_fingerprint(api_key: str, secret: str = "") -> str:
    """Impressão digital estável da chave (HMAC-SHA256), usada só para contar a cota diária.

    A chave em si nunca é persistida: o banco guarda apenas este identificador de 32 caracteres
    hexadecimais, que permite aplicar o limite de 3 vídeos/dia por chave/conta CLōD (trocar de
    chave não herda o contador da chave anterior e a mesma chave continua limitada em qualquer
    navegador). O prefixo separa esta finalidade dos cookies assinados que usam o mesmo segredo.
    """
    message = b"jarvis:clod-quota:v1:" + api_key.encode("utf-8")
    if secret:
        digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    else:
        digest = hashlib.sha256(message).hexdigest()
    return digest[:32]


def redact_secret(text: str, secret: str | None) -> str:
    """Remove qualquer ocorrência da chave de API de um texto antes de logar/exibir."""
    if secret and text and secret in text:
        return text.replace(secret, "[chave oculta]")
    return text


def _parse_json(res: httpx.Response) -> Any:
    try:
        return res.json()
    except (ValueError, json.JSONDecodeError):
        return None


def _retry_after(res: httpx.Response) -> float | None:
    raw = res.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


_FREE_LIMIT_CODES = frozenset({
    "free_requests_exhausted", "free_allowance_exhausted", "free_quota_exhausted",
})
# Códigos com significado próprio: mesmo que a mensagem cite "free/vídeos", não são cota
# grátis do dia esgotada.
_NON_FREE_LIMIT_CODES = frozenset({
    "free_allowance_unavailable", "human_check_required", "model_at_capacity",
    "budget_exceeded", "apikey_budget_exceeded", "project_budget_exceeded", "invalid_api_key",
})
# Trechos (em inglês, como o CLōD responde) que indicam cota grátis do dia esgotada.
_FREE_LIMIT_PHRASES = (
    "free videos for today", "free video for today", "free video limit", "free videos limit",
    "daily free video", "daily free videos", "free daily video", "free daily videos",
    "free video quota", "free videos quota", "free video allowance", "free videos allowance",
    "free allowance is used", "free allowance was used", "free allowance has been used",
    "free allowance exhausted", "free allowance is exhausted", "free quota", "free usage limit",
    "used all your free", "used all of your free", "used up your free", "out of free videos",
    "no more free videos",
)
_FREE_LIMIT_WORDS_RE = re.compile(
    r"\b(used up|used all|exhaust\w*|reached|hit|spent|gone|ran out|run out|no more|"
    r"exceeded|reset|limit|limits|quota)\b"
)


def _free_video_limit_hit(raw_code: str, raw_message: str) -> bool:
    """True quando o CLōD recusa o vídeo porque a cota grátis do dia da conta acabou.

    O CLōD não usa um texto único: pode responder 429 ``free_requests_exhausted`` ou, como
    observado na API real, 402 ``insufficient_quota`` com mensagens como "Your free videos for
    today are used up" / "free video limit reached". A detecção considera o código e o texto
    (em inglês) para a recusa não cair na mensagem genérica de "sem créditos". Mensagens de
    "free capacity" (modelo sobrecarregado) e de cota grátis indisponível/verificação humana
    ficam de fora e continuam com os códigos próprios.
    """
    code = (raw_code or "").strip().lower()
    if code in _FREE_LIMIT_CODES:
        return True
    if code in _NON_FREE_LIMIT_CODES:
        return False
    lowered = " ".join((raw_message or "").lower().split())
    if not lowered or "capacity" in lowered:
        return False
    # "unavailable"/"not available" sem palavra de esgotamento é indisponibilidade da cota
    # grátis (código free_allowance_unavailable), não cota do dia usada.
    if ("unavailable" in lowered or "not available" in lowered) and not re.search(
        r"\b(used|exhaust\w*|reached|spent|ran out|run out|no more|reset|exceeded)\b", lowered
    ):
        return False
    if any(phrase in lowered for phrase in _FREE_LIMIT_PHRASES):
        return True
    return "free" in lowered and bool(re.search(r"\bvideos?\b", lowered)) and bool(
        _FREE_LIMIT_WORDS_RE.search(lowered)
    )


def _raw_error(
    res: httpx.Response, secret: str | None = None
) -> tuple[str, str, str, float | None]:
    """Extrai (código, mensagem, detalhe sanitizado, retry_after) sem confiar no corpo."""
    body = _parse_json(res)
    error: dict[str, Any] = {}
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        error = body["error"]
    elif isinstance(body, dict) and body.get("detail"):
        error = {"message": str(body.get("detail"))}
    raw_code = redact_secret(str(error.get("code") or ""), secret)
    raw_message = redact_secret(str(error.get("message") or ""), secret)
    detail = sanitize_text(f"{res.status_code} {raw_code}: {raw_message}", 240)
    return raw_code, raw_message, detail, _retry_after(res)


def _error_from_response(
    res: httpx.Response, *, own_key: bool = False, secret: str | None = None
) -> ClodVideoError:
    raw_code, raw_message, detail, retry_after = _raw_error(res, secret)
    if _free_video_limit_hit(raw_code, raw_message):
        if retry_after is None:
            retry_after = max(1.0, 86400.0 - (time.time() % 86400.0))
        message = OWN_KEY_FREE_EXHAUSTED_MESSAGE if own_key else FREE_EXHAUSTED_MESSAGE
        return ClodVideoError(
            "free_exhausted", message, retry_after=retry_after, http_status=res.status_code, detail=detail
        )
    if own_key and raw_code in _OWN_KEY_ERROR_MAP:
        code, message = _OWN_KEY_ERROR_MAP[raw_code]
        if raw_code == "insufficient_quota" and raw_message:
            # Mostra o texto original do CLōD (já sem a chave, sanitizado) para diferenciar
            # "acabaram os vídeos grátis de hoje" de "sem saldo" e permitir conferir no painel.
            original = sanitize_text(raw_message, 200)
            if original:
                message = f'{message} Detalhe informado pelo CLōD: "{original}".'
        return ClodVideoError(code, message, retry_after=retry_after, http_status=res.status_code, detail=detail)
    if raw_code in _ERROR_MAP:
        code, message = _ERROR_MAP[raw_code]
        return ClodVideoError(code, message, retry_after=retry_after, http_status=res.status_code, detail=detail)
    lowered = raw_message.lower()
    if "content_policy" in raw_code or "content policy" in lowered or "safety" in lowered:
        code, message = _ERROR_MAP["content_policy_violation"]
        return ClodVideoError(code, message, http_status=res.status_code, detail=detail)
    if res.status_code in (401, 403):
        message = USER_KEY_AUTH_MESSAGE if own_key else _ERROR_MAP["invalid_api_key"][1]
        return ClodVideoError("auth", message, http_status=res.status_code, detail=detail)
    if res.status_code == 402:
        return ClodVideoError("quota", _DEFAULT_QUOTA_MESSAGE, http_status=res.status_code, detail=detail)
    if res.status_code == 429:
        return ClodVideoError(
            "rate_limited",
            "O serviço de vídeo limitou as solicitações agora. Aguarde alguns instantes e tente novamente.",
            retry_after=retry_after or 30.0, http_status=res.status_code, detail=detail,
        )
    if res.status_code >= 500:
        return ClodVideoError(
            "unavailable", "O serviço de vídeo está indisponível agora. Tente novamente em instantes.",
            http_status=res.status_code, detail=detail,
        )
    return ClodVideoError(
        "invalid", "O serviço de vídeo recusou a solicitação. Ajuste a descrição e tente novamente.",
        http_status=res.status_code, detail=detail,
    )


def _auth_headers(
    settings: Settings, *, api_key: str | None = None, idempotency_key: str | None = None
) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key or settings.clod_api_key}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


async def submit_video(
    settings: Settings, *, prompt: str, idempotency_key: str,
    image: str | None = None, api_key: str | None = None, timeout: float = 45.0,
) -> dict[str, Any]:
    """Cria o trabalho de geração de vídeo e devolve o objeto do trabalho.

    ``image`` é opcional (quadro inicial em data URI ou URL) e ativa o modo
    imagem-para-vídeo do LTX 2.5, usado para continuar a história a partir do
    último quadro da cena anterior. ``api_key`` é a chave opcional da conta CLōD
    do próprio usuário; quando ausente, usa a chave do servidor.
    """
    url = settings.clod_base_url.rstrip("/") + "/videos"
    payload: dict[str, Any] = {
        "model": settings.clod_video_model,
        "prompt": prompt,
        "seconds": int(settings.clod_video_seconds),
    }
    if image:
        payload["image"] = image
    own_key = bool(api_key)
    key = api_key or settings.clod_api_key
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.post(
                url, json=payload,
                headers={**_auth_headers(settings, api_key=api_key, idempotency_key=idempotency_key),
                         "Content-Type": "application/json"},
            )
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo demorou para responder ao enviar a solicitação. Tente novamente.",
            detail="timeout ao enviar o vídeo",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível conectar ao serviço de vídeo. Tente novamente.",
            detail=sanitize_text(redact_secret(str(exc), key), 160),
        ) from exc
    if res.status_code >= 400:
        raise _error_from_response(res, own_key=own_key, secret=key)
    data = _parse_json(res)
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not data["id"].strip():
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo respondeu de forma inesperada. Tente novamente.",
            http_status=res.status_code, detail="resposta sem id de vídeo",
        )
    return data


async def fetch_video(
    settings: Settings, job_id: str, *, api_key: str | None = None, timeout: float = 30.0
) -> dict[str, Any]:
    """Consulta o estado atual do trabalho de vídeo."""
    url = settings.clod_base_url.rstrip("/") + "/videos/" + quote(job_id, safe="")
    own_key = bool(api_key)
    key = api_key or settings.clod_api_key
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(url, headers=_auth_headers(settings, api_key=api_key))
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo demorou para responder. Tentando novamente…",
            detail="timeout ao consultar o vídeo",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível conectar ao serviço de vídeo. Tentando novamente…",
            detail=sanitize_text(redact_secret(str(exc), key), 160),
        ) from exc
    if res.status_code >= 400:
        if res.status_code == 404:
            raise ClodVideoError(
                "not_found", "O vídeo não foi encontrado no serviço de vídeo.",
                http_status=404, detail="trabalho não encontrado",
            )
        raise _error_from_response(res, own_key=own_key, secret=key)
    data = _parse_json(res)
    if not isinstance(data, dict):
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo respondeu de forma inesperada. Tentando novamente…",
            http_status=res.status_code, detail="resposta inválida ao consultar o vídeo",
        )
    return data


async def download_video(
    settings: Settings, job_id: str, *, api_key: str | None = None, timeout: float = 180.0
) -> bytes:
    """Baixa o arquivo do vídeo concluído (rota autenticada; não depende do link assinado de 24 h)."""
    url = settings.clod_base_url.rstrip("/") + "/videos/" + quote(job_id, safe="") + "/content"
    own_key = bool(api_key)
    key = api_key or settings.clod_api_key
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(url, headers=_auth_headers(settings, api_key=api_key))
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O serviço de vídeo demorou para entregar o arquivo. Tente novamente.",
            detail="timeout ao baixar o vídeo",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível baixar o vídeo do serviço de vídeo. Tente novamente.",
            detail=sanitize_text(redact_secret(str(exc), key), 160),
        ) from exc
    if res.status_code >= 400:
        raise _error_from_response(res, own_key=own_key, secret=key)
    return res.content


async def validate_api_key(settings: Settings, api_key: str, *, timeout: float = 15.0) -> bool:
    """Confere no CLōD se a chave do usuário é aceita, sem gerar vídeo nem consumir cota.

    Retorna ``True`` quando a chave autentica e pode usar vídeos e ``False`` quando o CLōD
    a recusa como inválida (401). Quando a chave autentica mas está restrita (403/402 de
    permissão, IP, orçamento ou preset), levanta ``ClodVideoError('key_restricted', ...)``
    com uma mensagem específica para o usuário corrigir a chave. Falhas de rede, limite de
    tentativas e respostas inesperadas levantam ``ClodVideoError`` para o chamador avisar
    que não foi possível validar agora.
    """
    key = normalize_api_key(api_key)
    if not key:
        return False
    url = settings.clod_base_url.rstrip("/") + "/videos?limit=1"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(url, headers={"Authorization": f"Bearer {key}"})
    except httpx.TimeoutException as exc:
        raise ClodVideoError(
            "unavailable", "O CLōD demorou para responder ao validar a chave. Tente novamente.",
            detail="timeout ao validar a chave do usuário",
        ) from exc
    except httpx.HTTPError as exc:
        raise ClodVideoError(
            "unavailable", "Não foi possível conectar ao CLōD para validar a chave. Tente novamente.",
            detail=sanitize_text(redact_secret(str(exc), key), 160),
        ) from exc
    if res.status_code == 200:
        data = _parse_json(res)
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            return True
        raise ClodVideoError(
            "unavailable", "O CLōD respondeu de forma inesperada ao validar a chave. Tente novamente.",
            http_status=res.status_code, detail="resposta inesperada ao validar a chave",
        )
    if res.status_code == 401:
        return False
    if res.status_code in (402, 403, 429):
        raw_code, raw_message, detail, retry_after = _raw_error(res, key)
        # Cota grátis do dia esgotada não invalida a chave: a geração mostra a mensagem certa.
        if _free_video_limit_hit(raw_code, raw_message):
            return True
        if res.status_code == 429:
            err = _error_from_response(res, own_key=True, secret=key)
            raise err
        if raw_code in _OWN_KEY_ERROR_MAP:
            kind, message = _OWN_KEY_ERROR_MAP[raw_code]
            if raw_code == "invalid_api_key":
                return False
            # Erro temporário do CLōD (ex.: saldo ilegível agora) não é culpa da chave.
            if kind == "unavailable":
                raise ClodVideoError(
                    "unavailable", message, retry_after=retry_after,
                    http_status=res.status_code, detail=detail,
                )
            raise ClodVideoError(
                "key_restricted", message, retry_after=retry_after,
                http_status=res.status_code, detail=detail,
            )
        if res.status_code == 403:
            raise ClodVideoError(
                "key_restricted",
                "O CLōD recusou esta chave para gerar vídeos. Confira as permissões e restrições "
                "da chave em app.clod.io/user/api-keys (use uma chave com permissão de API) ou "
                "gere outra chave.",
                retry_after=retry_after, http_status=res.status_code, detail=detail,
            )
    err = _error_from_response(res, own_key=True, secret=key)
    if err.code == "rate_limited":
        raise err
    raise ClodVideoError(
        "unavailable", "O CLōD não conseguiu validar a chave agora. Tente novamente em instantes.",
        http_status=res.status_code, detail=err.detail,
    )
