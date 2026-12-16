"""Proposals, validation, and coordinator decisions for the live session."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.commit.commit import CommitError, approve_and_commit, entitled_reviewer, revalidate
from app.store import StoreError
from app.trace.recorder import LiveTracer, activated
from app.trace.stages import trace_commit, trace_review
from app.web.errors import ApiError
from app.web.session import LiveSession

DECISIONS = {"approve", "reject", "defer"}
# The CLI asks the coordinator to type "yes". Live Mode accepts only that exact value.
CONFIRM_BLOCKED = "yes"


def list_proposals(session: LiveSession, meeting_no: int | None = None) -> dict[str, Any]:
    if not session.public()["ready"]:
        return {"meeting_no": None, "proposals": []}
    meeting_no = meeting_no or session.public()["meeting_no"]
    with session.open_store() as store:
        if meeting_no not in store.meeting_numbers():
            return {"meeting_no": meeting_no, "proposals": []}
        meeting = store.meeting(meeting_no)
        pairs = store.meeting_proposals(meeting_no)
        reviews = _reviews(store)
        deferred = session.deferred()
        proposals = []
        for proposal_id, _proposal in pairs:
            check = revalidate(store, proposal_id)
            proposal = check.proposal
            review = reviews.get(proposal_id)
            decision = None
            review_id = None
            committed = None
            note = None
            if review is not None:
                decision = review["decision"]
                review_id = review["review_id"]
                note = review.get("note")
                if decision == "approve":
                    record = store.version_for_approval(review_id)
                    if record is not None:
                        committed = f"{record.task_id} v{record.version}"
            elif proposal_id in deferred:
                decision = "defer"
                note = deferred[proposal_id] or None
            # A committed create matches its own new task, so a fresh check would say duplicate_task.
            if decision == "approve" and committed:
                check_body = {
                    "status": "committed",
                    "summary": f"Approved and committed as {committed}.",
                    "errors": [],
                    "blocks": [],
                    "notes": [],
                }
            elif decision == "reject":
                check_body = {
                    "status": "rejected",
                    "summary": "Rejected. The task list was not changed.",
                    "errors": [],
                    "blocks": [],
                    "notes": [],
                }
            else:
                check_body = {
                    "status": check.status,
                    "summary": check.summary(),
                    "errors": [{"code": issue.code, "message": issue.message} for issue in check.errors],
                    "blocks": [{"code": issue.code, "message": issue.message} for issue in check.blocks],
                    "notes": [{"code": issue.code, "message": issue.message} for issue in check.notes],
                }
            evidence = []
            for quote in proposal.evidence_quotes:
                utterance = meeting.utterance(quote.utterance_id)
                evidence.append(
                    {
                        "utterance_id": quote.utterance_id,
                        "quote": quote.quote,
                        "speaker": None if utterance is None else utterance.speaker,
                        "text": None if utterance is None else utterance.text,
                    }
                )
            proposals.append(
                {
                    "proposal_id": proposal_id,
                    "action": proposal.action.value,
                    "task_id": proposal.task_id,
                    "task_version": proposal.task_version,
                    "task_description": proposal.task_description,
                    "owner": proposal.fields.owner,
                    "due_date": None if proposal.fields.due_date is None else proposal.fields.due_date.isoformat(),
                    "confidence": proposal.confidence,
                    "origin": proposal.origin.value,
                    "evidence": evidence,
                    "validation": check_body,
                    "decision": decision,
                    "review_id": review_id,
                    "committed": committed,
                    "note": note,
                }
            )
    return {"meeting_no": meeting_no, "proposals": proposals}


def decide(
    session: LiveSession,
    proposal_id: str,
    decision: str,
    note: str | None = None,
    confirm_blocked: Any = None,
) -> dict[str, Any]:
    if decision not in DECISIONS:
        raise ApiError(400, "bad_decision", "Decision must be approve, reject, or defer.")
    if session.is_running():
        raise ApiError(409, "busy", "The agent is running. Wait for it to finish.")
    review_id = None
    committed = None
    with session.open_store() as store:
        try:
            proposal = store.proposal(proposal_id)
        except StoreError as exc:
            raise ApiError(404, "unknown_proposal", str(exc)) from exc
        reviews = _reviews(store)
        if proposal_id in reviews:
            raise ApiError(409, "already_decided", "This proposal was already approved or rejected.")
        reviewer = entitled_reviewer(store, store.team_profile().coordinator)
        tracer = _tracer(store, proposal.meeting_no)
        try:
            with activated(tracer):
                check = revalidate(store, proposal_id)
                if decision == "defer":
                    session.set_deferred(proposal_id, note)
                    trace_review(
                        proposal_id=proposal_id,
                        decision="defer",
                        reviewer=reviewer,
                        task_id=proposal.task_id,
                        task_version=proposal.task_version,
                        validation_status=check.status,
                        review_id=None,
                        committed=None,
                    )
                    trace_commit(
                        proposal_id=proposal_id,
                        executed=False,
                        task_id=proposal.task_id,
                        task_version=proposal.task_version,
                        decision="defer",
                    )
                elif decision == "reject":
                    session.clear_deferred(proposal_id)
                    try:
                        review_id = store.add_review(proposal_id, decision="reject", reviewer=reviewer, note=note)
                    except sqlite3.IntegrityError as exc:
                        raise ApiError(409, "already_decided", "This proposal already has a decision.") from exc
                    trace_review(
                        proposal_id=proposal_id,
                        decision="reject",
                        reviewer=reviewer,
                        task_id=proposal.task_id,
                        task_version=proposal.task_version,
                        validation_status=check.status,
                        review_id=review_id,
                        committed=None,
                    )
                    trace_commit(
                        proposal_id=proposal_id,
                        executed=False,
                        review_id=review_id,
                        task_id=proposal.task_id,
                        task_version=proposal.task_version,
                        decision="reject",
                    )
                else:
                    # Rule 1 / Rule 2 set check.status to "blocked" (the same result the CLI reads).
                    # A blocked proposal is committed only after an explicit "yes", and nothing is written before that.
                    if check.status == "blocked" and confirm_blocked != CONFIRM_BLOCKED:
                        rules = ", ".join(_rule_codes(check)) or "an injection rule"
                        raise ApiError(
                            400,
                            "blocked_needs_confirmation",
                            "This proposal is blocked by "
                            f"{rules}. Approving it requires confirm_blocked set to \"yes\" exactly. "
                            f"{check.summary()}",
                        )
                    session.clear_deferred(proposal_id)
                    blocked_rules = _rule_codes(check) if check.status == "blocked" else []
                    approval_note = _override_note(check, note) if blocked_rules else note
                    try:
                        review_id, task = approve_and_commit(
                            store, proposal_id, reviewer=reviewer, note=approval_note
                        )
                    except CommitError as exc:
                        raise ApiError(400, "commit", str(exc)) from exc
                    committed = f"{task.task_id} v{task.version}"
                    trace_review(
                        proposal_id=proposal_id,
                        decision="approve",
                        reviewer=reviewer,
                        task_id=proposal.task_id,
                        task_version=proposal.task_version,
                        validation_status=check.status,
                        review_id=review_id,
                        committed=committed,
                        blocked_override=bool(blocked_rules),
                        blocked_rules=blocked_rules,
                    )
        except ApiError:
            raise
        except CommitError as exc:
            raise ApiError(400, "commit", str(exc)) from exc
    return {
        "ok": True,
        "proposal_id": proposal_id,
        "decision": decision,
        "review_id": review_id,
        "committed": committed,
        "tasks": session.tasks(),
    }


def _rule_codes(check: Any) -> list[str]:
    codes: list[str] = []
    for issue in check.blocks:
        if issue.code not in codes:
            codes.append(issue.code)
    return codes


def _override_note(check: Any, note: str | None) -> str:
    """Record the override on the existing review note. No new column."""
    reasons = "; ".join(f"{issue.code}: {issue.message}" for issue in check.blocks) or check.summary()
    sentence = f"Blocked proposal approved with explicit override ({reasons})."
    extra = (note or "").strip()
    if extra:
        return f"{extra} {sentence}"
    return sentence


def _reviews(store: Any) -> dict[str, dict[str, Any]]:
    rows = store._con.execute(
        "SELECT review_id, proposal_id, decision, reviewer, note FROM reviews"
    ).fetchall()
    return {row["proposal_id"]: dict(row) for row in rows}


def _tracer(store: Any, meeting_no: int) -> LiveTracer | None:
    chosen: tuple[Path, str] | None = None
    for record in store.run_records():
        if record["meeting_no"] != meeting_no:
            continue
        metrics = json.loads(record.get("metrics_json") or "{}")
        path = metrics.get("trace_path")
        if path:
            chosen = (Path(path), record["run_id"])
    if chosen is None or not chosen[0].is_file():
        return None
    try:
        return LiveTracer(chosen[0], run_id=chosen[1], meeting_no=meeting_no)
    except OSError:
        return None
