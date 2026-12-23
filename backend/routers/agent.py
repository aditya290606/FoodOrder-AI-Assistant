from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from agent.loop import LLMStepFn, run_agent_stream
from agent.mcp_client import MCPHttpClient
from backend.config import Settings, get_settings
from backend.deps import get_current_user
from backend.models import User
from backend.schemas import AgentChatRequest

router = APIRouter(prefix="/api/agent", tags=["agent"])
_bearer_scheme = HTTPBearer(auto_error=False)


def get_agent_llm_step() -> LLMStepFn | None:
    """Dependency hook allowing tests to inject a mocked LLM step."""
    return None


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

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
