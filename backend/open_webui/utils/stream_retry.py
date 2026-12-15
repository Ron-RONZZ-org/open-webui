"""Retry policy for transient upstream model-stream failures.

Pure stdlib so the unit suite can import it without aiohttp: transient aiohttp
errors are recognised by class name in the exception MRO (and via the
``__cause__`` / ``__context__`` chain that wraps the transport error).
"""

from __future__ import annotations

import asyncio
import os
import random

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BASE_DELAY = 1.0
DEFAULT_MAX_DELAY = 8.0

STREAM_INTERRUPTED_MESSAGE = (
    'The model provider closed the connection mid-response. Please retry the message or use Continue Response.'
)

_TRANSIENT_CLASS_NAMES = frozenset(
    {
        'ClientConnectionError',
        'ClientConnectorError',
        'ClientOSError',
        'ClientPayloadError',
        'ServerDisconnectedError',
        'ServerTimeoutError',
        'TimeoutError',
        'TransferEncodingError',
    }
)

_TRANSIENT_BUILTIN_TYPES = (
    ConnectionAbortedError,
    BrokenPipeError,
    ConnectionResetError,
    TimeoutError,
)


def _env_number(name: str, cast: type, default, minimum):
    try:
        return max(cast(os.getenv(name, str(default))), minimum)
    except (TypeError, ValueError):
        return default


def stream_retry_attempts() -> int:
    """Total attempts (initial try plus retries) for one upstream stream."""
    return int(_env_number('AIOHTTP_CLIENT_STREAM_RETRY_ATTEMPTS', int, DEFAULT_MAX_ATTEMPTS, 1))


def stream_retry_base_delay() -> float:
    return float(_env_number('AIOHTTP_CLIENT_STREAM_RETRY_BASE_DELAY', float, DEFAULT_BASE_DELAY, 0.0))


def stream_retry_max_delay() -> float:
    return float(_env_number('AIOHTTP_CLIENT_STREAM_RETRY_MAX_DELAY', float, DEFAULT_MAX_DELAY, 0.0))


def is_transient_stream_error(exc: BaseException) -> bool:
    """True when ``exc`` (or a linked cause/context) is a transient transport failure."""
    seen: set[int] = set()
    pending = [exc]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, _TRANSIENT_BUILTIN_TYPES):
            return True
        if any(cls.__name__ in _TRANSIENT_CLASS_NAMES for cls in type(current).__mro__):
            return True
        pending.extend((getattr(current, '__cause__', None), getattr(current, '__context__', None)))
    return False


def stream_retry_delay(
    attempt: int,
    *,
    base_delay: float | None = None,
    max_delay: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Exponential backoff with equal jitter for a zero-based retry ``attempt``."""
    base = stream_retry_base_delay() if base_delay is None else base_delay
    cap = stream_retry_max_delay() if max_delay is None else max_delay
    exponential = min(max(cap, 0.0), max(base, 0.0) * (2 ** max(int(attempt), 0)))
    if exponential <= 0:
        return 0.0
    rand = rng.random() if rng is not None else random.random()
    return exponential * (0.5 + 0.5 * rand)


async def retry_transient_stream(
    attempt_fn,
    is_progressed,
    *,
    max_attempts: int | None = None,
    base_delay: float | None = None,
    max_delay: float | None = None,
    sleep=asyncio.sleep,
    on_retry=None,
):
    """Run ``attempt_fn(attempt)`` until it succeeds or fails non-retryably.

    A transient failure is retried only while ``is_progressed()`` is false
    (nothing was streamed yet) and attempts remain; otherwise the exception is
    re-raised. Returns ``attempt_fn``'s result.
    """
    attempts = stream_retry_attempts() if max_attempts is None else max_attempts
    attempt = 0
    while True:
        try:
            return await attempt_fn(attempt)
        except Exception as e:
            if is_progressed() or attempt + 1 >= attempts or not is_transient_stream_error(e):
                raise
            delay = stream_retry_delay(attempt, base_delay=base_delay, max_delay=max_delay)
            if on_retry is not None:
                on_retry(attempt + 2, attempts, delay, e)
            await sleep(delay)
            attempt += 1
