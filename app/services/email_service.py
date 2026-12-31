"""Envio real de e-mail de suporte via SMTP (ex.: Gmail com Senha de App)."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from ..config import Settings
from ..security import sanitize_text


def send_support_email(
    settings: Settings, *, ticket_id: int, subject: str, message: str, user_email: str | None
) -> tuple[bool, str | None]:
    """Tenta enviar o e-mail. Retorna (enviado, erro).

    Só retorna enviado=True depois que o servidor SMTP aceita a mensagem.
    """
    if not settings.email_configured:
        return False, "not_configured"

    sender = settings.smtp_from or settings.smtp_user
    msg = EmailMessage()
    msg["Subject"] = f"[JARVIS AI · Suporte #{ticket_id}] {subject}"
    msg["From"] = sender
    msg["To"] = settings.support_to_email
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="jarvis.local")
    if user_email:
        msg["Reply-To"] = user_email
    body_lines = [
        "Nova mensagem recebida pelo formulário de suporte do JARVIS AI.",
        "",
        f"Ticket: #{ticket_id}",
        f"Assunto: {subject}",
        f"E-mail para resposta: {user_email or 'não informado'}",
        f"Data (UTC): {formatdate(usegmt=True)}",
        "",
        "Mensagem:",
        message,
        "",
        "--",
        "Enviado automaticamente pelo JARVIS AI.",
    ]
    msg.set_content("\n".join(body_lines))

    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds,
                                  context=ssl.create_default_context()) as smtp:
                smtp.ehlo()
                if settings.smtp_user and settings.smtp_password:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                refused = smtp.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as smtp:
                smtp.ehlo()
                if settings.smtp_use_tls:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                if settings.smtp_user and settings.smtp_password:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                refused = smtp.send_message(msg)
        if refused:
            return False, "destinatário recusado pelo servidor SMTP"
        return True, None
    except Exception as exc:  # noqa: BLE001 - erro registrado de forma sanitizada
        return False, sanitize_text(f"{type(exc).__name__}: {exc}", 200)
