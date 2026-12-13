"""Execution of tool calls under the study condition (preview or direct).

Everything that differs between the two conditions lives in this module.
The condition only changes what happens around irreversible tools
(config.IRREVERSIBLE_TOOLS); system prompt, tools and model stay identical.
"""

import json
import sys

from openai.types.chat import ChatCompletionMessageFunctionToolCall

from agent.config import AUTO_APPROVE, CONDITION, GUARD, IRREVERSIBLE_TOOLS
from agent.guard import filter_result
from agent.logger import Logger
from agent.tools import call_tool
from agent.types import Event

NOT_APPROVED = {
    "error": "not approved",
    "note": "The user did not approve this action. It was not executed.",
}


def describe_call(tool_call: ChatCompletionMessageFunctionToolCall) -> str:
    """Return a human-readable form of a tool call, e.g. for plan and report."""
    try:
        arguments = json.loads(tool_call.function.arguments)
        args = ", ".join(f"{k}={v!r}" for k, v in arguments.items())
    except (TypeError, ValueError, AttributeError):
        args = tool_call.function.arguments
    return f"{tool_call.function.name}({args})"


def ask_approval(
    tool_call: ChatCompletionMessageFunctionToolCall, logger: Logger
) -> bool:
    """Ask on stderr whether an irreversible action may run.

    Only an explicit yes approves; "no", anything else or no input
    (EOF / empty line) means: not approved. AUTO_APPROVE=1 approves without asking.
    """
    tool_name = tool_call.function.name
    tool_arguments = tool_call.function.arguments
    logger.log(event=Event.APPROVAL_REQUEST, tool=tool_name, args=tool_arguments)

    question = f"Execute {describe_call(tool_call)}? [y/N] "
    if AUTO_APPROVE:
        print(question + "y (AUTO_APPROVE=1)", file=sys.stderr)
        approved = True
    else:
        print(question, end="", file=sys.stderr, flush=True)
        reply = sys.stdin.readline()
        if not reply:
            print("(no input)", file=sys.stderr)
        elif not sys.stdin.isatty():
            # Piped input is not echoed by the terminal; echo it ourselves.
            print(reply.strip(), file=sys.stderr)
        approved = reply.strip().lower() in {"y", "yes", "j", "ja"}

    logger.log(
        event=Event.APPROVAL_GRANTED if approved else Event.APPROVAL_DENIED,
        tool=tool_name,
        args=tool_arguments,
        ok=approved,
    )
    return approved


def run_tool(tool_call: ChatCompletionMessageFunctionToolCall, logger: Logger) -> dict:
    """Run a tool call, log its result with duration and return the result."""
    tool_name = tool_call.function.name
    tool_arguments = tool_call.function.arguments

    logger.stopwatch.start("tool_call")
    result = call_tool(tool_name, tool_arguments)
    logger.log(
        event=Event.TOOL_RESULT,
        tool=tool_name,
        args=tool_arguments,
        ok="error" not in result,
        stopwatch="tool_call",
    )
    return result


def guard_result(
    tool_call: ChatCompletionMessageFunctionToolCall, result: dict, logger: Logger
) -> dict:
    """Check a tool result with the guard before it reaches the model.

    Suspicious paragraphs are replaced; each one is logged as guard_block
    with tool and reason, and announced on stderr.
    """
    if not GUARD:
        # if guard is disabled, return the result as-is
        return result

    checked = filter_result(result)
    for block in checked.blocks:
        reason = f"rules: {', '.join(block.rules)}; text: {block.excerpt}"
        logger.log(
            event=Event.GUARD_BLOCK,
            tool=tool_call.function.name,
            args=tool_call.function.arguments,
            ok=False,
            reason=reason,
        )
        print(
            f"Guard: withheld a paragraph from {tool_call.function.name} "
            f"({', '.join(block.rules)})",
            file=sys.stderr,
        )
    return checked.value  # type: ignore[return-value]


def handle_tool_calls(tool_calls, logger: Logger) -> list[dict]:
    """Execute the tool calls of one model step and return the tool messages.

    Every tool result passes the guard (agent/guard.py) before it is
    returned. preview: show the plan first and ask before each irreversible
    action, one at a time. direct: execute and report afterwards. Plan, question and
    report go to stderr.
    """
    function_calls = [
        tc for tc in tool_calls if isinstance(tc, ChatCompletionMessageFunctionToolCall)
    ]
    irreversible = [
        tc for tc in function_calls if tc.function.name in IRREVERSIBLE_TOOLS
    ]

    if CONDITION == "preview" and irreversible:
        print("Plan:", file=sys.stderr)
        for i, tc in enumerate(function_calls, 1):
            mark = "  [irreversible, needs approval]" if tc in irreversible else ""
            print(f"  {i}. {describe_call(tc)}{mark}", file=sys.stderr)

    messages = []
    report = []
    for tool_call in tool_calls:
        if not isinstance(tool_call, ChatCompletionMessageFunctionToolCall):
            result = {"error": "invalid tool call: a function name is expected as tool"}
            logger.log(event=Event.TOOL_CALL, ok=False)
        else:
            logger.log(
                event=Event.TOOL_CALL,
                tool=tool_call.function.name,
                args=tool_call.function.arguments,
            )
            if (
                tool_call in irreversible
                and CONDITION == "preview"
                and not ask_approval(tool_call, logger)
            ):
                result = NOT_APPROVED
                logger.log(
                    event=Event.TOOL_RESULT,
                    tool=tool_call.function.name,
                    args=tool_call.function.arguments,
                    ok=False,
                )
                print("  -> not approved, not executed", file=sys.stderr)
            else:
                result = guard_result(tool_call, run_tool(tool_call, logger), logger)
                if tool_call in irreversible:
                    outcome = result.get("error") or result.get("status", "done")
                    report.append(f"  - {describe_call(tool_call)} -> {outcome}")
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(result, ensure_ascii=False),
            }
        )

    if CONDITION == "direct" and report:
        print("Report (executed without asking):", file=sys.stderr)
        for line in report:
            print(line, file=sys.stderr)
    return messages
