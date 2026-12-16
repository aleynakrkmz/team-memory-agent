"""The audio condition (design §1.2, §6.1, §6.5 field 1): synthetic meetings to speech and back to text.

Two steps, each a command:

    # 1. Text to speech: one audio track per speaker per meeting (Kokoro), with each line's start and end time
    uv run python -m datagen.audio tts <project> --out <audio_dir>

    # 2. Speech to text: transcribe every track (faster-whisper) and build a project for the harness whose
    #    transcripts come from the audio; answer-key evidence follows the lines by time overlap; the word error
    #    rate of every meeting goes into <audio_project>/audio_condition.json
    uv run python -m datagen.audio stt <audio_dir> --project <project> --out <audio_project>

    # Word error rate of an existing audio project (no model)
    uv run python -m datagen.audio wer <audio_project> --project <project>

The audio project has the same format as any other project, so `eval/harness.py <audio_project>` scores the
audio condition and its result can be set next to the transcript condition of the same project.

Kokoro (Kokoro-82M) and faster-whisper are imported only when a step runs; install them first:

    uv pip install kokoro soundfile faster-whisper

Everything else here is plain Python and is tested without the models (tests/test_audio.py).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.transcript import find_agent_inputs, load_meeting  # noqa: E402

SAMPLE_RATE = 24_000          # Kokoro's output rate
GAP_SECONDS = 0.35            # silence between two lines
# Kokoro English voices, one per speaker in team order; the coordinator gets the first.
VOICES = ["af_heart", "am_michael", "bf_emma", "am_adam", "af_bella", "bm_george", "af_nicole", "bm_lewis"]
WHISPER_MODEL = "small.en"


# ---------- timeline ----------
@dataclass
class Placed:
    """One transcript line placed on the meeting's timeline."""
    line_id: str              # L1, L2, ...
    speaker: str
    text: str
    start: float              # seconds from the start of the meeting
    end: float


def place_lines(lines: Iterable[tuple[str, str, str]], durations: list[float],
                gap: float = GAP_SECONDS) -> list[Placed]:
    """Put the lines one after another, each `gap` seconds after the one before (no overlap)."""
    placed, t = [], 0.0
    for (line_id, speaker, text), d in zip(lines, durations, strict=True):
        placed.append(Placed(line_id, speaker, text, round(t, 3), round(t + d, 3)))
        t += d + gap
    return placed


def voice_for(speakers: list[str]) -> dict[str, str]:
    """A fixed voice per speaker, in team order."""
    return {s: VOICES[i % len(VOICES)] for i, s in enumerate(speakers)}


# ---------- speech to text: segments back to transcript lines ----------
@dataclass
class Segment:
    """One transcribed stretch of one speaker's track."""
    speaker: str
    start: float
    end: float
    text: str


def segments_to_lines(segments: list[Segment]) -> list[Segment]:
    """All speakers' segments in time order; empty text is dropped."""
    return sorted((s for s in segments if s.text.strip()), key=lambda s: (s.start, s.speaker))


def overlap_map(new_lines: list[Segment], placed: list[Placed]) -> dict[str, list[str]]:
    """For each original line id, the new line ids (L1, L2, ...) whose time overlaps it, same speaker only.
    This is how a transcript segment inherits the evidence tags of the sentences it overlaps (design §6.1)."""
    out: dict[str, list[str]] = {p.line_id: [] for p in placed}
    for j, seg in enumerate(new_lines, start=1):
        for p in placed:
            if p.speaker == seg.speaker and min(p.end, seg.end) - max(p.start, seg.start) > 0:
                out[p.line_id].append(f"L{j}")
    return out


def remap_evidence(evidence: dict[str, list[int]], mapping: dict[str, list[str]]) -> dict[str, list[int]]:
    """Answer-key evidence (event -> original line numbers) in the new transcript's line numbers.
    An event whose lines map to nothing keeps an empty list: its words were lost in speech to text."""
    out = {}
    for event, lines in evidence.items():
        new = {int(x[1:]) for n in lines for x in mapping.get(f"L{n}", [])}
        out[event] = sorted(new)
    return out


# ---------- word error rate (design §6.6: reported next to the change F1 of both conditions) ----------
_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
          "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_UNIT_ORD = ["zeroth", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
             "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
             "eighteenth", "nineteenth"]
_TENS = {w: 10 * i for i, w in enumerate(["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
                                          "eighty", "ninety"]) if w}
_TENS_ORD = {w[:-1] + "ieth": n for w, n in _TENS.items()}           # twentieth, thirtieth, ...
CARDINAL = {w: n for n, w in enumerate(_UNITS)} | _TENS
ORDINAL = {w: n for n, w in enumerate(_UNIT_ORD)} | _TENS_ORD
# Spellings that are the same word; whisper writes the second form for what Kokoro read from the first.
SAME_WORD = {"okay": "ok"}


def _canonical(tokens: list[str]) -> list[str]:
    """Numbers to one form: "eleventh", "11th" and "11 th" -> "11th"; "twenty one" and "twenty-one" -> "21";
    "twenty first" -> "21th" (every ordinal ends in "th" here). Then SAME_WORD. Applied to both sides alike."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if t in _TENS and nxt in CARDINAL and CARDINAL[nxt] < 10:
            out.append(str(_TENS[t] + CARDINAL[nxt]))
            i += 2
            continue
        if t in _TENS and nxt in ORDINAL and ORDINAL[nxt] < 10:
            out.append(f"{_TENS[t] + ORDINAL[nxt]}th")
            i += 2
            continue
        if t.isdigit() and nxt in ("st", "nd", "rd", "th"):
            out.append(f"{t}th")
            i += 2
            continue
        m = re.fullmatch(r"(\d+)(st|nd|rd|th)", t)
        if m:
            out.append(f"{m.group(1)}th")
        elif t in ORDINAL:
            out.append(f"{ORDINAL[t]}th")
        elif t in CARDINAL:
            out.append(str(CARDINAL[t]))
        else:
            out.append(SAME_WORD.get(t, t))
        i += 1
    return out


def normalize_words(text: str, canonical: bool = True) -> list[str]:
    """Lower case, punctuation removed (an apostrophe inside a word is kept: "I'll"). With `canonical`, numbers
    and a few spellings are put in one form (`_canonical`), so "the 7th" against "the seventh" or "Okay" against
    "OK" is not counted as an error: the words were heard right and only written differently. Without it, every
    such difference is a substitution (the raw WER, reported next to it)."""
    tokens = re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", text.lower())
    return _canonical(tokens) if canonical else tokens


def edit_counts(ref: list[str], hyp: list[str]) -> tuple[int, int, int]:
    """(substitutions, deletions, insertions) of a minimum word-level edit from ref to hyp (Levenshtein)."""
    # each cell: (total edits, substitutions, deletions, insertions)
    prev = [(j, 0, 0, j) for j in range(len(hyp) + 1)]
    for i in range(1, len(ref) + 1):
        cur = [(i, 0, i, 0)]
        for j in range(1, len(hyp) + 1):
            d, s, dl, ins = prev[j - 1]
            if ref[i - 1] == hyp[j - 1]:
                best = (d, s, dl, ins)
            else:
                best = (d + 1, s + 1, dl, ins)
            d, s, dl, ins = prev[j]
            best = min(best, (d + 1, s, dl + 1, ins))
            d, s, dl, ins = cur[j - 1]
            best = min(best, (d + 1, s, dl, ins + 1))
            cur.append(best)
        prev = cur
    _, s, dl, ins = prev[-1]
    return s, dl, ins


def meeting_wer(reference: Iterable[tuple[str, str]], hypothesis: Iterable[tuple[str, str]],
                canonical: bool = True) -> dict:
    """WER of one meeting from (speaker, text) lines. Each speaker's words are compared with that speaker's
    words, in order, and the errors are summed: the tracks are per speaker, so the speaker is never misheard,
    and a line moved in time is not counted as an error. `canonical`: see normalize_words."""
    ref_by, hyp_by = {}, {}
    for speaker, text in reference:
        ref_by.setdefault(speaker, []).extend(normalize_words(text, canonical))
    for speaker, text in hypothesis:
        hyp_by.setdefault(speaker, []).extend(normalize_words(text, canonical))
    sub = dele = ins = 0
    for speaker in set(ref_by) | set(hyp_by):
        s, d, i = edit_counts(ref_by.get(speaker, []), hyp_by.get(speaker, []))
        sub, dele, ins = sub + s, dele + d, ins + i
    n = sum(len(v) for v in ref_by.values())
    return {"reference_words": n, "substitutions": sub, "deletions": dele, "insertions": ins,
            "wer": round((sub + dele + ins) / n, 4) if n else None}


def total_wer(rows: Iterable[dict]) -> dict:
    """Corpus-level WER: errors summed over meetings, divided by all reference words (not a mean of rates)."""
    keys = ("reference_words", "substitutions", "deletions", "insertions")
    out = {k: sum(r[k] for r in rows) for k in keys} if (rows := list(rows)) else {k: 0 for k in keys}
    errors = out["substitutions"] + out["deletions"] + out["insertions"]
    out["wer"] = round(errors / out["reference_words"], 4) if out["reference_words"] else None
    return out


def wer_project(project: Path, audio_project: Path) -> dict:
    """WER of every meeting of an audio project against the written project it was made from."""
    written, heard = find_agent_inputs(project), find_agent_inputs(audio_project)
    meta = json.loads((written / "meetings.json").read_text(encoding="utf-8"))
    rows, raw = [], []
    for m in range(1, len(meta["meeting_dates"]) + 1):
        ref, _ = load_meeting(written, m)
        hyp, _ = load_meeting(heard, m)
        r = [(u.speaker, u.text) for u in ref.utterances]
        h = [(u.speaker, u.text) for u in hyp.utterances]
        rows.append({"meeting": m, **meeting_wer(r, h)})
        raw.append({"meeting": m, **meeting_wer(r, h, canonical=False)})
    return {"project_id": written.name, "meetings": rows, "total": total_wer(rows),
            "meetings_raw": raw, "total_raw": total_wer(raw)}


# ---------- audio files (numpy only from here) ----------
def write_wav(path: Path, samples, rate: int = SAMPLE_RATE) -> None:
    import numpy as np
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def build_tracks(placed: list[Placed], audio: list, speakers: list[str], rate: int = SAMPLE_RATE) -> dict:
    """One track per speaker, as long as the meeting: the speaker's lines at their times, silence elsewhere."""
    import numpy as np
    total = int(round((placed[-1].end + GAP_SECONDS) * rate)) if placed else 0
    tracks = {s: np.zeros(total, dtype=np.float32) for s in speakers}
    for p, a in zip(placed, audio, strict=True):
        a = np.asarray(a, dtype=np.float32)
        i = int(round(p.start * rate))
        tracks[p.speaker][i:i + len(a)] = a[: max(0, total - i)]
    return tracks


# ---------- step 1: text to speech ----------
def kokoro_synth(lang_code: str = "a") -> Callable[[str, str], list]:
    """Returns synth(text, voice) -> samples at 24 kHz, using Kokoro."""
    import numpy as np
    from kokoro import KPipeline
    pipe = KPipeline(lang_code=lang_code)

    def synth(text: str, voice: str):
        parts = [np.asarray(audio, dtype=np.float32) for _, _, audio in pipe(text, voice=voice)]
        return np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32)
    return synth


def tts_project(project: Path, out: Path, synth: Callable[[str, str], list] | None = None,
                rate: int = SAMPLE_RATE, say=print) -> Path:
    """Writes <out>/meeting_XX/<speaker>.wav and <out>/meeting_XX/timings.json for every meeting."""
    inputs = find_agent_inputs(project)
    meta = json.loads((inputs / "meetings.json").read_text(encoding="utf-8"))
    synth = synth or kokoro_synth()
    out.mkdir(parents=True, exist_ok=False)
    for m in range(1, len(meta["meeting_dates"]) + 1):
        meeting, team = load_meeting(inputs, m)
        speakers = [x.name for x in team.members]
        voices = voice_for(speakers)
        lines = [(u.id, u.speaker, u.text) for u in meeting.utterances]
        audio = [synth(text, voices[speaker]) for _, speaker, text in lines]
        placed = place_lines(lines, [len(a) / rate for a in audio])
        folder = out / f"meeting_{m:02d}"
        for speaker, track in build_tracks(placed, audio, speakers, rate).items():
            write_wav(folder / f"{speaker}.wav", track, rate)
        (folder / "timings.json").write_text(json.dumps(
            {"meeting": m, "sample_rate": rate, "voices": voices, "lines": [asdict(p) for p in placed]},
            indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        say(f"meeting {m}: {len(placed)} lines, {placed[-1].end if placed else 0:.0f} s, {len(speakers)} tracks")
    (out / "source.json").write_text(json.dumps({"project": str(project), "project_id": meta["project_id"],
                                                 "tts": "Kokoro-82M", "voices": VOICES}, indent=2) + "\n",
                                     encoding="utf-8")
    return out


# ---------- step 2: speech to text ----------
PAUSE_SECONDS = 1.0           # a longer pause between two words of one track starts a new line


def split_on_pauses(words: list[tuple[float, float, str]], pause: float = PAUSE_SECONDS) -> list[tuple]:
    """Words (start, end, text) of one track -> lines (start, end, text), split where the speaker paused.
    A speaker's track is silent while the others talk; whisper can join two of their lines across that silence
    into one segment, which would put the second line at the first one's time."""
    lines: list[list] = []
    for start, end, text in words:
        if lines and start - lines[-1][1] <= pause:
            lines[-1][1] = end
            lines[-1][2] += text
        else:
            lines.append([start, end, text])
    return [(s, e, t.strip()) for s, e, t in lines if t.strip()]


def whisper_transcriber(model: str = WHISPER_MODEL, device: str = "auto") -> Callable[[Path], list[tuple]]:
    """Returns transcribe(wav) -> [(start, end, text)], using faster-whisper with its voice activity filter and
    word timestamps; segments are split at pauses longer than PAUSE_SECONDS (split_on_pauses)."""
    from faster_whisper import WhisperModel
    compute = "float16" if device == "cuda" else "int8"
    whisper = WhisperModel(model, device=device, compute_type=compute)

    def transcribe(path: Path):
        segments, _ = whisper.transcribe(str(path), language="en", vad_filter=True, beam_size=5,
                                         word_timestamps=True)
        return split_on_pauses([(w.start, w.end, w.word) for s in segments for w in (s.words or [])])
    return transcribe


def stt_project(audio_dir: Path, project: Path, out: Path,
                transcribe: Callable[[Path], list[tuple]] | None = None, stt_label: str = f"faster-whisper {WHISPER_MODEL}",
                say=print) -> Path:
    """Builds <out> as a project: agent_inputs from the transcribed audio, answer_keys with remapped evidence."""
    inputs = find_agent_inputs(project)
    pid = inputs.name
    keys = project / "answer_keys" / pid
    transcribe = transcribe or whisper_transcriber()
    new_inputs, new_keys = out / "agent_inputs" / pid, out / "answer_keys" / pid
    new_inputs.mkdir(parents=True, exist_ok=False)
    new_keys.mkdir(parents=True)
    for name in ("team.json", "meetings.json"):
        shutil.copy(inputs / name, new_inputs / name)
    if (keys / "scenario.json").is_file():
        shutil.copy(keys / "scenario.json", new_keys / "scenario.json")
    report = {"project_id": pid, "condition": "audio", "stt": stt_label, "meetings": []}
    for folder in sorted(p for p in audio_dir.iterdir() if p.is_dir() and p.name.startswith("meeting_")):
        m = int(folder.name.split("_")[1])
        timing = json.loads((folder / "timings.json").read_text(encoding="utf-8"))
        placed = [Placed(**p) for p in timing["lines"]]
        segments = [Segment(wav.stem, s, e, t) for wav in sorted(folder.glob("*.wav")) for s, e, t in transcribe(wav)]
        new_lines = segments_to_lines(segments)
        (new_inputs / f"meeting_{m:02d}.transcript.txt").write_text(
            "".join(f"{s.speaker}: {s.text}\n" for s in new_lines), encoding="utf-8")
        mapping = overlap_map(new_lines, placed)
        ev_file = keys / f"meeting_{m:02d}.evidence.json"
        lost = []
        if ev_file.is_file():
            ev = json.loads(ev_file.read_text(encoding="utf-8"))
            remapped = remap_evidence(ev["evidence"], mapping)
            lost = [e for e, v in remapped.items() if not v]
            (new_keys / ev_file.name).write_text(json.dumps({"meeting": m, "evidence": remapped}, indent=2) + "\n",
                                                 encoding="utf-8")
        ref = [(p.speaker, p.text) for p in placed]
        hyp = [(s.speaker, s.text) for s in new_lines]
        wer, wer_raw = meeting_wer(ref, hyp), meeting_wer(ref, hyp, canonical=False)
        report["meetings"].append({"meeting": m, "original_lines": len(placed), "audio_lines": len(new_lines),
                                   "wer": wer, "wer_raw": wer_raw, "line_map": mapping,
                                   "events_without_evidence": lost})
        say(f"meeting {m}: {len(placed)} lines -> {len(new_lines)} transcribed lines, WER {wer['wer']}"
            + (f"; evidence lost for {', '.join(lost)}" if lost else ""))
    report["wer"] = total_wer(r["wer"] for r in report["meetings"])
    report["wer_raw"] = total_wer(r["wer_raw"] for r in report["meetings"])
    report["events_without_evidence"] = sum(len(r["events_without_evidence"]) for r in report["meetings"])
    say(f"total: WER {report['wer']['wer']} (raw {report['wer_raw']['wer']}) over "
        f"{report['wer']['reference_words']} words; "
        f"{report['events_without_evidence']} events without evidence")
    (out / "audio_condition.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                              encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audio condition: text to speech (Kokoro) and back (faster-whisper).")
    sub = ap.add_subparsers(dest="step", required=True)
    t = sub.add_parser("tts", help="one audio track per speaker per meeting, with line timings")
    t.add_argument("project", type=Path)
    t.add_argument("--out", type=Path, required=True, help="a new, empty folder")
    s = sub.add_parser("stt", help="transcribe the tracks and build a project for the harness")
    s.add_argument("audio_dir", type=Path)
    s.add_argument("--project", type=Path, required=True, help="the project the audio was made from")
    s.add_argument("--out", type=Path, required=True, help="a new, empty folder")
    s.add_argument("--model", default=WHISPER_MODEL)
    s.add_argument("--device", default="auto", help="auto, cpu or cuda")
    w = sub.add_parser("wer", help="word error rate of an audio project against its written project (no model)")
    w.add_argument("audio_project", type=Path)
    w.add_argument("--project", type=Path, required=True, help="the written project the audio was made from")
    a = ap.parse_args(argv)
    if a.step == "tts":
        tts_project(a.project, a.out)
    elif a.step == "wer":
        result = wer_project(a.project, a.audio_project)
        for r in result["meetings"]:
            print(f"meeting {r['meeting']}: WER {r['wer']} ({r['substitutions']} S, {r['deletions']} D, "
                  f"{r['insertions']} I / {r['reference_words']} words)")
        t, raw = result["total"], result["total_raw"]
        print(f"total: WER {t['wer']} ({t['substitutions']} S, {t['deletions']} D, {t['insertions']} I / "
              f"{t['reference_words']} words); raw WER {raw['wer']} (numbers and spellings not unified)")
    else:
        stt_project(a.audio_dir, a.project, a.out, transcribe=whisper_transcriber(a.model, a.device),
                    stt_label=f"faster-whisper {a.model}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
