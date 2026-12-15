from __future__ import annotations

import asyncio
import unittest

from open_webui.utils.ask_user import request_user_input
from open_webui.utils.socket_sessions import (
    is_input_event_type,
    resolve_event_session_id,
)


class SocketSessionsTest(unittest.TestCase):
    def test_input_event_types(self):
        self.assertTrue(is_input_event_type('request:user_input'))
        self.assertTrue(is_input_event_type('confirmation'))
        self.assertFalse(is_input_event_type('execute:python'))
        self.assertFalse(is_input_event_type(None))

    def test_live_owned_session_wins(self):
        self.assertEqual(
            resolve_event_session_id('old', {'id': 'u1'}, 'u1', 'new'),
            'old',
        )

    def test_stale_session_moves_to_candidate(self):
        self.assertEqual(
            resolve_event_session_id('old', None, 'u1', 'new'),
            'new',
        )

    def test_wrong_owner_moves_to_candidate(self):
        self.assertEqual(
            resolve_event_session_id('old', {'id': 'other'}, 'u1', 'new'),
            'new',
        )

    def test_no_candidate_keeps_original(self):
        self.assertEqual(
            resolve_event_session_id('old', None, 'u1', None),
            'old',
        )


class AskUserDisconnectedWordingTest(unittest.TestCase):
    def test_disconnected_error_has_non_retry_guidance(self):
        async def event_call(_payload):
            return {'error': 'Client session disconnected.'}

        result = asyncio.run(
            request_user_input(
                event_call,
                [
                    {
                        'id': 'q1',
                        'question': 'Approve?',
                        'options': [
                            {'label': 'Approve', 'description': 'Yes', 'value': 'approve'},
                            {'label': 'Reject', 'description': 'No', 'value': 'reject'},
                        ],
                    }
                ],
            )
        )
        self.assertEqual(result['status'], 'error')
        self.assertIn('do not retry', result['error'].lower())
        self.assertIn('reopen this chat tab', result['error'].lower())


if __name__ == '__main__':
    unittest.main()
