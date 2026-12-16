"""Held-out runner and the compare columns it feeds. Sample projects and fixtures only."""

import csv
import json
from pathlib import Path

import pytest

from eval.compare import markdown, pass_table, repeats, rows, totals
from eval.run_heldout import (
    assess_meeting,
    audio_plan,
    audio_quality,
    main,
    run_heldout,
    select_plan,
    text_plan,
    tracks_for,
    word_error_rate,
)
from tests.demo_support import ROOT

DEMO = ROOT / "samples" / "demo"
AUDIO = ROOT / "samples" / "audio_demo"


def _write_run(folder: Path, *, project: str, configuration: str, mode: str, f1: float,
               tp: int, fp: int, fn: int, workload=None, clarification=None, seconds=1.0,
               execution="mock", model="qwen3:8b", by_type=None, field_problems=None, row_results=None):
    folder.mkdir(parents=True)
    (folder / "run_record.json").write_text(json.dumps({
        "project": project, "configuration": configuration, "mode": mode,
        "execution_mode": execution, "model": {"model": model},
    }), encoding="utf-8")
    scores = {
        "change_f1": {"all": {"precision": f1, "recall": f1, "f1": f1, "tp": tp, "fp": fp, "fn": fn},
                      "unsupported_rate_proxy": 0},
        "meetings": [{"meeting": 1, "stop_reason": "completed", "extraction_fallback": False,
                      "case_outcomes": {}, "seconds": seconds, "pipeline": {}}],
    }
    if by_type is not None:
        scores["change_f1"]["by_type"] = by_type
    if field_problems is not None:
        scores["change_f1"]["field_problems"] = field_problems
    if workload is not None:
        scores["workload"] = workload
    if clarification is not None:
        scores["clarification"] = clarification
    if mode == "carry":
        scores["task_state"] = {"mean_accuracy": 1.0}
    (folder / "scores.json").write_text(json.dumps(scores), encoding="utf-8")
    if row_results is not None:
        with (folder / "rows.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["result"])
            writer.writeheader()
            for result in row_results:
                writer.writerow({"result": result})


def _counts(tp, fp, fn, f1):
    return {"tp": tp, "fp": fp, "fn": fn, "precision": None, "recall": None, "f1": f1}


def _all_types(**overrides):
    block = {name: _counts(0, 0, 0, None) for name in ("create", "assign", "set_due_date", "complete", "cancel")}
    block.update(overrides)
    return block


def test_text_plan_is_the_contract_matrix_and_ablations_stay_reset():
    plan = {(s.configuration, s.mode, s.repeats) for s in text_plan()}
    assert plan == {
        ("agent", "reset", 3), ("agent", "carry", 3),
        ("b1", "reset", 1), ("b1", "carry", 1),
        ("b2", "reset", 3), ("b2", "carry", 3),
        ("agent_a1", "reset", 3), ("agent_a2", "reset", 3), ("agent_a3", "reset", 3),
    }
    audio = {(s.configuration, s.mode) for s in audio_plan()}
    assert audio == {("agent", "carry"), ("b1", "carry"), ("b2", "carry")}
    assert {s.configuration for s in audio_plan(full=True)} == {s.configuration for s in text_plan()}
    assert [s.configuration for s in select_plan(text_plan(1), ["a1", "b1"])] == ["b1", "b1", "agent_a1"]
    with pytest.raises(ValueError):
        select_plan(text_plan(), ["nope"])


def test_per_project_mean_sits_beside_pooled_f1_with_workload_and_clarification(tmp_path):
    one = {"mean_accuracy": 1.0, "abs_error": 0}
    two = {"mean_accuracy": 0.5, "abs_error": 2}
    asked = {"questions": 2, "asking_precision": 0.5, "asking_recall": 1.0, "resolution_rate": 1.0}
    silent = {"questions": 0, "asking_precision": None, "asking_recall": 0.0, "resolution_rate": None}
    _write_run(tmp_path / "one", project="one", configuration="agent", mode="carry", f1=1.0, tp=1, fp=0, fn=0,
               workload=one, clarification=asked)
    _write_run(tmp_path / "two", project="two", configuration="agent", mode="carry", f1=0.0, tp=0, fp=1, fn=1,
               workload=two, clarification=silent, seconds=301)
    table = rows([tmp_path / "one", tmp_path / "two"])
    assert {r["questions asked"] for r in table} == {2, 0}
    assert {r["asking recall"] for r in table} == {1.0, 0.0}
    assert {r["workload accuracy"] for r in table} == {1.0, 0.5}
    assert {r["meetings over 5 min"] for r in table} == {0, 1}
    (total,) = totals(table)
    assert total["f1"] == 0.5
    assert total["tp/fp/fn"] == "1/1/1"
    assert total["f1 per project mean (min-max)"] == "0.500 (0.000-1.000)"
    assert total["workload accuracy mean (min-max)"] == "0.750 (0.500-1.000)"
    assert total["workload abs error"] == 2
    assert total["questions asked"] == 2
    assert total["asking recall mean (min-max)"] == "0.500 (0.000-1.000)"
    assert total["asking precision mean (min-max)"] == "0.500 (0.500-0.500)"
    # Existing columns stay in front of the new ones.
    keys = list(total)
    assert keys.index("f1") < keys.index("f1 per project mean (min-max)")
    assert keys.index("tp/fp/fn") < keys.index("questions asked")


def test_a_run_without_the_new_scores_is_not_measured_and_reset_has_no_workload(tmp_path):
    _write_run(tmp_path / "old", project="old", configuration="agent", mode="carry", f1=0.5, tp=1, fp=0, fn=1)
    _write_run(tmp_path / "reset", project="old", configuration="b1", mode="reset", f1=1.0, tp=1, fp=0, fn=0,
               clarification={"questions": 0, "asking_precision": None, "asking_recall": None, "resolution_rate": None})
    old = totals(rows([tmp_path / "old"]))[0]
    assert old["questions asked"] == "not measured"
    assert old["asking recall mean (min-max)"] == "not measured"
    assert old["workload accuracy mean (min-max)"] == "not measured"
    reset = totals(rows([tmp_path / "reset"]))[0]
    assert reset["workload accuracy mean (min-max)"] == ""
    assert reset["questions asked"] == 0
    assert reset["asking recall mean (min-max)"] == ""


def test_repeats_and_pass_table_keep_their_pooled_columns_and_add_the_new_ones(tmp_path):
    for rep, f1, tp, fn in ((1, 1.0, 2, 0), (2, 0.0, 0, 2)):
        folder = tmp_path / f"rep{rep}" / "run"
        _write_run(folder, project="one", configuration="agent", mode="carry", f1=f1, tp=tp, fp=0, fn=fn,
                   workload={"mean_accuracy": f1, "abs_error": 0},
                   clarification={"questions": 1, "asking_precision": 1.0, "asking_recall": f1, "resolution_rate": f1})
    summary = repeats([tmp_path / "rep1", tmp_path / "rep2"])[0]
    assert summary["repeats"] == 2
    assert summary["f1 mean (min-max)"].startswith("0.500")
    assert summary["f1 per project mean (min-max)"] == "0.500 (0.500-0.500)"
    assert summary["questions asked"] == 2
    assert summary["asking recall mean (min-max)"] == "0.500 (0.500-0.500)"
    passed = pass_table([tmp_path / "rep1", tmp_path / "rep2"])[0]
    assert passed["success k / n"] == "2 / 4"
    assert passed["questions asked"] == 2
    assert passed["meetings over 5 min"] == 0
    assert "f1 per project mean (min-max)" in passed


def test_budget_flags_a_meeting_over_five_minutes_and_does_not_invent_token_counts():
    over, missing = assess_meeting(
        {"meeting": 1, "seconds": 301, "pipeline": {"calls": 26, "prompt_tokens": 10, "output_tokens": 5}}, "agent"), \
        assess_meeting({"meeting": 2, "seconds": 300, "pipeline": {}}, "agent")
    assert over["over_time_limit"] is True and over["over_call_limit"] is True and over["tokens"] == 15
    assert missing["over_time_limit"] is False
    assert missing["calls"] == "not measured" and missing["tokens"] == "not measured"
    assert missing["over_call_limit"] == "not measured"
    b2 = assess_meeting({"meeting": 1, "seconds": 1, "pipeline": {"b2_calls": 3, "prompt_tokens": 20000, "output_tokens": 10001}}, "b2")
    assert b2["over_call_limit"] is True and b2["over_token_limit"] is True and b2["call_limit"] == 2
    b1 = assess_meeting({"meeting": 1, "seconds": 0.2, "pipeline": {}}, "b1")
    assert b1["calls"] == 0 and b1["tokens"] == 0 and b1["over_call_limit"] is False


def test_word_error_rate_ignores_case_and_punctuation():
    assert word_error_rate("Hello, world", "hello world") == 0.0
    assert word_error_rate("a b c", "a c") == round(1 / 3, 3)
    assert word_error_rate("", "hello") is None


def test_tracks_are_the_per_speaker_folder_not_the_mixed_wav(tmp_path):
    project = tmp_path / "proj"
    (project / "audio").mkdir(parents=True)
    (project / "audio" / "meeting_01.wav").write_bytes(b"")
    assert tracks_for(project, {}, auto=True) is None
    meeting = project / "audio" / "tracks" / "meeting_01"
    meeting.mkdir(parents=True)
    assert tracks_for(project, {}, auto=True) == project / "audio" / "tracks"
    assert tracks_for(project, {}, auto=False) is None
    explicit = {project.name: meeting}
    assert tracks_for(project, explicit, auto=False) == meeting


def test_runner_on_demo_b1_writes_compare_budget_and_resumes(tmp_path):
    out = tmp_path / "out"
    messages: list[str] = []
    assert run_heldout([DEMO], out, repeats=1, configs=["b1"], say=messages.append) == 0
    scores = list((out / "text").rglob("scores.json"))
    assert len(scores) == 2  # reset and carry, one repeat
    carry = next(p for p in scores if "carry" in p.parent.name)
    recorded = json.loads((carry.parent / "scores.json").read_text(encoding="utf-8"))
    assert "workload" in recorded and "clarification" in recorded
    table = rows([p.parent for p in scores])
    carry_row = next(r for r in table if r["mode"] == "carry")
    assert isinstance(carry_row["workload accuracy"], float)
    assert isinstance(carry_row["asking recall"], float)
    assert isinstance(carry_row["questions asked"], int)
    compare = (out / "compare" / "text.md").read_text(encoding="utf-8")
    assert "asking recall" in compare and "f1 per project mean (min-max)" in compare
    assert "f1 create" in compare and "wrong rows" in compare and "field problems" in compare
    assert isinstance(carry_row["wrong rows"], int)
    assert carry_row["f1 create"] != "not measured"
    budget = json.loads((out / "budget.json").read_text(encoding="utf-8"))
    assert budget["meetings"] and all(m["configuration"] == "b1" for m in budget["meetings"])
    assert all(m["calls"] == 0 and m["tokens"] == 0 for m in budget["meetings"])
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["code"]["git_commit"] not in ("", "not recorded")
    assert manifest["model"]["model"]
    again: list[str] = []
    assert run_heldout([DEMO], out, repeats=1, configs=["b1"], say=again.append) == 0
    assert len(list((out / "text").rglob("scores.json"))) == 2
    assert any(line.startswith("skip ") for line in again)


def test_a_missing_project_is_recorded_and_the_other_project_still_runs(tmp_path):
    out = tmp_path / "out"
    code = run_heldout([DEMO, tmp_path / "not_a_project"], out, repeats=1, configs=["b1"], say=lambda *_: None)
    assert code == 1
    failures = json.loads((out / "failures.json").read_text(encoding="utf-8"))
    assert failures[0]["project"] == "not_a_project"
    assert "does not exist" in failures[0]["error"]
    assert list((out / "text").rglob("scores.json"))
    compare = (out / "compare" / "text.md").read_text(encoding="utf-8")
    assert "demo" in compare


def test_audio_condition_transcribes_tracks_then_scores_b1(tmp_path):
    tracks = tmp_path / "tracks"
    for name in ("meeting_01", "meeting_02"):
        timing = json.loads((AUDIO / "audio" / f"{name}.timings.json").read_text(encoding="utf-8"))
        folder = tracks / name
        folder.mkdir(parents=True)
        (folder / "timings.json").write_text(json.dumps(timing), encoding="utf-8")
        for speaker in timing["voices"]:
            (folder / f"{speaker}.wav").write_bytes(b"")

    def transcribe(path: Path):
        timing = json.loads((path.parent / "timings.json").read_text(encoding="utf-8"))
        return [(row["start"], row["end"], row["text"]) for row in timing["lines"] if row["speaker"] == path.stem]

    out = tmp_path / "out"
    code = run_heldout(
        [AUDIO], out, repeats=1, configs=["b1"], audio=True, tracks={"audio_demo": tracks},
        transcribe=transcribe, say=lambda *_: None,
    )
    assert code == 0
    quality = json.loads((out / "audio_quality" / "audio_demo.json").read_text(encoding="utf-8"))
    assert quality["word_error_rate_mean"] == 0.0
    assert quality["events_without_evidence"] == []
    assert (out / "audio_projects" / "audio_demo" / "audio_condition.json").is_file()
    audio_scores = list((out / "audio").rglob("scores.json"))
    assert len(audio_scores) == 1  # B1 carry only
    record = json.loads((audio_scores[0].parent / "run_record.json").read_text(encoding="utf-8"))
    assert record["mode"] == "carry" and record["configuration"] == "b1"
    text_scores = list((out / "text").rglob("scores.json"))
    assert len(text_scores) == 2
    # The mixed wav was not the tracks folder.
    assert "meeting_01.wav" not in (out / "audio_projects" / "audio_demo" / "audio_condition.json").read_text()


def test_compare_summary_adds_per_type_f1_and_near_miss_counts(tmp_path):
    """Per-type F1 is pooled from the scorer's by_type counts. Near misses are wrong rows and field problems.
    A scores.json that never stored them is 'not measured', never zero. A stored zero stays zero."""
    one = _all_types(create=_counts(1, 0, 0, 1.0), assign=_counts(0, 1, 1, 0.0))
    two = _all_types(create=_counts(1, 1, 0, 0.667), assign=_counts(1, 0, 0, 1.0))
    _write_run(tmp_path / "one", project="one", configuration="agent", mode="reset", f1=0.5, tp=1, fp=1, fn=1,
               by_type=one, field_problems={"owner wrong": 1}, row_results=["wrong", "correct"])
    _write_run(tmp_path / "two", project="two", configuration="agent", mode="reset", f1=0.8, tp=2, fp=1, fn=0,
               by_type=two, field_problems={"due_date missing": 1}, row_results=["correct", "missed"])
    _write_run(tmp_path / "old", project="old", configuration="b1", mode="reset", f1=1.0, tp=1, fp=0, fn=0)
    empty = _all_types()
    _write_run(tmp_path / "empty", project="empty", configuration="b2", mode="reset", f1=0.0, tp=0, fp=0, fn=0,
               by_type=empty, field_problems={}, row_results=["correct", "missed"])

    table = rows([tmp_path / "one", tmp_path / "two", tmp_path / "old", tmp_path / "empty"])
    by_project = {row["project"]: row for row in table}
    assert by_project["one"]["f1 create"] == 1.0
    assert by_project["one"]["f1 assign"] == 0.0
    assert by_project["one"]["f1 cancel"] == ""
    assert by_project["one"]["wrong rows"] == 1
    assert by_project["one"]["field problems"] == "owner wrong 1"
    assert by_project["two"]["wrong rows"] == 0
    assert by_project["old"]["f1 create"] == "not measured"
    assert by_project["old"]["wrong rows"] == "not measured"
    assert by_project["old"]["field problems"] == "not measured"
    assert by_project["empty"]["wrong rows"] == 0
    assert by_project["empty"]["field problems"] == "0"
    assert by_project["empty"]["f1 create"] == ""

    pooled = {row["configuration"]: row for row in totals(table)}
    assert pooled["agent"]["f1 create"] == 0.8
    assert pooled["agent"]["f1 assign"] == 0.5
    assert pooled["agent"]["f1 cancel"] == ""
    assert pooled["agent"]["wrong rows"] == 1
    assert pooled["agent"]["field problems"] == "due_date missing 1, owner wrong 1"
    assert pooled["b1"]["f1 create"] == "not measured"
    assert pooled["b1"]["wrong rows"] == "not measured"
    assert pooled["b1"]["field problems"] == "not measured"
    assert pooled["b2"]["wrong rows"] == 0
    assert pooled["b2"]["field problems"] == "0"
    # Existing columns stay, and the new ones are only appended.
    agent_keys = list(pooled["agent"])
    assert agent_keys.index("f1") < agent_keys.index("f1 per project mean (min-max)")
    assert agent_keys.index("resolution rate mean (min-max)") < agent_keys.index("f1 create")
    text = markdown(table)
    assert "f1 create" in text and "not measured" in text
    assert "_tp" not in text and "_field" not in text

    for rep, create, wrong in ((1, _counts(1, 0, 0, 1.0), ["wrong"]), (2, _counts(0, 1, 1, 0.0), ["correct"])):
        block = _all_types(create=create)
        _write_run(tmp_path / f"rep{rep}" / "run", project="one", configuration="agent", mode="reset",
                   f1=create["f1"], tp=create["tp"], fp=create["fp"], fn=create["fn"],
                   by_type=block, field_problems={}, row_results=wrong)
    summary = repeats([tmp_path / "rep1", tmp_path / "rep2"])[0]
    assert summary["f1 create mean (min-max)"] == "0.500 (0.000-1.000)"
    assert summary["wrong rows"] == 1
    assert summary["field problems"] == "0"
    passed = pass_table([tmp_path / "rep1", tmp_path / "rep2"])[0]
    assert passed["f1 create"] == 0.5
    assert passed["wrong rows"] == 1
    assert passed["field problems"] == "0"


def test_wall_clock_cap_stops_new_runs_records_not_measured_and_resumes(tmp_path, monkeypatch):
    """The cap is checked before a slot starts. A finished slot is kept. A slot not started is
    'not measured', never a zero score. The same output folder resumes."""
    session = {"t": 0.0}

    def clock():
        return session["t"]

    def fake_trial(project, configuration, mode, out_root, client=None, say=print, denial=None):
        session["t"] += 100.0
        folder = out_root / f"{configuration}-{mode}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "run_record.json").write_text(json.dumps({
            "project": project.name, "configuration": configuration, "mode": mode,
            "project_path": str(project), "execution_mode": "mock", "model": {"model": "none"},
        }), encoding="utf-8")
        (folder / "scores.json").write_text(json.dumps({
            "change_f1": {"all": {"precision": 1, "recall": 1, "f1": 1, "tp": 1, "fp": 0, "fn": 0},
                          "unsupported_rate_proxy": 0},
            "meetings": [{"meeting": 1, "stop_reason": "completed", "extraction_fallback": False,
                          "case_outcomes": {}, "seconds": 1.0, "pipeline": {}}],
        }), encoding="utf-8")
        return folder

    monkeypatch.setattr("eval.run_heldout.run_trial", fake_trial)
    out = tmp_path / "out"
    messages: list[str] = []
    # 50 seconds. The first slot starts at 0; the trial then moves the clock by 100 seconds.
    assert run_heldout([DEMO], out, repeats=1, configs=["b1"], max_hours=50 / 3600, clock=clock,
                       say=messages.append) == 0
    scores = list((out / "text").rglob("scores.json"))
    assert len(scores) == 1
    missing = json.loads((out / "not_measured.json").read_text(encoding="utf-8"))
    assert len(missing) == 1
    assert missing[0]["status"] == "not measured"
    assert missing[0]["configuration"] == "b1"
    assert missing[0]["f1"] == "not measured"
    assert "0" not in str(missing[0]["f1"])
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["max_hours"] == 50 / 3600
    assert manifest["cap_reached"] is True
    assert manifest["elapsed_seconds"] >= 100
    assert manifest["invocations"][0]["repeats"] == 1
    assert manifest["invocations"][0]["configs"] == ["b1"]
    budget = json.loads((out / "budget.json").read_text(encoding="utf-8"))
    assert budget["max_hours"] == 50 / 3600
    assert budget["elapsed_seconds"] >= 100
    assert budget["cap_reached"] is True
    compare = (out / "compare" / "text.md").read_text(encoding="utf-8")
    assert "not measured" in compare
    assert any("not measured" in line for line in messages)

    # Still over the same cap: the finished slot is skipped, the other stays not measured.
    session["t"] = 0.0
    held: list[str] = []
    assert run_heldout([DEMO], out, repeats=1, configs=["b1"], max_hours=50 / 3600, clock=clock,
                       say=held.append) == 0
    assert len(list((out / "text").rglob("scores.json"))) == 1
    assert any(line.startswith("skip ") for line in held)
    assert len(json.loads((out / "not_measured.json").read_text(encoding="utf-8"))) == 1

    # A later invocation under the default 30 hours finishes the remaining slot.
    session["t"] = 0.0
    resumed: list[str] = []
    assert run_heldout([DEMO], out, repeats=1, configs=["b1"], clock=clock, say=resumed.append) == 0
    assert len(list((out / "text").rglob("scores.json"))) == 2
    assert json.loads((out / "not_measured.json").read_text(encoding="utf-8")) == []
    assert any(line.startswith("skip ") for line in resumed)
    finished = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert finished["cap_reached"] is False
    assert finished["max_hours"] == 30
    assert len(finished["invocations"]) == 3
    assert finished["elapsed_seconds"] >= 200


def test_max_hours_zero_disables_the_cap(tmp_path, monkeypatch):
    session = {"t": 0.0}

    def clock():
        return session["t"]

    def fake_trial(project, configuration, mode, out_root, client=None, say=print, denial=None):
        session["t"] += 100_000.0
        folder = out_root / f"{configuration}-{mode}"
        folder.mkdir(parents=True)
        (folder / "run_record.json").write_text(json.dumps({
            "project": project.name, "configuration": configuration, "mode": mode,
            "project_path": str(project), "execution_mode": "mock", "model": {"model": "none"},
        }), encoding="utf-8")
        (folder / "scores.json").write_text(json.dumps({
            "change_f1": {"all": {"precision": 1, "recall": 1, "f1": 1, "tp": 1, "fp": 0, "fn": 0},
                          "unsupported_rate_proxy": 0},
            "meetings": [{"meeting": 1, "stop_reason": "completed", "extraction_fallback": False,
                          "case_outcomes": {}, "seconds": 1.0, "pipeline": {}}],
        }), encoding="utf-8")
        return folder

    monkeypatch.setattr("eval.run_heldout.run_trial", fake_trial)
    out = tmp_path / "out"
    assert run_heldout([DEMO], out, repeats=1, configs=["b1"], max_hours=0, clock=clock, say=lambda *_: None) == 0
    assert len(list((out / "text").rglob("scores.json"))) == 2
    assert json.loads((out / "not_measured.json").read_text(encoding="utf-8")) == []
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["max_hours"] == 0
    assert manifest["cap_reached"] is False


def test_cli_max_hours_defaults_to_thirty_and_rejects_a_negative(monkeypatch, tmp_path):
    seen = {}

    def fake(projects, out, **kwargs):
        seen.update(kwargs)
        return 0

    monkeypatch.setattr("eval.run_heldout.run_heldout", fake)
    assert main([str(DEMO), "--out", str(tmp_path / "a"), "--repeats", "1", "--configs", "b1"]) == 0
    assert seen["max_hours"] == 30
    assert main([str(DEMO), "--out", str(tmp_path / "b"), "--max-hours", "0", "--repeats", "1", "--configs", "b1"]) == 0
    assert seen["max_hours"] == 0
    with pytest.raises(SystemExit):
        main([str(DEMO), "--out", str(tmp_path / "c"), "--max-hours", "-1", "--repeats", "1", "--configs", "b1"])


def test_cli_dry_plan_does_not_score_and_requires_a_name_for_several_tracks(tmp_path, capsys):
    assert main([str(DEMO), "--out", str(tmp_path / "out"), "--dry-plan", "--repeats", "1", "--configs", "b1"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview[0]["text"] == [
        {"configuration": "b1", "mode": "reset", "repeats": 1},
        {"configuration": "b1", "mode": "carry", "repeats": 1},
    ]
    assert preview[0]["audio"] == []
    assert not (tmp_path / "out").exists()
    with pytest.raises(SystemExit):
        main([str(DEMO), str(AUDIO), "--out", str(tmp_path), "--tracks", str(tmp_path / "tracks")])
