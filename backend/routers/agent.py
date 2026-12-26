from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from agent.loop import AgentSSEEvent, LLMStepFn, run_agent_stream
from agent.mcp_client import MCPHttpClient
from backend.config import Settings, get_settings
from backend.db import get_db
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import AgentChatRequest, OrderRead, PlaceOrderRequest
from backend.services.confirmations import ConfirmationError, place_order

router = APIRouter(prefix="/api/agent", tags=["agent"])
logger = logging.getLogger("twiggy.agent.router")
_bearer_scheme = HTTPBearer(auto_error=False)

_CONFIRM_STATUS_MAP: dict[str, int] = {
    "NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "EXPIRED": status.HTTP_409_CONFLICT,
    "ALREADY_USED": status.HTTP_409_CONFLICT,
    "CART_CHANGED": status.HTTP_409_CONFLICT,
    "RESTAURANT_CLOSED": status.HTTP_409_CONFLICT,
    "SAFETY_VIOLATION": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "HIGH_VALUE_ACK_REQUIRED": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def get_agent_llm_step() -> LLMStepFn | None:
    """Dependency hook allowing tests to inject a mocked LLM step."""
    return None


@router.post("/confirm", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def confirm_order_directly(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OrderRead:
    # This endpoint is the ONLY UI path that places an order; it bypasses the
    # LLM agent entirely and calls `place_order` directly with the user's JWT.
    try:
        return place_order(
            db,
            current_user,
            payload.confirmation_id,
            settings=settings,
        )
    except ConfirmationError as exc:
        raise HTTPException(
            status_code=_CONFIRM_STATUS_MAP.get(exc.code, status.HTTP_400_BAD_REQUEST),
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/chat")
async def chat_with_agent(
    payload: AgentChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    llm_step: LLMStepFn | None = Depends(get_agent_llm_step),
) -> StreamingResponse:
    """Stream a Genie agent turn over Server-Sent Events (SSE)."""
    _ = current_user
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    transport = getattr(request.app.state, "mcp_transport", None)
    mcp_url = getattr(request.app.state, "mcp_url_override", None) or settings.mcp_url
    mcp_client = MCPHttpClient(
        url=mcp_url,
        bearer_token=credentials.credentials,
        transport=transport,
    )

    history = [m.model_dump() for m in payload.history]

    async def event_generator():
        try:
            async for evt in run_agent_stream(
                user_message=payload.message,
                mcp_client=mcp_client,
                history=history,
                ui_confirmation_id=payload.confirmation_id,
                user_confirmed=payload.user_confirmed,
                settings=settings,
                llm_step=llm_step,
                max_tool_calls=settings.max_agent_tool_calls,
            ):
                yield evt.to_sse()
        except Exception as exc:
            logger.exception("agent_chat_stream_error: %s", type(exc).__name__)
            err_evt = AgentSSEEvent(
                event="text",
                data={
                    "token": (
                        "Sorry, I hit an unexpected error while reaching the assistant service "
                        f"({type(exc).__name__}). Please try again in a moment."
                    )
                },
            )
            yield err_evt.to_sse()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
