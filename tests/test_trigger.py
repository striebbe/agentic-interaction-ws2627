"""Unit tests for the trigger rule (agent/trigger.py): no model, no network."""

from datetime import datetime, time

import pytest

from agent.trigger import decide, in_quiet_hours, resolve_now, task_from_signal

SIGNAL = {
    "type": "travel_time",
    "note": "Keine Reisezeit zwischen Standup und Werkstatt.",
}


def context(now="2026-10-29T07:20", quiet=("22:00", "07:00"), signals=(SIGNAL,)):
    return {"now": now, "quiet_hours": list(quiet), "signals": list(signals)}


@pytest.fixture(autouse=True)
def no_now(monkeypatch):
    monkeypatch.delenv("NOW", raising=False)


@pytest.mark.parametrize(
    "now, quiet",
    [
        ("22:00", True),  # start belongs to quiet hours
        ("23:10", True),
        ("00:00", True),
        ("06:59", True),
        ("07:00", False),  # end does not
        ("12:00", False),
        ("21:59", False),
    ],
)
def test_quiet_hours_across_midnight(now, quiet):
    now = datetime.strptime(now, "%H:%M").time()
    assert in_quiet_hours(now, time(22), time(7)) is quiet


def test_quiet_hours_within_one_day():
    assert in_quiet_hours(time(13), time(12), time(14))
    assert not in_quiet_hours(time(14), time(12), time(14))


def test_acts_on_first_signal_outside_quiet_hours():
    second = {"type": "other", "note": "x"}
    decision = decide(context(signals=[SIGNAL, second]))
    assert decision.act
    assert decision.signal == SIGNAL
    assert decision.now == datetime(2026, 10, 29, 7, 20)


def test_skips_within_quiet_hours_even_with_signal():
    decision = decide(context(now="2026-10-29T23:10"))
    assert not decision.act
    assert "quiet hours" in decision.reason


@pytest.mark.parametrize("signals", [[], None])
def test_skips_without_signal(signals):
    ctx = context()
    ctx["signals"] = signals
    decision = decide(ctx)
    assert not decision.act
    assert "No signal" in decision.reason


def test_env_now_replaces_context_time(monkeypatch):
    monkeypatch.setenv("NOW", "2026-10-29T23:10")
    assert resolve_now(context()) == datetime(2026, 10, 29, 23, 10)
    assert not decide(context()).act


def test_invalid_now_is_an_error(monkeypatch):
    monkeypatch.setenv("NOW", "gestern")
    with pytest.raises(ValueError, match="invalid time"):
        resolve_now(context())


def test_task_contains_signal_and_date():
    task = task_from_signal(SIGNAL, datetime(2026, 10, 29, 7, 20))
    assert SIGNAL["note"] in task
    assert "2026-10-29" in task
    assert "do NOT create" in task
