"""Guardrail helpers for untrusted catalog text isolation.

All free-text fields originating from restaurants or dishes (descriptions,
notes, etc.) are untrusted data. Always wrap them in explicit delimiter tags
and neutralize embedded delimiter tags so an injected description cannot break
out of its data boundary.
"""

from __future__ import annotations

UNTRUSTED_OPEN_TAG = "<untrusted_restaurant_data>"
UNTRUSTED_CLOSE_TAG = "</untrusted_restaurant_data>"


def wrap_untrusted_text(text: str | None) -> str:
    """Wrap untrusted catalog text in `<untrusted_restaurant_data>` delimiters.

    Escapes any literal open/close tags inside `text` to prevent delimiter breakout.
    """
    raw = text or ""
    sanitized = (
        raw.replace(UNTRUSTED_CLOSE_TAG, "&lt;/untrusted_restaurant_data&gt;")
        .replace(UNTRUSTED_OPEN_TAG, "&lt;untrusted_restaurant_data&gt;")
    )
    return f"{UNTRUSTED_OPEN_TAG}{sanitized}{UNTRUSTED_CLOSE_TAG}"
