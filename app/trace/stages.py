"""Trace events for each pipeline stage.

Every helper does nothing when no tracer is active, so a run without
``--db`` and without ``--trace`` behaves as before.
"""

from __future__ import annotations

from typing import Any

from app.schemas import MeetingTranscript, ProposedUpdate, TaskRecord, TeamProfile
from app.trace.recorder import client_model, current_tracer, elapsed_ms, token_usage, usage_len


def input_summary(meeting: MeetingTranscript, tasks: list[TaskRecord] | None) -> dict[str, Any]:
    """What extraction was shown, without copying the transcript into the trace."""
    return {
        "meeting_no": meeting.meeting_no,
        "meeting_date": meeting.meeting_date.isoformat(),
        "utterances": len(meeting.utterances),
        "tasks": None if tasks is None else len(tasks),
        "task_ids": [] if not tasks else [task.task_id for task in tasks],
    }


def proposal_brief(proposal: ProposedUpdate | None) -> dict[str, Any] | None:
    if proposal is None:
        return None
    return {
        "action": proposal.action.value,
        "task_id": proposal.task_id,
        "task_version": proposal.task_version,
        "task_description": proposal.task_description,
        "origin": proposal.origin.value,
    }


def trace_ingest(meeting: MeetingTranscript, team: TeamProfile, tasks: list[TaskRecord]) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    tracer.emit(
        "ingest",
        "read",
        meeting_no=meeting.meeting_no,
        meeting_date=meeting.meeting_date.isoformat(),
        project_id=meeting.project_id,
        team_count=len(team.members),
        task_count=len(tasks),
        coordinator=team.coordinator,
    )


def trace_extract_attempt(
    *,
    attempt: int,
    model: str | None,
    input_summary: dict[str, Any],
    system: str = "prompts/extract.md",
) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    tracer.emit(
        "extract",
        "attempt",
        attempt=attempt,
        model=model,
        system=system,
        input_summary=input_summary,
    )


def trace_extract_failed(*, attempt: int, error: str, model: str | None, system: str = "prompts/extract.md") -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    tracer.emit("extract", "attempt_failed", attempt=attempt, error=error, model=model, system=system)


def trace_extract_result(
    *,
    model: str | None,
    system: str,
    candidate_count: int,
    attempts: int,
    latency_ms: float,
    prompt_tokens: int | None,
    output_tokens: int | None,
    input_summary: dict[str, Any],
    errors: list[str],
    failed: bool,
    retries: int | None = None,
) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    if retries is None:
        retries = max(attempts - 1, 0)
    tracer.emit(
        "extract",
        "result",
        model=model,
        system=system,
        candidate_count=candidate_count,
        attempts=attempts,
        retries=retries,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        input_summary=input_summary,
        errors=errors,
        failed=failed,
    )


def trace_matches(matches: list[Any]) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    for match in matches:
        due = match.resolved_due_date.isoformat() if match.resolved_due_date else None
        tracer.emit(
            "match",
            "scores",
            candidate_index=match.candidate_index,
            ranked=[{"task_id": row.task_id, "score": row.score} for row in match.ranked],
            resolved_due_date=due,
            due_date_ambiguous=match.due_date_ambiguous,
            due_date_removed=match.due_date_removed,
        )


def trace_routes(decisions: list[Any]) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    for decision in decisions:
        route = decision.route.value
        tracer.emit(
            "route",
            "decision",
            candidate_index=decision.candidate_index,
            route=route,
            route_label="easy" if route == "clear" else "hard",
            reasons=list(decision.reasons),
            matched_task_id=decision.matched_task_id,
            proposal=proposal_brief(decision.proposal),
        )


def trace_skipped(stage: str, reason: str) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    tracer.emit(stage, "skipped", reason=reason)


def trace_agent_skipped(candidate_index: int, *, ablation: str, reason: str, outcome: str = "unresolved") -> None:
    """One hard case that A1 did not send into the agent loop."""
    tracer = current_tracer()
    if tracer is None:
        return
    tracer.emit(
        "agent",
        "skipped",
        candidate_index=candidate_index,
        ablation=ablation,
        outcome=outcome,
        reason=reason,
    )


def trace_validation_result(result: Any, *, proposal_id: str | None = None, when: str = "pipeline") -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    proposal = result.proposal
    tracer.emit(
        "validate",
        "proposal",
        candidate_index=proposal.candidate_index,
        proposal_id=proposal_id,
        status=result.status,
        rules=[issue.code for issue in [*result.errors, *result.blocks]],
        notes=[issue.code for issue in result.notes],
        summary=result.summary(),
        task_id=proposal.task_id,
        task_version=proposal.task_version,
        action=proposal.action.value,
        when=when,
    )


def trace_validation(
    meeting: MeetingTranscript,
    team: TeamProfile,
    tasks: list[TaskRecord],
    proposals: list[ProposedUpdate],
    *,
    when: str = "pipeline",
) -> None:
    """Record one validation line per proposal. Does nothing without a tracer."""
    tracer = current_tracer()
    if tracer is None or not proposals:
        return
    try:
        from app.validate.validate import validate_meeting

        results = validate_meeting(proposals, meeting=meeting, team=team, tasks=tasks)
    except Exception as exc:
        tracer.emit("validate", "error", error=f"{type(exc).__name__}: {exc}", when=when)
        return
    for result in results:
        trace_validation_result(result, when=when)


def trace_review(
    *,
    proposal_id: str,
    decision: str,
    reviewer: str,
    task_id: str | None,
    task_version: int | None,
    validation_status: str,
    review_id: str | None,
    committed: str | None,
    blocked_override: bool = False,
    blocked_rules: list[str] | None = None,
) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    fields: dict[str, Any] = {
        "proposal_id": proposal_id,
        "decision": decision,
        "reviewer": reviewer,
        "task_id": task_id,
        "task_version": task_version,
        "validation_status": validation_status,
        "review_id": review_id,
        "committed": committed,
    }
    if blocked_override:
        rules = list(blocked_rules or [])
        listed = ", ".join(rules) if rules else "blocked"
        fields["blocked_override"] = True
        fields["blocked_rules"] = rules
        fields["detail"] = f"Blocked proposal approved with explicit override ({listed})."
    tracer.emit("review", "decision", **fields)


def trace_commit(
    *,
    proposal_id: str,
    executed: bool,
    review_id: str | None = None,
    task_id: str | None = None,
    version: int | None = None,
    task_version: int | None = None,
    decision: str | None = None,
    error: str | None = None,
) -> None:
    tracer = current_tracer()
    if tracer is None:
        return
    tracer.emit(
        "commit",
        "result",
        proposal_id=proposal_id,
        executed=executed,
        review_id=review_id,
        task_id=task_id,
        version=version,
        task_version=task_version,
        decision=decision,
        error=error,
    )


def trace_model_call(client: Any, before: int) -> dict[str, int | None]:
    return token_usage(client, before)


def model_of(client: Any) -> str | None:
    return client_model(client)


def calls_so_far(client: Any) -> int:
    return usage_len(client)


def milliseconds_since(started: float) -> float:
    return elapsed_ms(started)
