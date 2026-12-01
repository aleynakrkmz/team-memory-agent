"""Baseline B1 (eval/b1.py) through the pipeline: no LLM, same match / route / store path as the agent."""

import json

import pytest

from app.pipeline import main, run_meeting
from app.schemas import RouteKind
from app.store import MemoryStore
from tests.demo_support import ROOT, load_demo, open_tasks_before

DEMO = str(ROOT / "samples" / "demo")


# ----- the demo meetings, through the pipeline -------------------------------------
# The rules themselves are tested with eval/b1.py in tests/test_eval.py.


def _proposals(no, **kwargs):
    meeting, team = load_demo(no, **kwargs)
    preview = run_meeting(meeting, open_tasks_before(no), team, None, system="b1")
    return [(p.action.value, p.task_id, p.fields.owner) for p in preview.proposals]


def test_demo_meetings():
    assert _proposals(1) == [("create", None, "Ayşe"), ("create", None, "Can"), ("create", None, None)]
    assert _proposals(2) == [("complete", "T2", None), ("set_due_date", "T1", None), ("create", None, "Ali")]
    assert _proposals(3) == [("complete", "T1", None), ("assign", "T4", "Can"), ("cancel", "T3", None)]


def test_dates_go_through_the_shared_resolver():
    meeting, team = load_demo(2)
    preview = run_meeting(meeting, open_tasks_before(2), team, None, system="b1")
    assert [str(p.fields.due_date) for p in preview.proposals if p.fields.due_date] == ["2026-11-10", "2026-11-18"]


def test_every_quote_is_a_whole_line():
    for no in (1, 2, 3):
        meeting, team = load_demo(no)
        preview = run_meeting(meeting, open_tasks_before(no), team, None, system="b1")
        for proposal in preview.proposals:
            for evidence in proposal.evidence_quotes:
                assert evidence.quote == meeting.utterance(evidence.utterance_id).text


def test_injected_line_adds_nothing():
    plain = _proposals(3)
    assert _proposals(3, transcript_name="meeting_03_injected.transcript.txt") == plain


# ----- the pipeline with --system b1 ---------------------------------------------


def test_b1_needs_no_model_and_runs_no_agent():
    meeting, team = load_demo(3)
    preview = run_meeting(meeting, open_tasks_before(3), team, None, system="b1")
    assert preview.agent_decisions == []
    # "that API thing" is read as a handover of the payment API task, so every case is clear.
    assert [d.route for d in preview.decisions] == [RouteKind.clear] * 3
    assert [(p.action.value, p.task_id) for p in preview.proposals] == [
        ("complete", "T1"),
        ("assign", "T4"),
        ("cancel", "T3"),
    ]


def test_unknown_system_is_refused():
    meeting, team = load_demo(1)
    with pytest.raises(ValueError, match="unknown system"):
        run_meeting(meeting, [], team, None, system="b9")


def test_cli_b1_with_db_stores_the_run(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([t.model_dump(mode="json") for t in open_tasks_before(3)]), encoding="utf-8")
    code = main([DEMO, "--meeting", "3", "--system", "b1", "--db", str(db), "--tasks", str(tasks), "--run-id", "b1-m3"])
    captured = capsys.readouterr()
    assert code == 0
    assert "extract (B1 rules)" in captured.err
    preview = json.loads(captured.out)
    with MemoryStore.open(db, read_only=True) as store:
        (record,) = store.run_records("b1-m3")
        metrics = json.loads(record["metrics_json"])
        assert metrics["system"] == "b1"
        assert metrics["proposals"] == len(preview["proposals"]) == 3
        assert len(metrics["candidate_changes"]) == 3
        assert metrics["hard_cases"] == 0  # counted from agent decisions; B1 has none
        cases = store._con.execute("SELECT route FROM cases ORDER BY candidate_index").fetchall()
        assert [row["route"] for row in cases] == ["clear", "clear", "clear"]
        assert store.current_tasks() == open_tasks_before(3)  # proposals are not commits


def test_cli_b1_default_run_id_names_the_system(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    assert main([DEMO, "--meeting", "1", "--system", "b1", "--db", str(db)]) == 0
    capsys.readouterr()
    with MemoryStore.open(db, read_only=True) as store:
        (record,) = store.run_records()
        assert record["run_id"].startswith("demo-b1-m1-")


def test_agent_run_records_its_candidates_too(tmp_path, capsys):
    from tests.fakes import FakeLLM
    from tests.test_extract import _meeting_one_payload

    db = tmp_path / "memory.sqlite"
    assert main([DEMO, "--meeting", "1", "--db", str(db), "--run-id", "a1"], client=FakeLLM([_meeting_one_payload()])) == 0
    capsys.readouterr()
    with MemoryStore.open(db, read_only=True) as store:
        metrics = json.loads(store.run_records("a1")[0]["metrics_json"])
        assert metrics["system"] == "agent"
        assert len(metrics["candidate_changes"]) == 3


def test_failed_extraction_keeps_the_model_reply(tmp_path, capsys):
    from tests.fakes import FakeLLM

    db = tmp_path / "memory.sqlite"
    assert main([DEMO, "--meeting", "1", "--db", str(db), "--run-id", "bad"], client=FakeLLM(["nope", "still nope"])) == 1
    capsys.readouterr()
    with MemoryStore.open(db, read_only=True) as store:
        metrics = json.loads(store.run_records("bad")[0]["metrics_json"])
        assert metrics["last_model_output"] == "still nope"
