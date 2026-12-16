"""BM25 stays the default. Nomic runs only when asked, and a missing model does not fall back."""

import json
from datetime import date

import pytest
from rank_bm25 import BM25Okapi

from app.match.match import BM25_B, BM25_K1, match_candidates, tokenize
from app.match.nomic import NOMIC_MODEL, NomicMatcherError, cosine, embed_texts
from app.match.select import selected_matcher, use_matcher
from app.schemas import ActionType, CandidateChange, EvidenceQuote, TaskRecord, TaskStatus
from tests.demo_support import load_demo, open_tasks_before


def _change(description, *, due_phrase=None, action=ActionType.complete):
    return CandidateChange(
        action=action,
        description=description,
        due_phrase=due_phrase,
        evidence=[EvidenceQuote(utterance_id="L2", quote=description)],
        confidence=0.9,
    )


def _bm25_ranked(description: str, tasks: list[TaskRecord]) -> list[tuple[str, float]]:
    """The BM25 formula the default path uses, written out here so a swap would fail."""
    open_tasks = [task for task in tasks if task.status == TaskStatus.open]
    tokenized = [tokenize(task.description) for task in open_tasks]
    query = tokenize(description)
    usable = bool(tokenized) and any(tokenized) and bool(query)
    if not usable:
        scores = [0.0] * len(open_tasks)
    else:
        index = BM25Okapi(tokenized, k1=BM25_K1, b=BM25_B)
        scores = [float(score) for score in index.get_scores(query)]
    order = sorted(range(len(open_tasks)), key=lambda i: (-scores[i], open_tasks[i].task_id))
    return [(open_tasks[i].task_id, scores[i]) for i in order]


def test_default_matcher_is_bm25_and_the_scores_match_rank_bm25(monkeypatch):
    monkeypatch.delenv("TMA_MATCHER", raising=False)

    def explode(_texts):
        raise AssertionError("the default path called the embedding model")

    monkeypatch.setattr("app.match.nomic.embed_texts", explode)
    assert selected_matcher() == "bm25"
    tasks = open_tasks_before(3)
    meeting, _team = load_demo(3)
    candidates = [
        _change("Login page"),
        _change("that API thing from last week", action=ActionType.assign),
    ]
    matches = match_candidates(candidates, tasks, meeting.meeting_date)
    for candidate, match in zip(candidates, matches, strict=True):
        ranked = [(row.task_id, row.score) for row in match.ranked]
        assert ranked == _bm25_ranked(candidate.description, tasks)
    scores = {row.task_id: row.score for row in matches[1].ranked}
    assert scores["T4"] == scores["T5"]
    assert "T2" not in scores
    again = match_candidates(candidates, tasks, meeting.meeting_date)
    assert [item.model_dump() for item in again] == [item.model_dump() for item in matches]


def test_explicit_bm25_beats_the_env_var(monkeypatch):
    monkeypatch.setenv("TMA_MATCHER", "nomic")

    def explode(_texts):
        raise AssertionError("BM25 was overridden by TMA_MATCHER")

    monkeypatch.setattr("app.match.nomic.embed_texts", explode)
    tasks = open_tasks_before(3)
    with use_matcher("bm25"):
        assert selected_matcher() == "bm25"
        matches = match_candidates([_change("Login page")], tasks, date(2026, 11, 12))
    assert [(row.task_id, row.score) for row in matches[0].ranked] == _bm25_ranked("Login page", tasks)


def test_opt_in_nomic_uses_the_embedding_and_not_bm25(monkeypatch):
    monkeypatch.setenv("TMA_MATCHER", "nomic")
    seen: list[list[str]] = []

    def fake(texts):
        seen.append(list(texts))
        # Query sits on the "near" task. BM25 would rank "Login page" first.
        table = {
            "search_document: Login page": [0.0, 1.0],
            "search_document: Unrelated zebra": [1.0, 0.0],
            "search_query: Login page": [1.0, 0.0],
        }
        return [table[text] for text in texts]

    monkeypatch.setattr("app.match.nomic.embed_texts", fake)
    tasks = [
        TaskRecord(task_id="T1", description="Login page"),
        TaskRecord(task_id="T9", description="Unrelated zebra"),
    ]
    matches = match_candidates([_change("Login page", due_phrase="by the 6th")], tasks, date(2026, 10, 29))
    assert seen and seen[0][0].startswith("search_document: ")
    assert "search_query: Login page" in seen[0]
    assert [row.task_id for row in matches[0].ranked] == ["T9", "T1"]
    assert matches[0].ranked[0].score == pytest.approx(1.0)
    assert matches[0].ranked[1].score == pytest.approx(0.0)
    assert matches[0].resolved_due_date == date(2026, 11, 6)
    assert [task_id for task_id, _score in _bm25_ranked("Login page", tasks)] == ["T1", "T9"]


def test_nomic_does_not_fall_back_when_the_embed_call_fails(monkeypatch):
    monkeypatch.setenv("TMA_MATCHER", "nomic-embed-text")

    def boom(_texts):
        raise ConnectionError("connection refused")

    monkeypatch.setattr("app.match.nomic.embed_texts", boom)
    with pytest.raises(NomicMatcherError, match="not used as a fallback") as caught:
        match_candidates([_change("Login page")], open_tasks_before(3), date(2026, 11, 12))
    assert "ollama pull nomic-embed-text" in str(caught.value)
    assert "connection refused" in str(caught.value)


def test_unknown_matcher_name_is_rejected(monkeypatch):
    monkeypatch.setenv("TMA_MATCHER", "word2vec")
    with pytest.raises(ValueError, match="unknown matcher"):
        selected_matcher()


def test_cosine_of_identical_orthogonal_and_zero_vectors():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine([0.0, 0.0], [1.0, 0.0]) == 0.0
    with pytest.raises(NomicMatcherError, match="not used as a fallback"):
        cosine([1.0], [1.0, 0.0])


def test_embed_texts_uses_the_ollama_client_and_wraps_failure(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    seen = {}

    class Client:
        def __init__(self, host, timeout):
            seen["host"] = host
            seen["timeout"] = timeout

        def embed(self, model, input):
            seen["model"] = model
            seen["input"] = list(input)
            return {"embeddings": [[0.0, 2.0] for _ in input]}

    monkeypatch.setattr("ollama.Client", Client)
    vectors = embed_texts(["search_query: Login page"])
    assert vectors == [[0.0, 2.0]]
    assert seen == {
        "host": "http://127.0.0.1:9",
        "timeout": 60.0,
        "model": NOMIC_MODEL,
        "input": ["search_query: Login page"],
    }

    class Down:
        def __init__(self, host, timeout):
            pass

        def embed(self, model, input):
            raise OSError("down")

    monkeypatch.setattr("ollama.Client", Down)
    with pytest.raises(NomicMatcherError, match="not used as a fallback") as caught:
        embed_texts(["search_query: Login page"])
    assert "OSError: down" in str(caught.value)


def test_pipeline_flag_selects_nomic_and_a_missing_model_exits(monkeypatch, capsys):
    from app.pipeline import main

    monkeypatch.delenv("TMA_MATCHER", raising=False)

    class Down:
        def __init__(self, host, timeout):
            pass

        def embed(self, model, input):
            raise OSError("down")

    monkeypatch.setattr("ollama.Client", Down)
    code = main(
        [
            "samples/demo",
            "--meeting",
            "3",
            "--system",
            "b1",
            "--tasks",
            "samples/demo/tasks_before_meeting_03.json",
            "--matcher",
            "nomic",
        ]
    )
    captured = capsys.readouterr()
    assert code == 3
    assert captured.out.strip() == ""
    assert "not used as a fallback" in captured.err
    assert "ollama pull nomic-embed-text" in captured.err


def test_pipeline_default_and_explicit_bm25_agree(monkeypatch, capsys):
    from app.pipeline import main

    monkeypatch.delenv("TMA_MATCHER", raising=False)
    argv = ["samples/demo", "--meeting", "3", "--system", "b1", "--tasks", "samples/demo/tasks_before_meeting_03.json"]
    plain = main(argv)
    plain_out = capsys.readouterr().out
    monkeypatch.setenv("TMA_MATCHER", "nomic")
    forced = main([*argv, "--matcher", "bm25"])
    forced_out = capsys.readouterr().out
    assert plain == forced == 0
    assert json.loads(plain_out) == json.loads(forced_out)
    top = json.loads(plain_out)["matches"][0]["ranked"][0]
    assert top["task_id"] == "T1"
    assert top["score"] == pytest.approx(_bm25_ranked("Login page", open_tasks_before(3))[0][1])


def test_harness_help_and_bad_env_stop_before_a_run(monkeypatch, capsys):
    from eval.harness import main

    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "--matcher" in capsys.readouterr().out

    monkeypatch.setenv("TMA_MATCHER", "word2vec")
    with pytest.raises(SystemExit) as exc:
        main(["samples/demo", "--config", "b1", "--mode", "reset"])
    assert exc.value.code == 2


def test_harness_nomic_failure_does_not_write_a_score(tmp_path, monkeypatch, capsys):
    from eval.harness import main

    monkeypatch.delenv("TMA_MATCHER", raising=False)

    class Down:
        def __init__(self, host, timeout):
            pass

        def embed(self, model, input):
            raise OSError("down")

    monkeypatch.setattr("ollama.Client", Down)
    code = main(
        ["samples/demo", "--config", "b1", "--mode", "reset", "--matcher", "nomic", "--out", str(tmp_path)]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "not used as a fallback" in captured.err
    assert list(tmp_path.glob("*/scores.json")) == []


def test_run_record_names_nomic_only_when_it_is_selected(monkeypatch):
    from eval.harness import _note_nomic, report, run_record
    from tests.demo_support import ROOT

    monkeypatch.delenv("TMA_MATCHER", raising=False)
    demo = ROOT / "samples" / "demo"
    record = _note_nomic(run_record(demo, "b1", "reset", "live (no model)", "id", None))
    assert "matcher" not in record
    scores = {
        "change_f1": {
            "all": {"precision": 1, "recall": 1, "f1": 1, "tp": 1, "fp": 0, "fn": 0},
            "unsupported_rate_proxy": 0,
            "by_type": {},
            "field_problems": {},
        },
        "meetings": [],
    }
    base = {
        "run_id": "id",
        "configuration": "b1",
        "mode": "reset",
        "execution_mode": "live (no model)",
        "model": {"model": None},
        "project": "demo",
        "data_snapshot_sha": "abc",
        "prompts_sha": "p",
        "config_sha": "c",
        "code": {"git_commit": "abcdef0123", "uncommitted_changes": False},
    }
    assert "Matcher" not in report(base, scores, [])
    with use_matcher("nomic"):
        named = _note_nomic(dict(record))
    assert named["matcher"] == "nomic-embed-text"
    assert "nomic-embed-text" in report({**base, "matcher": "nomic-embed-text"}, scores, [])
