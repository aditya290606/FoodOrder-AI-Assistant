from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db import get_db
from backend.schemas import EvalTokenRequest, EvalTokenResponse, SignupRequest
from backend.security import ConfigError, create_access_token
from backend.services.auth import signup_user

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
def issue_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EvalTokenResponse:
    """Create a fresh eval user and return `{"token": "<jwt>"}`.

    Disabled (returns 404) unless EVAL_ENDPOINTS=true.
    """
    if not settings.eval_endpoints:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not found.",
        )

    email = f"eval-{uuid.uuid4().hex}@eval.example.com"
    password = secrets.token_urlsafe(32)
    address = f"{payload.city} (eval)" if payload.city else "Eval Address"
    signup_data = SignupRequest(
        email=email,
        password=password,
        address=address,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        default_budget=payload.budget,
    )
    user = signup_user(db, signup_data)

    try:
        token, _ = create_access_token(user.id, settings=settings)
    except ConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server authentication is not configured.",
        ) from exc

    return EvalTokenResponse(token=token)
