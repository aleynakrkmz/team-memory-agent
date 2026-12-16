"""`python -m app.store verify`: task versions with no matching approve review."""

import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

from app.schemas import (
    ActionType,
    EvidenceQuote,
    EvidenceRef,
    EvidenceSource,
    ProposedUpdate,
    RouteKind,
    TaskRecord,
    TaskStatus,
    UpdateFields,
)
from app.store import MemoryStore
from app.store.__main__ import main as store_main
from tests.demo_support import load_demo

ROOT = Path(__file__).resolve().parents[1]


def _demo_store(path, meetings=(1,)):
    store = MemoryStore.create(path, "demo")
    team = None
    for meeting_no in meetings:
        meeting, team = load_demo(meeting_no)
        store.add_meeting(meeting)
    store.add_team_profile(team)
    return store


def _create_proposal(description="Login page", owner="Ayşe", line="L2"):
    return ProposedUpdate(
        project_id="demo",
        meeting_no=1,
        candidate_index=0,
        action=ActionType.create,
        task_id=None,
        task_description=description,
        fields=UpdateFields(description=description, owner=owner, due_date=date(2026, 11, 6)),
        evidence_refs=[EvidenceRef(source=EvidenceSource.transcript, id=line)],
        evidence_quotes=[EvidenceQuote(utterance_id=line, quote="login page")],
    )


def _commit_create(store, proposal, reviewer="Zeynep"):
    case_id = store.add_case(proposal.meeting_no, proposal.candidate_index, RouteKind.clear, [])
    proposal_id = store.add_proposal(proposal, case_id=case_id)
    review_id = store.add_review(proposal_id, decision="approve", reviewer=reviewer)
    return store.add_task_version(
        approval_id=review_id,
        task_id=None,
        base_version=None,
        description=proposal.fields.description,
        owner=proposal.fields.owner,
        due_date=proposal.fields.due_date,
        status=TaskStatus.open,
        meeting_no=proposal.meeting_no,
    )


def _json(capsys):
    return json.loads(capsys.readouterr().out)


def test_empty_database_is_clean(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    MemoryStore.create(db, "demo").close()
    assert store_main(["verify", "--db", str(db), "--json"]) == 0
    payload = _json(capsys)
    assert payload["clean"] is True
    assert payload["project_id"] == "demo"
    assert payload["unapproved"] == []
    assert payload["seeded_not_approved"] == []
    assert payload["unauthorized_reviews"] == []


def test_approved_commit_is_clean(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    with _demo_store(db) as store:
        _commit_create(store, _create_proposal())
    assert store_main(["verify", "--db", str(db)]) == 0
    assert "clean" in capsys.readouterr().out


def test_seed_rows_are_listed_as_seeded_not_approved(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    with _demo_store(db) as store:
        store.seed_tasks(
            [
                TaskRecord(task_id="T1", description="Login page", version=1),
                TaskRecord(task_id="T3", description="Old task", owner="Can", version=2),
            ],
            meeting_no=2,
        )
    assert store_main(["verify", "--db", str(db), "--json"]) == 1
    payload = _json(capsys)
    assert payload["clean"] is False
    assert payload["unapproved"] == []
    assert payload["unauthorized_reviews"] == []
    assert [row["task_id"] for row in payload["seeded_not_approved"]] == ["T1", "T3"]
    assert {row["label"] for row in payload["seeded_not_approved"]} == {"seeded, not approved"}
    assert all(row["source"] == "seed" and row["approval_id"] is None for row in payload["seeded_not_approved"])
    assert "cannot be told apart" in payload["seed_note"]

    assert store_main(["verify", "--db", str(db)]) == 1
    text = capsys.readouterr().out
    assert "seeded, not approved (2):" in text
    assert "T1 v1" in text and "T3 v2" in text
    assert "direct insert cannot" in text


def test_sql_insert_bypassing_approval_is_reported(tmp_path, capsys):
    """The residual bypass: INSERT source='seed', which the approval trigger does not cover."""
    db = tmp_path / "memory.sqlite"
    with _demo_store(db) as store:
        created = _commit_create(store, _create_proposal())
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO task_versions (task_no, task_id, version, description, owner, status, source) "
        "VALUES (1, ?, 9, 'forged by hand', 'Ali', 'open', 'seed')",
        (created.task_id,),
    )
    con.commit()
    con.close()

    assert store_main(["verify", "--db", str(db), "--json"]) == 1
    payload = _json(capsys)
    assert payload["unapproved"] == []
    assert len(payload["seeded_not_approved"]) == 1
    forged = payload["seeded_not_approved"][0]
    assert forged["task_id"] == created.task_id
    assert forged["version"] == 9
    assert forged["source"] == "seed"
    assert forged["label"] == "seeded, not approved"
    assert forged["description"] == "forged by hand"


def test_review_by_someone_other_than_the_coordinator_is_flagged(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    with _demo_store(db) as store:
        proposal = _create_proposal()
        proposal_id = store.add_proposal(proposal)
        review_id = store.add_review(proposal_id, decision="approve", reviewer="Ali")
        store.add_task_version(
            approval_id=review_id,
            task_id=None,
            base_version=None,
            description=proposal.fields.description,
            owner=proposal.fields.owner,
            due_date=proposal.fields.due_date,
            status=TaskStatus.open,
            meeting_no=proposal.meeting_no,
        )
    assert store_main(["verify", "--db", str(db), "--json"]) == 1
    payload = _json(capsys)
    assert payload["unapproved"] == []
    assert payload["seeded_not_approved"] == []
    assert len(payload["unauthorized_reviews"]) == 1
    finding = payload["unauthorized_reviews"][0]
    assert finding["review_id"] == review_id
    assert finding["reviewer"] == "Ali"
    assert finding["decision"] == "approve"
    assert "not the coordinator" in finding["reason"]


def test_missing_database_exits_2(tmp_path, capsys):
    code = store_main(["verify", "--db", str(tmp_path / "missing.sqlite")])
    assert code == 2
    assert "error:" in capsys.readouterr().err


def test_module_entry_on_a_clean_database(tmp_path):
    db = tmp_path / "memory.sqlite"
    MemoryStore.create(db, "demo").close()
    proc = subprocess.run(
        [sys.executable, "-m", "app.store", "verify", "--db", str(db)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "clean" in proc.stdout
