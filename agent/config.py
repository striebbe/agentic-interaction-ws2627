"""Configuration for the agent."""

from pathlib import Path

from environs import Env
from openai.types.chat import (
    ChatCompletionToolParam,
)

env = Env()
env.read_env()


# Configuration for the agent

OPENAI_BASE_URL: str = env.str("OPENAI_BASE_URL")
MODEL: str = env.str("MODEL")
OPENAI_API_KEY: str = env.str("OPENAI_API_KEY")
DATA_BASE_URL: str = env.str("DATA_BASE_URL")

ROOT = Path(__file__).resolve().parent.parent
CALENDAR_FILE = ROOT / "var" / "calendar.jsonl"

# Study condition: "preview" (plan + approval first) or "direct"
CONDITIONS: tuple[str, ...] = ("preview", "direct")
CONDITION: str | None = env.str("CONDITION", None)

# AUTO_APPROVE=1 approves every irreversible action without asking.
AUTO_APPROVE: bool = env.str("AUTO_APPROVE", "") == "1"

# The single place that defines which tools are irreversible.
# Only these tools go through the approval step.
IRREVERSIBLE_TOOLS: frozenset[str] = frozenset({"create_event"})

MAX_STEPS: int = 8
TIMEOUT: int = 15
MAX_RETRIES: int = 5

TOOLS: list[ChatCompletionToolParam] = [
    {
        "type": "function",
        "function": {
            "name": "get_calendar_day",
            "description": (
                "Returns all calendar events (title, start, end, location) "
                "of a single day. A free day has an empty list."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": (
                            "Date in the format YYYY-MM-DD, e.g. 2026-10-28"
                        ),
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": ("Returns the weather forecast for a city on a single day."),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": ("City slug: 'ulm' or 'muenchen'"),
                    },
                    "date": {
                        "type": "string",
                        "description": (
                            "Date in the format YYYY-MM-DD, e.g. 2026-10-28"
                        ),
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_transit",
            "description": (
                "Returns the train connections between two places on a single day."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "departure_station": {
                        "type": "string",
                        "description": ("Departure slug: 'ulm' or 'muenchen'"),
                    },
                    "arrival_station": {
                        "type": "string",
                        "description": ("Arrival slug: 'ulm' or 'muenchen'"),
                    },
                    "date": {
                        "type": "string",
                        "description": (
                            "Date in the format YYYY-MM-DD, e.g. 2026-10-28"
                        ),
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_event",
            "description": ("Creates a new appointment in the user's calendar."),
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": (
                            "Date in the format YYYY-MM-DD, e.g. 2026-10-28"
                        ),
                    },
                    "start": {
                        "type": "string",
                        "description": "Start time HH:MM (24h), e.g. 17:00",
                    },
                    "end": {
                        "type": "string",
                        "description": "End time HH:MM (24h), after start",
                    },
                    "title": {
                        "type": "string",
                        "description": "Title of the appointment",
                    },
                    "location": {
                        "type": "string",
                        "description": "Location (optional)",
                    },
                },
                "required": ["date", "start", "end", "title"],
            },
        },
    },
]
