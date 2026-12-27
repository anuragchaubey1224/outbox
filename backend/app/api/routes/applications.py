"""Applications, drafts and replies for the dashboard."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_db
from app.api.schemas import ApplicationDetail, ApplicationOut, DraftIn, ReplyOut
from app.core.users import mail_credentials, profile_of
from app.db.models import Application, Reply, User
from app.db.repo import recent_applications, recent_replies
from app.mail.provider import MailError
from app.mail.smtp_provider import SMTPProvider
from app.pipeline.run import redraft_from_extraction, run_pipeline
from app.pipeline.send import SendBlocked, send_stored_draft, store_draft
from app.schemas.job_post import JobPost

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["applications"])


def _owned(db: Session, user: User, application_id: int) -> Application:
    record = db.get(Application, application_id)
    if record is None or record.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such application.")
    return record


@router.get("/applications", response_model=list[ApplicationOut])
def list_applications(
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> list[Application]:
    return recent_applications(db, limit, user_id=user.id)


@router.get("/applications/{application_id}", response_model=ApplicationDetail)
def get_application(
    application_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Application:
    return _owned(db, user, application_id)


@router.post("/applications/{application_id}/send", response_model=ApplicationOut)
def send_draft(
    application_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Application:
    record = _owned(db, user, application_id)
    if not user.has_mail:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No mailbox connected.")
    try:
        address, password = mail_credentials(user)
        provider = SMTPProvider(username=address, password=password)
        return send_stored_draft(db, record, provider, profile_of(user))
    except SendBlocked as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except MailError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.post("/applications/{application_id}/discard", response_model=ApplicationOut)
def discard_draft(
    application_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Application:
    record = _owned(db, user, application_id)
    if record.status == "sent":
        raise HTTPException(status.HTTP_409_CONFLICT, "That one was already sent.")
    # Kept, not deleted: the row is also the duplicate marker for this post.
    record.status = "discarded"
    return record


@router.post("/applications/{application_id}/redraft", response_model=ApplicationDetail)
def redraft(
    application_id: int,
    payload: DraftIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Application:
    record = _owned(db, user, application_id)
    if record.status == "sent":
        raise HTTPException(status.HTTP_409_CONFLICT, "That one was already sent.")

    post = JobPost.model_validate_json(record.extraction_json)
    pkg = redraft_from_extraction(
        post, profile_of(user), extra_instruction=payload.instruction
    )
    if pkg.draft is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            pkg.stop_reason or "The rewrite was rejected.",
        )

    record.subject = pkg.draft.subject
    record.body = pkg.draft.body
    record.cost_usd = (record.cost_usd or 0.0) + pkg.spend.total_usd
    if pkg.choice:
        record.resume_id = pkg.choice.resume_id
    return record


@router.post("/drafts", response_model=ApplicationDetail, status_code=status.HTTP_201_CREATED)
async def create_draft(
    text: str | None = Form(default=None),
    note: str | None = Form(default=None),
    instruction: str | None = Form(default=None),
    screenshot: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Application:
    """Read a post and store a draft. Sends nothing."""
    if not text and screenshot is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Give post text or a screenshot."
        )

    profile = profile_of(user)

    if screenshot is not None:
        data = await screenshot.read()
        if not data:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "That file is empty.")
        # The pipeline reads from disk; the file is gone as soon as it has been read.
        with tempfile.TemporaryDirectory(prefix="outbox-") as tmp:
            suffix = Path(screenshot.filename or "post.png").suffix or ".png"
            path = Path(tmp) / f"post{suffix}"
            path.write_bytes(data)
            pkg = run_pipeline([path], note=note, extra_instruction=instruction, profile=profile)
    else:
        assert text
        pkg = run_pipeline(text, note=note, extra_instruction=instruction, profile=profile)

    if pkg.stopped_at == "validate":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, pkg.stop_reason or "Unusable post."
        )
    if pkg.stopped_at == "guard":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{pkg.stop_reason} — the draft claimed something your profile does not support.",
        )

    try:
        record, _ = store_draft(db, pkg, user)
    except SendBlocked as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return record


@router.get("/replies", response_model=list[ReplyOut])
def list_replies(
    limit: int = 50,
    pending: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> list[Reply]:
    return recent_replies(db, limit, user_id=user.id, unhandled_only=pending)


@router.post("/replies/{reply_id}/handled", response_model=ReplyOut)
def mark_handled(
    reply_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> Reply:
    reply = db.get(Reply, reply_id)
    if reply is None or reply.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such reply.")
    reply.handled = True
    return reply


@router.get("/replies/waiting-count")
def waiting_count(
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> dict[str, int]:
    count = int(
        db.scalar(
            select(func.count(Reply.id)).where(
                Reply.user_id == user.id, Reply.handled.is_(False)
            )
        )
        or 0
    )
    return {"waiting": count}
