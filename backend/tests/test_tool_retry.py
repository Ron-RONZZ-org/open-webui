from __future__ import annotations

import unittest

from open_webui.utils.tool_retry import (
    MAX_CONSECUTIVE_FAILURES,
    count_consecutive_failures,
    find_tool_call,
)


def call(call_id, name, arguments='{}', status='completed', **extra):
    return {
        'type': 'function_call',
        'id': call_id,
        'call_id': call_id,
        'name': name,
        'arguments': arguments,
        'status': status,
        **extra,
    }


def output(call_id, text='ok', status='completed'):
    return {
        'type': 'function_call_output',
        'id': f'fco_{call_id}',
        'call_id': call_id,
        'output': [{'type': 'input_text', 'text': text}],
        'status': status,
    }


class ToolRetryHelpersTest(unittest.TestCase):
    def test_find_most_recent_tool_call(self):
        message = [
            call('c1', 'edit_page', '{"text": "a"}'),
            output('c1'),
            call('c2', 'execute_code', '{"code": "print(1)"}'),
            output('c2'),
            call('c3', 'display_file', '{}', status='in_progress'),
        ]
        found, result = find_tool_call([message])
        self.assertEqual(found['call_id'], 'c2')
        self.assertEqual(result['call_id'], 'c2')

    def test_find_by_id_in_earlier_messages(self):
        older = [call('c1', 'edit_page'), output('c1')]
        newer = [call('c2', 'execute_code'), output('c2')]
        found, _ = find_tool_call([newer, older], call_id='c1')
        self.assertEqual(found['call_id'], 'c1')

    def test_skip_retry_tool_calls_and_rejected_outputs(self):
        message = [
            call('c1', 'retry_tool_call', '{"call_id": "c0"}'),
            output('c1'),
            call('c2', 'edit_page'),
            output('c2', 'Error: tool call rejected by user.', status='rejected'),
        ]
        found, _ = find_tool_call([message])
        self.assertIsNone(found)

    def test_find_successful_and_failed_calls_both_retryable(self):
        message = [
            call('c1', 'edit_page'),
            output('c1'),
            call('c2', 'execute_code'),
            output('c2', 'Error: boom', status='failed'),
        ]
        found_ok, _ = find_tool_call([message], call_id='c1')
        found_failed, _ = find_tool_call([message], call_id='c2')
        self.assertEqual(found_ok['call_id'], 'c1')
        self.assertEqual(found_failed['call_id'], 'c2')

    def test_consecutive_failures_include_original_call(self):
        message = [
            call('c1', 'edit_page'),
            output('c1', 'Error: boom', status='failed'),
        ]
        self.assertEqual(count_consecutive_failures([message], 'c1'), 1)

        retry1 = [
            call('r1', 'retry_tool_call', '{"call_id": "c1"}'),
            output('r1', 'Error: boom', status='failed'),
        ]
        retry2 = [
            call('r2', 'retry_tool_call', '{"call_id": "c1"}'),
            output('r2', 'Error: boom', status='failed'),
        ]
        self.assertEqual(count_consecutive_failures([message, retry1, retry2], 'c1'), 3)
        self.assertGreaterEqual(3, MAX_CONSECUTIVE_FAILURES)

    def test_success_resets_failure_streak(self):
        message = [call('c1', 'edit_page'), output('c1', 'Error: boom', status='failed')]
        retry_ok = [call('r1', 'retry_tool_call', '{"call_id": "c1"}'), output('r1', 'ok')]
        retry_failed = [
            call('r2', 'retry_tool_call', '{"call_id": "c1"}'),
            output('r2', 'Error: boom', status='failed'),
        ]
        self.assertEqual(count_consecutive_failures([message, retry_ok, retry_failed], 'c1'), 1)

    def test_default_retry_uses_annotated_target(self):
        message = [call('c1', 'edit_page'), output('c1', 'Error: boom', status='failed')]
        retry = [
            call('r1', 'retry_tool_call', '{}', retry_target_call_id='c1'),
            output('r1', 'Error: boom', status='failed'),
        ]
        self.assertEqual(count_consecutive_failures([message, retry], 'c1'), 2)


if __name__ == '__main__':
    unittest.main()
