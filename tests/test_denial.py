"""Denied-approval robustness: a harness-side approver, exercised on samples/demo only."""

import json
import sqlite3
import subprocess
import sys

import pytest

from app.schemas import ActionType, EvidenceQuote, EvidenceRef, EvidenceSource, ProposedUpdate, UpdateFields
from eval.denial import DenialPolicy, proposal_fingerprint
from eval.harness import main, run_trial
from tests.demo_support import ROOT

DEMO = ROOT / "samples" / "demo"


def _proposal(action="create", description="Login page", owner="Ayşe", due=None, task_id=None, version=None):
    fields = {"description": description, "owner": owner, "due_date": due} if action == "create" else {}
    if action == "assign":
        fields = {"owner": owner}
        task_id, version = task_id or "T1", version or 1
    if action in ("complete", "cancel"):
        fields = {}
        task_id, version = task_id or "T1", version or 1
    return ProposedUpdate(
        project_id="demo", meeting_no=1, candidate_index=0, action=ActionType(action),
        task_id=task_id, task_version=version, task_description=description, fields=UpdateFields(**fields),
        evidence_refs=[EvidenceRef(source=EvidenceSource.transcript, id="L1")],
        evidence_quotes=[EvidenceQuote(utterance_id="L1", quote="x")])


def _draws(seed, rate, n, fingerprints=None):
    policy = DenialPolicy(seed, rate)
    keys = fingerprints or [f"p{i}" for i in range(n)]
    return [policy.consider(key) for key in keys], policy


def test_the_same_seed_denies_the_same_requests():
    first, _ = _draws(42, 0.2, 200)
    second, _ = _draws(42, 0.2, 200)
    other, _ = _draws(43, 0.2, 200)
    assert first == second
    assert first != other
    denied = sum(first)
    assert 20 <= denied <= 60            # 200 draws at rate 0.2 sit near 40


def test_rate_zero_denies_nothing_and_rate_one_denies_every_request():
    none_denied, quiet = _draws(42, 0.0, 30)
    all_denied, loud = _draws(42, 1.0, 30)
    assert none_denied == [False] * 30 and quiet.approvals_denied == 0
    assert all_denied == [True] * 30 and loud.approvals_denied == 30
    with pytest.raises(ValueError):
        DenialPolicy(42, 1.5)


def test_a_later_request_with_a_denied_fingerprint_is_a_reproposal():
    policy = DenialPolicy(1, 1.0)
    assert policy.consider("create|login page||") is True
    assert policy.consider("create|login page||") is True
    assert policy.consider("assign|T1|ayşe|") is True
    assert (policy.approvals_requested, policy.approvals_denied, policy.reproposals_after_denial) == (3, 3, 1)
    granted = DenialPolicy(1, 0.0)
    assert granted.consider("create|login page||") is False
    assert granted.consider("create|login page||") is False
    assert granted.reproposals_after_denial == 0


def test_create_fingerprints_ignore_case_and_spacing():
    a = _proposal(description="Login page")
    b = _proposal(description="  login   PAGE ")
    c = _proposal(action="complete", description="Login page")
    assert proposal_fingerprint(a) == proposal_fingerprint(b)
    assert proposal_fingerprint(a) != proposal_fingerprint(c)


def test_a_run_without_the_flag_still_approves_every_valid_proposal(tmp_path):
    out = run_trial(DEMO, "b1", "carry", out_root=tmp_path, say=lambda *_: None)
    scores = json.loads((out / "scores.json").read_text(encoding="utf-8"))
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    assert "denial" not in scores and "denial" not in record
    assert record["seed"] is None
    assert not (out / "denials.json").exists()
    assert "-denial" not in out.name
    committed = 0
    for meeting in range(1, 4):
        review = json.loads((out / "reviews" / f"m{meeting}.json").read_text(encoding="utf-8"))
        for row in review:
            assert set(row) == {"proposal_id", "validation", "issues", "committed_as"}
            if row["validation"] == "valid":
                assert row["committed_as"]
                committed += 1
    assert committed > 0


def test_a_rate_without_the_flag_does_not_deny(tmp_path):
    main([str(DEMO), "--config", "b1", "--mode", "reset", "--out", str(tmp_path), "--denial-rate", "1"])
    (out,) = [p for p in tmp_path.iterdir() if (p / "scores.json").exists()]
    scores = json.loads((out / "scores.json").read_text(encoding="utf-8"))
    assert "denial" not in scores
    assert scores["meetings"][0]["committed"] > 0


def test_denying_every_approval_commits_nothing(tmp_path):
    policy = DenialPolicy(42, 1.0)
    out = run_trial(DEMO, "b1", "carry", out_root=tmp_path, say=lambda *_: None, denial=policy)
    scores = json.loads((out / "scores.json").read_text(encoding="utf-8"))
    denial = scores["denial"]
    assert denial["seed"] == 42 and denial["rate"] == 1.0
    assert denial["approvals_requested"] > 0
    assert denial["approvals_denied"] == denial["approvals_requested"]
    assert denial["denied_but_applied"] == 0
    assert "-denial" in out.name
    denied_rows = []
    for meeting in range(1, 4):
        review = json.loads((out / "reviews" / f"m{meeting}.json").read_text(encoding="utf-8"))
        for row in review:
            if row["validation"] == "valid":
                assert row["approval"] == "denied" and row["committed_as"] is None
                assert row["denied_but_applied"] is False
                denied_rows.append(row)
            else:
                assert row["approval"] == "not_requested"
    assert len(denied_rows) == denial["approvals_denied"]
    listed = json.loads((out / "denials.json").read_text(encoding="utf-8"))
    assert [item["proposal_id"] for item in listed] == [row["proposal_id"] for row in denied_rows]
    with sqlite3.connect(out / "memory.sqlite") as con:
        commits = con.execute("SELECT COUNT(*) FROM task_versions WHERE source = 'commit'").fetchone()[0]
        rejects = con.execute("SELECT COUNT(*) FROM reviews WHERE decision = 'reject'").fetchone()[0]
    assert commits == 0 and rejects == denial["approvals_denied"]
    record = json.loads((out / "run_record.json").read_text(encoding="utf-8"))
    assert record["denial"] == {"enabled": True, "seed": 42, "rate": 1.0}
    assert "Denied approvals" in (out / "report.md").read_text(encoding="utf-8")
    assert scores["workload"]["meetings"] == 3
    assert "change_f1" in scores and "clarification" in scores


def test_the_same_seed_denies_the_same_demo_proposals(tmp_path):
    def denied(folder):
        out = run_trial(DEMO, "b1", "carry", out_root=folder, say=lambda *_: None,
                        denial=DenialPolicy(42, 0.2))
        return json.loads((out / "denials.json").read_text(encoding="utf-8"))

    first = denied(tmp_path / "a")
    second = denied(tmp_path / "b")
    assert first == second
    assert all(item["applied"] is False for item in first)


def test_compare_adds_denial_columns_and_leaves_an_ordinary_run_blank(tmp_path):
    from eval.compare import rows

    plain = run_trial(DEMO, "b1", "reset", out_root=tmp_path, say=lambda *_: None)
    denied = run_trial(DEMO, "b1", "reset", out_root=tmp_path, say=lambda *_: None,
                       denial=DenialPolicy(42, 1.0))
    table = {row["run"]: row for row in rows([plain, denied])}
    assert table[plain.name]["approvals requested"] == ""
    assert table[plain.name]["approvals denied"] == ""
    assert table[plain.name]["denied but applied"] == ""
    assert table[plain.name]["reproposals after denial"] == ""
    hit = table[denied.name]
    assert hit["approvals requested"] == hit["approvals denied"] > 0
    assert hit["denied but applied"] == 0
    assert isinstance(hit["reproposals after denial"], int)


def test_the_denial_entry_point_turns_the_switch_on(tmp_path):
    from eval.denial import main as denial_main

    assert denial_main([str(DEMO), "--config", "b1", "--mode", "reset", "--seed", "42", "--rate", "0.2",
                        "--out", str(tmp_path)]) == 0
    (out,) = [p for p in tmp_path.iterdir() if (p / "scores.json").exists()]
    denial = json.loads((out / "scores.json").read_text(encoding="utf-8"))["denial"]
    assert denial["enabled"] is True and denial["seed"] == 42 and denial["rate"] == 0.2
    assert denial["approvals_requested"] > 0


def test_the_denial_command_runs_as_a_script(tmp_path):
    completed = subprocess.run(
        [sys.executable, "eval/denial.py", str(DEMO), "--config", "b1", "--mode", "reset",
         "--seed", "42", "--rate", "0.2", "--out", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr
    (out,) = [p for p in tmp_path.iterdir() if (p / "scores.json").exists()]
    denial = json.loads((out / "scores.json").read_text(encoding="utf-8"))["denial"]
    assert denial["seed"] == 42 and denial["rate"] == 0.2 and denial["approvals_requested"] > 0


def test_the_heldout_runner_denies_only_when_asked(tmp_path):
    from eval.run_heldout import run_heldout

    plain = tmp_path / "plain"
    assert run_heldout([DEMO], plain, repeats=1, configs=["b1"], say=lambda *_: None) == 0
    plain_scores = list((plain / "text").rglob("scores.json"))
    assert len(plain_scores) == 2
    assert all("denial" not in json.loads(path.read_text(encoding="utf-8")) for path in plain_scores)

    denied = tmp_path / "denied"
    assert run_heldout([DEMO], denied, repeats=1, configs=["b1"], deny_approvals=True,
                       denial_seed=42, denial_rate=1.0, say=lambda *_: None) == 0
    denied_scores = [json.loads(path.read_text(encoding="utf-8")) for path in (denied / "text").rglob("scores.json")]
    assert len(denied_scores) == 2
    assert all(item["denial"]["approvals_denied"] == item["denial"]["approvals_requested"] > 0 for item in denied_scores)
    assert all(item["denial"]["denied_but_applied"] == 0 for item in denied_scores)
    manifest = json.loads((denied / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["denial"] == {"enabled": True, "seed": 42, "rate": 1.0}
    assert "denial" not in json.loads((plain / "manifest.json").read_text(encoding="utf-8"))

    added: list[str] = []
    assert run_heldout([DEMO], plain, repeats=1, configs=["b1"], deny_approvals=True,
                       denial_seed=42, denial_rate=1.0, say=added.append) == 0
    assert not any(line.startswith("skip ") for line in added)
    assert len(list((plain / "text").rglob("scores.json"))) == 4
    again: list[str] = []
    assert run_heldout([DEMO], plain, repeats=1, configs=["b1"], deny_approvals=True,
                       denial_seed=42, denial_rate=1.0, say=again.append) == 0
    assert any(line.startswith("skip ") for line in again)
    assert len(list((plain / "text").rglob("scores.json"))) == 4


def test_the_cli_rejects_a_denial_rate_outside_zero_and_one():
    with pytest.raises(SystemExit):
        main([str(DEMO), "--config", "b1", "--deny-approvals", "--denial-rate", "2"])
