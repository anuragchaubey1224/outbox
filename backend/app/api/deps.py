"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.core import users as user_service
from app.db.models import User
from app.db.session import get_sessionmaker


def get_db() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def require_api_key(x_api_key: str = Header(default="")) -> None:
    """Guards the dashboard API.

    Phase 6 replaces this with real sign-in. Until then a single shared key is enough
    to stop a deployed instance from being an open relay for anyone who finds the URL —
    and refusing to start without one is safer than defaulting to open.
    """
    if not settings.api_key:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "API_KEY is not set on the server, so the API refuses every request.",
        )
    if x_api_key != settings.api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad or missing X-API-Key.")


def current_user(
    user_id: int | None = None,
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
) -> User:
    """The user a request acts for.

    With one account this resolves to it automatically; with several, `user_id` must say
    which, rather than silently picking one.
    """
    active = user_service.all_active(db)
    if not active:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No users yet. Run `uv run python cli.py profile-check` to create one from "
            "data/profile.json.",
        )
    if user_id is None:
        if len(active) > 1:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"{len(active)} users exist — pass user_id to say which one.",
            )
        return active[0]

    found = next((u for u in active if u.id == user_id), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No active user {user_id}.")
    return found
