"""Custom types for the agent."""

from enum import Enum


class Event(Enum):
    """Event types written to the run log (field ``event``)."""

    USER_TASK = "user_task"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    FINAL = "final"
    ERROR = "error"
    APPROVAL_REQUEST = "approval_request"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_DENIED = "approval_denied"
