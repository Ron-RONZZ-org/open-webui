"""Pure rules for server-injected built-in tools.

UI chat requests carry a ``session_id``. Stateless REST API requests (no
``session_id`` and no ``chat_id``) use the same built-in tool set when they run
through the server-side tool loop; interactive and client-side tools are
removed by :func:`open_webui.utils.rest_tool_helpers.filter_stateless_tools`.
"""

from __future__ import annotations

# Built-in tools that need an interactive UI session (user prompts, visible
# subagent sessions, chat timers) and must never be offered stateless.
STATELESS_BLOCKED_TOOL_NAMES = frozenset(
    {
        'ask_user',
        'delegate_task',
        'message_subagent',
        'timer',
        'contact_parent',
        'signal_completion_to_parent',
    }
)


def should_use_builtin_tools(
    *,
    is_note_chat: bool,
    session_id: str | None,
    chat_id: str | None,
    tool_loop: str | None,
    function_calling: str | None,
    builtin_tools_capability: bool,
    explicit_tools: bool = False,
) -> bool:
    """Whether the request may receive server-injected built-in tools.

    Note chats always receive them. Otherwise the model's ``builtin_tools``
    capability and native function calling are required, and either a UI
    session is present or the call is a stateless REST request that opted into
    the server-side tool loop (no chat/session, no caller-supplied ``tools``,
    and ``tool_loop`` is not ``"client"``).
    """
    if is_note_chat:
        return True
    if function_calling == 'legacy' or not builtin_tools_capability:
        return False
    if session_id:
        return True
    return not chat_id and not explicit_tools and (tool_loop or 'server') != 'client'
