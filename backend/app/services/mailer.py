"""Outgoing email over SMTP (any provider: Postmark, Resend, SES, Mailgun...).

Without SMTP_HOST (development only: the production guard refuses to start without
it) the message is written to the server log so the flow can be tested locally.
"""
import asyncio
import smtplib
import ssl
from email.message import EmailMessage

import structlog

from app.core.config import settings

log = structlog.get_logger(__name__)


def _send(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.smtp_from, to, subject
    message.set_content(body)
    context = ssl.create_default_context()
    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=20) as smtp:
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
        return
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        smtp.starttls(context=context)  # never send credentials or reset links in clear text
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)


async def send_email(to: str, subject: str, body: str) -> bool:
    if not settings.smtp_host:
        log.warning("email_not_configured_logged_instead", to=to, subject=subject, body=body)
        return False
    try:
        await asyncio.to_thread(_send, to, subject, body)
        return True
    except Exception as exc:  # noqa: BLE001 - reported to the caller as not sent; never leaks to the user
        log.error("email_send_failed", to=to, subject=subject, error=str(exc))
        return False
