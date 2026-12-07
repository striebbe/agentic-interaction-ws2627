"""An agent that uses the OpenAI Chat Completions API with tool calls."""

import sys
from datetime import date

from agent.config import (
    CONDITION,
    CONDITIONS,
)
from agent.logger import Logger
from agent.runner import run, run_triggered
from agent.types import Event


def main():
    """Run the agent with a question, or with --trigger without one."""

    # Check that the CONDITION environment variable is valid.
    if CONDITION not in CONDITIONS:
        print(
            f"Error: invalid CONDITION '{CONDITION}', must be one of {CONDITIONS}",
            file=sys.stderr,
        )
        return 1

    args = sys.argv[1:]

    # If no arguments are given, print usage and exit with code 2.
    if not args:
        print("Usage: python -m agent <question> | --trigger", file=sys.stderr)
        return 2
    # If the first argument is --trigger, run the agent in triggered mode.
    if args[0] == "--trigger":
        if len(args) > 1:
            print("Usage: python -m agent --trigger (no question)", file=sys.stderr)
            return 2
        return run_triggered()

    # Created only once the configuration is valid and the run is a requested
    # one, so neither an invalid CONDITION nor a triggered run (which creates
    # its own logger) leaves an extra, empty log file behind.
    logger = Logger()

    # If the first argument is not --trigger, get the user's question from the command line arguments.  # noqa: E501
    question = " ".join(args)
    if question.strip() == "":
        print("Error: no question given", file=sys.stderr)
        return 2

    logger.log(event=Event.USER_TASK)
    return run(question, logger, date.today())


if __name__ == "__main__":
    sys.exit(main())
