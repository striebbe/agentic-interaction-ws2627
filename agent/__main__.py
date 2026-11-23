"""A simple calendar assistant that uses the OpenAI Chat Completions API with tool calls."""  # noqa: E501

import json
import sys
import urllib.error
import urllib.request
from datetime import date, datetime

import openai
from openai import OpenAI
from openai.types.chat import (
    ChatCompletionMessageFunctionToolCall,
)

from agent.config import Config
from agent.logger import Logger
from agent.types import Event

client = OpenAI(
    base_url=Config.OPENAI_BASE_URL,
    api_key=Config.OPENAI_API_KEY,
    timeout=Config.TIMEOUT,
    max_retries=Config.MAX_RETRIES,
)
logger = Logger()


def get_calendar_day(date: str):
    """Return all calendar events (title, start, end, location) for a single day."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}

    url = f"{Config.DATA_BASE_URL.rstrip('/')}/calendar/{date}.json"
    try:
        with urllib.request.urlopen(url, timeout=Config.TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Return an empty list for a free day, instead of an error.
            return {"date": date, "events": [], "note": "no data (404)"}
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def get_weather(city: str, date: str):
    """Return the weather forecast for a single day."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}

    url = f"{Config.DATA_BASE_URL.rstrip('/')}/weather/{city}/{date}.json"
    try:
        with urllib.request.urlopen(url, timeout=Config.TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Return an empty list for a free day, instead of an error.
            return {
                "city": city,
                "date": date,
                "temp_c": None,
                "condition": None,
                "rain_probability": None,
                "wind_kmh": None,
                "note": "no data (404)",
            }
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def get_transit(departure_station: str, arrival_station: str, date: str):
    """Return the train connections for a single day."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}

    url = f"{Config.DATA_BASE_URL.rstrip('/')}/transit/{departure_station}/{arrival_station}/{date}.json"  # noqa: E501
    try:
        with urllib.request.urlopen(url, timeout=Config.TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Return an empty list for a free day, instead of an error.
            return {
                "from": departure_station,
                "to": arrival_station,
                "date": date,
                "connections": [],
                "note": "no data (404)",
            }
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def run_tool(tool_call: ChatCompletionMessageFunctionToolCall):
    """Run a tool call and return the result."""
    tool_name = tool_call.function.name
    tool_arguments = tool_call.function.arguments

    logger.log(Event.TOOL_CALL, tool=tool_name, args=tool_arguments)
    logger.stopwatch.start("tool_call")

    try:
        if tool_name == "get_calendar_day":
            # get the arguments from the model request
            # and call the get_calendar_day function with the date argument.
            arguments = json.loads(tool_arguments)

            # respond to the model with the result of the
            # get_calendar_day function call.
            result = get_calendar_day(arguments["date"])
        elif tool_name == "get_weather":
            # get the arguments from the model request
            # and call the get_weather function with the city and date arguments.
            arguments = json.loads(tool_arguments)

            # respond to the model with the result of the
            # get_weather function call.
            result = get_weather(arguments["city"], arguments["date"])
        elif tool_name == "get_transit":
            # get the arguments from the model request
            # and call the get_transit function with the
            # departure_station, arrival_station and date arguments.
            arguments = json.loads(tool_arguments)

            # respond to the model with the result of the
            # get_transit function call.
            result = get_transit(
                arguments["departure_station"],
                arguments["arrival_station"],
                arguments["date"],
            )
        else:
            # the model requested a tool that is not implemented
            result = {"error": f"unknown tool: {tool_call.function.name}"}
    except Exception as e:  # noqa: BLE001
        # respond to the model with an error message
        result = {"error": f"invalid arguments for {tool_call.function.name}: {e}"}

    logger.log(
        Event.TOOL_RESULT,
        tool=tool_name,
        args=tool_arguments,
        ok="error" not in result,
        stopwatch="tool_call",
    )
    return result


def main():
    """Run the calendar assistant with a user question from the command line."""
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
                "train connections on a single day.\n\n"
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
                "recommendation (e.g. which connection fits the appointment)."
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
        for _ in range(Config.MAX_STEPS):
            try:
                # Asks the model for a response
                # passes the current conversation
                # and the list of tools (functions) it can call.
                response = client.chat.completions.create(
                    model=Config.MODEL,
                    messages=messages,  # type: ignore
                    tools=Config.TOOLS,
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

            for tool_call in message.tool_calls:
                if isinstance(tool_call, ChatCompletionMessageFunctionToolCall):
                    result = run_tool(tool_call)
                else:
                    result = {
                        "error": "invalid tool call: "
                        "a function name is expected as tool"
                    }
                    logger.log(Event.TOOL_CALL, ok=False)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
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
