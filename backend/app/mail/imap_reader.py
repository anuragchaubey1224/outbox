"""Read incoming mail, so a reply can be noticed without anyone watching the inbox.

Uses stdlib imaplib rather than a client library: the job is narrow — list messages
since a date, pull their headers and plain-text body — and one fewer dependency handling
someone's mailbox credentials is worth the extra code.
"""

from __future__ import annotations

import email
import imaplib
import logging
import re
import ssl
from dataclasses import dataclass, field
from datetime import datetime
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime

from app.config import settings
from app.mail.provider import MailAuthError, MailError

log = logging.getLogger(__name__)

# Where a reply stops being the reply and starts being a copy of what we sent.
_QUOTE_MARKERS = [
    re.compile(r"^On .{10,80}\s+wrote:\s*$", re.IGNORECASE),
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.IGNORECASE),
    re.compile(r"^_{5,}\s*$"),
    re.compile(r"^From:\s*.+<.+@.+>\s*$", re.IGNORECASE),
    re.compile(r"^Sent from my \w+", re.IGNORECASE),
]


def _header(msg: Message, name: str) -> str:
    raw = msg.get(name)
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw))).strip()
    except (UnicodeDecodeError, LookupError, ValueError):
        return raw.strip()


def strip_quoted(body: str) -> str:
    """Drop the quoted history, keeping only what this person actually wrote.

    Without this the classifier reads our own application back to itself and happily
    reports that the recruiter is very interested in the role.
    """
    kept: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(">"):
            break
        if any(marker.match(stripped) for marker in _QUOTE_MARKERS):
            break
        kept.append(line)
    text = "\n".join(kept).strip()
    # Collapse the runs of blank lines mail clients leave behind.
    return re.sub(r"\n{3,}", "\n\n", text)


def _plain_body(msg: Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(
                part.get("Content-Disposition", "")
            ):
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    return payload.decode(charset, errors="replace")
        # No text part at all: fall back to HTML with the tags taken out.
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    html = payload.decode(charset, errors="replace")
                    return re.sub(r"<[^>]+>", " ", html)
        return ""

    payload = msg.get_payload(decode=True)
    if payload is None:
        return str(msg.get_payload())
    return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")


@dataclass
class IncomingMessage:
    message_id: str
    in_reply_to: str
    references: list[str] = field(default_factory=list)
    from_email: str = ""
    from_name: str = ""
    subject: str = ""
    body: str = ""
    received_at: datetime | None = None

    def refers_to(self, *message_ids: str | None) -> bool:
        """True if this message is threaded onto any of the given ids."""
        wanted = {m for m in message_ids if m}
        if not wanted:
            return False
        chain = {self.in_reply_to, *self.references}
        return bool(wanted & {c for c in chain if c})


class IMAPReader:
    def __init__(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        folder: str = "INBOX",
    ) -> None:
        self.host = host or settings.imap_host
        self.port = port or settings.imap_port
        self.username = username or settings.mail_address
        self.password = password or settings.mail_app_password
        self.folder = folder

        if not self.username or not self.password:
            raise MailAuthError("IMAP is not configured — no mailbox address or app password.")

    def _connect(self) -> imaplib.IMAP4_SSL:
        try:
            client = imaplib.IMAP4_SSL(
                self.host, self.port, ssl_context=ssl.create_default_context(), timeout=30
            )
        except (OSError, imaplib.IMAP4.error) as exc:
            raise MailError(f"Could not reach {self.host}:{self.port} — {exc}") from exc

        try:
            assert self.username and self.password
            client.login(self.username, self.password)
        except imaplib.IMAP4.error as exc:
            try:
                client.logout()
            except Exception:  # noqa: BLE001 — already failing, nothing to salvage
                pass
            raise MailAuthError(
                f"{self.host} rejected the sign-in for {self.username}. For Gmail, IMAP has "
                "to be enabled in Settings, and the app password must be the 16-character one."
            ) from exc
        return client

    def check_credentials(self) -> None:
        client = self._connect()
        try:
            status, _ = client.select(self.folder, readonly=True)
            if status != "OK":
                raise MailError(f"Mailbox '{self.folder}' could not be opened.")
        finally:
            client.logout()

    def messages_since(self, since: datetime, *, limit: int = 200) -> list[IncomingMessage]:
        """Every message in the folder received on or after `since`.

        IMAP's SINCE has day granularity, so this over-fetches slightly and the caller
        filters precisely — better than missing a reply that arrived earlier the same day.
        """
        client = self._connect()
        try:
            status, _ = client.select(self.folder, readonly=True)
            if status != "OK":
                raise MailError(f"Mailbox '{self.folder}' could not be opened.")

            criterion = f'(SINCE "{since.strftime("%d-%b-%Y")}")'
            status, data = client.search(None, criterion)
            if status != "OK":
                raise MailError(f"IMAP search failed: {status}")

            ids = (data[0] or b"").split()
            if not ids:
                return []
            ids = ids[-limit:]  # newest, if the window is wide

            out: list[IncomingMessage] = []
            for msg_id in ids:
                status, payload = client.fetch(msg_id, "(RFC822)")
                if status != "OK" or not payload:
                    continue
                raw = next(
                    (p[1] for p in payload if isinstance(p, tuple) and isinstance(p[1], bytes)),
                    None,
                )
                if raw is None:
                    continue
                out.append(self._parse(email.message_from_bytes(raw)))
            return out
        finally:
            try:
                client.close()
            except imaplib.IMAP4.error:
                pass
            client.logout()

    @staticmethod
    def _parse(msg: Message) -> IncomingMessage:
        name, addr = parseaddr(_header(msg, "From"))
        try:
            received = parsedate_to_datetime(msg.get("Date", "")) if msg.get("Date") else None
        except (TypeError, ValueError):
            received = None

        refs = [r for r in re.findall(r"<[^>]+>", msg.get("References", "") or "")]

        return IncomingMessage(
            message_id=(msg.get("Message-ID") or "").strip(),
            in_reply_to=(msg.get("In-Reply-To") or "").strip(),
            references=refs,
            from_email=addr.lower(),
            from_name=name,
            subject=_header(msg, "Subject"),
            body=strip_quoted(_plain_body(msg)),
            received_at=received,
        )
