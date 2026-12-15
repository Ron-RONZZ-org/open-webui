"""Pure helpers for finding tool calls and counting consecutive retry failures."""

from __future__ import annotations

import ast
import json

MAX_CONSECUTIVE_FAILURES = 3


def _parse_arguments(arguments):
    if isinstance(arguments, (dict, list)):
        return arguments
    if not isinstance(arguments, str):
        return None
    try:
        value = json.loads(arguments)
    except (json.JSONDecodeError, TypeError, ValueError):
        try:
            value = ast.literal_eval(arguments)
        except (ValueError, SyntaxError):
            return None
    return value if isinstance(value, dict) else None


def _output_map(output: list[dict]) -> dict[str, dict]:
    return {
        item.get('call_id'): item
        for item in output
        if isinstance(item, dict) and item.get('type') == 'function_call_output' and item.get('call_id')
    }


def _is_rejected(output_item: dict | None) -> bool:
    if not isinstance(output_item, dict):
        return False
    if output_item.get('status') in {'rejected', 'incomplete'}:
        return True
    for part in output_item.get('output') or []:
        if isinstance(part, dict) and 'rejected by user' in str(part.get('text', '')).lower():
            return True
    return False


def is_failed_output(output_item: dict | None) -> bool:
    if not isinstance(output_item, dict):
        return True
    if output_item.get('status') in {'failed', 'rejected', 'incomplete'}:
        return True
    texts = [
        str(part.get('text', ''))
        for part in output_item.get('output') or []
        if isinstance(part, dict) and part.get('type') == 'input_text'
    ]
    text = '\n'.join(texts).strip()
    if text.lower().startswith(('error:', 'exception:', 'traceback')):
        return True
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return False
    if isinstance(parsed, dict):
        if parsed.get('error'):
            return True
        if str(parsed.get('status', '')).lower() in {'error', 'failed'}:
            return True
    return False


def find_tool_call(
    outputs: list[list[dict]],
    call_id: str = '',
    exclude_call_id: str | None = None,
) -> tuple[dict | None, dict | None]:
    """Find a completed tool call and its output.

    ``outputs`` is ordered newest message first. Within each message the search
    runs newest first. A call with no result yet, or one rejected by the user,
    is not retryable. ``retry_tool_call`` calls themselves are skipped.
    """
    for output in outputs:
        if not isinstance(output, list):
            continue
        results = _output_map(output)
        for item in reversed(output):
            if not isinstance(item, dict) or item.get('type') != 'function_call':
                continue
            item_call_id = item.get('call_id') or item.get('id')
            if not item_call_id or item_call_id == exclude_call_id:
                continue
            if item.get('name') == 'retry_tool_call':
                continue
            if call_id and item_call_id != call_id:
                continue
            output_item = results.get(item_call_id)
            if output_item is None or _is_rejected(output_item):
                continue
            if item.get('status') in {'pending', 'queued', 'requires_approval', 'in_progress'}:
                continue
            return item, output_item
    return None, None


def _retry_target(call_item: dict) -> str:
    if isinstance(call_item.get('retry_target_call_id'), str):
        return call_item['retry_target_call_id']
    params = _parse_arguments(call_item.get('arguments'))
    if isinstance(params, dict) and isinstance(params.get('call_id'), str):
        return params['call_id']
    return ''


def count_consecutive_failures(outputs: list[list[dict]], target_call_id: str) -> int:
    """Count consecutive failed executions of a call id, including the original call.

    ``outputs`` is in chronological order (oldest message first). A successful
    execution of the target call or a successful retry resets the streak.
    """
    streak = 0
    for output in outputs:
        if not isinstance(output, list):
            continue
        results = _output_map(output)
        for item in output:
            if not isinstance(item, dict) or item.get('type') != 'function_call':
                continue
            item_call_id = item.get('call_id') or item.get('id')
            is_target = item_call_id == target_call_id
            is_retry = item.get('name') == 'retry_tool_call' and _retry_target(item) == target_call_id
            if not (is_target or is_retry):
                continue
            output_item = results.get(item_call_id)
            if output_item is None:
                continue
            if is_failed_output(output_item):
                streak += 1
            else:
                streak = 0
    return streak
