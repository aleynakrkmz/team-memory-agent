"""Live execution traces, the trace viewer, and the no-progress guard.

Lecture 9 slides 27-29: a trace is written as the run happens, one run shows
what was read, scored, proposed, decided and committed, and a repeated tool
call stops with ``no_progress`` instead of burning the step budget.
"""

import json
from pathlib import Path

import pytest

from app.agent.config import load_agent_config
from app.agent.loop import run_case
from app.agent.progress import call_fingerprint, progress_block
from app.extract.client import OllamaClient
from app.pipeline import main
from app.review.cli import main as review_main
from app.schemas import AgentOutcome
from app.store import MemoryStore
from app.trace import LiveTracer, read_events, render_trace
from app.trace.recorder import default_trace_path
from app.trace.viewer import main as trace_main
from tests.demo_support import ROOT, open_tasks_before
from tests.fakes import FakeLLM
from tests.test_agent import _propose_api, _run, _tool
from tests.test_extract import _meeting_one_payload
from tests.test_pipeline import _meeting_three_payload, unassigned_create_replies

DEMO = str(ROOT / "samples" / "demo")


def _tasks_file(tmp_path: Path, meeting_no: int) -> Path:
    path = tmp_path / "tasks.json"
    path.write_text(
        json.dumps([task.model_dump(mode="json") for task in open_tasks_before(meeting_no)]),
        encoding="utf-8",
    )
    return path


class _ScriptChat:
    """Ollama-shaped replies, including the token counts a real call returns."""

    def __init__(self, contents: list[str], *, prompt_tokens: int = 120, output_tokens: int = 40):
        self.contents = list(contents)
        self.prompt_tokens = prompt_tokens
        self.output_tokens = output_tokens
        self.calls = 0

    def __call__(self, **kwargs):
        self.calls += 1
        content = self.contents.pop(0)
        return {
            "message": {"content": content},
            "prompt_eval_count": self.prompt_tokens,
            "eval_count": self.output_tokens,
            "total_duration": 1_500_000_000,
        }


def _events(path: Path) -> list[dict]:
    return read_events(path)


def _stage_order(events: list[dict], stage: str) -> int:
    return next(event["seq"] for event in events if event["stage"] == stage)


# ----- the file is written as the run happens ---------------------------------


def test_each_event_is_on_disk_before_emit_returns(tmp_path):
    path = tmp_path / "live.jsonl"
    tracer = LiveTracer(path, run_id="r", project_id="demo", meeting_no=1)
    tracer.emit("ingest", "read", meeting_no=1, team_count=4, task_count=2)
    # The handle is still open. A crash here must not lose the line.
    text = path.read_text(encoding="utf-8")
    tracer.close()
    assert '"stage": "ingest"' in text
    assert _events(path)[0]["task_count"] == 2


def test_a_truncated_tail_does_not_hide_earlier_events(tmp_path):
    path = tmp_path / "partial.jsonl"
    tracer = LiveTracer(path, run_id="r")
    tracer.emit("ingest", "read", meeting_no=1, team_count=1, task_count=0)
    tracer.close()
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"seq": 2, "stage": "extract", "event": "res')
    events = _events(path)
    assert events[0]["stage"] == "ingest"
    assert events[-1]["event"] == "truncated"


def test_trace_is_on_disk_before_a_failing_model_call_returns(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    trace = tmp_path / "live.jsonl"
    seen: dict = {}

    class Boom(FakeLLM):
        def complete_json(self, **kwargs):
            events = _events(trace)
            seen["events"] = [(event["stage"], event["event"]) for event in events]
            raise RuntimeError("killed mid-extract")

    code = main(
        [DEMO, "--meeting", "1", "--db", str(db), "--run-id", "mid", "--trace", str(trace)],
        client=Boom([]),
    )
    captured = capsys.readouterr()
    assert code == 2
    assert ("ingest", "read") in seen["events"]
    assert ("extract", "attempt") in seen["events"]
    events = _events(trace)
    assert any(event["stage"] == "ingest" for event in events)
    assert any(event["stage"] == "run" and event["event"] == "end" and event["stop_reason"] == "error" for event in events)
    with MemoryStore.open(db, read_only=True) as store:
        (record,) = store.run_records("mid")
        assert record["stop_reason"] == "error"
        metrics = json.loads(record["metrics_json"])
        assert metrics["trace_path"] == str(trace.resolve())
        assert metrics["trace_format"] == "jsonl"
    assert "trace:" in captured.err


def test_default_trace_sits_next_to_the_database(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    code = main(
        [DEMO, "--meeting", "1", "--db", str(db), "--run-id", "r1"],
        client=FakeLLM([_meeting_one_payload()]),
    )
    assert code == 0
    capsys.readouterr()
    path = default_trace_path(db, "r1")
    assert path.is_file()
    assert path.parent == db.parent
    with MemoryStore.open(db, read_only=True) as store:
        metrics = json.loads(store.run_records("r1")[0]["metrics_json"])
    assert metrics["trace_path"] == str(path.resolve())
    assert any(event["stage"] == "extract" and event["event"] == "result" for event in _events(path))


# ----- one meeting shows read, scores, route, agent, validate -----------------


def _meeting_three_client() -> OllamaClient:
    return OllamaClient(
        model="qwen3:8b",
        chat=_ScriptChat(
            [
                _meeting_three_payload(),
                _tool("search_meetings", query="payment API endpoint"),
                _propose_api(),
                *unassigned_create_replies(),
            ],
            prompt_tokens=80,
            output_tokens=20,
        ),
    )


def test_pipeline_trace_covers_every_stage_and_ollama_token_counts(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    trace = tmp_path / "meeting3.jsonl"
    code = main(
        [
            DEMO,
            "--meeting",
            "3",
            "--db",
            str(db),
            "--tasks",
            str(_tasks_file(tmp_path, 3)),
            "--run-id",
            "r3",
            "--trace",
            str(trace),
        ],
        client=_meeting_three_client(),
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    events = _events(trace)
    stages = [event["stage"] for event in events]
    assert stages[0] == "run"
    assert "ingest" in stages and "extract" in stages and "match" in stages
    assert "route" in stages and "agent" in stages and "validate" in stages
    assert _stage_order(events, "ingest") < _stage_order(events, "extract")
    assert _stage_order(events, "extract") < _stage_order(events, "match")
    assert _stage_order(events, "match") < _stage_order(events, "route")
    assert _stage_order(events, "route") < _stage_order(events, "agent")
    assert _stage_order(events, "agent") < _stage_order(events, "validate")

    ingest = next(event for event in events if event["stage"] == "ingest")
    assert ingest["meeting_no"] == 3
    assert ingest["team_count"] == 4
    assert ingest["task_count"] == 5

    result = next(event for event in events if event["stage"] == "extract" and event["event"] == "result")
    assert result["model"] == "qwen3:8b"
    assert result["system"] == "prompts/extract.md"
    assert result["candidate_count"] == 4
    assert result["attempts"] == 1
    assert result["prompt_tokens"] == 80
    assert result["output_tokens"] == 20
    assert result["latency_ms"] >= 0
    assert result["input_summary"]["utterances"] >= 1
    assert result["input_summary"]["tasks"] == 5

    ranked = [event for event in events if event["stage"] == "match"]
    assert len(ranked) == 4
    assert all(len(event["ranked"]) >= 2 for event in ranked)
    assert all("score" in row and "task_id" in row for event in ranked for row in event["ranked"])

    routes = [event for event in events if event["stage"] == "route" and event["event"] == "decision"]
    assert [event["route"] for event in routes] == ["clear", "hard", "hard", "clear"]
    assert [event["route_label"] for event in routes] == ["easy", "hard", "hard", "easy"]
    assert routes[1]["reasons"]
    assert routes[0]["proposal"]["task_version"] == 1

    steps = [event for event in events if event["stage"] == "agent" and event["event"] == "step"]
    assert steps[0]["tool"] == "search_meetings"
    assert steps[0]["arguments"]["query"] == "payment API endpoint"
    assert steps[0]["valid"] is True
    assert steps[0]["executed"] is True
    assert steps[0]["prompt_tokens"] == 80
    assert steps[0]["output_tokens"] == 20
    assert "observation_summary" in steps[0]
    outcome = next(event for event in events if event["stage"] == "agent" and event["event"] == "outcome")
    assert outcome["outcome"] == "propose_update"
    assert outcome["proposal"]["task_id"] == "T4"
    assert outcome["proposal"]["task_version"] == 1

    checks = [event for event in events if event["stage"] == "validate"]
    assert len(checks) == 4
    assert {event["status"] for event in checks} == {"valid"}
    assert all("rules" in event and "summary" in event for event in checks)

    end = next(event for event in events if event["stage"] == "run" and event["event"] == "end")
    assert end["stop_reason"] == "completed"
    with MemoryStore.open(db, read_only=True) as store:
        metrics = json.loads(store.run_records("r3")[0]["metrics_json"])
    assert metrics["trace_path"] == str(trace.resolve())
    # The agent trace stored for the run record stays the AgentTrace list.
    with MemoryStore.open(db, read_only=True) as store:
        stored = json.loads(store.run_records("r3")[0]["trace_json"])
    assert stored[0]["outcome"] == "propose_update"


def test_a_rejected_extraction_is_in_the_trace_before_the_retry(tmp_path, capsys):
    trace = tmp_path / "retry.jsonl"
    code = main(
        [DEMO, "--meeting", "1", "--trace", str(trace), "--run-id", "retry"],
        client=FakeLLM(["nope", _meeting_one_payload()]),
    )
    assert code == 0
    capsys.readouterr()
    events = _events(trace)
    failed = [event for event in events if event["stage"] == "extract" and event["event"] == "attempt_failed"]
    result = next(event for event in events if event["stage"] == "extract" and event["event"] == "result")
    assert failed and "invalid JSON" in failed[0]["error"]
    assert result["attempts"] == 2
    assert result["candidate_count"] == 3
    assert result["retries"] == 1
    assert failed[0]["seq"] < result["seq"]


def test_ollama_client_token_counts_are_copied_into_the_extract_trace(tmp_path):
    from app.extract import extract_candidates
    from app.trace import activated
    from tests.demo_support import load_demo

    meeting, _team = load_demo(1)
    client = OllamaClient(
        model="qwen3:8b",
        chat=_ScriptChat([_meeting_one_payload()], prompt_tokens=321, output_tokens=54),
    )
    path = tmp_path / "extract.jsonl"
    with activated(LiveTracer(path, run_id="ex", meeting_no=1)):
        candidates = extract_candidates(meeting, client, tasks=[])
    assert len(candidates) == 3
    result = next(event for event in _events(path) if event["event"] == "result")
    assert result["prompt_tokens"] == 321
    assert result["output_tokens"] == 54
    assert result["model"] == "qwen3:8b"
    assert client.usage[0]["prompt_tokens"] == 321


def test_viewer_prints_scores_routes_tokens_and_the_stop_reason(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    trace = tmp_path / "meeting3.jsonl"
    assert main(
        [
            DEMO,
            "--meeting",
            "3",
            "--db",
            str(db),
            "--tasks",
            str(_tasks_file(tmp_path, 3)),
            "--run-id",
            "r3",
            "--trace",
            str(trace),
        ],
        client=_meeting_three_client(),
    ) == 0
    capsys.readouterr()
    events = _events(trace)
    text = render_trace(events, source=trace)
    match = next(event for event in events if event["stage"] == "match" and event["candidate_index"] == 1)
    for row in match["ranked"][:2]:
        assert row["task_id"] in text
        assert f"{row['score']:.4f}" in text
    assert "team members 4" in text
    assert "tasks read 5" in text
    assert "route easy (clear)" in text
    assert "route hard" in text
    hard = next(event for event in events if event["stage"] == "route" and event["route"] == "hard")
    for reason in hard["reasons"]:
        assert reason in text
    assert "qwen3:8b" in text
    assert "prompt_tokens 80" in text
    assert "output_tokens 20" in text
    assert "T4" in text and "version 1" in text
    assert "search_meetings" in text
    assert "valid" in text
    assert "stop_reason: completed" in text

    assert trace_main([str(trace)]) == 0
    cli = capsys.readouterr().out
    assert "stop_reason: completed" in cli
    assert "route hard" in cli

    assert trace_main(["--db", str(db), "--run-id", "r3"]) == 0
    from_db = capsys.readouterr().out
    assert "stop_reason: completed" in from_db
    assert "run record" in from_db
    assert "r3" in from_db


def test_review_and_commit_append_to_the_same_trace(tmp_path, capsys):
    db = tmp_path / "memory.sqlite"
    trace = tmp_path / "meeting3.jsonl"
    assert main(
        [
            DEMO,
            "--meeting",
            "3",
            "--db",
            str(db),
            "--tasks",
            str(_tasks_file(tmp_path, 3)),
            "--run-id",
            "r3",
            "--trace",
            str(trace),
        ],
        client=_meeting_three_client(),
    ) == 0
    capsys.readouterr()
    before = _events(trace)
    decisions = tmp_path / "decisions.json"
    # P1 complete T1, P2 assign T4, and leave the rest for later.
    decisions.write_text(json.dumps({"P1": "approve", "P2": "reject", "*": "skip"}), encoding="utf-8")
    assert review_main([str(db), "--meeting", "3", "--decisions", str(decisions)]) == 0
    capsys.readouterr()
    events = _events(trace)
    assert events[len(before)]["seq"] == before[-1]["seq"] + 1
    reviews = [event for event in events if event["stage"] == "review"]
    commits = [event for event in events if event["stage"] == "commit"]
    assert [event["decision"] for event in reviews] == ["approve", "reject", "skip", "skip"]
    assert reviews[0]["reviewer"] == "Zeynep"
    assert reviews[0]["proposal_id"] == "P1"
    assert reviews[0]["task_version"] == 1
    approved = next(event for event in commits if event["proposal_id"] == "P1")
    assert approved["executed"] is True
    assert approved["task_id"] == "T1"
    assert approved["version"] == 2
    rejected = next(event for event in commits if event["proposal_id"] == "P2")
    assert rejected["executed"] is False
    skipped = [event for event in commits if event["executed"] is False and event["proposal_id"] not in {"P1", "P2"}]
    assert len(skipped) == 2

    text = render_trace(events, source=trace)
    assert "approve" in text
    assert "Zeynep" in text
    assert "committed T1 version 2" in text
    assert "not committed" in text


def test_validate_trace_names_the_rule_that_fired(tmp_path):
    from app.trace import activated
    from app.trace.stages import trace_validation
    from tests.demo_support import load_demo
    from tests.test_review_commit import proposal

    meeting, team = load_demo(3)
    blocked = proposal(
        "assign",
        "T4",
        1,
        ("L4",),
        description="Payment API endpoint",
        owner="Can",
    )
    other = proposal(
        "assign",
        "T5",
        1,
        ("L4",),
        description="API documentation",
        owner="Can",
    )
    path = tmp_path / "rules.jsonl"
    with activated(LiveTracer(path, run_id="rules", meeting_no=3)):
        trace_validation(meeting, team, open_tasks_before(3), [blocked, other])
    events = _events(path)
    assert [event["status"] for event in events] == ["blocked", "blocked"]
    assert all("rule1" in event["rules"] for event in events)
    text = render_trace(events, source=path)
    assert "blocked" in text and "rule1" in text


# ----- progress check (slide 29) ----------------------------------------------


def test_fingerprint_ignores_key_order_and_surrounding_space():
    left = call_fingerprint("search_meetings", {"query": " payment API ", "max_results": None})
    right = call_fingerprint("search_meetings", {"max_results": None, "query": "payment API"})
    assert left == right
    assert progress_block([left], right).kind == "identical"


def test_a_single_repeat_after_a_different_call_is_not_a_cycle():
    search = call_fingerprint("search_meetings", {"query": "api"})
    team = call_fingerprint("get_team_profile", {})
    assert progress_block([search, team], search) is None


def test_identical_tool_call_stops_before_it_runs_again():
    decision, client, _route = _run(
        [
            _tool("search_meetings", query="payment API endpoint"),
            _tool("search_meetings", query="  payment API endpoint  "),
            _propose_api(),
        ]
    )
    assert decision.outcome == AgentOutcome.escalate
    assert decision.automatic is True
    assert decision.proposal is None
    assert decision.reason.startswith("no_progress")
    assert decision.trace.reason == decision.reason
    assert decision.trace.reason.startswith("no_progress")
    assert [step.tool for step in decision.trace.steps] == ["search_meetings", "search_meetings"]
    assert "not executed" in decision.trace.steps[1].observation
    assert "hits" in decision.trace.steps[0].observation
    assert len(client.calls) == 2


def test_identical_call_is_recorded_on_the_live_trace_as_no_progress(tmp_path):
    from app.trace import activated

    path = tmp_path / "loop.jsonl"
    with activated(LiveTracer(path, run_id="loop", meeting_no=3)):
        decision, _client, _route = _run(
            [
                _tool("get_team_profile"),
                _tool("get_team_profile"),
                _propose_api(),
            ]
        )
    assert decision.trace.reason.startswith("no_progress")
    events = _events(path)
    outcome = next(event for event in events if event["event"] == "outcome")
    assert outcome["stop_reason"] == "no_progress"
    assert outcome["automatic"] is True
    repeated = [event for event in events if event["event"] == "step"][-1]
    assert repeated["tool"] == "get_team_profile"
    assert repeated["executed"] is False
    text = render_trace(events, source=path)
    assert "no_progress" in text
    assert "stop_reason: no_progress" in text


def test_a_repeated_cycle_stops_as_no_progress():
    decision, client, _route = _run(
        [
            _tool("search_meetings", query="payment API endpoint"),
            _tool("get_team_profile"),
            _tool("search_meetings", query="payment API endpoint"),
            _tool("get_team_profile"),
            _propose_api(),
        ]
    )
    assert decision.outcome == AgentOutcome.escalate
    assert decision.reason.startswith("no_progress")
    assert "cycle" in decision.reason
    assert [step.tool for step in decision.trace.steps] == [
        "search_meetings",
        "get_team_profile",
        "search_meetings",
        "get_team_profile",
    ]
    assert "not executed" in decision.trace.steps[-1].observation
    assert len(client.calls) == 4


def test_searching_again_after_a_different_tool_is_allowed():
    decision, _client, _route = _run(
        [
            _tool("search_meetings", query="payment API endpoint"),
            _tool("get_team_profile"),
            _tool("search_meetings", query="login page"),
            _propose_api(),
        ]
    )
    assert decision.outcome == AgentOutcome.propose_update
    assert decision.automatic is False
    assert [step.tool for step in decision.trace.steps] == [
        "search_meetings",
        "get_team_profile",
        "search_meetings",
        "propose_update",
    ]


def test_step_budget_is_budget_exhausted_on_the_live_trace_and_unchanged_on_the_case(tmp_path):
    from app.trace import activated

    config = load_agent_config().model_copy(update={"max_steps": 1})
    path = tmp_path / "budget.jsonl"
    with activated(LiveTracer(path, run_id="budget")):
        decision, client, _route = _run(
            [_tool("search_meetings", query="payment API endpoint"), _propose_api()],
            config=config,
        )
    assert "step budget" in decision.reason
    assert not decision.reason.startswith("no_progress")
    assert len(client.calls) == 1
    outcome = next(event for event in _events(path) if event["event"] == "outcome")
    assert outcome["stop_reason"] == "budget_exhausted"
    assert "step budget" in outcome["reason"]


def test_viewer_requires_a_trace_file_or_a_database():
    with pytest.raises(SystemExit):
        trace_main([])
