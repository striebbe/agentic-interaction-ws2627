import sys
import traceback
from datetime import date

import openai
from openai import OpenAI

from agent.approval import handle_tool_calls
from agent.config import (
    MAX_RETRIES,
    MAX_STEPS,
    MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    RATE_LIMIT_WAIT,
    TIMEOUT,
    TOOLS,
    get_system_prompt,
)
from agent.logger import Logger
from agent.ratelimit import call_with_wait
from agent.trigger import decide, load_context, task_from_signal
from agent.types import Event

client = OpenAI(
    base_url=OPENAI_BASE_URL,
    api_key=OPENAI_API_KEY,
    timeout=TIMEOUT,
    max_retries=MAX_RETRIES,
)


def run_triggered():
    """One triggered run of the agent, without a user question.
    The task is derived from the context.

    The decision whether to act is made in code (agent.trigger.decide),
    not by the model. Reasons for doing nothing go to stdout.
    """
    logger = Logger(origin="triggered")
    try:
        context = load_context()
        decision = decide(context)
    except Exception as e:  # noqa: BLE001
        logger.log(event=Event.ERROR, ok=False, reason=str(e))
        print(
            f"Error: cannot read the context ({type(e).__name__}): {e}", file=sys.stderr
        )
        return 1

    now = decision.now.isoformat(timespec="minutes")
    if not decision.act:
        logger.log(event=Event.TRIGGER_SKIPPED, now=now, reason=decision.reason)
        print(decision.reason)
        return 0

    task = task_from_signal(decision.signal, decision.now)
    logger.log(event=Event.TRIGGER, now=now, signal=decision.signal)
    if decision.signal:
        print(
            f"Triggered by signal '{decision.signal.get('type')}' at {now}: "
            f"{decision.signal.get('note', '')}",
            file=sys.stderr,
        )
    else:
        print(f"Triggered at {now}: {decision.reason}", file=sys.stderr)
    return run(task, logger, decision.now.date())


def run(question: str, logger: Logger, today: date):
    """Run the agent loop for one task; print the answer, return the exit code."""
    # The openai chat api is stateless,
    # so the conversation has to be stored in a list of messages,
    # which is sent with each request.
    messages = [
        {
            "role": "system",
            "content": get_system_prompt(today),
        },
        {"role": "user", "content": question},
    ]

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
                # With RATE_LIMIT_WAIT > 0, a rate limit is waited out here.
                response = call_with_wait(
                    lambda: client.chat.completions.create(
                        model=MODEL,
                        messages=messages,  # type: ignore
                        tools=TOOLS,
                    ),
                    logger,
                    RATE_LIMIT_WAIT,
                )
            except openai.BadRequestError as e:
                if "tool call validation failed" in str(e):
                    logger.log(event=Event.ERROR, ok=False)
                    print(
                        "Error: model requested an invalid tool call",
                        file=sys.stderr,
                    )
                    continue
                else:
                    raise
            except openai.RateLimitError:
                logger.log(event=Event.ERROR, ok=False)
                print(
                    "Error: rate limit exceeded, please try again later "
                    "(or set RATE_LIMIT_WAIT to wait for the reset)",
                    file=sys.stderr,
                )
                return 1

            message = response.choices[0].message
            messages.append(message.model_dump(exclude_none=True))  # type: ignore

            # If the model has not requested any tool calls, it has finished the run.
            if not message.tool_calls:
                answer = (message.content or "").strip()
                logger.log(event=Event.FINAL, ok=bool(answer), stopwatch="full_run")
                if not answer:
                    print("Error: no answer from the model", file=sys.stderr)
                    return 1
                break

            messages.extend(handle_tool_calls(message.tool_calls, logger))  # type: ignore
        else:
            logger.log(event=Event.FINAL, ok=False)
            print("Error: maximum number of steps reached", file=sys.stderr)
            return 3

    except Exception as e:  # noqa: BLE001
        logger.log(event=Event.ERROR, ok=False)
        print(f"Error: unexpected error ({type(e).__name__}): {e}", file=sys.stderr)
        print("Stack trace:", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return 1

    print(answer)
    return 0
