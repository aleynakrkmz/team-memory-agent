"""Run one live meeting on a background thread and keep its trace."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from app.baseline import B2Error
from app.extract import ExtractionError
from app.extract.client import ollama_client_from_env, usage_summary
from app.pipeline import run_meeting
from app.store import SqliteMemory
from app.store.session import default_run_id, prepare_meeting, record_failure, record_preview
from app.trace.recorder import LiveTracer, activated, default_trace_path, read_events
from app.trace.stages import trace_ingest
from app.web.errors import ApiError
from app.web.session import LiveSession

SYSTEMS = ("agent", "b1", "b2")


class RunManager:
    """At most one meeting runs at a time. Past runs stay readable."""

    def __init__(self, session: LiveSession, client: Any = None):
        self.session = session
        self.client = client
        self._lock = threading.Lock()
        self._runs: dict[str, dict[str, Any]] = {}
        self._latest: dict[int, str] = {}
        self._active: str | None = None

    def start(self, system: str) -> dict[str, Any]:
        if system not in SYSTEMS:
            raise ApiError(400, "bad_system", "System must be agent, b1, or b2.")
        with self._lock:
            if self._active is not None:
                raise ApiError(409, "busy", "A meeting is already running.")
            self._active = "pending"
        self.session.set_running(True)
        try:
            meeting = self.session.transcript()
            team = self.session.team()
            if self.session.has_completed_run(meeting.meeting_no):
                raise ApiError(
                    409,
                    "already_ran",
                    "This meeting already has a completed run. Review it, then start the next meeting.",
                )
            run_id = default_run_id(team.project_id, meeting.meeting_no, system)
            trace_path = default_trace_path(self.session.db, run_id)
            info = {
                "run_id": run_id,
                "status": "running",
                "meeting_no": meeting.meeting_no,
                "system": system,
                "error": None,
                "stop_reason": None,
                "trace_path": str(trace_path),
            }
            with self._lock:
                self._runs[run_id] = info
                self._latest[meeting.meeting_no] = run_id
                self._active = run_id
        except Exception:
            with self._lock:
                if self._active == "pending":
                    self._active = None
            self.session.set_running(False)
            raise
        thread = threading.Thread(
            target=self._worker,
            args=(run_id, system, meeting, team),
            name=f"live-run-{run_id}",
            daemon=True,
        )
        thread.start()
        return {"run_id": run_id, "status": "running", "meeting_no": meeting.meeting_no, "system": system}

    def view(self, run_id: str) -> dict[str, Any]:
        info = self._lookup(run_id)
        events: list[dict[str, Any]] = []
        path = info.get("trace_path")
        if path and Path(path).is_file():
            events = read_events(Path(path))
        body = {key: value for key, value in info.items() if key != "trace_path"}
        body["trace_path"] = path
        body["events"] = events
        return body

    def latest(self, meeting_no: int | None) -> dict[str, Any] | None:
        if meeting_no is None:
            return None
        with self._lock:
            run_id = self._latest.get(meeting_no)
            if run_id and run_id in self._runs:
                return _brief(self._runs[run_id])
        return self._latest_from_store(meeting_no)

    def _worker(self, run_id: str, system: str, meeting: Any, team: Any) -> None:
        try:
            self._execute(run_id, system, meeting, team)
            self._finish(run_id, "completed", None, "completed")
        except Exception as exc:
            self._finish(run_id, "failed", f"{type(exc).__name__}: {exc}", _failure_stop(exc))
        finally:
            with self._lock:
                if self._active == run_id:
                    self._active = None
            self.session.set_running(False)

    def _execute(self, run_id: str, system: str, meeting: Any, team: Any) -> None:
        with self._lock:
            trace_path = Path(self._runs[run_id]["trace_path"])
        started = time.monotonic()
        tracer = LiveTracer(
            trace_path,
            run_id=run_id,
            project_id=team.project_id,
            meeting_no=meeting.meeting_no,
        )
        with self.session.open_store() as store:
            with activated(tracer):
                tracer.emit(
                    "run",
                    "start",
                    system=system,
                    project_id=team.project_id,
                    meeting_no=meeting.meeting_no,
                    db=str(self.session.db),
                )
                try:
                    tasks, _notes = prepare_meeting(
                        store,
                        agent_inputs=self.session.db.parent / "live-agent-inputs",
                        meeting=meeting,
                        team=team,
                    )
                    self.session.mark_locked(meeting.meeting_no)
                    trace_ingest(meeting, team, tasks)
                    client = self._client_for(system)
                    history = [store.meeting(no) for no in store.meeting_numbers() if no < meeting.meeting_no]
                    run_info: dict[str, Any] = {}
                    usage = getattr(client, "usage", None) if client is not None else None
                    calls_before = len(usage) if isinstance(usage, list) else 0
                    with SqliteMemory(self.session.db, project_id=team.project_id) as reader:
                        preview = run_meeting(
                            meeting,
                            tasks,
                            team,
                            client,
                            reader=reader,
                            system=system,
                            history=history,
                            run_info=run_info,
                        )
                    if client is not None and isinstance(getattr(client, "usage", None), list):
                        run_info["model_usage"] = usage_summary(client.usage[calls_before:])
                    run_info["trace_path"] = str(trace_path)
                    run_info["trace_format"] = "jsonl"
                    record_preview(
                        store,
                        preview,
                        run_id=run_id,
                        seconds=time.monotonic() - started,
                        system=system,
                        extra=run_info,
                    )
                    tracer.emit("run", "end", stop_reason="completed")
                except Exception as exc:
                    stop = _failure_stop(exc)
                    detail = f"{type(exc).__name__}: {exc}"
                    try:
                        tracer.emit("run", "end", stop_reason=stop, detail=detail)
                    except Exception:
                        pass
                    try:
                        record_failure(
                            store,
                            run_id=run_id,
                            meeting_no=meeting.meeting_no,
                            stop_reason=stop,
                            detail=detail,
                            seconds=time.monotonic() - started,
                            system=system,
                            raw_output=getattr(exc, "last_output", None),
                            trace_path=str(trace_path),
                        )
                    except Exception:
                        pass
                    raise

    def _client_for(self, system: str) -> Any:
        if system == "b1":
            return None
        if self.client is not None:
            return self.client
        return ollama_client_from_env()

    def _finish(self, run_id: str, status: str, error: str | None, stop_reason: str) -> None:
        with self._lock:
            info = self._runs.get(run_id)
            if info is None:
                return
            info["status"] = status
            info["error"] = error
            info["stop_reason"] = stop_reason

    def _lookup(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            info = self._runs.get(run_id)
            if info is not None:
                return dict(info)
        found = self._run_from_store(run_id)
        if found is None:
            raise ApiError(404, "unknown_run", f"No run {run_id}.")
        return found

    def _latest_from_store(self, meeting_no: int) -> dict[str, Any] | None:
        if not self.session.db.exists():
            return None
        with self.session.open_store() as store:
            rows = [row for row in store.run_records() if row["meeting_no"] == meeting_no]
        if not rows:
            return None
        return _from_record(rows[-1])

    def _run_from_store(self, run_id: str) -> dict[str, Any] | None:
        if not self.session.db.exists():
            return None
        with self.session.open_store() as store:
            rows = store.run_records(run_id)
        if not rows:
            return None
        return _from_record(rows[-1])


def _brief(info: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": info["run_id"],
        "status": info["status"],
        "system": info["system"],
        "meeting_no": info["meeting_no"],
        "error": info.get("error"),
    }


def _from_record(row: dict[str, Any]) -> dict[str, Any]:
    metrics = json.loads(row.get("metrics_json") or "{}")
    status = "completed" if row.get("stop_reason") == "completed" else "failed"
    return {
        "run_id": row["run_id"],
        "status": status,
        "system": metrics.get("system"),
        "meeting_no": row["meeting_no"],
        "error": row.get("failure_detail"),
        "stop_reason": row.get("stop_reason"),
        "trace_path": metrics.get("trace_path"),
    }


def _failure_stop(exc: BaseException) -> str:
    if isinstance(exc, B2Error):
        return "b2_failed"
    if isinstance(exc, ExtractionError):
        return "extraction_failed"
    return "error"
