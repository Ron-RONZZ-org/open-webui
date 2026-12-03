"""Pure helpers for the stateless REST tool loop.

Kept separate from :mod:`rest_tool_loop` so the loop itself stays focused and
each unit can be read (and tested) without the request flow around it.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.middleware import _is_tool_result_error, tool_result_content

log = logging.getLogger(__name__)

BLOCKED_TOOL_NAMES = {'ask_user'}
BLOCKED_TOOL_TYPES = {'terminal'}

TOOL_TRACE_MODES = {'none', 'summary', 'full'}
DEFAULT_TRACE_ENTRY_BYTES = 4096
DEFAULT_TRACE_TOTAL_BYTES = 64 * 1024
MAX_TRACE_ENTRY_BYTES = 64 * 1024
MAX_TRACE_TOTAL_BYTES = 1024 * 1024
MAX_TRACE_ENTRIES = 100
MAX_SOURCES = 50

_DATA_URI_RE = re.compile(
    r'data:[a-zA-Z0-9.+-]+/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+',
    re.IGNORECASE,
)


def _blocked_tool(name: str, tool: dict) -> bool:
    if name in BLOCKED_TOOL_NAMES:
        return True
    if tool.get('direct'):
        return True
    if tool.get('type') in BLOCKED_TOOL_TYPES:
        return True
    server = tool.get('server') or {}
    return server.get('is_terminal') is True


def filter_stateless_tools(form_data: dict, metadata: dict) -> set[str]:
    """Hide interactive/client-side tools and disable interactive approval.

    Returns the names removed from the tool set.
    """
    tools = dict(metadata.get('tools') or {})
    blocked = {name for name, tool in tools.items() if _blocked_tool(name, tool)}
    if 'ask_user' in tools:
        blocked.add('ask_user')

    metadata['tools'] = {name: tool for name, tool in tools.items() if name not in blocked}

    specs = form_data.get('tools')
    if isinstance(specs, list):
        form_data['tools'] = [
            spec for spec in specs if (spec.get('function') or {}).get('name') not in blocked | {'ask_user'}
        ]

    params = metadata.setdefault('params', {})
    if params.get('tool_approval_mode') != 'full':
        log.debug('Stateless API: forcing tool_approval_mode=full')
        params['tool_approval_mode'] = 'full'

    return blocked


def _trace_limits(metadata: dict) -> tuple[int, int]:
    try:
        entry_limit = int(metadata.get('tool_trace_max_bytes') or DEFAULT_TRACE_ENTRY_BYTES)
    except (TypeError, ValueError):
        entry_limit = DEFAULT_TRACE_ENTRY_BYTES
    try:
        total_limit = int(metadata.get('tool_trace_max_total_bytes') or DEFAULT_TRACE_TOTAL_BYTES)
    except (TypeError, ValueError):
        total_limit = DEFAULT_TRACE_TOTAL_BYTES

    entry_limit = max(0, min(entry_limit, MAX_TRACE_ENTRY_BYTES))
    total_limit = max(0, min(total_limit, MAX_TRACE_TOTAL_BYTES))
    return entry_limit, total_limit


def _trace_mode(metadata: dict) -> str:
    mode = metadata.get('tool_trace') or 'none'
    return mode if mode in TOOL_TRACE_MODES else 'none'


def _strip_data_uris(text: str) -> str:
    if not isinstance(text, str):
        text = str(text)
    return _DATA_URI_RE.sub('[data-uri omitted]', text)


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if not isinstance(text, str):
        text = str(text)
    if limit <= 0:
        return '', bool(text)
    encoded = text.encode('utf-8')
    if len(encoded) <= limit:
        return text, False
    return encoded[:limit].decode('utf-8', 'ignore') + '…', True


def _compact_source(source: dict) -> dict | None:
    if not isinstance(source, dict):
        return None
    origin = source.get('source') or {}
    if not isinstance(origin, dict):
        origin = {}

    compact_origin = {key: origin[key] for key in ('id', 'name', 'type', 'url') if origin.get(key)}
    if not compact_origin:
        return None

    compact = {'source': compact_origin}
    metadata = source.get('metadata')
    if isinstance(metadata, list):
        compact['metadata'] = [
            {
                key: item[key]
                for key in ('source', 'name', 'url', 'file_id', 'note_id', 'knowledge_name', 'type')
                if isinstance(item, dict) and item.get(key)
            }
            for item in metadata[:3]
            if isinstance(item, dict)
        ]
    return compact


def _compact_file(file_item: dict) -> dict:
    return {
        key: file_item[key]
        for key in ('id', 'name', 'url', 'type', 'content_type', 'size')
        if file_item.get(key) not in (None, '')
    }


def _files_manifest(files: list[dict]) -> str:
    lines = []
    for file_item in files:
        label = file_item.get('name') or file_item.get('id') or file_item.get('url') or 'file'
        location = file_item.get('url') or file_item.get('path') or ''
        lines.append(f'- {label}' + (f' ({location})' if location else ''))
    return '\n\nFiles:\n' + '\n'.join(lines) if lines else ''


def _add_event(events: list, key: str, value: Any) -> None:
    for event in events:
        if isinstance(event, dict) and key in event and isinstance(event[key], list):
            event[key].extend(value)
            return
    events.append({key: value})


def _tool_trace_entry(
    call: dict,
    arguments: dict,
    result: Any,
    mode: str,
    started: float,
    entry_limit: int,
) -> dict:
    name = call.get('function', {}).get('name', '')
    call_id = call.get('id', '')
    content = tool_result_content(result) if result is not None else ''

    entry = {
        'call_id': call_id,
        'name': name,
        'status': 'failed' if _is_tool_result_error(content) else 'completed',
        'duration_ms': int((time.monotonic() - started) * 1000),
    }
    if mode == 'full':
        entry['arguments'] = arguments
        text = _strip_data_uris(content)
        text, truncated = _truncate(text, entry_limit)
        entry['result'] = text
        entry['bytes'] = len(content.encode('utf-8'))
        entry['truncated'] = truncated
    return entry


def _append_trace(
    trace: list[dict],
    entry: dict,
    total_limit: int,
    used_bytes: int,
) -> tuple[int, bool]:
    """Append a trace entry, enforcing the overall byte cap."""
    size = len(JSONCodec.dumps(entry, ensure_ascii=False).encode('utf-8'))
    if used_bytes + size > total_limit:
        entry = {key: value for key, value in entry.items() if key in ('call_id', 'name', 'status', 'duration_ms')}
        entry['result'] = '[omitted: total trace cap]'
        entry['truncated'] = True
        return used_bytes, True
    trace.append(entry)
    return used_bytes + size, False
