"""Drafted email, resume choice, and the verification reports that gate sending."""

from typing import Literal

from pydantic import BaseModel, Field

ClaimSupport = Literal["supported", "partial", "unsupported"]
IssueLevel = Literal["block", "warn"]


class ResumeChoice(BaseModel):
    """Which resume variant to attach, and why."""

    resume_id: str = Field(description="id of the chosen variant from the library.")
    reasoning: str = Field(description="One or two sentences on why this variant fits the role.")
    match_score: float = Field(
        ge=0.0, le=1.0, description="How well the chosen variant fits this role."
    )
    gaps: list[str] = Field(
        default_factory=list,
        description="Required skills the post asks for that this resume does not evidence.",
    )


class EmailDraft(BaseModel):
    """The email itself, plus an audit trail of what it asserts."""

    subject: str = Field(description="Final subject line, placeholders already filled in.")
    body: str = Field(
        description=(
            "Plain-text body. No markdown, no placeholder brackets. Ends with a signature "
            "carrying the candidate's name, phone, LinkedIn and GitHub."
        )
    )
    claims_made: list[str] = Field(
        default_factory=list,
        description=(
            "Every factual assertion the body makes about the candidate, one per item, as a "
            "standalone sentence. Include years of experience, skills claimed, projects "
            "referenced and any numbers. This is audited against the profile, so omitting a "
            "claim here is worse than listing a trivial one."
        ),
    )
    instructions_followed: list[str] = Field(
        default_factory=list,
        description="Which of the post's explicit_instructions this draft satisfies, and how.",
    )
    instructions_skipped: list[str] = Field(
        default_factory=list,
        description="Any instruction that could not be satisfied, with the reason.",
    )


class ClaimVerdict(BaseModel):
    claim: str
    support: ClaimSupport
    evidence: str = Field(
        description="The profile line that backs the claim, or why nothing backs it."
    )


class GuardIssue(BaseModel):
    level: IssueLevel = Field(
        description="'block' stops the send outright. 'warn' is shown to the human but allows it."
    )
    code: str = Field(description="Stable machine code, e.g. 'unsupported_claim'.")
    message: str


class GuardReport(BaseModel):
    ok: bool = Field(description="True when nothing is blocking.")
    issues: list[GuardIssue] = Field(default_factory=list)
    claim_verdicts: list[ClaimVerdict] = Field(default_factory=list)

    @property
    def blocking(self) -> list[GuardIssue]:
        return [i for i in self.issues if i.level == "block"]

    @property
    def warnings(self) -> list[GuardIssue]:
        return [i for i in self.issues if i.level == "warn"]
