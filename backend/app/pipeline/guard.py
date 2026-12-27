"""Step 5 — refuse to send an email that lies, or that ignores the post's instructions.

Two layers: a cheap deterministic pass over mechanical failures, and one model call that
audits each claim against the profile. Anything in `blocking` stops the send.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.config import settings
from app.core.llm import Spend, parse_structured
from app.pipeline.prompts import VERIFY_SYSTEM
from app.schemas.draft import ClaimVerdict, EmailDraft, GuardIssue, GuardReport
from app.schemas.job_post import JobPost
from app.schemas.profile import Profile

# Leftover template scaffolding. Any of these reaching a recruiter is unrecoverable.
_PLACEHOLDER_RE = re.compile(
    r"\[(?:your|company|role|name|position|insert|x+)\b[^\]]*\]"
    r"|<(?:your|company|role|name|insert)\b[^>]*>"
    r"|\{\{[^}]+\}\}"
    r"|\bTBD\b|\bTODO\b|\bXYZ\b|\bABC Company\b|\bLorem ipsum\b",
    re.IGNORECASE,
)

_BANNED_PHRASES = [
    "hope this email finds you well",
    "hope this finds you well",
    "i am writing to express my keen interest",
    "i would be a great fit",
    "please find attached herewith",
    "i am confident that i would",
    "dear sir/madam",
    "dear sir or madam",
    "to whom it may concern",
]


class _Verification(BaseModel):
    verdicts: list[ClaimVerdict] = Field(default_factory=list)
    overall_note: str = Field(description="One sentence on the draft's factual grounding.")


def _mechanical_checks(post: JobPost, draft: EmailDraft, profile: Profile) -> list[GuardIssue]:
    issues: list[GuardIssue] = []
    blob = f"{draft.subject}\n{draft.body}"

    for match in _PLACEHOLDER_RE.finditer(blob):
        issues.append(
            GuardIssue(
                level="block",
                code="placeholder_left",
                message=f"Unfilled placeholder in the email: {match.group(0)!r}",
            )
        )

    lowered = blob.lower()
    for phrase in _BANNED_PHRASES:
        if phrase in lowered:
            issues.append(
                GuardIssue(
                    level="warn",
                    code="cliche",
                    message=f"Contains a filtered-out opener: {phrase!r}",
                )
            )

    if not draft.subject.strip():
        issues.append(GuardIssue(level="block", code="no_subject", message="Subject is empty."))

    # A dictated subject line is a hard requirement; recruiters filter on it.
    if post.required_subject_line:
        required = post.required_subject_line
        skeleton = re.sub(r"[<\[{][^>\]}]*[>\]}]", "", required)
        tokens = [t for t in re.split(r"[^A-Za-z0-9]+", skeleton) if len(t) > 2]
        subject_l = draft.subject.lower()
        missing = [t for t in tokens if t.lower() not in subject_l]
        if missing:
            issues.append(
                GuardIssue(
                    level="block",
                    code="subject_mismatch",
                    message=(
                        f"The post dictates the subject {required!r}, but the draft's subject "
                        f"{draft.subject!r} is missing: {', '.join(missing)}"
                    ),
                )
            )

    if profile.full_name.split()[0].lower() not in blob.lower():
        issues.append(
            GuardIssue(
                level="warn",
                code="name_absent",
                message="The candidate's name does not appear in the email.",
            )
        )

    for url, label in ((profile.github_url, "GitHub"), (profile.linkedin_url, "LinkedIn")):
        if url and url not in draft.body:
            issues.append(
                GuardIssue(
                    level="warn",
                    code="link_missing",
                    message=f"{label} link is not in the body.",
                )
            )

    words = len(draft.body.split())
    if words > 320:
        issues.append(
            GuardIssue(
                level="warn",
                code="too_long",
                message=f"Body is {words} words. Recruiters skim; aim under 200.",
            )
        )
    elif words < 50:
        issues.append(
            GuardIssue(level="warn", code="too_short", message=f"Body is only {words} words.")
        )

    for skipped in draft.instructions_skipped:
        issues.append(
            GuardIssue(
                level="warn",
                code="instruction_skipped",
                message=f"Instruction not satisfied: {skipped}",
            )
        )

    return issues


def guard(
    post: JobPost,
    draft: EmailDraft,
    profile: Profile,
    *,
    spend: Spend | None = None,
) -> GuardReport:
    issues = _mechanical_checks(post, draft, profile)
    verdicts: list[ClaimVerdict] = []

    if draft.claims_made:
        content = (
            "=== CANDIDATE FACTS ===\n"
            + profile.facts_block()
            + "\n\n=== CLAIMS MADE BY THE DRAFT ===\n"
            + "\n".join(f"{i + 1}. {c}" for i, c in enumerate(draft.claims_made))
            + "\n\n=== THE EMAIL BODY, for context ===\n"
            + draft.body
        )
        verification = parse_structured(
            step="verify",
            system=VERIFY_SYSTEM,
            content=content,
            output_model=_Verification,
            effort=settings.apply_effort_verify,
            cache_system=True,
            spend=spend,
        )
        verdicts = verification.verdicts

        for verdict in verdicts:
            if verdict.support == "unsupported":
                issues.append(
                    GuardIssue(
                        level="block",
                        code="unsupported_claim",
                        message=(
                            f"Not backed by your profile: {verdict.claim!r} "
                            f"— {verdict.evidence}"
                        ),
                    )
                )
            elif verdict.support == "partial":
                issues.append(
                    GuardIssue(
                        level="warn",
                        code="overstated_claim",
                        message=f"Overstated: {verdict.claim!r} — {verdict.evidence}",
                    )
                )
    else:
        issues.append(
            GuardIssue(
                level="warn",
                code="no_claims_listed",
                message="The drafter listed no claims, so nothing could be fact-checked.",
            )
        )

    report = GuardReport(ok=True, issues=issues, claim_verdicts=verdicts)
    report.ok = not report.blocking
    return report
