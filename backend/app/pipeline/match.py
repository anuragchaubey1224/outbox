"""Step 3 — pick the resume variant to attach.

A deterministic skill-overlap score runs first and is handed to the model as a signal.
Keeping the arithmetic in code makes the choice explainable and cheap; the model is only
there to break ties and name the gaps.
"""

from __future__ import annotations

import json

from app.core.llm import Spend, parse_structured
from app.pipeline.prompts import MATCH_SYSTEM
from app.schemas.draft import ResumeChoice
from app.schemas.job_post import JobPost
from app.schemas.profile import Profile


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum() or ch == "+")


def overlap_scores(post: JobPost, profile: Profile) -> dict[str, float]:
    """Fraction of the post's required skills each variant visibly emphasises."""
    required = {_norm(s) for s in post.required_skills if s.strip()}
    preferred = {_norm(s) for s in post.preferred_skills if s.strip()}
    scores: dict[str, float] = {}

    for variant in profile.resumes:
        emphasised = {_norm(s) for s in variant.emphasises}
        targets = {_norm(t) for t in variant.targets}

        req_hits = len(required & emphasised)
        pref_hits = len(preferred & emphasised)
        title_hit = 1 if post.role_title and _norm(post.role_title) in targets else 0
        # Looser title check: any target word appearing in the role title.
        if not title_hit and post.role_title:
            rt = _norm(post.role_title)
            title_hit = 1 if any(t and t in rt for t in targets) else 0

        denom = max(len(required), 1)
        score = (req_hits / denom) * 0.7 + (pref_hits / max(len(preferred), 1)) * 0.15
        score += title_hit * 0.15
        scores[variant.id] = round(min(score, 1.0), 3)

    return scores


def match_resume(post: JobPost, profile: Profile, *, spend: Spend | None = None) -> ResumeChoice:
    scores = overlap_scores(post, profile)

    library = [
        {
            "id": v.id,
            "label": v.label,
            "targets": v.targets,
            "emphasises": v.emphasises,
            "keyword_overlap_score": scores.get(v.id, 0.0),
        }
        for v in profile.resumes
    ]

    payload = {
        "job": {
            "role_title": post.role_title,
            "seniority": post.seniority,
            "company": post.company,
            "required_skills": post.required_skills,
            "preferred_skills": post.preferred_skills,
            "min_experience_years": post.min_experience_years,
        },
        "resume_library": library,
        "candidate_skills": profile.skills,
        "candidate_years_experience": profile.years_experience,
    }

    choice = parse_structured(
        step="match",
        system=MATCH_SYSTEM,
        content=json.dumps(payload, indent=2, sort_keys=True),
        output_model=ResumeChoice,
        effort="low",
        spend=spend,
    )

    # The model must pick from the library; if it invents an id, fall back to the best score.
    if profile.resume_by_id(choice.resume_id) is None:
        best = max(scores, key=lambda k: scores[k]) if scores else profile.resumes[0].id
        choice.resume_id = best
        choice.reasoning = f"(corrected to '{best}') " + choice.reasoning

    return choice
