#!/usr/bin/env python3
"""Fetch Open WebUI chats by URL into local JSON + Markdown files.

Auth comes from a local secret, never from the command line:

1. ``--api-key-file PATH``
2. ``$OWUI_API_KEY``
3. ``~/.local/share/opencode/.secrets/owui-api-key`` (a symlink to the prompt-hub key)

The key is read and used in the Authorization header only; it is never printed or written.

Usage::

    fetch_chats.py https://llm.ronzz.org/c/<uuid> [<uuid> ...]
    fetch_chats.py --out ~/chats --no-markdown <uuid> <uuid>

Each chat becomes ``<id>.json`` (the raw ``/api/v1/chats/<id>`` document) and, unless
``--no-markdown`` is given, ``<id>.md`` (the active conversation as a readable transcript).
The output directory defaults to ``tools/ronzz/chats`` next to this file.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://llm.ronzz.org"
DEFAULT_KEY_FILE = Path.home() / ".local/share/opencode/.secrets/owui-api-key"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "chats"
TIMEOUT_SECONDS = 60

UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class ChatFetchError(RuntimeError):
    """A chat could not be parsed, fetched, or written."""


class ChatParseError(ChatFetchError):
    """The value is not an Open WebUI chat URL or id."""


class ChatAuthError(ChatFetchError):
    """The API key was rejected."""


class ChatNotFoundError(ChatFetchError):
    """The chat does not exist (or is not visible to this account)."""


def parse_chat_id(value: str) -> str:
    """Extract the chat uuid from ``https://llm.ronzz.org/c/<uuid>`` or a bare uuid."""
    text = value.strip()
    if "/s/" in text:
        raise ChatParseError(
            f"{value!r} is a share link (/s/), not a chat URL; use the /c/<uuid> URL"
        )
    match = UUID_RE.search(text)
    if match is None:
        raise ChatParseError(f"not an Open WebUI chat URL or uuid: {value!r}")
    return match.group(0)


def content_text(content: Any) -> str:
    """Flatten a message ``content`` (string or list of parts) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str) and part.get("type") in ("text", "output_text"):
                    parts.append(text)
            elif isinstance(part, str):
                parts.append(part)
        return "\n".join(parts)
    return ""


def _chat_body(chat: dict[str, Any]) -> dict[str, Any]:
    """The conversation body: ``/api/v1/chats/<id>`` wraps it under ``chat``."""
    body = chat.get("chat")
    return body if isinstance(body, dict) else chat


def active_chain(chat: dict[str, Any]) -> list[dict[str, Any]]:
    """The messages on the active branch, oldest first (root → currentId → parent chain)."""
    body = _chat_body(chat)
    history = body.get("history") or {}
    messages = history.get("messages") or {}
    current = (
        history.get("currentId")
        or body.get("current_message_id")
        or chat.get("current_message_id")
    )
    if current not in messages:
        current = next(reversed(messages), None) if messages else None
    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    while isinstance(current, str) and current in messages and current not in seen:
        seen.add(current)
        message = messages[current]
        chain.append(message)
        parent = message.get("parentId")
        current = parent if isinstance(parent, str) else None
    chain.reverse()
    return chain


def render_markdown(chat: dict[str, Any]) -> str:
    """Render the active branch of a fetched chat as a readable Markdown transcript."""
    body = _chat_body(chat)
    title = str(chat.get("title") or body.get("title") or "(untitled chat)")
    lines = [f"# {title}", ""]
    lines.append(f"- id: `{chat.get('id') or body.get('id', '')}`")
    created = chat.get("created_at") or body.get("created_at")
    updated = chat.get("updated_at") or body.get("updated_at")
    if created:
        lines.append(f"- created: {created}")
    if updated:
        lines.append(f"- updated: {updated}")
    lines.append("")
    for message in active_chain(chat):
        role = str(message.get("role") or "unknown")
        model = message.get("model")
        heading = f"## {role}" + (f" ({model})" if model else "")
        lines.extend([heading, "", content_text(message.get("content")).strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def read_api_key(path: str | None) -> str:
    """Resolve the API key: explicit file, then ``$OWUI_API_KEY``, then the local secret."""
    if path:
        key_file = Path(path).expanduser()
    elif os.environ.get("OWUI_API_KEY"):
        return os.environ["OWUI_API_KEY"].strip()
    else:
        key_file = DEFAULT_KEY_FILE
    try:
        key = key_file.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise ChatAuthError(f"cannot read the API key from {key_file}: {error}") from error
    if not key:
        raise ChatAuthError(f"the API key file {key_file} is empty")
    return key


def fetch_chat(
    base_url: str, chat_id: str, api_key: str, *, timeout: int = TIMEOUT_SECONDS
) -> dict[str, Any]:
    """GET ``/api/v1/chats/<id>`` and return the decoded chat document."""
    url = f"{base_url.rstrip('/')}/api/v1/chats/{chat_id}"
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise ChatAuthError(
                f"the API key was rejected for chat {chat_id} (HTTP {error.code})"
            ) from error
        if error.code == 404:
            raise ChatNotFoundError(f"chat {chat_id} was not found (HTTP 404)") from error
        raise ChatFetchError(f"HTTP {error.code} fetching chat {chat_id}") from error
    except urllib.error.URLError as error:
        raise ChatFetchError(f"cannot reach {base_url}: {error.reason}") from error
    except TimeoutError as error:
        raise ChatFetchError(f"timed out fetching chat {chat_id}") from error
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as error:
        raise ChatFetchError(f"invalid JSON for chat {chat_id}: {error}") from error
    if not isinstance(data, dict):
        raise ChatFetchError(f"unexpected response for chat {chat_id}: not a JSON object")
    return data


def write_chat(
    out_dir: Path,
    chat: dict[str, Any],
    *,
    markdown: bool = True,
    overwrite: bool = False,
) -> list[Path]:
    """Write one chat as ``<id>.json`` (+ ``<id>.md``) with private permissions."""
    chat_id = str(chat.get("id") or _chat_body(chat).get("id") or "")
    if UUID_RE.fullmatch(chat_id) is None:
        raise ChatFetchError(f"the response has no usable chat id: {chat_id!r}")
    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    paths = [out_dir / f"{chat_id}.json"]
    if markdown:
        paths.append(out_dir / f"{chat_id}.md")
    if not overwrite:
        existing = next((path for path in paths if path.exists()), None)
        if existing is not None:
            raise ChatFetchError(f"{existing} exists; use --overwrite to replace it")
    json_path = paths[0]
    json_path.write_text(
        json.dumps(chat, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.chmod(json_path, 0o600)
    if markdown:
        md_path = paths[1]
        md_path.write_text(render_markdown(chat), encoding="utf-8")
        os.chmod(md_path, 0o600)
    return paths


def run(
    urls: list[str],
    *,
    out_dir: Path,
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    markdown: bool = True,
    overwrite: bool = False,
    dry_run: bool = False,
) -> tuple[list[Path], list[tuple[str, str]]]:
    """Fetch every URL, continuing past failures; return (written paths, [(url, error)])."""
    written: list[Path] = []
    failures: list[tuple[str, str]] = []
    for value in urls:
        try:
            chat_id = parse_chat_id(value)
            if dry_run:
                print(f"would fetch {chat_id} -> {out_dir}")
                continue
            chat = fetch_chat(base_url, chat_id, api_key)
            paths = write_chat(out_dir, chat, markdown=markdown, overwrite=overwrite)
        except ChatFetchError as error:
            failures.append((value, str(error)))
            print(f"error: {value}: {error}", file=sys.stderr)
            continue
        for path in paths:
            print(path)
        written.extend(paths)
    return written, failures


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch Open WebUI chats by URL into local JSON + Markdown files."
    )
    parser.add_argument("urls", nargs="+", metavar="URL", help="chat URL or uuid")
    parser.add_argument("--out", default=str(DEFAULT_OUT_DIR), help="output directory")
    parser.add_argument("--api-key-file", default=None, help="file holding the API key")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Open WebUI base URL")
    parser.add_argument("--no-markdown", action="store_true", help="write JSON only")
    parser.add_argument("--overwrite", action="store_true", help="replace existing files")
    parser.add_argument("--dry-run", action="store_true", help="parse and report, write nothing")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        api_key = read_api_key(args.api_key_file)
    except ChatAuthError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    _, failures = run(
        args.urls,
        out_dir=Path(args.out).expanduser(),
        api_key=api_key,
        base_url=args.base_url,
        markdown=not args.no_markdown,
        overwrite=args.overwrite,
        dry_run=args.dry_run,
    )
    if failures:
        print(f"{len(failures)} of {len(args.urls)} chat(s) failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
