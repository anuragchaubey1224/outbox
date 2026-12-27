"""Load and sanity-check the candidate profile + resume library."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import PROFILE_PATH, RESUME_DIR
from app.schemas.profile import Profile


class ProfileError(RuntimeError):
    pass


def load_profile(path: Path | None = None) -> Profile:
    path = path or PROFILE_PATH
    if not path.exists():
        raise ProfileError(
            f"No profile at {path}.\n"
            f"Copy data/profile.example.json to {path.name} and fill it in with your own "
            "details. Everything the agent writes comes from that file."
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProfileError(f"{path} is not valid JSON: {exc}") from exc

    profile = Profile.model_validate(raw)

    if not profile.resumes:
        raise ProfileError(
            "Your profile lists no resumes. Add at least one entry under 'resumes' and put "
            f"the PDF in {RESUME_DIR}."
        )

    missing = [
        r.filename for r in profile.resumes if not (RESUME_DIR / r.filename).is_file()
    ]
    if missing:
        raise ProfileError(
            "These resume files are listed in your profile but missing from "
            f"{RESUME_DIR}: {', '.join(missing)}"
        )

    duplicate_ids = {r.id for r in profile.resumes}
    if len(duplicate_ids) != len(profile.resumes):
        raise ProfileError("Two resume variants share the same id. Ids must be unique.")

    return profile


def resume_path(profile: Profile, resume_id: str) -> Path:
    variant = profile.resume_by_id(resume_id)
    if variant is None:
        raise ProfileError(f"No resume variant with id '{resume_id}'.")
    return RESUME_DIR / variant.filename
