"""The one-command audio run (eval/audio_run.py) without the models: fake speech, fake transcription, B1 for real."""

import json
from pathlib import Path

import pytest

pytest.importorskip("numpy")

from eval.audio_run import done_run, markdown, run_project, runs_for, summarize  # noqa: E402
from eval.harness import run_trial  # noqa: E402
from tests.demo_support import ROOT  # noqa: E402
from tests.test_audio import RATE, fake_synth, transcribe_from_timings  # noqa: E402

DEMO = ROOT / "samples" / "demo"


@pytest.fixture
def patch_rate(monkeypatch):
    """The fake audio uses a small sample rate; tts_project's default rate must match it."""
    import datagen.audio as A
    original = A.tts_project

    def tts(project, out, synth=None, rate=RATE, say=print):
        return original(project, out, synth=synth, rate=rate, say=say)
    monkeypatch.setattr(A, "tts_project", tts)


def fake_model_runner(f1_by_condition):
    """A runner for the model systems that writes a finished run folder without a model; B1 runs for real."""
    calls = []

    def runner(project: Path, system: str, out_root: Path) -> Path:
        calls.append((project.name, system, out_root.parent.name, out_root.name))
        if system == "b1":
            return run_trial(project, "b1", "carry", out_root=out_root, say=lambda _: None)
        condition = out_root.parent.name
        run = out_root / f"{project.name}-{system}-carry-mock-{len(calls)}"
        run.mkdir(parents=True)
        (run / "scores.json").write_text(json.dumps({"change_f1": {"all": {"f1": f1_by_condition[condition]}}}))
        return run
    return runner, calls


def test_model_systems_repeat_and_b1_runs_once():
    assert runs_for(("agent", "b1", "b2"), 3) == [("agent", 1), ("agent", 2), ("agent", 3), ("b1", 1),
                                                   ("b2", 1), ("b2", 2), ("b2", 3)]


def test_one_project_end_to_end_and_resumed(tmp_path, patch_rate):
    out = tmp_path / "audio_run"
    runner, calls = fake_model_runner({"written": 0.5, "audio": 0.4})
    res = run_project(DEMO, out, systems=("agent", "b1"), n_repeats=2, synth=fake_synth,
                      transcribe=transcribe_from_timings(), runner=runner, say=lambda _: None)
    assert (res["audio"] / "source.json").is_file()
    report = json.loads((res["stt"] / "audio_condition.json").read_text())
    assert report["wer"]["wer"] == 0.0                      # a perfect fake transcription
    # agent twice and B1 once, in both conditions; the audio condition runs on the stt project
    assert sorted(calls) == sorted([("demo", "agent", "written", "rep1"), ("demo", "agent", "written", "rep2"),
                                    ("demo", "b1", "written", "rep1"), ("demo", "agent", "audio", "rep1"),
                                    ("demo", "agent", "audio", "rep2"), ("demo", "b1", "audio", "rep1")])
    assert done_run(out / "runs" / "audio" / "rep1", "demo", "b1")

    # run again: every step is already there, nothing runs twice
    again, more = fake_model_runner({"written": 0.5, "audio": 0.4})
    run_project(DEMO, out, systems=("agent", "b1"), n_repeats=2, synth=None, transcribe=None, runner=again,
                say=lambda _: None)
    assert more == []

    result = summarize(out, [("demo", "demo")])
    cells = {(r["condition"], r["system"]): r for r in result["per_project"]}
    assert cells[("written", "agent")]["f1_mean"] == 0.5 and cells[("audio", "agent")]["runs"] == 2
    assert cells[("written", "b1")]["f1_mean"] == cells[("audio", "b1")]["f1_mean"]   # same text, same rules
    assert result["wer"][0]["events_without_evidence"] == 0
    text = markdown(result)
    assert "| demo | agent | 0.500 (0.500-0.500) | 0.400 (0.400-0.400) |" in text
    assert "## Speech to text" in text


def test_a_partial_folder_from_a_stopped_run_is_not_overwritten(tmp_path, patch_rate):
    out = tmp_path / "audio_run"
    (out / "audio" / "demo" / "meeting_01").mkdir(parents=True)          # stopped during text to speech
    runner, _ = fake_model_runner({"written": 0.5, "audio": 0.4})
    with pytest.raises(SystemExit, match="stopped run"):
        run_project(DEMO, out, systems=("b1",), n_repeats=1, synth=fake_synth,
                    transcribe=transcribe_from_timings(), runner=runner, say=lambda _: None)


def test_written_condition_can_be_skipped(tmp_path, patch_rate):
    out = tmp_path / "audio_run"
    runner, calls = fake_model_runner({"written": 0.5, "audio": 0.4})
    run_project(DEMO, out, systems=("b1",), n_repeats=1, conditions=("audio",), synth=fake_synth,
                transcribe=transcribe_from_timings(), runner=runner, say=lambda _: None)
    assert [c[2] for c in calls] == ["audio"]


def test_tracks_made_earlier_are_used_and_checked(tmp_path, patch_rate):
    import datagen.audio as A
    earlier = A.tts_project(DEMO, tmp_path / "made_earlier", synth=fake_synth, rate=RATE, say=lambda _: None)

    def no_synth(text, voice):
        raise AssertionError("speech was synthesized although tracks were given")
    out = tmp_path / "audio_run"
    runner, _ = fake_model_runner({"written": 0.5, "audio": 0.4})
    res = run_project(DEMO, out, systems=("b1",), n_repeats=1, synth=no_synth, transcribe=transcribe_from_timings(),
                      audio_from=earlier, runner=runner, say=lambda _: None)
    assert res["audio"] == earlier and not (out / "audio").exists()
    assert (res["stt"] / "audio_condition.json").is_file()

    # tracks of another project are refused
    other = A.tts_project(ROOT / "samples" / "demo2", tmp_path / "other", synth=fake_synth, rate=RATE, say=lambda _: None)
    with pytest.raises(SystemExit, match="another transcript|not this project"):
        run_project(DEMO, tmp_path / "run2", systems=("b1",), n_repeats=1, synth=no_synth,
                    transcribe=transcribe_from_timings(), audio_from=other, runner=runner, say=lambda _: None)
