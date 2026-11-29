"""An agent that uses the OpenAI Chat Completions API with tool calls."""

import sys
from datetime import date

import openai
from openai import OpenAI

from agent.approval import handle_tool_calls
from agent.config import (
    CONDITION,
    CONDITIONS,
    MAX_RETRIES,
    MAX_STEPS,
    MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    TIMEOUT,
    TOOLS,
)
from agent.logger import Logger
from agent.types import Event

client = OpenAI(
    base_url=OPENAI_BASE_URL,
    api_key=OPENAI_API_KEY,
    timeout=TIMEOUT,
    max_retries=MAX_RETRIES,
)


def main():
    """Run the agent with a user question from the command line."""

    # Check that the CONDITION environment variable is valid.
    if CONDITION not in CONDITIONS:
        print(
            f"Error: invalid CONDITION '{CONDITION}', must be one of {CONDITIONS}",
            file=sys.stderr,
        )
        return 1

    # Created only once the configuration is valid,
    # so an invalid CONDITION does not leave an empty log file behind.
    logger = Logger()

    # get the users question from the command line arguments
    if len(sys.argv) < 2:
        print("Usage: python -m agent <question>", file=sys.stderr)
        return 2
    question = " ".join(sys.argv[1:])
    if question.strip() == "":
        print("Error: no question given", file=sys.stderr)
        return 2

    # The openai chat api is stateless,
    # so the conversation has to be stored in a list of messages,
    # which is sent with each request.
    messages = [
        {
            "role": "system",
            "content": (
                "You are an assistant for scheduling and travel planning. "
                f"Today is {date.today().isoformat()}. "
                "Answer concisely and factually, in the language of the "
                "user's question.\n\n"
                "Tools:\n"
                "- get_calendar_day(date): appointments of a single day. "
                "One call per day.\n"
                "- get_weather(city, date): weather forecast for a city on a "
                "single day.\n"
                "- get_transit(departure_station, arrival_station, date): "
                "train connections on a single day.\n"
                "- create_event(date, start, end, title, location): creates "
                "a new appointment in the user's calendar.\n\n"
                "Rules:\n"
                "1. Convert relative dates (tomorrow, next Monday, ...) to "
                "YYYY-MM-DD using today's date.\n"
                "2. Only call the tools that the question needs. "
                "The default starting point is Ulm (home) unless stated "
                "otherwise. If a place, date or station is missing but can be "
                "derived from calendar appointments, read the calendar first. "
                "Only ask the user if it cannot be derived.\n"
                "3. Never invent data. Use only tool results. "
                "A result with the note 'no data (404)' means: no information "
                "is available (for the calendar: a free day), not that "
                "something is wrong. State clearly that no data is available "
                "instead of guessing.\n"
                "4. If a tool returns an error, correct the call "
                "(e.g. date format) and retry at most once. "
                "Otherwise say clearly that the information is unavailable.\n"
                "5. Run independent queries (e.g. several days) separately, "
                "but without unnecessary repetition.\n"
                "6. Finish with a short answer containing the relevant facts "
                "(times, places, weather, connection) and, where useful, a "
                "recommendation (e.g. which connection fits the appointment).\n"
                "7. Only create appointments when the user asks for it. "
                "Check the calendar of that day first. "
                "If an action was not executed, do not claim that it was; "
                "tell the user and continue without it."
            ),
        },
        {"role": "user", "content": question},
    ]
    logger.log(Event.USER_TASK)

    answer = ""
    try:
        logger.stopwatch.start("full_run")

        # Limit the number of steps to avoid infinite loops
        # if the model keeps requesting tool calls.
        for _ in range(MAX_STEPS):
            try:
                # Asks the model for a response
                # passes the current conversation
                # and the list of tools (functions) it can call.
                response = client.chat.completions.create(
                    model=MODEL,
                    messages=messages,  # type: ignore
                    tools=TOOLS,
                )
            except openai.BadRequestError as e:
                if "tool call validation failed" in str(e):
                    logger.log(Event.ERROR, ok=False)
                    print(
                        "Error: model requested an invalid tool call",
                        file=sys.stderr,
                    )
                    continue
                else:
                    raise
            except openai.RateLimitError:
                logger.log(Event.ERROR, ok=False)
                print(
                    "Error: rate limit exceeded, please try again later",
                    file=sys.stderr,
                )
                return 1

            message = response.choices[0].message
            messages.append(message.model_dump(exclude_none=True))  # type: ignore

            # If the model has not requested any tool calls, it has finished the run.
            if not message.tool_calls:
                answer = (message.content or "").strip()
                logger.log(Event.FINAL, ok=bool(answer), stopwatch="full_run")
                if not answer:
                    print("Error: no answer from the model", file=sys.stderr)
                    return 1
                break

            messages.extend(handle_tool_calls(message.tool_calls, logger))  # type: ignore
        else:
            logger.log(Event.FINAL, ok=False)
            print("Error: maximum number of steps reached", file=sys.stderr)
            return 3

    except Exception as e:  # noqa: BLE001
        logger.log(Event.ERROR, ok=False)
        print(f"Error: unexpected error ({type(e).__name__}): {e}", file=sys.stderr)
        return 1

    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
