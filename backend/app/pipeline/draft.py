"""Step 4 — write the email."""

from __future__ import annotations

import json

from app.config import settings
from app.core.llm import Spend, parse_structured
from app.pipeline.prompts import DRAFT_SYSTEM
from app.schemas.draft import EmailDraft, ResumeChoice
from app.schemas.job_post import JobPost
from app.schemas.profile import Profile


def _system_for(profile: Profile) -> str:
    """Instructions + the candidate's facts, in a fixed order.

    This whole string is the cached prefix, so it must not vary between applications —
    only the user turn carries the per-job content.
    """
    return (
        DRAFT_SYSTEM
        + "\n\n=== CANDIDATE FACTS (the only permitted source of claims) ===\n"
        + profile.facts_block()
    )


def draft_email(
    post: JobPost,
    profile: Profile,
    choice: ResumeChoice,
    *,
    spend: Spend | None = None,
    extra_instruction: str | None = None,
) -> EmailDraft:
    variant = profile.resume_by_id(choice.resume_id)

    job_payload = {
        "company": post.company,
        "role_title": post.role_title,
        "seniority": post.seniority,
        "location": post.location,
        "work_mode": post.work_mode,
        "required_skills": post.required_skills,
        "preferred_skills": post.preferred_skills,
        "min_experience_years": post.min_experience_years,
        "required_subject_line": post.required_subject_line,
        "explicit_instructions": post.explicit_instructions,
        "requested_attachments": post.requested_attachments,
        "deadline": post.deadline,
        "poster_name": post.poster_name,
        "post_language": post.post_language,
        "attached_resume": {
            "label": variant.label if variant else choice.resume_id,
            "emphasises": variant.emphasises if variant else [],
        },
        "known_gaps_do_not_paper_over": choice.gaps,
    }

    content = (
        "Write the application email for this post.\n\n"
        "<job>\n" + json.dumps(job_payload, indent=2, sort_keys=True) + "\n</job>"
    )
    if extra_instruction:
        content += (
            "\n\nThe candidate asked for this specific change, which overrides style "
            f"defaults but never the no-fabrication rule:\n{extra_instruction}"
        )

    return parse_structured(
        step="draft",
        system=_system_for(profile),
        content=content,
        output_model=EmailDraft,
        effort=settings.apply_effort_draft,
        spend=spend,
    )
