"""The audio condition (datagen/audio.py) without the models: fake speech synthesis and transcription."""

import json
import wave
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from app.transcript import find_agent_inputs, load_meeting  # noqa: E402
from datagen.audio import (  # noqa: E402
    Placed,
    Segment,
    overlap_map,
    place_lines,
    remap_evidence,
    segments_to_lines,
    split_on_pauses,
    stt_project,
    tts_project,
    voice_for,
)
from tests.demo_support import ROOT  # noqa: E402

DEMO = ROOT / "samples" / "demo"
RATE = 1000  # a small rate keeps the fake audio tiny


def fake_synth(text, voice):
    """One sample per character: a line's length in seconds is len(text) / RATE."""
    return np.full(len(text), 0.1, dtype=np.float32)


def transcribe_from_timings(merge_first_two=False, drop=()):
    """A fake speech-to-text that reads the meeting's own timings: one segment per line of that speaker,
    optionally merging the speaker's first two lines into one segment or dropping some line ids."""
    def transcribe(path: Path):
        timing = json.loads((path.parent / "timings.json").read_text(encoding="utf-8"))
        mine = [p for p in timing["lines"] if p["speaker"] == path.stem and p["line_id"] not in drop]
        segs = [(p["start"], p["end"], p["text"]) for p in mine]
        if merge_first_two and len(segs) >= 2:
            segs = [(segs[0][0], segs[1][1], segs[0][2] + " " + segs[1][2])] + segs[2:]
        return segs
    return transcribe


def test_lines_are_placed_one_after_another_with_a_gap():
    placed = place_lines([("L1", "Ali", "a"), ("L2", "Can", "b")], [1.0, 2.0], gap=0.5)
    assert [(p.start, p.end) for p in placed] == [(0.0, 1.0), (1.5, 3.5)]


def test_every_speaker_gets_a_fixed_voice():
    assert voice_for(["Zeynep", "Ali"]) == voice_for(["Zeynep", "Ali"])
    assert len(set(voice_for(["A", "B", "C", "D"]).values())) == 4


def test_segments_are_ordered_by_time_and_blank_ones_dropped():
    segs = [Segment("Can", 2.0, 3.0, "two"), Segment("Ali", 0.0, 1.0, "one"), Segment("Ali", 4.0, 5.0, "  ")]
    assert [s.text for s in segments_to_lines(segs)] == ["one", "two"]


def test_evidence_follows_the_lines_by_time_overlap():
    placed = [Placed("L1", "Ali", "a", 0.0, 1.0), Placed("L2", "Can", "b", 1.5, 2.5), Placed("L3", "Ali", "c", 3.0, 4.0)]
    new = [Segment("Ali", 0.0, 1.0, "a"), Segment("Can", 1.5, 2.5, "b")]   # L3 lost in transcription
    mapping = overlap_map(new, placed)
    assert mapping == {"L1": ["L1"], "L2": ["L2"], "L3": []}
    assert remap_evidence({"E1": [1, 2], "E2": [3]}, mapping) == {"E1": [1, 2], "E2": []}


def test_text_to_speech_writes_one_track_per_speaker_and_the_timings(tmp_path):
    out = tts_project(DEMO, tmp_path / "audio", synth=fake_synth, rate=RATE, say=lambda _: None)
    meeting, team = load_meeting(find_agent_inputs(DEMO), 1)
    folder = out / "meeting_01"
    assert sorted(p.stem for p in folder.glob("*.wav")) == sorted(m.name for m in team.members)
    timing = json.loads((folder / "timings.json").read_text(encoding="utf-8"))
    assert [p["line_id"] for p in timing["lines"]] == [u.id for u in meeting.utterances]
    with wave.open(str(folder / f"{team.members[0].name}.wav")) as w:
        assert w.getframerate() == RATE
        assert w.getnframes() == int(round((timing["lines"][-1]["end"] + 0.35) * RATE))


def test_a_perfect_transcription_gives_back_the_same_project(tmp_path):
    audio = tts_project(DEMO, tmp_path / "audio", synth=fake_synth, rate=RATE, say=lambda _: None)
    out = stt_project(audio, DEMO, tmp_path / "demo_audio", transcribe=transcribe_from_timings(), say=lambda _: None)
    inputs = find_agent_inputs(DEMO)
    for m in (1, 2, 3):
        original, _ = load_meeting(inputs, m)
        heard, _ = load_meeting(find_agent_inputs(out), m)
        assert [(u.speaker, u.text) for u in heard.utterances] == [(u.speaker, u.text) for u in original.utterances]
        key = json.loads((DEMO / "answer_keys" / "demo" / f"meeting_{m:02d}.evidence.json").read_text())
        new_key = json.loads((out / "answer_keys" / "demo" / f"meeting_{m:02d}.evidence.json").read_text())
        assert new_key["evidence"] == {e: sorted(v) for e, v in key["evidence"].items()}
    assert (out / "answer_keys" / "demo" / "scenario.json").is_file()


def test_merged_and_lost_lines_move_the_evidence(tmp_path):
    audio = tts_project(DEMO, tmp_path / "audio", synth=fake_synth, rate=RATE, say=lambda _: None)
    meeting, _ = load_meeting(find_agent_inputs(DEMO), 1)
    lost = meeting.utterances[-1].id
    out = stt_project(audio, DEMO, tmp_path / "demo_audio", transcribe=transcribe_from_timings(drop={lost}),
                      say=lambda _: None)
    heard, _ = load_meeting(find_agent_inputs(out), 1)
    assert len(heard.utterances) == len(meeting.utterances) - 1
    report = json.loads((out / "audio_condition.json").read_text())
    assert report["meetings"][0]["line_map"][lost] == []

    merged = stt_project(audio, DEMO, tmp_path / "demo_merged", transcribe=transcribe_from_timings(merge_first_two=True),
                         say=lambda _: None)
    heard, _ = load_meeting(find_agent_inputs(merged), 1)
    assert len(heard.utterances) < len(meeting.utterances)
    line_map = json.loads((merged / "audio_condition.json").read_text())["meetings"][0]["line_map"]
    assert any(len(set(v)) == 1 and v for v in line_map.values())


def test_words_are_split_into_lines_at_long_pauses():
    # Whisper joined two lines of one speaker across 9 s of silence (seen with the real model on samples/audio_demo).
    words = [(0.0, 0.4, " Quick"), (0.42, 1.2, " updates please."), (11.6, 12.0, " Fine,"), (12.1, 13.1, " the 11th.")]
    assert split_on_pauses(words) == [(0.0, 1.2, "Quick updates please."), (11.6, 13.1, "Fine, the 11th.")]
    assert split_on_pauses([]) == []


def test_tts_refuses_a_folder_that_exists(tmp_path):
    (tmp_path / "audio").mkdir()
    with pytest.raises(FileExistsError):
        tts_project(DEMO, tmp_path / "audio", synth=fake_synth, rate=RATE, say=lambda _: None)
