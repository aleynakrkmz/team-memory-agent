"""Print one run so a person who was not there can follow it.

    python -m app.trace path/to/run.jsonl
    python -m app.trace --db data/demo/run1/memory.sqlite --run-id demo-m3-...

The lines stay in the order they were written. ``clear`` routes are shown
as easy, which is the lecture's word for that path. The stored value
``clear`` is still in the file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.trace.recorder import read_events


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a live execution trace in chronological order.")
    parser.add_argument("trace", nargs="?", type=Path, help="JSONL trace file")
    parser.add_argument("--db", type=Path, default=None, help="Project SQLite database")
    parser.add_argument("--run-id", default=None, help="Run id stored in run_records. Default: the latest.")
    args = parser.parse_args(argv)
    if args.trace is None and args.db is None:
        parser.error("give a trace file or --db")
    if args.trace is not None and args.db is not None:
        parser.error("give a trace file or --db, not both")
    record = None
    if args.db is not None:
        path, record = _path_from_db(args.db, args.run_id)
    else:
        path = args.trace
    assert path is not None
    if not path.is_file():
        print(f"error: {path} does not exist", file=sys.stderr)
        return 1
    sys.stdout.write(render_trace(read_events(path), source=path, run_record=record))
    return 0


def render_trace(
    events: list[dict[str, Any]],
    *,
    source: Path,
    run_record: dict[str, Any] | None = None,
) -> str:
    """Human-readable trace. The lines follow the file, top to bottom."""
    lines = [
        "Team Memory Agent trace",
        f"source: {source}",
        f"run_id: {_run_id(events)}",
        f"stop_reason: {_header_stop(events)}",
    ]
    if run_record is not None:
        lines.append(
            f"run record: {run_record.get('run_id')} stop_reason={run_record.get('stop_reason')} "
            "(this trace is not the approval record or the evaluation record)"
        )
    for event in events:
        if event.get("stage") == "agent" and event.get("event") == "outcome":
            if event.get("stop_reason") in {"no_progress", "budget_exhausted"}:
                lines.append(
                    f"case stop_reason: {event.get('stop_reason')} "
                    f"(candidate {event.get('candidate_index')})"
                )
    lines.append("")
    for event in events:
        lines.extend(_render_event(event))
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    return text


def _path_from_db(db: Path, run_id: str | None) -> tuple[Path, dict[str, Any]]:
    from app.store import MemoryStore
    from app.store.store import StoreError

    try:
        store = MemoryStore.open(db, read_only=True)
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    with store:
        records = store.run_records(run_id)
    if not records:
        which = run_id or "any run"
        print(f"error: {db} has no run record for {which}", file=sys.stderr)
        raise SystemExit(1)
    record = records[-1]
    try:
        metrics = json.loads(record.get("metrics_json") or "{}")
    except ValueError as exc:
        print(f"error: run {record.get('run_id')} has unreadable metrics", file=sys.stderr)
        raise SystemExit(1) from exc
    path = metrics.get("trace_path")
    if not path:
        print(
            f"error: run {record.get('run_id')} has no trace_path. "
            "Re-run the pipeline with --db or --trace.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return Path(path), record


def _run_id(events: list[dict[str, Any]]) -> str:
    for event in events:
        if event.get("run_id"):
            return str(event["run_id"])
    return "?"


def _header_stop(events: list[dict[str, Any]]) -> str:
    ends = [event for event in events if event.get("stage") == "run" and event.get("event") == "end"]
    if ends:
        return str(ends[-1].get("stop_reason"))
    outcomes = [event for event in events if event.get("stage") == "agent" and event.get("event") == "outcome"]
    if outcomes:
        return str(outcomes[-1].get("stop_reason"))
    return "unknown"


def _render_event(event: dict[str, Any]) -> list[str]:
    seq = event.get("seq")
    label = "?" if seq is None else str(seq)
    stage = event.get("stage") or "?"
    name = event.get("event") or "?"
    head = f"[{label}] {stage} {name}"
    detail = _detail(event)
    if not detail:
        return [head]
    return [head, *[f"    {line}" for line in detail]]


def _detail(event: dict[str, Any]) -> list[str]:
    stage = event.get("stage")
    name = event.get("event")
    if stage == "ingest" and name == "read":
        return [
            f"meeting {event.get('meeting_no')} | team members {event.get('team_count')} | "
            f"tasks read {event.get('task_count')}"
        ]
    if stage == "extract" and name == "attempt":
        return [f"attempt {event.get('attempt')} | model {event.get('model')} | system {event.get('system')}"]
    if stage == "extract" and name == "attempt_failed":
        return [f"attempt {event.get('attempt')} failed: {event.get('error')}"]
    if stage == "extract" and name == "result":
        return [
            f"model {event.get('model')} | system {event.get('system')} | "
            f"candidates {event.get('candidate_count')} | attempts {event.get('attempts')} | "
            f"retries {event.get('retries')} | latency_ms {event.get('latency_ms')} | "
            f"prompt_tokens {event.get('prompt_tokens')} | output_tokens {event.get('output_tokens')}"
        ]
    if stage == "match" and name == "scores":
        ranked = event.get("ranked") or []
        scores = ", ".join(f"{row['task_id']} {row['score']:.4f}" for row in ranked) or "none"
        return [f"candidate {event.get('candidate_index')} | scores: {scores}"]
    if stage == "route" and name == "decision":
        route = event.get("route")
        shown = "route easy (clear)" if route == "clear" else "route hard"
        reasons = event.get("reasons") or []
        reason_text = ", ".join(str(reason) for reason in reasons) if reasons else "none"
        return [
            f"candidate {event.get('candidate_index')} | {shown} | reasons: {reason_text} | "
            f"{_proposal_text(event.get('proposal'))}"
        ]
    if stage == "agent" and name == "step":
        valid = "yes" if event.get("valid") else "no"
        executed = "yes" if event.get("executed") else "no"
        arguments = json.dumps(event.get("arguments") or {}, ensure_ascii=False, default=str)
        return [
            f"candidate {event.get('candidate_index')} step {event.get('step')} | "
            f"tool {event.get('tool')} | valid {valid} | executed {executed} | "
            f"latency_ms {event.get('latency_ms')} | "
            f"prompt_tokens {event.get('prompt_tokens')} | output_tokens {event.get('output_tokens')}",
            f"arguments: {arguments}",
            f"observation: {event.get('observation_summary') or ''}",
        ]
    if stage == "agent" and name == "outcome":
        lines = [
            f"candidate {event.get('candidate_index')} | outcome {event.get('outcome')} | "
            f"reason: {event.get('reason') or '(none)'} | stop_reason: {event.get('stop_reason')} | "
            f"automatic {event.get('automatic')}",
            _proposal_text(event.get("proposal")),
        ]
        return lines
    if stage == "validate":
        rules = event.get("rules") or []
        rule_text = ", ".join(str(rule) for rule in rules) if rules else "none"
        return [
            f"candidate {event.get('candidate_index')} | proposal {event.get('proposal_id') or '(not stored yet)'} | "
            f"status {event.get('status')} | rules: {rule_text} | {event.get('summary')}"
        ]
    if stage == "review":
        version = event.get("task_version")
        version_text = "none" if version is None else str(version)
        line = (
            f"decision {event.get('decision')} | by {event.get('reviewer')} | "
            f"proposal {event.get('proposal_id')} | task {event.get('task_id')} version {version_text}"
        )
        if event.get("blocked_override"):
            rules = ", ".join(str(rule) for rule in (event.get("blocked_rules") or []))
            line += f" | blocked proposal approved with explicit override ({rules})"
        return [line]
    if stage == "commit":
        if event.get("executed"):
            return [f"committed {event.get('task_id')} version {event.get('version')}"]
        why = event.get("decision") or event.get("error") or "skipped"
        return [f"not committed ({event.get('proposal_id')}) {why}"]
    if stage == "run" and name == "end":
        detail = event.get("detail")
        line = f"stop_reason: {event.get('stop_reason')}"
        return [line if not detail else f"{line} | {detail}"]
    if stage == "run" and name == "start":
        line = f"system {event.get('system')} | meeting {event.get('meeting_no')}"
        if event.get("ablation"):
            label = event.get("ablation_name")
            shown = f"{event.get('ablation')} ({label})" if label else str(event.get("ablation"))
            line += f" | ablation {shown}"
        return [line]
    if stage == "agent" and name == "skipped":
        if event.get("candidate_index") is None:
            return [str(event.get("reason") or "")]
        outcome = event.get("outcome") or "unresolved"
        return [
            f"candidate {event.get('candidate_index')} | ablation {event.get('ablation')} | "
            f"outcome {outcome} | {event.get('reason') or ''}"
        ]
    if name == "skipped":
        return [str(event.get("reason") or "")]
    if name == "truncated":
        return [str(event.get("detail") or "truncated")]
    if name == "error":
        return [str(event.get("error") or "")]
    return []


def _proposal_text(proposal: Any) -> str:
    if not isinstance(proposal, dict):
        return "proposal none"
    task_id = proposal.get("task_id") or "new"
    version = proposal.get("task_version")
    version_text = "(new)" if version is None else str(version)
    return f"proposal {proposal.get('action')} {task_id} version {version_text}"
