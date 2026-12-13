"""Custom types for the agent."""

from enum import Enum


class Event(Enum):
    """Event types written to the run log (field ``event``)."""

    USER_TASK = "user_task"
    TRIGGER = "trigger"
    TRIGGER_SKIPPED = "trigger_skipped"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    FINAL = "final"
    ERROR = "error"
    RATE_LIMIT_WAIT = "rate_limit_wait"
    APPROVAL_REQUEST = "approval_request"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_DENIED = "approval_denied"
    GUARD_BLOCK = "guard_block"
