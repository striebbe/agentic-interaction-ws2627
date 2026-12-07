"""Optional waiting for a rate-limit reset (RATE_LIMIT_WAIT).

The endpoint limits tokens per minute. If RATE_LIMIT_WAIT > 0, a model
request that fails with HTTP 429 is repeated after the limit has reset,
instead of ending the run. The wait time comes from the response:
`retry-after-ms`, `retry-after`, `x-ratelimit-reset-tokens` (e.g. "7.66s",
"1m2.5s"), the "try again in ..." of the error message, or a default.
"""

import re
import sys
import time
from collections.abc import Callable
from typing import TypeVar

import openai

from agent.types import Event

T = TypeVar("T")

DEFAULT_DELAY = 10.0  # seconds, if the response says nothing usable
MARGIN = 0.5  # seconds on top, so we do not hit the limit right at the reset

_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_TRY_AGAIN = re.compile(r"try again in ((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)", re.IGNORECASE)
_UNIT = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def parse_duration(value: str) -> float | None:
    """Parse '3', '7.66s', '1m2.5s' or '120ms' into seconds; None if unknown."""
    value = value.strip()
    try:
        return float(value)
    except ValueError:
        pass
    parts = _PART.findall(value)
    if not parts or "".join(n + u for n, u in parts) != value:
        return None
    return sum(float(n) * _UNIT[u] for n, u in parts)


def retry_delay(error: openai.RateLimitError) -> float:
    """Seconds to wait before the request may be repeated."""
    headers = error.response.headers

    if ms := headers.get("retry-after-ms"):
        try:
            return float(ms) / 1000 + MARGIN
        except ValueError:
            pass
    for name in ("retry-after", "x-ratelimit-reset-tokens"):
        value = headers.get(name)
        if value and (seconds := parse_duration(value)) is not None:
            return seconds + MARGIN
    match = _TRY_AGAIN.search(str(error))
    if match and (seconds := parse_duration(match.group(1))) is not None:
        return seconds + MARGIN
    return DEFAULT_DELAY


def call_with_wait(
    request: Callable[[], T],
    logger,
    max_wait: float,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Run `request`; on a rate limit wait for the reset and retry.

    Waits at most `max_wait` seconds in total; with max_wait <= 0 (default
    configuration) or once the budget is used up, the RateLimitError is
    raised as before.
    """
    waited = 0.0
    while True:
        try:
            return request()
        except openai.RateLimitError as e:
            delay = retry_delay(e)
            if max_wait <= 0 or waited + delay > max_wait:
                raise
            logger.log(
                event=Event.RATE_LIMIT_WAIT,
                ok=False,
                reason=f"rate limit reached, waiting {delay:.1f}s",
            )
            print(
                f"Rate limit reached, waiting {delay:.1f}s for the reset ...",
                file=sys.stderr,
            )
            sleep(delay)
            waited += delay
