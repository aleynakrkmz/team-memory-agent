"""B1, the scorer and the harness, on the sample projects (no model; the agent path uses a fake model)."""

import json

from app.schemas import Utterance, ActionType, EvidenceQuote, EvidenceRef, EvidenceSource, ProposedUpdate, TaskRecord, UpdateFields
from eval.b1 import extract
from eval.harness import gold_tasks_before, load_key, run_trial, simulated_answers
from eval.scorer import (Row, change_f1, clarification_scores, desc_similarity, score_meeting, state_accuracy,
                         workload_accuracy)
from tests.demo_support import ROOT, load_demo
from tests.fakes import FakeLLM
from tests.test_extract import _meeting_one_payload
from tests.test_pipeline import _meeting_three_payload, unassigned_create_replies

DEMO = ROOT / "samples" / "demo"


def _p(action, task_id=None, version=None, lines=("L2",), **fields):
    if action == "create":
        fields = {"description": fields.pop("description", "x"), "owner": None, "due_date": None} | fields
    return ProposedUpdate(project_id="demo", meeting_no=3, candidate_index=0, action=ActionType(action), task_id=task_id,
                          task_version=version, task_description=fields.get("description", "t"), fields=UpdateFields(**fields),
                          evidence_refs=[EvidenceRef(source=EvidenceSource.transcript, id=l) for l in lines],
                          evidence_quotes=[EvidenceQuote(utterance_id=lines[0], quote="x")])


# ---------- B1 ----------
def _talk(*lines):
    """A demo meeting with these lines instead of the real ones."""
    meeting, team = load_demo(3)
    utts = [Utterance(id=f"L{i}", speaker=spk, text=t) for i, (spk, t) in enumerate(lines, 1)]
    return meeting.model_copy(update={"utterances": utts}), team


def _found(meeting, team, tasks=()):
    return [(c.action.value, c.description, c.owner, c.due_phrase) for c in extract(meeting, team, list(tasks))]


def test_b1_reads_a_change_spread_over_several_lines():
    meeting, team = _talk(("Zeynep", "Next, we've got a new task - the sales dashboard. Who can take it?"),
                          ("Ali", "I'm full this week."),
                          ("Ayşe", "Sure, I can take it. When do you need it by?"),
                          ("Zeynep", "By Thursday, please."))
    assert _found(meeting, team) == [("create", "sales dashboard", "Ayşe", "By Thursday")]


def test_b1_leaves_an_open_owner_open():
    meeting, team = _talk(("Zeynep", "We need a regression test suite by the 2nd. Any volunteers?"),
                          ("Can", "I'm swamped."), ("Zeynep", "Alright, let's figure out who later."))
    assert _found(meeting, team) == [("create", "regression test suite", None, "by the 2nd")]


def test_b1_tells_done_from_will_be_done():
    tasks = [TaskRecord(task_id="T1", description="Login page", owner="Ayşe"),
             TaskRecord(task_id="T2", description="Database schema", owner="Can")]
    meeting, team = _talk(("Zeynep", "Ayşe, how's the login page?"), ("Ayşe", "Almost done, I'll make sure it's done by Friday."),
                          ("Zeynep", "And the schema, Can?"), ("Can", "Yeah, I wrapped it up yesterday."))
    assert _found(meeting, team, tasks) == [("complete", "Database schema", None, None)]


def test_b1_finds_a_handover_and_skips_the_current_owner():
    tasks = [TaskRecord(task_id="T1", description="Release checklist", owner="Ayşe")]
    meeting, team = _talk(("Zeynep", "Ayşe, could you please pass the release checklist to Can?"), ("Ayşe", "Sure thing."))
    assert _found(meeting, team, tasks) == [("assign", "Release checklist", "Can", None)]


def test_b1_still_reads_the_short_sample_requests():
    meeting, team = load_demo(1)
    found = _found(meeting, team)
    assert ("create", "login page", "Ayşe", "by the 6th") in found
    assert ("create", "database schema", "Can", "by the 4th") in found


# ---------- scorer ----------
def test_description_similarity_and_threshold():
    assert desc_similarity("load tests", "Load tests before the release") == 1.0
    assert desc_similarity("event tracking", "Event tracking setup") == 1.0
    assert desc_similarity("payment API endpoint", "API documentation") < 0.6


def test_description_similarity_folds_plurals():
    # seen on samples/audio_demo: whisper heard "setting screen" for "settings screen"
    assert desc_similarity("Design setting screen", "Settings screen") == 1.0
    assert desc_similarity("release note", "Release notes") == 1.0
    assert desc_similarity("user story", "User stories") == 1.0
    assert desc_similarity("status page", "Status page") == 1.0         # -us is not a plural
    assert desc_similarity("news feed", "New feed design") < 0.6         # "news" is not "new" plus s
    assert desc_similarity("payment APIs", "API documentation") < 0.6    # a fold does not make unrelated titles match


def test_scorer_counts_correct_wrong_missed_and_extra():
    scenario, evidence = load_key(DEMO)
    ids = {t.task_id: t.task_id for t in gold_tasks_before(scenario, 3)}
    proposals = [_p("complete", "T1", 2, ("L2",)),                               # correct
                 _p("assign", "T4", 1, ("L4", "L5"), owner="Ali"),             # wrong owner
                 _p("cancel", "T5", 1, ("L8",))]                               # extra
    rows, _ = score_meeting(3, proposals, scenario, evidence[3], ids)
    result = {r.event_id or r.proposed: r.result for r in rows}
    assert result["E8"] == "correct" and result["E9"] == "wrong" and result["E10"] == "missed" and result["E11"] == "missed"
    assert any(r.result == "extra" for r in rows)
    f = change_f1(rows)
    assert (f["all"]["tp"], f["all"]["fp"], f["all"]["fn"]) == (1, 2, 3)
    assert f["field_problems"] == {"owner wrong": 1}


def test_an_owner_left_open_must_stay_empty_unless_the_coordinator_answered():
    scenario, evidence = load_key(DEMO)
    guessed = _p("create", lines=("L6",), description="Load tests before the release", owner="Ali")
    answered = _p("create", lines=("L6",), description="Load tests before the release", owner="Ayşe")
    for p, want in ((guessed, "wrong"), (answered, "correct")):
        rows, _ = score_meeting(3, [p], scenario, evidence[3], {})
        assert next(r for r in rows if r.event_id == "E10").result == want


def test_state_accuracy():
    scenario, _ = load_key(DEMO)
    gold = gold_tasks_before(scenario, 3)
    expected = scenario["expected_state"]["2"]
    ids = {t.task_id: t.task_id for t in gold}
    assert state_accuracy(gold, expected, ids)["fully_correct"]
    wrong = [t.model_copy(update={"owner": "Can"}) if t.task_id == "T4" else t for t in gold]
    s = state_accuracy(wrong + [TaskRecord(task_id="T9", description="extra")], expected, ids)
    assert s["correct_pairs"] == s["pairs"] - 1 and s["extra_tasks"] == ["T9"] and not s["fully_correct"]


def test_simulated_answers_come_from_the_scenario():
    scenario, _ = load_key(DEMO)
    rows = simulated_answers(scenario)["answers"]
    assert {r["contains"] for r in rows} == {"release", "tests", "load"}
    assert {(r["meeting_no"], r["answer"]) for r in rows} == {(3, "Ayşe")}


# ---------- harness ----------
def test_b1_trial_in_both_modes(tmp_path):
    for mode in ("reset", "carry"):
        out = run_trial(DEMO, "b1", mode, out_root=tmp_path, say=lambda _: None)
        scores = json.loads((out / "scores.json").read_text())
        record = json.loads((out / "run_record.json").read_text())
        assert scores["change_f1"]["all"]["tp"] >= 7
        assert record["execution_mode"] == "live (no model)" and record["data_snapshot_sha"]
        assert (out / "report.md").read_text().startswith("# Evaluation run")
        if mode == "carry":
            assert scores["task_state"]["meetings"] == 3


def _meeting_two_payload():
    return json.dumps({"candidates": [
        {"action": "complete", "description": "Database schema", "owner": None, "due_phrase": None,
         "evidence": [{"utterance_id": "L2", "quote": "The database schema is finished"}], "confidence": 0.9}]})


def test_agent_trial_with_a_fake_model_is_marked_mock(tmp_path):
    client = FakeLLM([_meeting_one_payload(), _meeting_two_payload(), _meeting_three_payload(),
                      json.dumps({"tool": "escalate", "reason": "test"}), *unassigned_create_replies()])
    out = run_trial(DEMO, "agent", "reset", out_root=tmp_path, client=client, say=lambda _: None)
    scores = json.loads((out / "scores.json").read_text())
    assert scores["execution_mode"] == "mock"
    assert [m["stop_reason"] for m in scores["meetings"]] == ["completed"] * 3
    assert scores["meetings"][2]["case_outcomes"].get("escalated") == 1
    assert (out / "previews" / "m3.json").exists()
    # the saved previews can be replayed without a model
    again = run_trial(DEMO, "agent", "reset", out_root=tmp_path, replay=out / "previews", say=lambda _: None)
    assert json.loads((again / "scores.json").read_text())["change_f1"] == scores["change_f1"]


def test_b2_trial_runs_through_the_pipeline_with_a_fake_model(tmp_path):
    empty = json.dumps({"changes": [], "unclear": []})
    done = json.dumps({"changes": [{"action": "complete", "task_id": "T2", "description": "Database schema", "owner": None,
                                    "due_phrase": None, "evidence": [{"line": "L2", "quote": "The database schema is finished"}]}],
                       "unclear": []})
    out = run_trial(DEMO, "b2", "reset", out_root=tmp_path, client=FakeLLM([empty, done, empty]), say=lambda _: None)
    scores = json.loads((out / "scores.json").read_text())
    assert scores["execution_mode"] == "mock" and scores["change_f1"]["all"]["tp"] == 1
    assert scores["meetings"][1]["pipeline"]["b2_calls"] == 1


def test_real_token_counts_reach_the_scores(tmp_path):
    from app.extract.client import OllamaClient

    def chat(**payload):          # answers like Ollama, with its token counts and times
        return {"message": {"content": json.dumps({"changes": [], "unclear": []})},
                "prompt_eval_count": 900, "eval_count": 40, "total_duration": 2_500_000_000, "load_duration": 0}

    client = OllamaClient("qwen3:8b", chat=chat)
    out = run_trial(DEMO, "b2", "carry", out_root=tmp_path, client=client, say=lambda _: None)
    usage = json.loads((out / "scores.json").read_text())["meetings"][0]["pipeline"]
    assert (usage["calls"], usage["prompt_tokens"], usage["output_tokens"], usage["model_seconds"]) == (1, 900, 40, 2.5)


def test_repeats_are_summarised_as_mean_and_range(tmp_path):
    from eval.compare import repeats
    for k in (1, 2):
        run_trial(DEMO, "b1", "carry", out_root=tmp_path / f"rep{k}", say=lambda _: None)
    table = repeats([tmp_path / "rep1", tmp_path / "rep2"])
    assert len(table) == 1 and table[0]["repeats"] == 2
    f1 = table[0]["f1 mean (min-max)"]
    assert f1.split()[0] == f1.split("(")[1].split("-")[0]       # B1 is deterministic: mean = min


def test_pass_table_has_success_cost_latency_and_failures(tmp_path):
    from app.extract.client import OllamaClient
    from eval.compare import pass_table

    def chat(**payload):
        return {"message": {"content": json.dumps({"changes": [], "unclear": []})},
                "prompt_eval_count": 900, "eval_count": 40, "total_duration": 2_500_000_000, "load_duration": 0}

    for k in (1, 2):
        run_trial(DEMO, "b1", "carry", out_root=tmp_path / f"rep{k}", say=lambda _: None)
    run_trial(DEMO, "b2", "carry", out_root=tmp_path / "rep1", client=OllamaClient("qwen3:8b", chat=chat), say=lambda _: None)
    table = {r["configuration"]: r for r in pass_table([tmp_path / "rep1", tmp_path / "rep2"])}

    b1 = table["b1"]
    assert b1["projects x repeats"] == 2 and b1["meetings"] == 6
    k, n = (int(x) for x in b1["success k / n"].split(" / "))
    assert n == 2 * 11 and 0 < k <= n                       # every expected change of both repeats is in n
    assert b1["model calls / meeting"] == 0 and b1["failed meetings"] == "0 / 6"

    b2 = table["b2"]
    assert b2["execution"] == "mock" and b2["success k / n"] == "0 / 11"
    assert b2["model calls / meeting"] == 1 and b2["tokens / meeting"] == 940
    assert isinstance(b2["seconds / meeting"], float)


def test_a_failed_meeting_stays_in_the_denominator(tmp_path):
    from eval.compare import pass_table

    out = run_trial(DEMO, "b2", "carry", out_root=tmp_path, client=FakeLLM(["x", "y"] * 3), say=lambda _: None)
    (row,) = pass_table([out])
    assert row["failed meetings"] == "3 / 3" and row["success k / n"] == "0 / 11"


def test_counts_that_were_not_recorded_are_not_measured_not_zero(tmp_path):
    from eval.compare import pass_table

    out = run_trial(DEMO, "b2", "carry", out_root=tmp_path, client=FakeLLM([json.dumps({"changes": [], "unclear": []})] * 3),
                    say=lambda _: None)
    (row,) = pass_table([out])
    assert row["model calls / meeting"] == "not measured" and row["tokens / meeting"] == "not measured"


def test_workload_accuracy_counts_open_tasks_per_person():
    scenario, _ = load_key(DEMO)
    gold = gold_tasks_before(scenario, 3)            # the key's list after meeting 2
    expected = scenario["expected_state"]["2"]
    w = workload_accuracy(gold, expected)
    assert w["accuracy"] == 1.0 and w["abs_error"] == 0
    moved = [t.model_copy(update={"owner": "Can"}) if t.task_id == "T4" else t for t in gold]
    w = workload_accuracy(moved, expected)            # Ali loses a task, Can gains one
    assert w["by_person"]["Ali"] == {"system": 0, "key": 1} and w["by_person"]["Can"] == {"system": 1, "key": 0}
    assert w["abs_error"] == 2 and w["accuracy"] < 1.0


def test_clarification_scores():
    scenario, _ = load_key(DEMO)                      # E10: load tests, owner left open, coordinator answers Ayşe
    right = [Row(3, "E10", "T6", "create", 0, "create", "create", "correct")]
    asked = {1: [], 2: [], 3: ["Who will run the load tests before the release?", "Is the login page really done?"]}
    c = clarification_scores(asked, scenario, right)
    assert (c["questions"], c["needed"], c["asked_about_needed"]) == (2, 1, 1)
    assert c["asking_precision"] == 0.5 and c["asking_recall"] == 1.0 and c["resolution_rate"] == 1.0
    silent = clarification_scores({1: [], 2: [], 3: []}, scenario, right)
    assert silent["asking_recall"] == 0.0 and silent["asking_precision"] is None and silent["resolution_rate"] is None
