"""Build the actual message that goes on the wire."""

from __future__ import annotations

import re
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid
from pathlib import Path

from app.db.models import utcnow
from app.schemas.profile import Profile


def attachment_filename(profile: Profile, role_title: str | None = None) -> str:
    """What the recruiter sees in their attachment list.

    'resume-ai-ml.pdf' tells them nothing and looks like a mail merge; their own
    download folder is full of files called resume.pdf.
    """
    name = re.sub(r"[^A-Za-z0-9]+", "_", profile.full_name).strip("_") or "Candidate"
    parts = [name, "Resume"]
    if role_title:
        role = re.sub(r"[^A-Za-z0-9]+", "_", role_title).strip("_")
        if role and len(role) <= 40:
            parts.insert(1, role)
    return "_".join(parts) + ".pdf"


def build_message(
    *,
    profile: Profile,
    to_email: str,
    to_name: str | None,
    subject: str,
    body: str,
    attachment: Path | None,
    attachment_as: str | None = None,
    from_address: str | None = None,
) -> EmailMessage:
    """One plain-text email with an optional PDF attached.

    Deliberately plain text, no HTML alternative: a single-part text mail from a personal
    address is the least likely shape to be filtered, and the body has no formatting to lose.
    """
    sender = from_address or str(profile.email)

    msg = EmailMessage()
    msg["From"] = formataddr((profile.full_name, sender))
    msg["To"] = formataddr((to_name, to_email)) if to_name else to_email
    msg["Subject"] = subject
    msg["Date"] = format_datetime(utcnow())

    # Our own Message-ID, so a reply's In-Reply-To can be traced back to this send.
    # Some providers replace it; the sender records both and Phase 4 matches on either.
    domain = sender.split("@", 1)[1] if "@" in sender else "localhost"
    msg["Message-ID"] = make_msgid(domain=domain)

    # Stated explicitly so a reply cannot be routed anywhere unexpected.
    msg["Reply-To"] = formataddr((profile.full_name, sender))

    msg.set_content(body)

    if attachment is not None:
        data = attachment.read_bytes()
        if not data:
            raise ValueError(f"{attachment} is empty — refusing to attach a zero-byte resume.")
        msg.add_attachment(
            data,
            maintype="application",
            subtype="pdf",
            filename=attachment_as or attachment.name,
        )

    return msg
