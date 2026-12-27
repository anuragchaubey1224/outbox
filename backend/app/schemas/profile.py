"""The candidate's own facts. This file is the single source of truth the drafter may
draw on — if something is not in here, the email must not claim it."""

from pydantic import BaseModel, EmailStr, Field


class ProjectEntry(BaseModel):
    name: str
    one_liner: str = Field(description="What it does, in one sentence.")
    tech: list[str] = Field(default_factory=list)
    impact: str | None = Field(
        default=None, description="Concrete outcome: users, latency, accuracy, stars."
    )
    url: str | None = None


class ExperienceEntry(BaseModel):
    title: str
    org: str
    start: str = Field(description="YYYY-MM")
    end: str | None = Field(default=None, description="YYYY-MM, or null if current")
    highlights: list[str] = Field(default_factory=list)


class ResumeVariant(BaseModel):
    """One PDF in the resume library."""

    id: str = Field(description="Short slug, e.g. 'ai-ml' or 'backend'.")
    label: str = Field(description="Human name, e.g. 'AI / ML Engineer'.")
    filename: str = Field(description="File inside backend/data/resumes/.")
    targets: list[str] = Field(
        default_factory=list,
        description="Role families this variant is for, e.g. ['ML Engineer', 'AI Engineer'].",
    )
    emphasises: list[str] = Field(
        default_factory=list, description="Skills/tech this variant foregrounds."
    )


class Profile(BaseModel):
    full_name: str
    email: EmailStr
    phone: str | None = None
    location: str | None = None
    headline: str = Field(description="One line, e.g. 'Final-year CS student, AI systems'.")

    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None

    years_experience: float = Field(
        description="Total professional experience in years. Internships count at full value."
    )
    skills: list[str] = Field(
        default_factory=list,
        description="Every skill you can honestly defend in an interview. Nothing aspirational.",
    )
    experience: list[ExperienceEntry] = Field(default_factory=list)
    projects: list[ProjectEntry] = Field(default_factory=list)
    education: list[str] = Field(default_factory=list)

    resumes: list[ResumeVariant] = Field(default_factory=list)

    # Standing answers so replies don't stall on routine questions.
    notice_period: str | None = None
    expected_ctc: str | None = None
    open_to_relocate: bool | None = None
    work_authorization: str | None = None

    def resume_by_id(self, resume_id: str) -> ResumeVariant | None:
        return next((r for r in self.resumes if r.id == resume_id), None)

    def facts_block(self) -> str:
        """Compact, stable rendering of the profile for the model.

        Stable ordering matters: this string sits in the cached prompt prefix, so any
        reordering would silently blow the prompt cache.
        """
        lines = [
            f"NAME: {self.full_name}",
            f"HEADLINE: {self.headline}",
            f"YEARS_EXPERIENCE: {self.years_experience}",
            f"LOCATION: {self.location or 'not stated'}",
            f"LINKEDIN: {self.linkedin_url or 'none'}",
            f"GITHUB: {self.github_url or 'none'}",
            f"PORTFOLIO: {self.portfolio_url or 'none'}",
            "",
            "SKILLS: " + ", ".join(self.skills),
            "",
            "EXPERIENCE:",
        ]
        for e in self.experience:
            lines.append(f"  - {e.title} @ {e.org} ({e.start} to {e.end or 'present'})")
            lines.extend(f"      * {h}" for h in e.highlights)
        lines.append("")
        lines.append("PROJECTS:")
        for p in self.projects:
            tech = ", ".join(p.tech)
            lines.append(f"  - {p.name}: {p.one_liner}")
            lines.append(f"      tech: {tech}")
            if p.impact:
                lines.append(f"      impact: {p.impact}")
            if p.url:
                lines.append(f"      url: {p.url}")
        lines.append("")
        lines.append("EDUCATION: " + "; ".join(self.education))
        lines.append("")
        lines.append("STANDING ANSWERS:")
        lines.append(f"  notice_period: {self.notice_period or 'not set'}")
        lines.append(f"  expected_ctc: {self.expected_ctc or 'not set'}")
        lines.append(f"  open_to_relocate: {self.open_to_relocate}")
        lines.append(f"  work_authorization: {self.work_authorization or 'not set'}")
        return "\n".join(lines)
