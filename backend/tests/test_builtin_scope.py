"""Tests for server-injected built-in tools on UI and stateless requests."""

from open_webui.utils.builtin_scope import STATELESS_BLOCKED_TOOL_NAMES, should_use_builtin_tools


def _decide(**overrides) -> bool:
    values = {
        'is_note_chat': False,
        'session_id': None,
        'chat_id': None,
        'tool_loop': 'server',
        'function_calling': 'native',
        'builtin_tools_capability': True,
        'explicit_tools': False,
    }
    values.update(overrides)
    return should_use_builtin_tools(**values)


def test_ui_session_receives_builtin_tools():
    assert _decide(session_id='socket-1') is True


def test_note_chat_always_receives_builtin_tools():
    assert _decide(is_note_chat=True, builtin_tools_capability=False) is True


def test_stateless_server_tool_loop_receives_builtin_tools():
    assert _decide(chat_id='', tool_loop='server') is True


def test_stateless_default_tool_loop_is_server():
    assert _decide(chat_id='', tool_loop=None) is True


def test_stateless_client_tool_loop_keeps_raw_contract():
    assert _decide(chat_id='', tool_loop='client') is False


def test_stateless_explicit_tools_opt_out():
    assert _decide(chat_id='', explicit_tools=True) is False


def test_legacy_function_calling_or_disabled_capability_hides_builtin_tools():
    assert _decide(session_id='socket-1', function_calling='legacy') is False
    assert _decide(session_id='socket-1', builtin_tools_capability=False) is False


def test_chat_without_session_keeps_existing_behaviour():
    assert _decide(chat_id='chat-1') is False


def test_stateless_blocked_tools_are_interactive_or_subagent_tools():
    assert {
        'ask_user',
        'delegate_task',
        'message_subagent',
        'timer',
        'contact_parent',
        'signal_completion_to_parent',
    }.issubset(STATELESS_BLOCKED_TOOL_NAMES)
