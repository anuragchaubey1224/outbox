"""SMTP transport, aimed at Gmail with an app password."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings
from app.mail.provider import MailAuthError, MailError, MailProvider, SendResult

log = logging.getLogger(__name__)


class SMTPProvider(MailProvider):
    def __init__(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        self.host = host or settings.smtp_host
        self.port = port or settings.smtp_port
        self.username = username or settings.mail_address
        self.password = password or settings.mail_app_password

        if not self.username or not self.password:
            raise MailAuthError(
                "Mail is not configured. Set MAIL_ADDRESS and MAIL_APP_PASSWORD in .env.\n"
                "For Gmail: turn on 2-Step Verification, then create a 16-character app "
                "password at https://myaccount.google.com/apppasswords — your normal Google "
                "password will not work for SMTP."
            )

    @property
    def address(self) -> str:
        assert self.username
        return self.username

    def _connect(self) -> smtplib.SMTP:
        context = ssl.create_default_context()
        try:
            if self.port == 465:
                client: smtplib.SMTP = smtplib.SMTP_SSL(
                    self.host, self.port, timeout=30, context=context
                )
            else:
                client = smtplib.SMTP(self.host, self.port, timeout=30)
                client.ehlo()
                client.starttls(context=context)
                client.ehlo()
        except (OSError, smtplib.SMTPException) as exc:
            raise MailError(f"Could not reach {self.host}:{self.port} — {exc}") from exc

        try:
            assert self.username and self.password
            client.login(self.username, self.password)
        except smtplib.SMTPAuthenticationError as exc:
            client.close()
            raise MailAuthError(
                f"{self.host} rejected the sign-in for {self.username}. "
                "With Gmail this almost always means the app password is wrong, or 2-Step "
                "Verification is off so app passwords do not exist yet. "
                "Paste the 16 characters with no spaces."
            ) from exc
        except smtplib.SMTPException as exc:
            client.close()
            raise MailError(f"Sign-in failed: {exc}") from exc

        return client

    def check_credentials(self) -> None:
        client = self._connect()
        try:
            client.noop()
        finally:
            client.quit()

    def send(self, message: EmailMessage) -> SendResult:
        recipients = message.get_all("To") or []
        if not recipients:
            raise MailError("Message has no To: address.")

        client = self._connect()
        try:
            refused = client.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            raise MailError(f"The server refused the recipient: {exc.recipients}") from exc
        except smtplib.SMTPException as exc:
            raise MailError(f"Send failed: {exc}") from exc
        finally:
            client.quit()

        if refused:
            raise MailError(f"Not delivered to: {refused}")

        return SendResult(
            provider_message_id=message["Message-ID"],
            detail=f"accepted by {self.host} for {', '.join(recipients)}",
        )


class DryRunProvider(MailProvider):
    """Prints what would be sent and sends nothing. Used by `--dry-run`."""

    def __init__(self, address: str = "dry-run@localhost") -> None:
        self._address = address
        self.last_message: EmailMessage | None = None

    @property
    def address(self) -> str:
        return self._address

    def check_credentials(self) -> None:
        return None

    def send(self, message: EmailMessage) -> SendResult:
        self.last_message = message
        return SendResult(provider_message_id=message["Message-ID"], detail="dry run — not sent")
