"""Pure tool-call comparison helpers used by the tool-loop repetition guard."""

from __future__ import annotations

import ast
import json


def _parse_arguments(arguments):
    if isinstance(arguments, (dict, list)):
        return arguments
    if not isinstance(arguments, str):
        return arguments
    try:
        return json.loads(arguments)
    except (json.JSONDecodeError, TypeError, ValueError):
        try:
            return ast.literal_eval(arguments)
        except (ValueError, SyntaxError):
            return arguments


def tool_call_key(call):
    """Compare calls by name and arguments, independently of provider ids."""
    arguments = call.get('arguments', '{}')
    try:
        parsed = _parse_arguments(arguments)
        normalized = json.dumps(parsed, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        normalized = repr(arguments)
    return call.get('name', ''), normalized


def tool_repetition_error(call, previous_calls):
    """Stop unchanged retries after two consecutive failures; successful polls can repeat."""
    key = tool_call_key(call)
    recent = previous_calls[-2:]
    if len(recent) == 2 and all(tool_call_key(item) == key and item.get('status') == 'failed' for item in recent):
        return 'Error: the same tool call failed twice. Finish using the available results.'
    return None
