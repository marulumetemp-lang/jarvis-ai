"""Modelos de entrada da API com validação estrita."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from .config import VIDEO_STORY_FRAME_MAX_CHARS
from .security import is_valid_email, normalize_text


class LoginRequest(BaseModel):
    code: str = Field(min_length=1, max_length=200)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    provider: str | None = Field(default=None, max_length=32, pattern=r"^[a-z0-9_-]+$")
    model: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9._:/\-]+$")
    image_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        cleaned = normalize_text(value)
        if not cleaned:
            raise ValueError("A mensagem não pode ficar vazia.")
        return cleaned

    @field_validator("provider", "model")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class UploadRequest(BaseModel):
    """Imagem enviada em base64 (aceita também data URL) para análise no chat."""

    image_base64: str = Field(min_length=16, max_length=15_000_000)
    file_name: str | None = Field(default=None, max_length=160)

    @field_validator("file_name")
    @classmethod
    def _clean_file_name(cls, value: str | None) -> str | None:
        cleaned = " ".join((value or "").replace("\\", "/").split("/")[-1].split())
        return cleaned[:120] or None


class ImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)

    @field_validator("prompt")
    @classmethod
    def _clean_prompt(cls, value: str) -> str:
        cleaned = normalize_text(value)
        if not cleaned:
            raise ValueError("A descrição da imagem não pode ficar vazia.")
        return cleaned


class VideoStoryRequest(BaseModel):
    """Contexto de uma história em cenas: a próxima cena continua a anterior."""

    id: str = Field(pattern=r"^[a-f0-9]{16,32}$")
    title: str = Field(min_length=1, max_length=120)
    scene_number: int | None = Field(default=None, ge=1, le=999)
    start_frame: str | None = Field(default=None, max_length=VIDEO_STORY_FRAME_MAX_CHARS)
    previous_scene: str | None = Field(default=None, max_length=1200)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = " ".join(normalize_text(value).split())
        if not cleaned:
            raise ValueError("O título da história não pode ficar vazio.")
        return cleaned[:80]

    @field_validator("previous_scene")
    @classmethod
    def _clean_previous_scene(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = normalize_text(value)
        return cleaned[:600] or None


class VideoRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    story: VideoStoryRequest | None = None

    @field_validator("prompt")
    @classmethod
    def _clean_prompt(cls, value: str) -> str:
        cleaned = normalize_text(value)
        if not cleaned:
            raise ValueError("A descrição do vídeo não pode ficar vazia.")
        return cleaned


class ClodKeyRequest(BaseModel):
    """Chave de API da conta CLōD do próprio usuário, validada ao conectar (não é persistida).

    O formato (16–1024 caracteres ASCII imprimíveis) é conferido no handler para responder
    ``400 invalid_clod_key``; aqui só evitamos corpos gigantes.
    """

    api_key: str = Field(max_length=8192)


class ConversationPatch(BaseModel):
    title: str = Field(min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("O título não pode ficar vazio.")
        return cleaned


class SupportRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=4000)
    email: str | None = Field(default=None, max_length=254)

    @field_validator("subject")
    @classmethod
    def _clean_subject(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        return normalize_text(value)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str | None) -> str | None:
        cleaned = (value or "").strip()
        if not cleaned:
            return None
        if not is_valid_email(cleaned):
            raise ValueError("Informe um e-mail válido ou deixe o campo vazio.")
        return cleaned
