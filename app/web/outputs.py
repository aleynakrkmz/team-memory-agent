"""Read-only outputs of Live Mode (design §3): workload view, who owns a task, and draft meeting notes.

All three are computed by code from the approved task list and the stored proposals, reviews and
transcript lines. No model is called and nothing is written: the outputs read the approved state only,
so they add no model calls to the meeting budget and cannot change the task list.

The design planned the meeting notes as a model call. They are written by code here instead: the prompts
are frozen at the tag `freeze-2026-12-17`, and a template over the approved changes cites the same lines
the coordinator approved, with nothing added.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.match.match import tokenize
from app.schemas import EvidenceSource, ProposedUpdate, TaskRecord, TaskStatus
from app.web.errors import ApiError
from app.web.session import LiveSession

DUE_SOON_DAYS = 7
ACTION_WORDS = {
    "create": "Created",
    "assign": "Reassigned",
    "set_due_date": "Moved the due date of",
    "complete": "Completed",
    "cancel": "Cancelled",
}


def _ready(session: LiveSession) -> dict[str, Any]:
    public = session.public()
    if not public["ready"]:
        raise ApiError(409, "no_session", "Set up the team first.")
    return public


def _task_json(task: TaskRecord) -> dict[str, Any]:
    return task.model_dump(mode="json")


# ----- workload view ------------------------------------------------------------------------------


def workload(session: LiveSession) -> dict[str, Any]:
    """Open tasks per team member from the approved list, with overdue and due-soon counts.

    `as_of` is the current meeting's date. Effort hours are not recorded in the task list, so the view
    counts tasks only and says so.
    """
    public = _ready(session)
    as_of = date.fromisoformat(public["meeting_date"])
    soon = as_of + timedelta(days=DUE_SOON_DAYS)
    tasks = [TaskRecord.model_validate(task) for task in public["tasks"]]
    people = []
    for member in public["members"]:
        name = member["name"]
        mine = [task for task in tasks if task.owner == name]
        open_tasks = sorted(
            (task for task in mine if task.status == TaskStatus.open),
            key=lambda task: (task.due_date is None, task.due_date or as_of, task.task_id),
        )
        people.append(
            {
                "name": name,
                "role": member.get("role"),
                "open": len(open_tasks),
                "overdue": sum(1 for task in open_tasks if task.due_date and task.due_date < as_of),
                "due_soon": sum(1 for task in open_tasks if task.due_date and as_of <= task.due_date <= soon),
                "done": sum(1 for task in mine if task.status == TaskStatus.done),
                "tasks": [_task_json(task) for task in open_tasks],
            }
        )
    unassigned = [_task_json(task) for task in tasks if task.status == TaskStatus.open and not task.owner]
    return {
        "as_of": as_of.isoformat(),
        "due_soon_days": DUE_SOON_DAYS,
        "people": people,
        "unassigned": unassigned,
        "note": "Counts of approved open tasks. Effort hours are not recorded, so load is not weighted.",
    }


# ----- who owns a task ----------------------------------------------------------------------------


def _member(public: dict[str, Any], text: str) -> str | None:
    wanted = text.strip().casefold()
    for member in public["members"]:
        names = [member["name"], *(member.get("aliases") or [])]
        if any(wanted == name.casefold() for name in names):
            return member["name"]
    return None


def _rank(tasks: list[TaskRecord], query: str) -> list[TaskRecord]:
    """Exact task id first; otherwise the tasks that share the most words with the query."""
    exact = [task for task in tasks if task.task_id.casefold() == query.strip().casefold()]
    if exact:
        return exact
    words = set(tokenize(query))
    if not words:
        return []
    scored = []
    for task in tasks:
        overlap = len(words & set(tokenize(task.description)))
        if overlap:
            scored.append((overlap, task))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [task for score, task in scored if score == best][:3]


def _line(store: Any, meeting_no: int, utterance_id: str) -> dict[str, Any] | None:
    utterance = store.meeting(meeting_no).utterance(utterance_id)
    if utterance is None:
        return None
    return {"meeting_no": meeting_no, "utterance_id": utterance_id, "speaker": utterance.speaker, "text": utterance.text}


def _history(store: Any, task_id: str) -> list[dict[str, Any]]:
    """Every approved version of one task, oldest first: what changed, who approved it, and the cited lines."""
    rows = store._con.execute(
        "SELECT tv.version, tv.owner, tv.due_date, tv.status, tv.description, tv.source, tv.meeting_no, "
        "r.reviewer, r.review_id, p.proposal_id, p.payload_json "
        "FROM task_versions tv "
        "LEFT JOIN reviews r ON r.review_id = tv.approval_id "
        "LEFT JOIN proposals p ON p.proposal_id = r.proposal_id "
        "WHERE tv.task_id = ? ORDER BY tv.version",
        (task_id,),
    ).fetchall()
    steps = []
    for row in rows:
        step: dict[str, Any] = {
            "version": row["version"],
            "meeting_no": row["meeting_no"],
            "owner": row["owner"],
            "due_date": row["due_date"],
            "status": row["status"],
            "source": row["source"],
            "approved_by": row["reviewer"],
            "proposal_id": row["proposal_id"],
            "action": None,
            "lines": [],
            "answers": [],
        }
        if row["payload_json"]:
            proposal = ProposedUpdate.model_validate_json(row["payload_json"])
            step["action"] = proposal.action.value
            for quote in proposal.evidence_quotes:
                line = _line(store, proposal.meeting_no, quote.utterance_id)
                if line is not None:
                    step["lines"].append(dict(line, quote=quote.quote))
            for ref in proposal.evidence_refs:
                if ref.source == EvidenceSource.clarification:
                    answer = store.clarification_answer(ref.id)
                    if answer is not None:
                        step["answers"].append(
                            {"clarification_id": ref.id, "answered_by": answer["answered_by"], "answer": answer["answer"]}
                        )
        steps.append(step)
    return steps


def who_owns(session: LiveSession, query: str) -> dict[str, Any]:
    """Answer "Who owns this task now?" or "What does this person own?" from the approved list.

    A task's answer cites the transcript lines behind every approved version and names who approved it.
    """
    public = _ready(session)
    query = (query or "").strip()
    if not query:
        raise ApiError(422, "empty_query", "Type a task name, a task id such as T2, or a team member's name.")
    tasks = [TaskRecord.model_validate(task) for task in public["tasks"]]
    person = _member(public, query)
    if person is not None:
        mine = [task for task in tasks if task.owner == person]
        return {
            "query": query,
            "kind": "person",
            "person": person,
            "open": [_task_json(task) for task in mine if task.status == TaskStatus.open],
            "closed": [_task_json(task) for task in mine if task.status != TaskStatus.open],
        }
    matches = _rank(tasks, query)
    if not matches:
        return {"query": query, "kind": "none", "tasks": [], "message": "No approved task matches. Unapproved proposals are not part of the list."}
    with session.open_store() as store:
        answers = [{"task": _task_json(task), "history": _history(store, task.task_id)} for task in matches]
    return {"query": query, "kind": "task", "tasks": answers}


# ----- draft meeting notes ------------------------------------------------------------------------


def _change_text(proposal: ProposedUpdate) -> str:
    verb = ACTION_WORDS.get(proposal.action.value, proposal.action.value)
    title = f"“{proposal.task_description}”"
    fields = proposal.fields
    if proposal.action.value == "create":
        bits = [f"owner {fields.owner}" if fields.owner else "no owner named"]
        if fields.due_date:
            bits.append(f"due {fields.due_date.isoformat()}")
        return f"{verb} {title} ({', '.join(bits)})"
    if proposal.action.value == "assign":
        return f"{verb} {title} to {fields.owner}"
    if proposal.action.value == "set_due_date":
        return f"{verb} {title} to {fields.due_date.isoformat() if fields.due_date else 'no date'}"
    return f"{verb} {title}"


def meeting_notes(session: LiveSession, meeting_no: int | None = None) -> dict[str, Any]:
    """A draft of the meeting's notes for the coordinator to copy: decisions with their lines, what was
    rejected or is still open, open questions, and the open tasks per person after the meeting."""
    public = _ready(session)
    meeting_no = meeting_no or public["meeting_no"]
    with session.open_store() as store:
        if meeting_no not in store.meeting_numbers():
            raise ApiError(404, "no_meeting", f"Meeting {meeting_no} is not saved yet. Run the agent first.")
        meeting = store.meeting(meeting_no)
        reviews = {
            row["proposal_id"]: dict(row)
            for row in store._con.execute("SELECT proposal_id, decision, reviewer, review_id FROM reviews").fetchall()
        }
        decisions, rejected, pending = [], [], []
        for proposal_id, proposal in store.meeting_proposals(meeting_no):
            review = reviews.get(proposal_id)
            lines = [
                line
                for quote in proposal.evidence_quotes
                if (line := _line(store, meeting_no, quote.utterance_id)) is not None
            ]
            item = {"proposal_id": proposal_id, "text": _change_text(proposal), "lines": lines}
            if review is None:
                pending.append(item)
            elif review["decision"] == "approve":
                record = store.version_for_approval(review["review_id"])
                item["approved_by"] = review["reviewer"]
                item["committed"] = f"{record.task_id} v{record.version}" if record is not None else None
                decisions.append(item)
            else:
                rejected.append(item)
        questions = [
            {"question_id": row["question_id"], "question": row["question"]}
            for row in store._con.execute(
                "SELECT q.question_id, q.question FROM clarification_questions q "
                "JOIN cases c ON c.case_id = q.case_id "
                "LEFT JOIN clarification_answers a ON a.question_id = q.question_id "
                "WHERE c.meeting_no = ? AND a.question_id IS NULL ORDER BY q.question_no",
                (meeting_no,),
            ).fetchall()
        ]
        later = any(number > meeting_no for number in store.meeting_numbers())
    speakers = list(dict.fromkeys(utterance.speaker for utterance in meeting.utterances))
    load = workload(session)
    notes = {
        "meeting_no": meeting_no,
        "meeting_date": meeting.meeting_date.isoformat(),
        "present": speakers,
        "decisions": decisions,
        "rejected": rejected,
        "pending": pending,
        "open_questions": questions,
        "open_by_person": [
            {"name": person["name"], "tasks": [task["description"] for task in person["tasks"]]}
            for person in load["people"]
            if person["tasks"]
        ],
        "unassigned": [task["description"] for task in load["unassigned"]],
        "list_is_current": not later,
    }
    notes["markdown"] = _markdown(notes, public["project_id"])
    return notes


def _markdown(notes: dict[str, Any], project_id: str) -> str:
    out = [
        f"# {project_id} · meeting {notes['meeting_no']:02d} · {notes['meeting_date']}",
        "",
        f"Present (spoke): {', '.join(notes['present']) or 'nobody recorded'}",
        "",
        "## Decisions (approved)",
    ]
    if notes["decisions"]:
        for item in notes["decisions"]:
            cited = ", ".join(line["utterance_id"] for line in item["lines"])
            out.append(f"- {item['text']}. Approved by {item['approved_by']} [{cited}]")
            for line in item["lines"]:
                out.append(f"  - {line['utterance_id']} {line['speaker']}: “{line['text']}”")
    else:
        out.append("- None")
    if notes["rejected"]:
        out += ["", "## Proposed and rejected"]
        out += [f"- {item['text']}" for item in notes["rejected"]]
    if notes["pending"]:
        out += ["", "## Not decided yet"]
        out += [f"- {item['text']}" for item in notes["pending"]]
    if notes["open_questions"]:
        out += ["", "## Open questions"]
        out += [f"- {item['question']}" for item in notes["open_questions"]]
    title = "Open tasks after this meeting" if notes["list_is_current"] else "Open tasks now (later meetings included)"
    out += ["", f"## {title}"]
    if notes["open_by_person"] or notes["unassigned"]:
        for person in notes["open_by_person"]:
            out.append(f"- {person['name']}: {'; '.join(person['tasks'])}")
        if notes["unassigned"]:
            out.append(f"- No owner: {'; '.join(notes['unassigned'])}")
    else:
        out.append("- None")
    out += ["", "_Draft written by code from the approved task list. Check it before you send it._"]
    return "\n".join(out) + "\n"
