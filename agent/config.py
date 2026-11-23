"""Configuration for the calendar assistant."""

from typing import ClassVar

from environs import Env
from openai.types.chat import (
    ChatCompletionToolParam,
)

env = Env()
env.read_env()


class Config:
    """Configuration for the calendar assistant."""

    OPENAI_BASE_URL: str = env.str("OPENAI_BASE_URL")
    MODEL: str = env.str("MODEL")
    OPENAI_API_KEY: str = env.str("OPENAI_API_KEY")
    DATA_BASE_URL: str = env.str("DATA_BASE_URL")

    MAX_STEPS: int = 8
    TIMEOUT: int = 15
    MAX_RETRIES: int = 5

    TOOLS: ClassVar[list[ChatCompletionToolParam]] = [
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
                "description": (
                    "Returns the weather forecast for a city on a single day."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "city": {
                            "type": "string",
                            "description": (
                                "City slug: 'ulm' or 'muenchen'"
                            ),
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
                            "description": (
                                "Departure slug: 'ulm' or 'muenchen'"
                            ),
                        },
                        "arrival_station": {
                            "type": "string",
                            "description": (
                                "Arrival slug: 'ulm' or 'muenchen'"
                            ),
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
    ]
