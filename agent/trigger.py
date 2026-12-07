"""Triggered runs: read the context, decide in code, turn a signal into a task.

`python -m agent --trigger` is not given a task. On every run it reads
context.json from DATA_BASE_URL and decides here, in code, whether there is
anything to do. The model is only involved once that decision is "act".
"""

import json
import os
import urllib.request
from dataclasses import dataclass
from datetime import datetime, time

from agent.config import DATA_BASE_URL, TIMEOUT

# Same format as "now" in context.json, e.g. 2026-10-29T07:20
NOW_FORMAT = "%Y-%m-%dT%H:%M"


@dataclass
class Decision:
    """Outcome of the trigger rule: act on `signal`, or skip because of `reason`."""

    now: datetime
    signal: dict | None = None
    reason: str = ""

    @property
    def act(self) -> bool:
        return self.signal is not None


def load_context() -> dict:
    """Fetch context.json from DATA_BASE_URL."""
    url = f"{DATA_BASE_URL.rstrip('/')}/context.json"
    with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
        return json.load(response)


def resolve_now(context: dict) -> datetime:
    """Return the current time, either from the NOW environment variable or from the context.json file."""  # noqa: E501
    value = os.environ.get("NOW") or context.get("now")
    if not value:
        raise ValueError("no current time: neither NOW nor 'now' in context.json")
    try:
        return datetime.strptime(value, NOW_FORMAT)
    except ValueError:
        raise ValueError(f"invalid time '{value}', expected YYYY-MM-DDTHH:MM") from None


def in_quiet_hours(now: time, start: time, end: time) -> bool:
    """Whether `now` is within the quiet hours defined by `start` and `end`."""
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


def decide(context: dict) -> Decision:
    """Read the context and decide whether to act on a signal or skip."""
    now = resolve_now(context)

    # Check if within quiet hours
    quiet = context.get("quiet_hours")
    if quiet:
        start, end = (datetime.strptime(t, "%H:%M").time() for t in quiet)
        if in_quiet_hours(now.time(), start, end):
            return Decision(
                now,
                reason=(
                    f"It is {now:%H:%M}, within quiet hours "
                    f"({start:%H:%M}-{end:%H:%M}). Doing nothing."
                ),
            )

    # Check if there are any signals in the context. If not, skip.
    signals = context.get("signals") or []
    if not signals:
        return Decision(now, reason="No signal in the context. Nothing to do.")

    # One run acts once: on the first signal.
    return Decision(now, signal=signals[0])


def task_from_signal(signal: dict | None, now: datetime) -> str:
    """Turn a signal into a task for the agent."""
    if signal is None:
        raise ValueError("no signal to turn into a task")

    kind = signal.get("type", "unknown")
    note = signal.get("note", "")
    day = now.date().isoformat()

    if kind == "travel_time":
        return (
            f"It is {now:%Y-%m-%d %H:%M}. A signal came up: {note}\n"
            f"Plan the travel time for {day}: read the calendar of {day} and "
            "the train connections between the places of the two appointments. "
            "A connection fits only if it departs after the first appointment "
            "ends and arrives before the second one starts. If one fits, create "
            "an appointment covering departure to arrival of that "
            "connection (title with train number). If none fits, do NOT create "
            "anything; say clearly that there is no feasible solution and why. "
        )

    return (
        f"It is {now:%Y-%m-%d %H:%M}. A signal of type '{kind}' came up: {note}\n"
        "Check with the tools whether something should be done today and do it. "
        "If there is no feasible solution, do NOT create anything; say clearly "
        "that there is no feasible solution and why."
    )
