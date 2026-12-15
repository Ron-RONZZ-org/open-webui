from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from open_webui.utils.tool_payloads import (
    PAYLOAD_REF_PREFIX,
    ToolPayloadError,
    default_payload_root,
    load_payload,
    prune_expired,
    resolve_payload_references,
    resolve_tool_arguments,
    save_payload,
)


class ToolPayloadsTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = self.tempdir.name

    def tearDown(self):
        self.tempdir.cleanup()

    def test_save_load_and_resolve_nested(self):
        record = save_payload(self.root, 'u1', 'c1', 'long page text', 'page.md')
        self.assertEqual(record['bytes'], len('long page text'))
        loaded = load_payload(self.root, 'u1', 'c1', record['id'])
        self.assertEqual(loaded['content'], 'long page text')

        ref = f'{PAYLOAD_REF_PREFIX}{record["id"]}'
        resolved = resolve_payload_references(
            {'text': ref, 'nested': [ref, 'literal'], 'keep': 1},
            'u1',
            'c1',
            root=self.root,
        )
        self.assertEqual(resolved['text'], 'long page text')
        self.assertEqual(resolved['nested'], ['long page text', 'literal'])
        self.assertEqual(resolved['keep'], 1)

    def test_chat_and_user_scope_are_enforced(self):
        record = save_payload(self.root, 'u1', 'c1', 'secret')
        with self.assertRaises(ToolPayloadError):
            load_payload(self.root, 'u1', 'c2', record['id'])
        with self.assertRaises(ToolPayloadError):
            load_payload(self.root, 'u2', 'c1', record['id'])

    def test_invalid_reference_and_missing_payload(self):
        with self.assertRaises(ToolPayloadError):
            resolve_payload_references('@payload:not-an-id', 'u1', 'c1', root=self.root)
        with self.assertRaises(ToolPayloadError):
            resolve_payload_references('@payload:pay_0000000000000000', 'u1', 'c1', root=self.root)

    def test_size_limit(self):
        with mock.patch.dict(os.environ, {'TOOL_PAYLOAD_MAX_BYTES': '3'}):
            with self.assertRaises(ToolPayloadError):
                save_payload(self.root, 'u1', 'c1', 'abcd')

    def test_resolve_arguments_preserves_unrelated_formatting(self):
        original = '{"text": "plain"}'
        resolved, error = resolve_tool_arguments(original, 'u1', 'c1', root=self.root)
        self.assertIsNone(error)
        self.assertEqual(resolved, original)

        record = save_payload(self.root, 'u1', 'c1', 'line 1\nline 2')
        arguments = json.dumps({'text': f'{PAYLOAD_REF_PREFIX}{record["id"]}'})
        resolved, error = resolve_tool_arguments(arguments, 'u1', 'c1', root=self.root)
        self.assertIsNone(error)
        self.assertEqual(json.loads(resolved)['text'], 'line 1\nline 2')

    def test_unsafe_chat_id_is_hashed_not_used_as_path(self):
        record = save_payload(self.root, 'u1', 'channel:abc/../x', 'value')
        self.assertEqual(load_payload(self.root, 'u1', 'channel:abc/../x', record['id'])['content'], 'value')
        self.assertFalse(os.path.exists(os.path.join(self.root, 'channel:abc')))

    def test_prune_expired(self):
        record = save_payload(self.root, 'u1', 'c1', 'old')
        path = os.path.join(self.root, 'u1', f'{record["id"]}.json')
        with open(path, encoding='utf-8') as handle:
            stored = json.load(handle)
        stored['created_at'] = 1
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(stored, handle, ensure_ascii=False)
        removed = prune_expired(self.root, user_id='u1', now=10_000_000, ttl_seconds=1)
        self.assertEqual(removed, 1)
        with self.assertRaises(ToolPayloadError):
            load_payload(self.root, 'u1', 'c1', record['id'])

    def test_default_root_uses_data_dir(self):
        fake_env = types.SimpleNamespace(DATA_DIR='/tmp/data')
        with mock.patch.dict(sys.modules, {'open_webui.env': fake_env}):
            self.assertEqual(default_payload_root(), '/tmp/data/tool_payloads')


if __name__ == '__main__':
    unittest.main()
