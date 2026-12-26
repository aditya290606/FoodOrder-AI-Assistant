"""Authentication and user profile services.

Shared between the FastAPI REST API and the MCP server so all invariants
are enforced in one place.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import User
from backend.schemas import ProfileRead, ProfileUpdateRequest, SignupRequest
from backend.security import hash_password, verify_password
from backend.services.catalog import normalize_city


class DuplicateEmailError(Exception):
    """Raised when attempting to register an email that already exists."""


class InvalidCredentialsError(Exception):
    """Raised when email or password verification fails."""


class UserNotFoundError(Exception):
    """Raised when a user record does not exist."""


def signup_user(session: Session, data: SignupRequest) -> User:
    """Create a new user with an Argon2id password hash."""
    existing = session.scalar(select(User.id).where(User.email == data.email))
    if existing is not None:
        raise DuplicateEmailError("An account with this email already exists.")

    user = User(
        email=data.email,
        password_hash=hash_password(data.password),
        address=data.address,
        diet=data.diet,
        allergens=list(data.allergens),
        city=normalize_city(data.city) or data.city,
        default_budget=data.default_budget,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateEmailError("An account with this email already exists.") from exc
    session.refresh(user)
    return user


def authenticate_user(session: Session, email: str, password: str) -> User:
    """Verify email/password credentials and return the matching user."""
    normalized_email = email.strip().lower()
    user = session.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(password, user.password_hash):
        raise InvalidCredentialsError("Invalid email or password.")
    return user


def get_user_by_id(session: Session, user_id: str) -> User:
    """Fetch a user strictly by `user_id`."""
    user = session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise UserNotFoundError("User not found.")
    return user


def get_user_profile(session: Session, user_id: str) -> ProfileRead:
    """Return the authenticated user's profile scoped by `user_id`."""
    user = get_user_by_id(session, user_id)
    return ProfileRead.model_validate(user)


def update_user_profile(
    session: Session, user_id: str, data: ProfileUpdateRequest
) -> ProfileRead:
    """Update only provided profile fields for the scoped `user_id`."""
    user = get_user_by_id(session, user_id)

    updates = data.model_dump(exclude_unset=True)
    for field in ("address", "diet", "allergens", "city", "default_budget"):
        if field in updates:
            value = updates[field]
            if field in ("address", "city") and value is None:
                value = ""
            if field == "city" and isinstance(value, str):
                value = normalize_city(value) or value
            if field == "allergens" and value is None:
                value = []
            if field == "diet" and value is None:
                continue
            setattr(user, field, value)

    session.add(user)
    session.commit()
    session.refresh(user)
    return ProfileRead.model_validate(user)
