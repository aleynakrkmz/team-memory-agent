"""Append-only JSONL trace, written as each step happens.

One line is one event. The line is flushed and fsynced before ``emit``
returns, so a crash or a timeout keeps every event that finished.
The approval record (``reviews``) and the evaluation record stay separate.
This file is the execution trace only.
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_current: contextvars.ContextVar["LiveTracer | None"] = contextvars.ContextVar("live_trace", default=None)


def current_tracer() -> LiveTracer | None:
    return _current.get()


@contextmanager
def activated(tracer: LiveTracer | None) -> Iterator[LiveTracer | None]:
    """Make `tracer` visible to the pipeline for the duration of the block."""
    if tracer is None:
        yield None
        return
    token = _current.set(tracer)
    try:
        yield tracer
    finally:
        _current.reset(token)
        tracer.close()


def default_trace_path(db: Path, run_id: str) -> Path:
    """``memory.sqlite`` + run ``r3`` -> ``memory.r3.jsonl`` in the same folder."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", run_id).strip("._") or "run"
    db = Path(db)
    return db.with_name(f"{db.stem}.{safe}.jsonl")


def client_model(client: Any) -> str | None:
    if client is None:
        return None
    model = getattr(client, "model", None)
    if model is None:
        return None
    text = str(model).strip()
    return text or None


def usage_len(client: Any) -> int:
    usage = getattr(client, "usage", None) if client is not None else None
    return len(usage) if isinstance(usage, list) else 0


def token_usage(client: Any, before: int) -> dict[str, int | None]:
    """Token totals for calls appended after index `before`.

    OllamaClient stores ``prompt_tokens`` and ``output_tokens`` from
    ``prompt_eval_count`` and ``eval_count``. A client without ``usage``
    yields None.
    """
    usage = getattr(client, "usage", None) if client is not None else None
    if not isinstance(usage, list):
        return {"prompt_tokens": None, "output_tokens": None}

    def total(key: str) -> int | None:
        values = [
            item[key]
            for item in usage[before:]
            if isinstance(item, dict) and isinstance(item.get(key), (int, float))
        ]
        if not values:
            return None
        summed = sum(values)
        return int(summed) if float(summed).is_integer() else summed

    return {"prompt_tokens": total("prompt_tokens"), "output_tokens": total("output_tokens")}


def elapsed_ms(started: float, now: float | None = None) -> float:
    end = time.monotonic() if now is None else now
    return round(max(0.0, (end - started) * 1000), 3)


def summarize(text: str | None, limit: int = 400) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1] + "…"


def read_events(path: Path) -> list[dict[str, Any]]:
    """Read a trace. A torn last line is reported and earlier events are kept."""
    path = Path(path)
    events: list[dict[str, Any]] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    last = len(lines) - 1
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            if index == last:
                events.append(
                    {
                        "seq": None,
                        "stage": "run",
                        "event": "truncated",
                        "detail": "the last trace line was incomplete",
                    }
                )
                continue
            raise ValueError(f"{path}:{index + 1}: invalid trace line") from None
        if not isinstance(item, dict):
            raise ValueError(f"{path}:{index + 1}: a trace line must be an object")
        events.append(item)
    return events


class LiveTracer:
    """One run, one JSONL file, appended as the run goes."""

    def __init__(
        self,
        path: Path,
        *,
        run_id: str,
        project_id: str | None = None,
        meeting_no: int | None = None,
    ):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.project_id = project_id
        self.meeting_no = meeting_no
        self._seq = _existing_lines(self.path)
        self._fh = self.path.open("a", encoding="utf-8")

    def emit(self, stage: str, event: str, **fields: Any) -> dict[str, Any]:
        if self._fh is None:
            raise RuntimeError("this trace is closed")
        self._seq += 1
        record: dict[str, Any] = {
            "seq": self._seq,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "run_id": self.run_id,
            "stage": stage,
            "event": event,
        }
        if self.project_id is not None:
            record["project_id"] = self.project_id
        if self.meeting_no is not None and "meeting_no" not in fields:
            record["meeting_no"] = self.meeting_no
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        try:
            self._fh.write(line)
            self._fh.flush()
            os.fsync(self._fh.fileno())
        except OSError as exc:
            print(f"trace: could not write {self.path}: {exc}", file=sys.stderr)
        return record

    def close(self) -> None:
        handle = self._fh
        self._fh = None
        if handle is None:
            return
        handle.flush()
        try:
            os.fsync(handle.fileno())
        except OSError:
            pass
        handle.close()


def _existing_lines(path: Path) -> int:
    if not path.exists():
        return 0
    count = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                count += 1
    return count
