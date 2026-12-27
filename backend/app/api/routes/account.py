"""The signed-in person: their profile, resumes, mailbox and settings."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_db
from app.api.schemas import (
    MailConnectIn,
    ResumeOut,
    SettingsIn,
    StatsOut,
    UserOut,
)
from app.config import RESUME_DIR
from app.core import users as user_service
from app.core.crypto import CryptoNotConfigured
from app.db.models import Reply, User
from app.db.repo import stats as stats_query
from app.mail.provider import MailAuthError, MailError
from app.mail.smtp_provider import SMTPProvider
from app.pipeline.replies import poll_user
from app.schemas.profile import Profile

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["account"])

MAX_RESUME_BYTES = 5 * 1024 * 1024


def _as_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        telegram_chat_id=user.telegram_chat_id,
        mail_address=user.mail_address,
        mail_connected=user.has_mail,
        daily_cap=user.daily_cap,
        auto_send=user.auto_send,
        last_reply_check=user.last_reply_check,
    )


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> UserOut:
    return _as_out(user)


@router.patch("/me/settings", response_model=UserOut)
def update_settings(
    payload: SettingsIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> UserOut:
    if payload.daily_cap is not None:
        if not 1 <= payload.daily_cap <= 200:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Keep the daily cap between 1 and 200. Personal Gmail starts refusing "
                "well before the upper end, and bursts of similar mail get flagged.",
            )
        user.daily_cap = payload.daily_cap
    if payload.auto_send is not None:
        user.auto_send = payload.auto_send
    db.flush()
    return _as_out(user)


@router.post("/me/mail", response_model=UserOut)
def connect_mail(
    payload: MailConnectIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> UserOut:
    """Verify an app password before storing it, so a typo fails here and not mid-send."""
    cleaned = payload.app_password.replace(" ", "").strip()
    try:
        provider = SMTPProvider(username=payload.address, password=cleaned)
        provider.check_credentials()
    except MailAuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    except MailError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    try:
        user_service.set_mail_credentials(user, payload.address, cleaned)
    except CryptoNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    db.flush()
    return _as_out(user)


@router.delete("/me/mail", response_model=UserOut)
def disconnect_mail(
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> UserOut:
    user.mail_address = None
    user.mail_password_enc = None
    db.flush()
    return _as_out(user)


@router.get("/me/profile", response_model=Profile)
def get_profile(user: User = Depends(current_user)) -> Profile:
    return user_service.profile_of(user)


@router.put("/me/profile", response_model=Profile)
def put_profile(
    profile: Profile,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Profile:
    """Replace the profile.

    This is the file the drafter is allowed to draw on, so what lands here decides what
    the agent may claim. Validation is Profile's own; nothing else is inferred.
    """
    user.full_name = profile.full_name
    user.profile_json = profile.model_dump_json()
    db.flush()
    return profile


@router.get("/resumes", response_model=list[ResumeOut])
def list_resumes(user: User = Depends(current_user)) -> list[ResumeOut]:
    profile = user_service.profile_of(user)
    out: list[ResumeOut] = []
    for variant in profile.resumes:
        path = RESUME_DIR / variant.filename
        exists = path.is_file()
        out.append(
            ResumeOut(
                id=variant.id,
                label=variant.label,
                filename=variant.filename,
                targets=variant.targets,
                emphasises=variant.emphasises,
                exists=exists,
                size_kb=round(path.stat().st_size / 1024) if exists else None,
            )
        )
    return out


@router.post("/resumes", response_model=list[ResumeOut], status_code=status.HTTP_201_CREATED)
async def upload_resume(
    resume_id: str = Form(...),
    label: str = Form(...),
    targets: str = Form(default=""),
    emphasises: str = Form(default=""),
    pdf: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> list[ResumeOut]:
    """Add or replace a resume variant.

    `targets` and `emphasises` are comma-separated; they drive which variant gets picked,
    so they should use the words recruiters put in posts.
    """
    slug = "".join(c for c in resume_id.lower() if c.isalnum() or c in "-_")
    if not slug:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "resume_id must have letters or digits.")

    data = await pdf.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That file is empty.")
    if len(data) > MAX_RESUME_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"{len(data) // 1024 // 1024} MB is too big for a resume.",
        )
    if not data.startswith(b"%PDF"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "That is not a PDF. Recruiters' filters reject other formats, so outbox only "
            "attaches PDFs.",
        )

    RESUME_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"resume-{slug}.pdf"
    (RESUME_DIR / filename).write_bytes(data)

    profile = user_service.profile_of(user)
    from app.schemas.profile import ResumeVariant

    variant = ResumeVariant(
        id=slug,
        label=label,
        filename=filename,
        targets=[t.strip() for t in targets.split(",") if t.strip()],
        emphasises=[e.strip() for e in emphasises.split(",") if e.strip()],
    )
    profile.resumes = [r for r in profile.resumes if r.id != slug] + [variant]
    user.profile_json = profile.model_dump_json()
    db.flush()
    return list_resumes(user)


@router.get("/stats", response_model=StatsOut)
def stats(
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> StatsOut:
    data = stats_query(db, user_id=user.id)
    waiting = int(
        db.scalar(
            select(func.count(Reply.id)).where(
                Reply.user_id == user.id, Reply.handled.is_(False)
            )
        )
        or 0
    )
    return StatsOut(
        total=int(data["total"]),
        by_status={str(k): int(v) for k, v in dict(data["by_status"]).items()},
        sent_last_24h=int(data["sent_last_24h"]),
        daily_cap=user.daily_cap,
        total_cost_usd=float(data["total_cost_usd"]),
        replies_waiting=waiting,
    )


@router.post("/poll-replies")
def trigger_poll(
    analyse: bool = True,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, object]:
    if not user.has_mail:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No mailbox connected.")
    result = poll_user(db, user, analyse=analyse)
    return {
        "checked": result.checked,
        "matched": result.matched,
        "new": len(result.new_replies),
        "skipped_duplicates": result.skipped_duplicates,
        "errors": result.errors,
        "cost_usd": round(result.spend.total_usd, 4),
    }
