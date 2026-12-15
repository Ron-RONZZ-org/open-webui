"""Server-side payload storage and ``@payload:<id>`` reference resolution.

Pure stdlib: the storage root is passed in by tests and resolved lazily from
``DATA_DIR`` at runtime. Payloads are scoped to a user and a chat so a reference
created in one conversation cannot be resolved from another.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import uuid
from typing import Any

log = logging.getLogger(__name__)

PAYLOAD_REF_PREFIX = '@payload:'
PAYLOAD_ID_RE = re.compile(r'^pay_[0-9a-f]{16,32}$')
SAFE_COMPONENT_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')
DEFAULT_MAX_PAYLOAD_BYTES = 5 * 1024 * 1024
DEFAULT_PAYLOAD_TTL_SECONDS = 7 * 24 * 3600


class ToolPayloadError(ValueError):
    """A payload reference is invalid, missing, too large, or out of scope."""


def _max_payload_bytes() -> int:
    try:
        return max(int(os.getenv('TOOL_PAYLOAD_MAX_BYTES', str(DEFAULT_MAX_PAYLOAD_BYTES))), 1)
    except (TypeError, ValueError):
        return DEFAULT_MAX_PAYLOAD_BYTES


def _payload_ttl_seconds() -> int:
    try:
        return max(int(os.getenv('TOOL_PAYLOAD_TTL_SECONDS', str(DEFAULT_PAYLOAD_TTL_SECONDS))), 1)
    except (TypeError, ValueError):
        return DEFAULT_PAYLOAD_TTL_SECONDS


def default_payload_root() -> str:
    from open_webui.env import DATA_DIR

    return os.path.join(str(DATA_DIR), 'tool_payloads')


def _component_key(value: str) -> str:
    text = str(value or '')
    if SAFE_COMPONENT_RE.fullmatch(text):
        return text
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]
    return f'h-{digest}'


def _user_dir(root: str, user_id: str) -> str:
    if not user_id:
        raise ToolPayloadError('payload requires a user context')
    return os.path.join(root, _component_key(user_id))


def _payload_path(root: str, user_id: str, payload_id: str) -> str:
    if not PAYLOAD_ID_RE.fullmatch(str(payload_id or '')):
        raise ToolPayloadError(f'invalid payload id: {payload_id!r}')
    return os.path.join(_user_dir(root, user_id), f'{payload_id}.json')


def _write_record(path: str, record: dict) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    tmp_path = f'{path}.tmp-{uuid.uuid4().hex}'
    with open(tmp_path, 'w', encoding='utf-8') as handle:
        json.dump(record, handle, ensure_ascii=False)
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, path)


def _read_record(path: str) -> dict:
    with open(path, encoding='utf-8') as handle:
        record = json.load(handle)
    if not isinstance(record, dict):
        raise ToolPayloadError('stored payload record is malformed')
    return record


def save_payload(root: str, user_id: str, chat_id: str, content: str, name: str = '') -> dict:
    """Store one text payload and return its metadata record."""
    if not isinstance(content, str):
        raise ToolPayloadError('payload content must be text')
    data = content.encode('utf-8')
    max_bytes = _max_payload_bytes()
    if len(data) > max_bytes:
        raise ToolPayloadError(f'payload is {len(data)} bytes; the limit is {max_bytes} bytes')

    payload_id = f'pay_{uuid.uuid4().hex[:24]}'
    record = {
        'id': payload_id,
        'user_id': str(user_id),
        'chat_id': str(chat_id or ''),
        'name': str(name or ''),
        'bytes': len(data),
        'created_at': time.time(),
        'content': content,
    }
    _write_record(_payload_path(root, user_id, payload_id), record)
    prune_expired(root, user_id=user_id)
    return {key: value for key, value in record.items() if key != 'content'}


def load_payload(root: str, user_id: str, chat_id: str, payload_id: str) -> dict:
    path = _payload_path(root, user_id, payload_id)
    try:
        record = _read_record(path)
    except FileNotFoundError as exc:
        raise ToolPayloadError(f'payload {payload_id} was not found') from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ToolPayloadError(f'payload {payload_id} could not be read') from exc

    if str(record.get('user_id')) != str(user_id):
        raise ToolPayloadError(f'payload {payload_id} is not available to this user')
    if str(record.get('chat_id') or '') != str(chat_id or ''):
        raise ToolPayloadError(f'payload {payload_id} is not available in this chat')
    if not isinstance(record.get('content'), str):
        raise ToolPayloadError(f'payload {payload_id} is malformed')
    return record


def resolve_payload_references(value: Any, user_id: str, chat_id: str, root: str | None = None) -> Any:
    """Resolve exact ``@payload:<id>`` strings recursively inside tool arguments."""
    if isinstance(value, str):
        if not value.startswith(PAYLOAD_REF_PREFIX):
            return value
        payload_id = value[len(PAYLOAD_REF_PREFIX) :].strip()
        if not PAYLOAD_ID_RE.fullmatch(payload_id):
            raise ToolPayloadError(f'invalid payload reference: {value}')
        record = load_payload(root or default_payload_root(), user_id, chat_id, payload_id)
        return record['content']
    if isinstance(value, list):
        return [resolve_payload_references(item, user_id, chat_id, root) for item in value]
    if isinstance(value, dict):
        return {key: resolve_payload_references(item, user_id, chat_id, root) for key, item in value.items()}
    return value


def resolve_tool_arguments(
    arguments: str, user_id: str, chat_id: str, root: str | None = None
) -> tuple[str, str | None]:
    """Resolve payload references in a JSON argument object.

    Returns ``(arguments, error)``. Arguments without the reference prefix are
    returned verbatim so unrelated formatting is preserved.
    """
    if not isinstance(arguments, str) or PAYLOAD_REF_PREFIX not in arguments:
        return arguments, None
    try:
        params = json.loads(arguments)
    except (json.JSONDecodeError, TypeError, ValueError):
        return arguments, None
    if not isinstance(params, dict):
        return arguments, None
    try:
        resolved = resolve_payload_references(params, user_id, chat_id, root)
    except ToolPayloadError as exc:
        return arguments, str(exc)
    return json.dumps(resolved, ensure_ascii=False), None


def prune_expired(
    root: str,
    *,
    user_id: str | None = None,
    now: float | None = None,
    ttl_seconds: int | None = None,
) -> int:
    """Delete payload records older than the TTL. Returns the number removed."""
    cutoff = (time.time() if now is None else now) - (
        _payload_ttl_seconds() if ttl_seconds is None else max(int(ttl_seconds), 1)
    )
    base = _user_dir(root, user_id) if user_id else root
    if not os.path.isdir(base):
        return 0
    removed = 0
    for dirpath, _dirnames, filenames in os.walk(base):
        for filename in filenames:
            if not filename.endswith('.json'):
                continue
            path = os.path.join(dirpath, filename)
            try:
                record = _read_record(path)
                created_at = float(record.get('created_at') or 0)
                if created_at and created_at < cutoff:
                    os.remove(path)
                    removed += 1
            except (OSError, ValueError, json.JSONDecodeError):
                log.warning('Could not inspect payload file %s', path)
    return removed
