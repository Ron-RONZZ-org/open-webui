"""Tests for the local Open WebUI chat fetcher."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fetch_chats as fc  # noqa: E402

CHAT_ID = "5f9b51b1-fb4f-46a7-a5b1-0dc325ad6525"
OTHER_ID = "11111111-2222-3333-4444-555555555555"


def sample_chat() -> dict:
    return {
        "id": CHAT_ID,
        "title": "Poisson ratio",
        "created_at": "2026-12-07T10:00:00Z",
        "updated_at": "2026-12-07T10:05:00Z",
        "history": {
            "currentId": "a3",
            "messages": {
                "a1": {
                    "id": "a1",
                    "parentId": None,
                    "childrenIds": ["a2"],
                    "role": "user",
                    "content": "Illustrate \\nu",
                },
                "a2": {
                    "id": "a2",
                    "parentId": "a1",
                    "childrenIds": ["a3"],
                    "role": "assistant",
                    "model": "veramiko-illustrator",
                    "content": [{"type": "text", "text": "Drew the figure."}],
                },
                "a3": {
                    "id": "a3",
                    "parentId": "a2",
                    "childrenIds": [],
                    "role": "user",
                    "content": "Make it dark",
                },
            },
        },
    }


class FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class ParseChatIdTest(unittest.TestCase):
    def test_full_url(self) -> None:
        self.assertEqual(
            fc.parse_chat_id(f"https://llm.ronzz.org/c/{CHAT_ID}"), CHAT_ID
        )

    def test_bare_uuid(self) -> None:
        self.assertEqual(fc.parse_chat_id(CHAT_ID), CHAT_ID)

    def test_share_link_is_rejected(self) -> None:
        with self.assertRaises(fc.ChatParseError):
            fc.parse_chat_id(f"https://llm.ronzz.org/s/{CHAT_ID}")

    def test_not_a_chat(self) -> None:
        with self.assertRaises(fc.ChatParseError):
            fc.parse_chat_id("https://example.org/hello")


class ActiveChainTest(unittest.TestCase):
    def test_follows_the_parent_chain(self) -> None:
        chain = fc.active_chain(sample_chat())
        self.assertEqual([m["id"] for m in chain], ["a1", "a2", "a3"])

    def test_missing_current_falls_back_to_last(self) -> None:
        chat = sample_chat()
        chat["history"].pop("currentId")
        self.assertEqual(len(fc.active_chain(chat)), 3)


class MarkdownTest(unittest.TestCase):
    def test_roles_and_content(self) -> None:
        text = fc.render_markdown(sample_chat())
        self.assertIn("# Poisson ratio", text)
        self.assertIn("## user", text)
        self.assertIn("## assistant (veramiko-illustrator)", text)
        self.assertIn("Drew the figure.", text)
        self.assertIn("Make it dark", text)

    def test_api_wrapper_shape(self) -> None:
        body = sample_chat()
        wrapped = {"id": CHAT_ID, "title": body["title"], "chat": body}
        text = fc.render_markdown(wrapped)
        self.assertIn("## assistant (veramiko-illustrator)", text)
        self.assertIn("Drew the figure.", text)


class FetchChatTest(unittest.TestCase):
    def test_sets_bearer_and_decodes(self) -> None:
        seen: dict = {}

        def fake_urlopen(request, timeout):
            seen["auth"] = request.get_header("Authorization")
            seen["url"] = request.full_url
            return FakeResponse(json.dumps(sample_chat()).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            chat = fc.fetch_chat("https://llm.ronzz.org", CHAT_ID, "secret")
        self.assertEqual(chat["id"], CHAT_ID)
        self.assertEqual(seen["auth"], "Bearer secret")
        self.assertEqual(seen["url"], f"https://llm.ronzz.org/api/v1/chats/{CHAT_ID}")

    def test_401_is_an_auth_error(self) -> None:
        error = fc.urllib.error.HTTPError("u", 401, "no", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(fc.ChatAuthError):
                fc.fetch_chat("https://llm.ronzz.org", CHAT_ID, "bad")


class WriteChatTest(unittest.TestCase):
    def test_writes_private_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "chats"
            paths = fc.write_chat(out, sample_chat())
            self.assertEqual(paths[0].name, f"{CHAT_ID}.json")
            self.assertEqual(paths[1].name, f"{CHAT_ID}.md")
            self.assertEqual(json.loads(paths[0].read_text())["id"], CHAT_ID)
            self.assertEqual(os.stat(paths[0]).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(paths[1]).st_mode & 0o777, 0o600)

    def test_refuses_to_overwrite_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "chats"
            fc.write_chat(out, sample_chat())
            with self.assertRaises(fc.ChatFetchError):
                fc.write_chat(out, sample_chat())


class RunTest(unittest.TestCase):
    def test_continues_past_a_failure(self) -> None:
        good = sample_chat()

        def fake_fetch(base_url, chat_id, api_key, timeout=60):
            if chat_id == OTHER_ID:
                raise fc.ChatFetchError("boom")
            return good

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(fc, "fetch_chat", fake_fetch):
                written, failures = fc.run(
                    [f"https://llm.ronzz.org/c/{OTHER_ID}", f"https://llm.ronzz.org/c/{CHAT_ID}"],
                    out_dir=Path(tmp),
                    api_key="secret",
                )
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0], f"https://llm.ronzz.org/c/{OTHER_ID}")
        self.assertEqual(len(written), 2)


if __name__ == "__main__":
    unittest.main()
