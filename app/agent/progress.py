"""Stop a hard case that is not making progress. Lecture 9, slide 29.

Read tools do not change the task list, so progress is a new tool call.
The same call again, or the same cycle of calls again, is not progress.
A call may still be repeated after a different call: the step in between
can be new information. The second copy of that cycle is a loop.

Whitespace and key order are ignored, so ``" api "`` and ``"api"`` are the
same call. The duplicate is not executed.
"""

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProgressStop:
    """Why the loop should escalate instead of running this call.

    `kind` is ``identical`` (the previous tool call again) or ``cycle``
    (a block of calls repeated back to back).
    """

    kind: str


def canonicalize(value: Any) -> Any:
    """A stable shape for tool arguments."""
    if isinstance(value, dict):
        return {str(key): canonicalize(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, list):
        return [canonicalize(item) for item in value]
    if isinstance(value, str):
        return " ".join(value.split())
    return value


def call_fingerprint(tool: str, arguments: dict | None) -> str:
    """One string for ``(tool, arguments)``. Key order does not matter."""
    payload = {"tool": tool, "arguments": canonicalize(arguments or {})}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def progress_block(prior: list[str], new: str) -> ProgressStop | None:
    """Return a stop when `new` repeats the previous call or a whole cycle.

    `prior` is the fingerprint of each tool call already executed, in order.
    """
    sequence = [*prior, new]
    if len(sequence) >= 2 and sequence[-1] == sequence[-2]:
        return ProgressStop("identical")
    count = len(sequence)
    for period in range(2, count // 2 + 1):
        if sequence[-period:] == sequence[-2 * period : -period]:
            return ProgressStop("cycle")
    return None
