"""What a recruiter's reply means, and what to say back."""

from typing import Literal

from pydantic import BaseModel, Field

ReplyKind = Literal[
    "interview_invite",
    "interested_needs_info",
    "assignment",
    "rejection",
    "auto_acknowledgement",
    "out_of_office",
    "not_about_application",
    "unclear",
]

Urgency = Literal["high", "medium", "low"]


class ReplyAnalysis(BaseModel):
    kind: ReplyKind = Field(
        description=(
            "What this reply is. 'auto_acknowledgement' for no-reply receipts and ATS "
            "confirmations, 'assignment' when they set a task or test, "
            "'not_about_application' when it has nothing to do with the application."
        )
    )
    summary: str = Field(
        description=(
            "One sentence, under 120 characters, written to be read on a phone "
            "notification. Lead with what changed, not with pleasantries."
        )
    )
    urgency: Urgency = Field(
        description=(
            "'high' when a date, deadline or interview slot is on the table. 'low' for "
            "automated receipts and rejections."
        )
    )
    action_required: bool = Field(
        description="Whether the candidate has to do or decide something."
    )

    questions_asked: list[str] = Field(
        default_factory=list,
        description="Every question the sender asked, one per item, in their own terms.",
    )
    deadline: str | None = Field(
        default=None, description="Any date, time or deadline stated, as written."
    )

    suggested_reply: str = Field(
        description=(
            "A plain-text reply the candidate could send as-is: answers what was asked "
            "using only the candidate facts, and asks nothing the sender already answered. "
            "Empty string when no reply is warranted (rejections, automated receipts)."
        )
    )
    reply_claims: list[str] = Field(
        default_factory=list,
        description=(
            "Every factual assertion the suggested reply makes about the candidate, one "
            "per item. Audited against the profile exactly like the original email."
        ),
    )
    cannot_answer: list[str] = Field(
        default_factory=list,
        description=(
            "Questions the candidate facts do not settle — availability on a specific "
            "date, an opinion, a preference, a number not recorded. The draft must leave "
            "these to the human rather than inventing an answer."
        ),
    )
