import logging
import smtplib
import ssl
from email.message import EmailMessage

from starlette.concurrency import run_in_threadpool

from app.core.config import settings


logger = logging.getLogger(__name__)


class EmailDeliveryError(RuntimeError):
    """Raised when an authentication email cannot be delivered."""


def _send_smtp_email(
    *,
    recipient: str,
    subject: str,
    body: str,
) -> None:
    """Deliver an email using the configured SMTP server."""

    if not settings.smtp_host:
        raise EmailDeliveryError("SMTP_HOST is not configured")

    message = EmailMessage()
    message["From"] = settings.email_from_address
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)

    username = settings.smtp_username
    password = (
        settings.smtp_password.get_secret_value()
        if settings.smtp_password is not None
        else None
    )

    if username and not password:
        raise EmailDeliveryError(
            "SMTP_PASSWORD is required when SMTP_USERNAME is configured"
        )

    if password and not username:
        raise EmailDeliveryError(
            "SMTP_USERNAME is required when SMTP_PASSWORD is configured"
        )

    try:
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=15,
                context=ssl.create_default_context(),
            ) as smtp:
                if username and password:
                    smtp.login(username, password)

                smtp.send_message(message)

        else:
            with smtplib.SMTP(
                settings.smtp_host,
                settings.smtp_port,
                timeout=15,
            ) as smtp:
                smtp.ehlo()

                if settings.smtp_use_starttls:
                    smtp.starttls(
                        context=ssl.create_default_context(),
                    )
                    smtp.ehlo()

                if username and password:
                    smtp.login(username, password)

                smtp.send_message(message)

    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError(
            "The configured email provider rejected the delivery"
        ) from exc
    if (
        settings.is_production
        and settings.smtp_port != 465
        and not settings.smtp_use_starttls
    ):
        raise EmailDeliveryError(
            "Production SMTP must use implicit TLS on port 465 "
            "or STARTTLS."
        )


async def send_auth_email(
    *,
    recipient: str,
    subject: str,
    body: str,
) -> None:
    """Deliver an authentication email without blocking the event loop."""

    if settings.email_delivery_mode == "console":
        if settings.is_production:
            raise EmailDeliveryError(
                "Console email delivery is forbidden in production"
            )

        # Development only: this makes local email flows usable before
        # configuring a real SMTP provider. Never use this mode in production.
        logger.warning(
            "DEVELOPMENT EMAIL — recipient=%s subject=%s\n%s",
            recipient,
            subject,
            body,
        )
        return

    await run_in_threadpool(
        _send_smtp_email,
        recipient=recipient,
        subject=subject,
        body=body,
    )