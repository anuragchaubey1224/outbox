"""Rendering for Telegram messages.

Everything user- or post-derived goes through esc(): a company called "A <b> Co" or a
post containing an angle bracket would otherwise break HTML parse mode, and Telegram
rejects the whole message rather than the offending tag.
"""

from __future__ import annotations

from html import escape

from app.db.models import Application, Reply
from app.pipeline.run import ApplicationPackage
from app.pipeline.send import SendDecision

KIND_LABEL = {
    "interview_invite": "🎯 Interview invite",
    "assignment": "📝 Assignment",
    "interested_needs_info": "💬 Wants more info",
    "rejection": "❌ Rejection",
    "auto_acknowledgement": "📬 Auto-acknowledgement",
    "out_of_office": "🏖 Out of office",
    "not_about_application": "📎 Not about an application",
    "unclear": "❓ Unclear",
}


def esc(value: object) -> str:
    return escape(str(value if value is not None else ""), quote=False)


def draft_message(pkg: ApplicationPackage, record: Application, decision: SendDecision) -> str:
    post = pkg.post
    assert pkg.draft and pkg.choice

    lines = [
        f"<b>{esc(post.role_title or 'Role not stated')}</b>"
        + (f" · {esc(post.company)}" if post.company else ""),
        f"to <code>{esc(record.recipient_email)}</code>",
        "",
        f"<b>Subject:</b> {esc(pkg.draft.subject)}",
        "",
        f"<blockquote expandable>{esc(pkg.draft.body)}</blockquote>",
        "",
        f"📎 {esc(record.attachment_name)} · match {pkg.choice.match_score:.0%}",
    ]

    if pkg.choice.gaps:
        lines.append(f"⚠️ not evidenced: {esc(', '.join(pkg.choice.gaps))}")

    warnings = pkg.guard_report.warnings if pkg.guard_report else []
    for issue in warnings[:4]:
        lines.append(f"• {esc(issue.message)}")

    if pkg.validation.primary and pkg.validation.primary.needs_confirmation:
        lines.append("")
        lines.append("‼️ <b>The address was reconstructed, not read outright. Check it.</b>")

    lines.append("")
    lines.append(f"<i>sent today: {decision.sends_today}/{decision.cap}</i>")
    return "\n".join(lines)


def blocked_message(reason: str) -> str:
    return f"🚫 <b>Not drafted</b>\n\n{esc(reason)}"


def sent_message(record: Application) -> str:
    return (
        f"✅ <b>Sent</b> to <code>{esc(record.recipient_email)}</code>\n"
        f"{esc(record.role_title or 'role')}"
        + (f" · {esc(record.company)}" if record.company else "")
        + f"\n<i>application #{record.id}</i>"
    )


def reply_notification(reply: Reply, record: Application) -> str:
    label = KIND_LABEL.get(reply.kind, reply.kind)
    lines = [
        f"{label}",
        f"<b>{esc(record.company or reply.from_email)}</b>"
        + (f" · {esc(record.role_title)}" if record.role_title else ""),
        "",
        esc(reply.summary),
    ]
    if reply.matched_by == "sender":
        lines.append("")
        lines.append("<i>matched by sender address, not by threading</i>")

    if reply.suggested_reply:
        lines += ["", "<b>Suggested reply</b>",
                  f"<blockquote expandable>{esc(reply.suggested_reply)}</blockquote>"]

    analysis = reply.analysis_json
    if analysis:
        import json

        try:
            data = json.loads(analysis)
        except ValueError:
            data = {}
        unanswerable = data.get("cannot_answer") or []
        if unanswerable:
            lines += ["", "<b>Only you can answer these</b>"]
            lines += [f"• {esc(q)}" for q in unanswerable[:5]]

    return "\n".join(lines)
