"""Ablations A1 (no agent loop), A2 (no search), A3 (no clarification).

Default runs (no ablation) stay on the full agent. Nothing here reads held-out data.
"""

import csv
import json

import pytest

from app.agent.ablation import ablation_label, disabled_tools, normalize_ablation, split_configuration
from app.agent.loop import resolve_hard_cases
from app.agent.tools import TOOL_JSON_SCHEMA, TOOL_NAMES, tool_json_schema
from app.pipeline import main
from app.schemas import AgentOutcome
from app.trace import read_events, render_trace
from eval.compare import pass_table, rows, totals
from eval.harness import run_trial
from tests.demo_support import ROOT
from tests.fakes import FakeLLM
from tests.test_agent import _api_case, _propose_api, _run, _tool
from tests.test_eval import _meeting_two_payload
from tests.test_extract import _meeting_one_payload
from tests.test_pipeline import _meeting_three_payload, unassigned_create_replies

DEMO = ROOT / "samples" / "demo"


def _tasks_file(tmp_path):
    from tests.demo_support import open_tasks_before

    path = tmp_path / "tasks.json"
    path.write_text(
        json.dumps([task.model_dump(mode="json") for task in open_tasks_before(3)]),
        encoding="utf-8",
    )
    return path


def _meeting_three_argv(tmp_path, *extra):
    return [
        str(DEMO),
        "--meeting",
        "3",
        "--tasks",
        str(_tasks_file(tmp_path)),
        *extra,
    ]


def _preview(capsys):
    captured = capsys.readouterr()
    return json.loads(captured.out), captured


# ---------- names ----------
def test_ablation_names_and_aliases():
    assert normalize_ablation(None) is None
    assert normalize_ablation("a1") == normalize_ablation("no_agent") == "a1"
    assert normalize_ablation("A2") == normalize_ablation("no-search") == "a2"
    assert normalize_ablation("a3") == normalize_ablation("no_clarification") == "a3"
    assert ablation_label("a1") == "no_agent"
    assert ablation_label("a2") == "no_search"
    assert ablation_label("a3") == "no_clarification"
    assert ablation_label(None) is None
    recorded, ablation, system = split_configuration("agent_a2", None)
    assert (recorded, ablation, system) == ("agent_a2", "a2", "agent")
    recorded, ablation, system = split_configuration("agent", "no_clarification")
    assert (recorded, ablation, system) == ("agent_a3", "a3", "agent")
    assert split_configuration("b1", None) == ("b1", None, "b1")
    with pytest.raises(ValueError):
        split_configuration("agent_a1", "a2")
    with pytest.raises(ValueError):
        split_configuration("b1", "a1")
    with pytest.raises(ValueError):
        normalize_ablation("a9")


def test_default_tool_schema_is_the_full_set_and_is_not_copied():
    assert tool_json_schema(None) is TOOL_JSON_SCHEMA
    assert tool_json_schema(frozenset()) is TOOL_JSON_SCHEMA
    assert TOOL_JSON_SCHEMA["properties"]["tool"]["enum"] == list(TOOL_NAMES)
    assert disabled_tools(None) == frozenset()
    assert disabled_tools("a1") == frozenset()


# ---------- default unchanged ----------
def test_default_loop_still_searches_and_uses_the_full_schema():
    decision, client, _route = _run(
        [_tool("search_meetings", query="payment API endpoint"), _propose_api()]
    )
    assert decision.outcome == AgentOutcome.propose_update
    assert decision.proposal is not None and decision.proposal.task_id == "T4"
    assert [step.tool for step in decision.trace.steps] == ["search_meetings", "propose_update"]
    assert client.calls[0]["json_schema"] is TOOL_JSON_SCHEMA
    assert "Disabled tools" not in client.calls[0]["user"]
    assert decision.trace.steps[0].tool == "search_meetings"
    assert "payment API endpoint" in decision.trace.steps[0].observation


def test_default_pipeline_trace_does_not_name_an_ablation(tmp_path, capsys):
    trace = tmp_path / "default.jsonl"
    code = main(
        _meeting_three_argv(tmp_path, "--trace", str(trace)),
        client=FakeLLM(
            [
                _meeting_three_payload(),
                json.dumps({"tool": "escalate", "reason": "default path"}),
                *unassigned_create_replies(),
            ]
        ),
    )
    preview, captured = _preview(capsys)
    assert code == 0
    assert preview["agent_decisions"][0]["outcome"] == "escalate"
    assert "agent case 1/2 step 1" in captured.err
    start = next(event for event in read_events(trace) if event["stage"] == "run" and event["event"] == "start")
    assert start["system"] == "agent"
    assert "ablation" not in start


# ---------- A1 ----------
def test_a1_skips_the_agent_loop_and_keeps_easy_cases(tmp_path, capsys):
    trace = tmp_path / "a1.jsonl"
    client = FakeLLM([_meeting_three_payload()])
    code = main(
        _meeting_three_argv(tmp_path, "--ablation", "no_agent", "--trace", str(trace)),
        client=client,
    )
    preview, captured = _preview(capsys)
    assert code == 0, captured.err
    assert [item["route"] for item in preview["decisions"]] == ["clear", "hard", "clear", "clear"]
    assert preview["agent_decisions"] == []
    assert [(item["action"], item["origin"], item["task_id"]) for item in preview["proposals"]] == [
        ("complete", "clear_path", "T1"),
        ("create", "clear_path", None),
        ("cancel", "clear_path", "T3"),
    ]
    assert len(client.calls) == 1
    assert "agent case" not in captured.err
    events = read_events(trace)
    start = next(event for event in events if event["stage"] == "run" and event["event"] == "start")
    assert start["ablation"] == "a1"
    assert start["ablation_name"] == "no_agent"
    skipped = [event for event in events if event["stage"] == "agent" and event["event"] == "skipped"]
    per_case = [event for event in skipped if event.get("candidate_index") == 1]
    assert len(per_case) == 1
    assert per_case[0]["outcome"] == "unresolved"
    assert per_case[0]["ablation"] == "a1"
    assert any(event["stage"] == "validate" for event in events)
    text = render_trace(events, source=trace)
    assert "ablation a1" in text
    assert "unresolved" in text


def test_a1_resolve_hard_cases_does_not_call_the_model():
    meeting, tasks, team, candidate, match, decision, reader = _api_case()
    client = FakeLLM([])
    result = resolve_hard_cases(
        meeting=meeting,
        candidates=[candidate],
        matches=[match.model_copy(update={"candidate_index": 0})],
        decisions=[decision.model_copy(update={"candidate_index": 0})],
        tasks=tasks,
        team=team,
        client=client,
        reader=reader,
        ablation="a1",
    )
    assert result == []
    assert client.calls == []


def test_a1_hard_case_stays_unresolved_in_the_denominator(tmp_path):
    client = FakeLLM([_meeting_one_payload(), _meeting_two_payload(), _meeting_three_payload()])
    out = run_trial(DEMO, "agent", "reset", ablation="no_agent", out_root=tmp_path, client=client, say=lambda *_: None)
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    scores = json.loads((out / "scores.json").read_text(encoding="utf-8"))
    assert record["configuration"] == "agent_a1"
    assert record["ablation"] == "a1"
    assert record["ablation_name"] == "no_agent"
    assert record["mode"] == "reset"
    assert scores["configuration"] == "agent_a1"
    assert scores["ablation"] == "a1"
    assert "Ablation **a1** (no_agent)" in (out / "report.md").read_text(encoding="utf-8")
    meeting_3 = scores["meetings"][2]
    assert meeting_3["case_outcomes"].get("unresolved") == 1
    assert "escalated" not in meeting_3["case_outcomes"]
    assert meeting_3["agent_steps"] == 0
    with (out / "rows.csv").open(encoding="utf-8") as handle:
        scored = list(csv.DictReader(handle))
    assert sum(1 for row in scored if row["event_id"]) == 11
    assert next(row for row in scored if row["event_id"] == "E9")["result"] == "missed"
    traces = list(out.glob("*.jsonl"))
    assert traces
    skipped = [
        event
        for path in traces
        for event in read_events(path)
        if event.get("stage") == "agent" and event.get("event") == "skipped" and event.get("candidate_index") == 1
    ]
    assert skipped and skipped[0]["outcome"] == "unresolved"
    table = rows([out])
    assert table[0]["configuration"] == "agent_a1"
    assert table[0]["ablation"] == "a1"
    assert table[0]["mode"] == "reset"


def test_a1_is_accepted_in_carry_mode_and_as_a_config_name(tmp_path):
    client = FakeLLM([_meeting_one_payload(), _meeting_two_payload(), _meeting_three_payload()])
    out = run_trial(DEMO, "agent_a1", "carry", out_root=tmp_path, client=client, say=lambda *_: None)
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    assert record["configuration"] == "agent_a1"
    assert record["ablation"] == "a1"
    assert record["mode"] == "carry"
    assert record["execution_mode"] == "mock"


# ---------- A2 ----------
def test_a2_removes_search_and_refuses_it_while_other_tools_work():
    decision, client, _route = _run(
        [
            _tool("search_meetings", query="payment API endpoint"),
            _tool("get_task_history", task_id="T4"),
            _tool("get_team_profile"),
            _tool("ask_clarification", question="Which API thing from last week?"),
            _propose_api(),
        ],
        ablation="a2",
    )
    assert decision.outcome == AgentOutcome.propose_update
    assert decision.automatic is False
    assert decision.proposal is not None and decision.proposal.task_id == "T4"
    steps = decision.trace.steps
    assert [step.tool for step in steps] == [
        "search_meetings",
        "get_task_history",
        "get_team_profile",
        "ask_clarification",
        "propose_update",
    ]
    assert "disabled" in steps[0].observation
    assert "T4" in steps[1].observation
    assert "disabled" not in steps[1].observation
    assert "disabled" not in steps[2].observation
    assert "disabled" not in steps[3].observation
    schema = client.calls[0]["json_schema"]
    assert schema is not TOOL_JSON_SCHEMA
    assert schema["properties"]["tool"]["enum"] == [name for name in TOOL_NAMES if name != "search_meetings"]
    assert "search_meetings" in TOOL_JSON_SCHEMA["properties"]["tool"]["enum"]
    assert "Disabled tools" in client.calls[0]["user"]
    assert "search_meetings" in client.calls[0]["user"]


def test_a2_refuses_a_search_transcripts_alias_without_escalating():
    decision, _client, _route = _run(
        [
            _tool("search_transcripts", query="payment API endpoint"),
            _tool("abstain", reason="search is off"),
        ],
        ablation="no_search",
    )
    assert decision.outcome == AgentOutcome.abstain
    assert decision.automatic is False
    assert decision.trace.steps[0].tool == "search_transcripts"
    assert decision.trace.steps[0].valid is True
    assert "disabled" in decision.trace.steps[0].observation


def test_a2_pipeline_exposes_no_search_tool(tmp_path, capsys):
    client = FakeLLM(
        [
            _meeting_three_payload(),
            _tool("search_meetings", query="payment API endpoint"),
            _tool("abstain", reason="search is off"),
            *unassigned_create_replies(),
        ]
    )
    code = main(_meeting_three_argv(tmp_path, "--ablation", "no_search"), client=client)
    preview, captured = _preview(capsys)
    assert code == 0, captured.err
    assert "search_meetings" not in client.calls[1]["json_schema"]["properties"]["tool"]["enum"]
    assert "ask_clarification" in client.calls[1]["json_schema"]["properties"]["tool"]["enum"]
    assert "propose_update" in client.calls[1]["json_schema"]["properties"]["tool"]["enum"]
    step = preview["agent_decisions"][0]["trace"]["steps"][0]
    assert step["tool"] == "search_meetings"
    assert "disabled" in step["observation"]
    start_note = captured.err
    assert "a2" in start_note or "no_search" in start_note


# ---------- A3 ----------
def test_a3_removes_clarification_and_keeps_search_and_propose():
    decision, client, _route = _run(
        [
            _tool("ask_clarification", question="Which API thing from last week?"),
            _tool("search_meetings", query="payment API endpoint"),
            _propose_api(),
        ],
        ablation="no_clarification",
    )
    assert decision.outcome == AgentOutcome.propose_update
    assert decision.automatic is False
    steps = decision.trace.steps
    assert [step.tool for step in steps] == ["ask_clarification", "search_meetings", "propose_update"]
    assert "disabled" in steps[0].observation
    assert "payment API endpoint" in steps[1].observation
    assert "disabled" not in steps[1].observation
    enum = client.calls[0]["json_schema"]["properties"]["tool"]["enum"]
    assert "ask_clarification" not in enum
    assert "search_meetings" in enum
    assert "get_task_history" in enum
    assert "get_team_profile" in enum
    assert "propose_update" in enum
    assert "abstain" in enum
    assert "escalate" in enum
    assert "ask_clarification" in TOOL_JSON_SCHEMA["properties"]["tool"]["enum"]


def test_a3_harness_records_the_label_and_compare_keeps_it_apart(tmp_path):
    client = FakeLLM(
        [
            _meeting_one_payload(),
            _meeting_two_payload(),
            _meeting_three_payload(),
            _tool("ask_clarification", question="Which API thing from last week?"),
            _tool("abstain", reason="cannot ask"),
        ]
    )
    out = run_trial(DEMO, "agent", "reset", ablation="a3", out_root=tmp_path, client=client, say=lambda *_: None)
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    assert record["configuration"] == "agent_a3"
    assert record["ablation"] == "a3"
    assert record["ablation_name"] == "no_clarification"
    preview = json.loads((out / "previews" / "m3.json").read_text(encoding="utf-8"))
    # Clarification is off, so a create with no owner stays on the clear path.
    assert [item["route"] for item in preview["decisions"]] == ["clear", "hard", "clear", "clear"]
    first = preview["agent_decisions"][0]["trace"]["steps"][0]
    assert first["tool"] == "ask_clarification"
    assert "disabled" in first["observation"]
    b1 = run_trial(DEMO, "b1", "reset", out_root=tmp_path, say=lambda *_: None)
    plain = json.loads((b1 / "run_record.json").read_text(encoding="utf-8"))
    assert plain["configuration"] == "b1"
    assert plain["ablation"] is None
    assert plain["ablation_name"] is None
    table = rows([out, b1])
    assert {(row["configuration"], row["ablation"]) for row in table} == {("agent_a3", "a3"), ("b1", "")}
    assert len(totals(table)) == 2


# ---------- compare and CLI ----------
def _write_run(folder, *, configuration, ablation, tp=1, fp=0, fn=1):
    folder.mkdir(parents=True)
    record = {
        "project": "demo",
        "configuration": configuration,
        "mode": "reset",
        "execution_mode": "mock",
        "model": {"model": "qwen3:8b"},
    }
    if ablation is not None:
        record["ablation"] = ablation
    (folder / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    scores = {
        "change_f1": {
            "all": {"precision": 0.5, "recall": 0.5, "f1": 0.5, "tp": tp, "fp": fp, "fn": fn},
            "unsupported_rate_proxy": 0,
        },
        "meetings": [
            {
                "stop_reason": "completed",
                "extraction_fallback": False,
                "case_outcomes": {"unresolved": 1} if ablation == "a1" else {},
                "seconds": 1.0,
                "pipeline": {},
            }
        ],
    }
    (folder / "scores.json").write_text(json.dumps(scores), encoding="utf-8")


def test_compare_shows_ablation_runs_beside_the_full_agent(tmp_path):
    agent = tmp_path / "agent"
    a1 = tmp_path / "a1"
    named = tmp_path / "named"
    _write_run(agent, configuration="agent", ablation=None)
    _write_run(a1, configuration="agent", ablation="a1", tp=0, fn=2)
    _write_run(named, configuration="agent_a2", ablation="omit")
    # "omit" is a sentinel: write the file without an ablation key, configuration already says agent_a2.
    record = json.loads((named / "run_record.json").read_text(encoding="utf-8"))
    del record["ablation"]
    (named / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    table = rows([agent, a1, named])
    by_config = {row["configuration"]: row for row in table}
    assert set(by_config) == {"agent", "agent_a1", "agent_a2"}
    assert by_config["agent"]["ablation"] == ""
    assert by_config["agent_a1"]["ablation"] == "a1"
    assert by_config["agent_a2"]["ablation"] == "a2"
    grouped = totals(table)
    assert len(grouped) == 3
    assert {row["configuration"] for row in grouped} == {"agent", "agent_a1", "agent_a2"}
    passed = {row["configuration"]: row for row in pass_table([agent, a1, named])}
    assert set(passed) == {"agent", "agent_a1", "agent_a2"}
    assert passed["agent_a1"]["ablation"] == "a1"


def test_ablation_does_not_apply_to_baselines(tmp_path):
    with pytest.raises(SystemExit):
        main([str(DEMO), "--meeting", "1", "--system", "b1", "--ablation", "a1"])
    with pytest.raises(SystemExit):
        run_trial(DEMO, "b2", "reset", ablation="a3", out_root=tmp_path, say=lambda *_: None)
    with pytest.raises(SystemExit):
        run_trial(DEMO, "agent_a1", "reset", ablation="a2", out_root=tmp_path, say=lambda *_: None)


def test_harness_cli_accepts_config_and_ablation_flags(monkeypatch, tmp_path):
    from eval.harness import main as harness_main

    seen = {}

    def fake_run_trial(project, config, mode, **kwargs):
        seen["config"] = config
        seen["mode"] = mode
        seen["ablation"] = kwargs.get("ablation")
        path = tmp_path / "out"
        path.mkdir(exist_ok=True)
        return path

    monkeypatch.setattr("eval.harness.run_trial", fake_run_trial)
    assert harness_main([str(DEMO), "--config", "agent_a2", "--mode", "reset"]) == 0
    assert seen == {"config": "agent_a2", "mode": "reset", "ablation": None}
    assert harness_main([str(DEMO), "--config", "agent", "--mode", "carry", "--ablation", "no_agent"]) == 0
    assert seen["ablation"] == "a1"
    assert seen["mode"] == "carry"
    with pytest.raises(SystemExit):
        harness_main([str(DEMO), "--config", "agent_a1", "--ablation", "a3"])
