"""The mail transport seam.

Phase 2 ships SMTP with a Gmail app password because it needs no Google review and no
weekly re-authorisation. Gmail API OAuth can be added behind this interface later without
touching the send path.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage


class MailError(RuntimeError):
    """Transport failed. The message did not go out."""


class MailAuthError(MailError):
    """Credentials were rejected — nothing will send until they are fixed."""


@dataclass
class SendResult:
    provider_message_id: str | None
    detail: str


class MailProvider(ABC):
    @property
    @abstractmethod
    def address(self) -> str:
        """The address mail will appear to come from."""

    @abstractmethod
    def check_credentials(self) -> None:
        """Raise MailAuthError if we could not sign in. Sends nothing."""

    @abstractmethod
    def send(self, message: EmailMessage) -> SendResult:
        """Deliver the message, or raise MailError."""
