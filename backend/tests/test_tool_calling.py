from __future__ import annotations

import unittest

from open_webui.utils.tool_calling import tool_call_key, tool_repetition_error


class ToolRepetitionTest(unittest.TestCase):
    def test_key_normalizes_key_order_and_types(self):
        first = {'name': 'edit', 'arguments': '{"b": 1, "a": "x"}'}
        second = {'name': 'edit', 'arguments': '{"a": "x", "b": 1}'}
        self.assertEqual(tool_call_key(first), tool_call_key(second))

    def test_key_handles_python_literal(self):
        first = {'name': 'edit', 'arguments': "{'a': 1, 'b': 2}"}
        second = {'name': 'edit', 'arguments': '{"b": 2, "a": 1}'}
        self.assertEqual(tool_call_key(first), tool_call_key(second))

    def test_blocks_third_identical_failed_call(self):
        call = {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'}
        history = [
            {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'},
            {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'},
        ]
        error = tool_repetition_error(call, history)
        self.assertIsNotNone(error)
        self.assertIn('failed twice', error)

    def test_success_breaks_failure_streak(self):
        call = {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'}
        history = [
            {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'},
            {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'completed'},
        ]
        self.assertIsNone(tool_repetition_error(call, history))

    def test_different_arguments_not_blocked(self):
        call = {'name': 'edit', 'arguments': '{"a": 2}', 'status': 'failed'}
        history = [
            {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'},
            {'name': 'edit', 'arguments': '{"a": 1}', 'status': 'failed'},
        ]
        self.assertIsNone(tool_repetition_error(call, history))


if __name__ == '__main__':
    unittest.main()
