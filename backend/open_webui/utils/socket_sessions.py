"""Pure helpers for routing browser input events back to a user's live session."""

from __future__ import annotations

INPUT_EVENT_TYPES = frozenset(
    {
        'confirmation',
        'input',
        'request:user_input',
        'request:elicitation',
    }
)


def is_input_event_type(event_type: str | None) -> bool:
    return event_type in INPUT_EVENT_TYPES


def resolve_event_session_id(
    session_id: str,
    session: dict | None,
    user_id: str | None,
    candidate_session_id: str | None = None,
) -> str:
    """Pick the session id to target for a browser event.

    The original sid wins when it is still live and owned by the requesting user.
    Otherwise a caller-resolved live session for the same user and chat is used.
    """
    if session is not None and session.get('id') == user_id:
        return session_id
    if candidate_session_id:
        return candidate_session_id
    return session_id
