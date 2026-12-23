"""ASGI bearer-token authentication middleware for the Twiggy Genie MCP endpoint.

Rejects any request without a valid, unexpired Bearer JWT pointing to an existing
user BEFORE the request reaches FastMCP or any tool executes.
"""

from __future__ import annotations

import json
from typing import Any

from backend.security import ConfigError, TokenError, decode_access_token
from backend.services.auth import UserNotFoundError, get_user_by_id
from mcp_server.context import (
    bind_user_id,
    get_mcp_session_factory,
    get_mcp_settings,
)


async def _send_json_error(
    send: Any,
    status_code: int,
    code: str,
    message: str,
    *,
    www_authenticate: bool = False,
) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if www_authenticate:
        headers.append((b"www-authenticate", b"Bearer"))
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )
    await send({"type": "http.response.body", "body": body})


class BearerAuthMCPMiddleware:
    """Validate Authorization: Bearer <jwt> and bind user_id before invoking MCP app."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        auth_raw = headers.get(b"authorization", b"").decode("latin-1").strip()
        if not auth_raw.lower().startswith("bearer "):
            await _send_json_error(
                send,
                401,
                "UNAUTHORIZED",
                "Missing or invalid Bearer token.",
                www_authenticate=True,
            )
            return

        token = auth_raw[7:].strip()
        if not token:
            await _send_json_error(
                send,
                401,
                "UNAUTHORIZED",
                "Missing Bearer token.",
                www_authenticate=True,
            )
            return

        settings = get_mcp_settings()
        try:
            user_id = decode_access_token(token, settings=settings)
        except ConfigError:
            await _send_json_error(
                send,
                500,
                "AUTH_NOT_CONFIGURED",
                "Server authentication is not configured.",
            )
            return
        except TokenError:
            await _send_json_error(
                send,
                401,
                "UNAUTHORIZED",
                "Invalid or expired authentication token.",
                www_authenticate=True,
            )
            return

        session_factory = get_mcp_session_factory()
        with session_factory() as session:
            try:
                get_user_by_id(session, user_id)
            except UserNotFoundError:
                await _send_json_error(
                    send,
                    401,
                    "UNAUTHORIZED",
                    "Authentication token references an unknown user.",
                    www_authenticate=True,
                )
                return

        with bind_user_id(user_id):
            await self.app(scope, receive, send)
