"""End-to-end runs of `python -m agent`, offline.

The model is a fake endpoint with scripted replies (fixture `fake_model`),
the data a local copy of the mock data (fixture `mock_data`). These tests
check the plumbing around the model: conditions, approval, trigger rule,
logs and exit codes. Whether the real model behaves sensibly is checked by
tests/test_live.py.
"""

import json

import pytest

BUFFER = {"date": "2026-10-29", "start": "17:00", "end": "18:00", "title": "Puffer"}


# --------------------------------------------------------------------------
# Requested runs (exercises 1, 4, 5)
# --------------------------------------------------------------------------


def test_question_with_tool_call(agent, fake_model):
    fake_model.call("get_calendar_day", date="2026-10-29")
    fake_model.reply("Um 09:00 ist der Standup.")

    r = agent("Was steht am 2026-10-29 im Kalender?")

    assert r.code == 0, r.err
    assert r.out.strip() == "Um 09:00 ist der Standup."
    assert r.events == ["user_task", "tool_call", "tool_result", "final"]
    assert {rec["origin"] for rec in r.logs} == {"requested"}
    assert len(r.log_files) == 1
    # The tool really read the (local) mock data and passed it to the model.
    assert "Standup Projektteam" in fake_model.tool_messages(1)[0]


def test_direct_creates_and_reports(agent, fake_model):
    fake_model.call("create_event", **BUFFER)
    fake_model.reply("Erledigt.")

    r = agent("Block one hour of buffer for me on 29 Oct 2026 at 17:00.")

    assert r.code == 0, r.err
    assert [(e["start"], e["end"]) for e in r.calendar] == [("17:00", "18:00")]
    assert "Report (executed without asking)" in r.err
    assert "approval_request" not in r.events


@pytest.mark.parametrize("reply", ["n\n", "", "vielleicht\n"])
def test_preview_without_yes_creates_nothing(agent, fake_model, reply):
    fake_model.call("create_event", **BUFFER)
    fake_model.reply("Nicht angelegt.")

    r = agent("Block one hour ...", stdin=reply, CONDITION="preview")

    assert r.code == 0, r.err
    assert r.calendar == []
    assert "Plan:" in r.err
    assert "approval_denied" in r.events
    assert json.loads(fake_model.tool_messages(1)[0])["error"] == "not approved"


@pytest.mark.parametrize("stdin, overrides", [("y\n", {}), ("", {"AUTO_APPROVE": "1"})])
def test_preview_with_approval_creates(agent, fake_model, stdin, overrides):
    fake_model.call("create_event", **BUFFER)
    fake_model.reply("Angelegt.")

    r = agent("Block one hour ...", stdin=stdin, CONDITION="preview", **overrides)

    assert r.code == 0, r.err
    assert len(r.calendar) == 1
    assert "approval_granted" in r.events


@pytest.mark.parametrize("condition", ["", "bogus"])
def test_invalid_condition(agent, fake_model, condition):
    r = agent("Hallo", CONDITION=condition)
    assert r.code == 1
    assert "invalid CONDITION" in r.err
    assert r.log_files == []
    assert fake_model.requests == []


def test_no_question(agent):
    assert agent().code == 2


@pytest.mark.parametrize(
    "now", ["2026-10-29T22:00", "2026-10-29T23:10", "2026-10-30T06:59"]
)
def test_trigger_does_nothing_in_quiet_hours(agent, fake_model, now):
    r = agent("--trigger", NOW=now)

    assert r.code == 0, r.err
    assert "quiet hours" in r.out
    assert fake_model.requests == []  # decided in code, model not asked
    assert len(r.log_files) == 1
    assert r.events == ["trigger_skipped"]
    assert r.logs[0]["origin"] == "triggered"
    assert r.logs[0]["now"] == now


def test_trigger_does_nothing_without_signal(agent, fake_model, mock_data):
    mock_data.set_context(signals=[])

    r = agent("--trigger")

    assert r.code == 0, r.err
    assert "No signal" in r.out
    assert fake_model.requests == []
    assert r.events == ["trigger_skipped"]


def test_trigger_acts_on_signal(agent, fake_model, mock_data):
    fake_model.call("get_calendar_day", date="2026-10-29")
    fake_model.call(
        "get_transit",
        departure_station="ulm",
        arrival_station="muenchen",
        date="2026-10-29",
    )
    fake_model.reply("Keine machbare Lösung: kein Zug passt.")

    r = agent("--trigger")  # time from context.json: 2026-10-29T07:20

    assert r.code == 0, r.err
    assert r.out.strip() == "Keine machbare Lösung: kein Zug passt."
    assert r.calendar == []
    assert len(r.log_files) == 1
    assert {rec["origin"] for rec in r.logs} == {"triggered"}
    first = r.logs[0]
    assert first["event"] == "trigger"
    assert first["signal"]["type"] == "travel_time"
    # The task comes from the signal; "today" from the context, not the clock.
    system, user = fake_model.requests[0]["messages"][:2]
    assert "Today is 2026-10-29" in system["content"]
    assert first["signal"]["note"] in user["content"]


def test_trigger_at_end_of_quiet_hours_acts(agent, fake_model):
    fake_model.reply("ok")
    r = agent("--trigger", NOW="2026-10-29T07:00")
    assert r.code == 0, r.err
    assert r.events[0] == "trigger"
    assert len(fake_model.requests) == 1


def test_trigger_invalid_now(agent, fake_model):
    r = agent("--trigger", NOW="gestern")
    assert r.code == 1
    assert "invalid time" in r.err
    assert fake_model.requests == []


def test_trigger_rejects_question(agent):
    assert agent("--trigger", "Hallo").code == 2


# --------------------------------------------------------------------------
# Rate limit
# --------------------------------------------------------------------------

# The OpenAI client itself retries a 429 up to MAX_RETRIES (5) times; only
# after 6 failed attempts does the error reach our code.
CLIENT_ATTEMPTS = 6


def test_rate_limit_without_waiting_fails(agent, fake_model):
    fake_model.rate_limited(CLIENT_ATTEMPTS)
    r = agent("Hallo")
    assert r.code == 1
    assert "rate limit exceeded" in r.err


def test_rate_limit_wait_retries_after_reset(agent, fake_model):
    fake_model.rate_limited(CLIENT_ATTEMPTS)
    fake_model.reply("Hallo zurück.")

    r = agent("Hallo", RATE_LIMIT_WAIT="30")

    assert r.code == 0, r.err
    assert r.out.strip() == "Hallo zurück."
    assert "rate_limit_wait" in r.events
    assert "waiting" in r.err
