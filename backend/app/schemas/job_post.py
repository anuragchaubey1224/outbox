"""What we extract from a LinkedIn post (screenshot or pasted text).

This is the Pydantic model handed to Claude as a structured-output schema, so every
field name and docstring here is part of the prompt. Wording matters.
"""

from typing import Literal

from pydantic import BaseModel, Field

ApplicationChannel = Literal["email", "form", "dm", "unclear"]
Seniority = Literal["intern", "entry", "junior", "mid", "senior", "lead", "unknown"]
WorkMode = Literal["remote", "onsite", "hybrid", "unknown"]
EmailSource = Literal["explicit", "inferred"]


class ExtractedEmail(BaseModel):
    """One email address found in the post."""

    email: str = Field(
        description=(
            "The address transcribed EXACTLY as it appears, character for character. "
            "Do not fix typos, do not normalise case, do not expand abbreviations."
        )
    )
    raw_text_seen: str = Field(
        description=(
            "The surrounding snippet the address was read from, verbatim. Used by a human "
            "to spot OCR mistakes, so include a few words either side."
        )
    )
    source: EmailSource = Field(
        description=(
            "'explicit' only when the full address is literally written in the post. "
            "'inferred' when any part was guessed, reconstructed from a pattern "
            "(e.g. 'careers@<company>.com'), or read from a blurry/cropped region."
        )
    )
    purpose: str = Field(
        description=(
            "What the post says this address is for, e.g. 'send resume here', "
            "'HR contact', 'CC'."
        )
    )


class JobPost(BaseModel):
    """Structured form of a hiring post."""

    # --- gate ---------------------------------------------------------
    is_job_post: bool = Field(
        description=(
            "True only if this is a hiring post that a candidate could apply to. "
            "False for memes, 'we are hiring' teasers with no instructions, "
            "course ads, or anything unrelated."
        )
    )
    not_a_job_post_reason: str | None = Field(
        default=None, description="If is_job_post is false, one short sentence explaining why."
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Your confidence that the extracted fields are correct. Lower it for blurry "
            "screenshots, cropped text, or heavy guessing."
        ),
    )

    # --- how to apply --------------------------------------------------
    application_channel: ApplicationChannel = Field(
        description=(
            "'email' if an address is given, 'form' if the post points at a link/ATS, "
            "'dm' if it says to message the poster, 'unclear' otherwise."
        )
    )
    emails: list[ExtractedEmail] = Field(
        default_factory=list, description="Every email address in the post."
    )
    apply_url: str | None = Field(
        default=None, description="Application form or ATS link, if the post gives one."
    )

    # --- the role --------------------------------------------------------
    company: str | None = Field(default=None, description="Hiring company. Null if not stated.")
    role_title: str | None = Field(default=None, description="Job title as written in the post.")
    seniority: Seniority = Field(description="Inferred seniority band.")
    location: str | None = Field(default=None, description="Location as written.")
    work_mode: WorkMode
    min_experience_years: float | None = Field(default=None)
    max_experience_years: float | None = Field(default=None)
    compensation: str | None = Field(default=None, description="Pay/stipend as written.")

    # --- skills -----------------------------------------------------------
    required_skills: list[str] = Field(
        default_factory=list, description="Must-have skills/technologies, as written."
    )
    preferred_skills: list[str] = Field(
        default_factory=list, description="Nice-to-have skills, as written."
    )

    # --- the fine print that gets applications filtered out ---------------
    required_subject_line: str | None = Field(
        default=None,
        description=(
            "VERBATIM subject line the post demands, if any (e.g. 'Application - Backend Intern "
            "- <Your Name>'). Keep their placeholders intact. Null if no subject is specified."
        ),
    )
    explicit_instructions: list[str] = Field(
        default_factory=list,
        description=(
            "Every procedural demand the post makes: what to attach, what to mention, what not "
            "to do, where to apply from. One instruction per item, close to the original wording."
        ),
    )
    requested_attachments: list[str] = Field(
        default_factory=list,
        description="Files the post asks for, e.g. 'resume', 'portfolio', 'GitHub link'.",
    )
    deadline: str | None = Field(default=None, description="Application deadline as written.")

    # --- provenance ----------------------------------------------------------
    poster_name: str | None = Field(default=None, description="Who posted it, if visible.")
    post_language: str = Field(
        description="Primary language of the post, e.g. 'English', 'Hinglish', 'Hindi'."
    )
    ambiguities: list[str] = Field(
        default_factory=list,
        description=(
            "Anything a human should double-check before this email goes out: unreadable "
            "characters, conflicting instructions, multiple roles in one post, missing company."
        ),
    )
