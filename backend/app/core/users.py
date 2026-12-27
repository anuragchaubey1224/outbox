"""Creating and reading users, and getting their profile and mail credentials out."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt, encrypt
from app.db.models import User
from app.schemas.profile import Profile


class NoSuchUser(RuntimeError):
    pass


def get_by_email(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == email.lower().strip())).first()


def get_by_telegram(session: Session, chat_id: str | int) -> User | None:
    return session.scalars(
        select(User).where(User.telegram_chat_id == str(chat_id))
    ).first()


def require(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise NoSuchUser(f"No user {user_id}.")
    return user


def upsert_from_profile(session: Session, profile: Profile) -> User:
    """Create or refresh a user from a Profile.

    Used by the CLI to make data/profile.json usable without a signup flow, and by the
    dashboard when someone edits their profile.
    """
    email = str(profile.email).lower().strip()
    user = get_by_email(session, email)
    if user is None:
        user = User(
            email=email,
            full_name=profile.full_name,
            profile_json=profile.model_dump_json(),
        )
        session.add(user)
    else:
        user.full_name = profile.full_name
        user.profile_json = profile.model_dump_json()
    session.flush()
    return user


def profile_of(user: User) -> Profile:
    return Profile.model_validate_json(user.profile_json)


def set_mail_credentials(user: User, address: str, app_password: str) -> None:
    """Store an app password encrypted. The plaintext is never written anywhere."""
    user.mail_address = address.strip()
    user.mail_password_enc = encrypt(app_password.replace(" ", "").strip())


def mail_credentials(user: User) -> tuple[str, str]:
    if not user.has_mail:
        raise RuntimeError(
            f"{user.email} has not connected a mailbox yet. "
            "Add MAIL_ADDRESS and MAIL_APP_PASSWORD, or set them from the dashboard."
        )
    assert user.mail_address and user.mail_password_enc
    return user.mail_address, decrypt(user.mail_password_enc)


def all_active(session: Session) -> list[User]:
    return list(session.scalars(select(User).where(User.is_active.is_(True))))
