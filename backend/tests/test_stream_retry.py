from __future__ import annotations

import asyncio
import os
import random
import unittest
from unittest import mock

from open_webui.utils.stream_retry import (
    DEFAULT_BASE_DELAY,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_DELAY,
    is_transient_stream_error,
    retry_transient_stream,
    stream_retry_attempts,
    stream_retry_base_delay,
    stream_retry_delay,
    stream_retry_max_delay,
)


class ClientPayloadError(Exception):
    pass


class ServerDisconnectedError(Exception):
    pass


class ClientResponseError(Exception):
    pass


class TransientErrorClassificationTest(unittest.TestCase):
    def test_builtin_connection_reset_is_transient(self):
        self.assertTrue(is_transient_stream_error(ConnectionResetError(104, 'Connection reset by peer')))

    def test_aiohttp_class_name_is_transient_without_import(self):
        self.assertTrue(is_transient_stream_error(ClientPayloadError('incomplete')))
        self.assertTrue(is_transient_stream_error(ServerDisconnectedError('closed')))

    def test_wrapped_cause_chain_is_transient(self):
        try:
            try:
                raise ConnectionResetError(104, 'Connection reset by peer')
            except ConnectionResetError as cause:
                raise RuntimeError('upstream failed') from cause
        except RuntimeError as outer:
            self.assertTrue(is_transient_stream_error(outer))

    def test_timeout_is_transient(self):
        self.assertTrue(is_transient_stream_error(TimeoutError()))
        self.assertTrue(is_transient_stream_error(asyncio.TimeoutError()))

    def test_http_status_error_is_not_transient(self):
        self.assertFalse(is_transient_stream_error(ClientResponseError('400 Bad Request')))

    def test_value_error_is_not_transient(self):
        self.assertFalse(is_transient_stream_error(ValueError('bad input')))

    def test_cancelled_error_is_not_transient(self):
        self.assertFalse(is_transient_stream_error(asyncio.CancelledError()))


class RetryDelayTest(unittest.TestCase):
    class _FixedRandom(random.Random):
        def __init__(self, value):
            super().__init__()
            self._value = value

        def random(self):
            return self._value

    def test_exponential_backoff_grows(self):
        low = self._FixedRandom(0.0)
        attempts = [stream_retry_delay(n, base_delay=1.0, max_delay=8.0, rng=low) for n in range(4)]
        self.assertEqual(attempts, [0.5, 1.0, 2.0, 4.0])

    def test_equal_jitter_upper_bound(self):
        high = self._FixedRandom(1.0)
        self.assertEqual(stream_retry_delay(0, base_delay=1.0, max_delay=8.0, rng=high), 1.0)
        self.assertEqual(stream_retry_delay(1, base_delay=1.0, max_delay=8.0, rng=high), 2.0)

    def test_delay_is_capped(self):
        high = self._FixedRandom(1.0)
        self.assertEqual(stream_retry_delay(10, base_delay=1.0, max_delay=8.0, rng=high), 8.0)

    def test_zero_base_delay_disables_wait(self):
        self.assertEqual(stream_retry_delay(3, base_delay=0.0, max_delay=8.0), 0.0)

    def test_env_overrides_and_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(stream_retry_attempts(), DEFAULT_MAX_ATTEMPTS)
            self.assertEqual(stream_retry_base_delay(), DEFAULT_BASE_DELAY)
            self.assertEqual(stream_retry_max_delay(), DEFAULT_MAX_DELAY)
        with mock.patch.dict(
            os.environ,
            {
                'AIOHTTP_CLIENT_STREAM_RETRY_ATTEMPTS': '5',
                'AIOHTTP_CLIENT_STREAM_RETRY_BASE_DELAY': '0.25',
                'AIOHTTP_CLIENT_STREAM_RETRY_MAX_DELAY': '4',
            },
            clear=True,
        ):
            self.assertEqual(stream_retry_attempts(), 5)
            self.assertEqual(stream_retry_base_delay(), 0.25)
            self.assertEqual(stream_retry_max_delay(), 4.0)

    def test_invalid_env_falls_back_to_default(self):
        with mock.patch.dict(
            os.environ,
            {
                'AIOHTTP_CLIENT_STREAM_RETRY_ATTEMPTS': 'many',
                'AIOHTTP_CLIENT_STREAM_RETRY_BASE_DELAY': 'soon',
            },
            clear=True,
        ):
            self.assertEqual(stream_retry_attempts(), DEFAULT_MAX_ATTEMPTS)
            self.assertEqual(stream_retry_base_delay(), DEFAULT_BASE_DELAY)


class RetryTransientStreamTest(unittest.TestCase):
    def _run(self, attempt_fn, progressed, **kwargs):
        return asyncio.run(retry_transient_stream(attempt_fn, lambda: progressed, **kwargs))

    def test_success_first_attempt_does_not_sleep(self):
        calls = []
        sleeps = []

        async def attempt_fn(attempt):
            calls.append(attempt)
            return 'ok'

        async def fake_sleep(delay):
            sleeps.append(delay)

        result = self._run(attempt_fn, False, max_attempts=3, sleep=fake_sleep)
        self.assertEqual(result, 'ok')
        self.assertEqual(calls, [0])
        self.assertEqual(sleeps, [])

    def test_retries_transient_error_then_succeeds(self):
        calls = []
        sleeps = []

        async def attempt_fn(attempt):
            calls.append(attempt)
            if attempt < 2:
                raise ConnectionResetError(104, 'Connection reset by peer')
            return 'recovered'

        async def fake_sleep(delay):
            sleeps.append(delay)

        result = self._run(attempt_fn, False, max_attempts=3, base_delay=0.1, max_delay=1.0, sleep=fake_sleep)
        self.assertEqual(result, 'recovered')
        self.assertEqual(calls, [0, 1, 2])
        self.assertEqual(len(sleeps), 2)
        self.assertTrue(0.05 <= sleeps[0] <= 0.1)
        self.assertTrue(0.1 <= sleeps[1] <= 0.2)

    def test_exhausts_attempts_and_reraises_last_error(self):
        calls = []
        sleeps = []

        async def attempt_fn(attempt):
            calls.append(attempt)
            raise ClientPayloadError(f'payload incomplete {attempt}')

        async def fake_sleep(delay):
            sleeps.append(delay)

        with self.assertRaises(ClientPayloadError) as ctx:
            self._run(attempt_fn, False, max_attempts=3, base_delay=0.0, sleep=fake_sleep)
        self.assertIn('payload incomplete 2', str(ctx.exception))
        self.assertEqual(calls, [0, 1, 2])
        self.assertEqual(len(sleeps), 2)

    def test_no_retry_after_progress(self):
        calls = []
        sleeps = []

        async def attempt_fn(attempt):
            calls.append(attempt)
            raise ConnectionResetError(104, 'Connection reset by peer')

        async def fake_sleep(delay):
            sleeps.append(delay)

        with self.assertRaises(ConnectionResetError):
            self._run(attempt_fn, True, max_attempts=3, base_delay=0.0, sleep=fake_sleep)
        self.assertEqual(calls, [0])
        self.assertEqual(sleeps, [])

    def test_non_transient_error_is_not_retried(self):
        calls = []

        async def attempt_fn(attempt):
            calls.append(attempt)
            raise ValueError('bad payload')

        with self.assertRaises(ValueError):
            self._run(attempt_fn, False, max_attempts=3, base_delay=0.0)
        self.assertEqual(calls, [0])

    def test_on_retry_reports_attempt_numbers(self):
        calls = []
        retries = []

        async def attempt_fn(attempt):
            calls.append(attempt)
            if attempt == 0:
                raise ServerDisconnectedError('closed')
            return 'ok'

        def on_retry(next_attempt, max_attempts, delay, error):
            retries.append((next_attempt, max_attempts, error))

        async def fake_sleep(delay):
            pass

        result = self._run(attempt_fn, False, max_attempts=3, base_delay=0.0, sleep=fake_sleep, on_retry=on_retry)
        self.assertEqual(result, 'ok')
        self.assertEqual(calls, [0, 1])
        self.assertEqual(len(retries), 1)
        self.assertEqual(retries[0][0], 2)
        self.assertEqual(retries[0][1], 3)


if __name__ == '__main__':
    unittest.main()
