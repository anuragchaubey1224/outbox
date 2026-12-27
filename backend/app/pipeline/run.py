"""The pipeline, end to end — everything short of actually sending.

Returns one object carrying the extraction, the validation verdict, the resume choice,
the draft and the guard report, so a UI (CLI, Telegram, web) only has to render it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.config import settings
from app.core.llm import Spend
from app.core.profile_store import load_profile, resume_path
from app.pipeline.draft import draft_email
from app.pipeline.extract import extract
from app.pipeline.guard import guard
from app.pipeline.match import match_resume
from app.pipeline.validate import ValidationReport, validate
from app.schemas.draft import EmailDraft, GuardReport, ResumeChoice
from app.schemas.job_post import JobPost
from app.schemas.profile import Profile


@dataclass
class ApplicationPackage:
    """Everything a human needs to decide 'send' or 'no'."""

    post: JobPost
    validation: ValidationReport
    profile: Profile
    spend: Spend = field(default_factory=Spend)

    choice: ResumeChoice | None = None
    draft: EmailDraft | None = None
    attachment: Path | None = None
    guard_report: GuardReport | None = None

    stopped_at: str | None = None
    stop_reason: str | None = None

    @property
    def ready_to_send(self) -> bool:
        return (
            self.stopped_at is None
            and self.draft is not None
            and self.guard_report is not None
            and self.guard_report.ok
            and self.validation.can_proceed
        )

    @property
    def needs_confirmation(self) -> bool:
        """True when a human must eyeball the recipient before it goes out."""
        if not settings.require_confirm_new_recipient:
            return False
        return self.validation.primary is not None and self.validation.primary.needs_confirmation


def run_pipeline(
    source: str | Path | list[Path],
    *,
    note: str | None = None,
    extra_instruction: str | None = None,
    profile: Profile | None = None,
) -> ApplicationPackage:
    spend = Spend()
    profile = profile or load_profile()

    post = extract(source, note=note, spend=spend)
    validation = validate(post, min_confidence=settings.min_extraction_confidence)

    pkg = ApplicationPackage(post=post, validation=validation, profile=profile, spend=spend)

    if not validation.can_proceed:
        pkg.stopped_at = "validate"
        pkg.stop_reason = "; ".join(validation.blockers) or "Validation failed."
        return pkg

    pkg.choice = match_resume(post, profile, spend=spend)
    pkg.attachment = resume_path(profile, pkg.choice.resume_id)

    pkg.draft = draft_email(
        post, profile, pkg.choice, spend=spend, extra_instruction=extra_instruction
    )
    pkg.guard_report = guard(post, pkg.draft, profile, spend=spend)

    if not pkg.guard_report.ok:
        pkg.stopped_at = "guard"
        pkg.stop_reason = "; ".join(i.message for i in pkg.guard_report.blocking)

    return pkg


def redraft_from_extraction(
    post: JobPost,
    profile: Profile,
    *,
    extra_instruction: str | None = None,
) -> ApplicationPackage:
    """Rebuild a draft from an extraction we already have.

    Pressing "rewrite" should not pay for the screenshot to be read again — the
    extraction is the expensive, stable part, and re-reading it could also produce a
    different address than the one the human already approved.
    """
    from app.pipeline.draft import draft_email
    from app.pipeline.guard import guard
    from app.pipeline.match import match_resume

    spend = Spend()
    validation = validate(post, min_confidence=settings.min_extraction_confidence)
    pkg = ApplicationPackage(post=post, validation=validation, profile=profile, spend=spend)

    if not validation.can_proceed:
        pkg.stopped_at = "validate"
        pkg.stop_reason = "; ".join(validation.blockers) or "Validation failed."
        return pkg

    pkg.choice = match_resume(post, profile, spend=spend)
    pkg.attachment = resume_path(profile, pkg.choice.resume_id)
    pkg.draft = draft_email(
        post, profile, pkg.choice, spend=spend, extra_instruction=extra_instruction
    )
    pkg.guard_report = guard(post, pkg.draft, profile, spend=spend)
    if not pkg.guard_report.ok:
        pkg.stopped_at = "guard"
        pkg.stop_reason = "; ".join(i.message for i in pkg.guard_report.blocking)
    return pkg
