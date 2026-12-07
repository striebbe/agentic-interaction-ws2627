"""Unit tests for waiting on a rate-limit reset (agent/ratelimit.py)."""

import httpx2
import openai
import pytest

from agent.ratelimit import (
    DEFAULT_DELAY,
    MARGIN,
    call_with_wait,
    parse_duration,
    retry_delay,
)


def rate_limit_error(headers=None, message="Rate limit reached"):
    request = httpx2.Request("POST", "http://test/v1/chat/completions")
    response = httpx2.Response(429, headers=headers or {}, request=request)
    return openai.RateLimitError(message, response=response, body=None)


class FakeLogger:
    def __init__(self):
        self.events = []

    def log(self, **record):
        self.events.append(record)


@pytest.mark.parametrize(
    "value, seconds",
    [("3", 3), ("7.66s", 7.66), ("1m2.5s", 62.5), ("120ms", 0.12), ("soon", None)],
)
def test_parse_duration(value, seconds):
    if seconds is None:
        assert parse_duration(value) is None
    else:
        assert parse_duration(value) == pytest.approx(seconds)


@pytest.mark.parametrize(
    "headers, message, expected",
    [
        ({"retry-after-ms": "1500"}, "", 1.5 + MARGIN),
        ({"retry-after": "7"}, "", 7 + MARGIN),
        ({"x-ratelimit-reset-tokens": "1m2.5s"}, "", 62.5 + MARGIN),
        ({}, "Please try again in 7.66s. Visit ...", 7.66 + MARGIN),
        ({}, "Rate limit reached", DEFAULT_DELAY),
    ],
)
def test_retry_delay(headers, message, expected):
    assert retry_delay(rate_limit_error(headers, message)) == pytest.approx(expected)


def flaky(failures: int):
    """A request that is rate limited `failures` times, then succeeds."""
    calls = {"n": 0}

    def request():
        calls["n"] += 1
        if calls["n"] <= failures:
            raise rate_limit_error({"retry-after": "5"})
        return "response"

    return request, calls


def test_waits_for_reset_and_retries():
    request, calls = flaky(2)
    logger, slept = FakeLogger(), []
    assert (
        call_with_wait(request, logger, max_wait=60, sleep=slept.append) == "response"
    )
    assert calls["n"] == 3
    assert slept == [5 + MARGIN] * 2
    assert [e["event"].value for e in logger.events] == ["rate_limit_wait"] * 2


def test_off_by_default_raises_immediately():
    request, calls = flaky(1)
    slept = []
    with pytest.raises(openai.RateLimitError):
        call_with_wait(request, FakeLogger(), max_wait=0, sleep=slept.append)
    assert calls["n"] == 1
    assert slept == []


def test_gives_up_when_budget_is_used_up():
    request, calls = flaky(10)
    slept = []
    with pytest.raises(openai.RateLimitError):
        call_with_wait(request, FakeLogger(), max_wait=12, sleep=slept.append)
    assert slept == [5 + MARGIN] * 2  # a third wait would exceed 12 s
    assert calls["n"] == 3
