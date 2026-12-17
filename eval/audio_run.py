"""The audio condition in one command (design §6.6, docs/audio_condition.md): every step, in order, for every project.

    uv run python eval/audio_run.py datagen/out/test/test01 datagen/out/test/test02 --out runs/audio --device cuda

For each project:

1. **Text to speech** (Kokoro): `<out>/audio/<project>/meeting_XX/<speaker>.wav` and `timings.json`. The audio is
   made once: when `<out>/audio/<project>` is already there, or `--audio-from` gives tracks made earlier (for example
   `samples/audio_demo/audio/tracks`), no speech is synthesized. Kokoro's output is not bit-identical from one run
   to the next, so reusing the same tracks keeps the audio condition the same across runs.
2. **Speech to text** (faster-whisper): `<out>/stt/<project>/`, a project for the harness, with the word error
   rate and the events without evidence in `audio_condition.json`.
3. **Runs, carry-forward**, in both conditions (written transcript and transcript from audio), the same project and
   code: the agent and B2 `--repeats` times (3 by default), B1 once (no model, deterministic).
   `<out>/runs/<condition>/rep<k>/<run folder>`, as `eval/harness.py` writes it.
4. **Summary**: `<out>/summary.md` and `summary.json`: change F1 per condition and system (mean and range over the
   repeats, as `eval/compare.py --repeats`), F1 per project, WER and events without evidence per project.
   `<out>/environment.json` records the code commit and the package and model versions (contract field 7), and
   the wall-clock seconds of every start: the contract's 30 hours are for the whole test run, so this time is
   added to the held-out runner's (`eval/run_heldout.py`, transcript condition) when the budget is reported.

The command can be run again after a stop: a step whose output is already there is skipped (a run is done when its
folder has `scores.json`), so nothing is overwritten and nothing is run twice. `--skip-written` leaves out the
written condition when its runs come from the main held-out run instead.
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.transcript import find_agent_inputs  # noqa: E402
from datagen import audio as A  # noqa: E402
from eval.compare import repeats as repeat_table  # noqa: E402

CONDITIONS = ("written", "audio")
SYSTEMS = ("agent", "b1", "b2")
MODE = "carry"                       # the plan: carry-forward (docs/audio_condition.md)
DETERMINISTIC = ("b1",)              # no model: one run (contract field 5)


def project_id(project: Path) -> str:
    return find_agent_inputs(project).name


def runs_for(systems: tuple[str, ...], n_repeats: int) -> list[tuple[str, int]]:
    """(system, repeat) pairs to run: model systems n_repeats times, B1 once."""
    return [(s, k) for s in systems for k in range(1, (1 if s in DETERMINISTIC else n_repeats) + 1)]


def done_run(folder: Path, name: str, system: str) -> Path | None:
    """The finished run of this project and system in a repeat folder, if there is one. `name` is the project
    folder's name, which the harness puts first in the run folder's name."""
    hits = sorted(p.parent for p in folder.glob(f"{name}-{system}-{MODE}-*/scores.json"))
    return hits[-1] if hits else None


def check_tracks(audio_dir: Path, project: Path) -> None:
    """Tracks made earlier must be the audio of this project: every meeting folder with its timings, and the
    timings' lines (speaker and text, in order) the same as the project's transcript."""
    from app.transcript import load_meeting
    inputs = find_agent_inputs(project)
    n = len(json.loads((inputs / "meetings.json").read_text(encoding="utf-8"))["meeting_dates"])
    for m in range(1, n + 1):
        timings = audio_dir / f"meeting_{m:02d}" / "timings.json"
        if not timings.is_file():
            raise SystemExit(f"{audio_dir}: no meeting_{m:02d}/timings.json; these tracks are not this project's audio")
        lines = [(x["speaker"], x["text"]) for x in json.loads(timings.read_text(encoding="utf-8"))["lines"]]
        meeting, _ = load_meeting(inputs, m)
        if lines != [(u.speaker, u.text) for u in meeting.utterances]:
            raise SystemExit(f"{audio_dir}: meeting {m}'s tracks were made from another transcript than {project}")
        speakers = {s for s, _ in lines}
        missing = [s for s in speakers if not (audio_dir / f"meeting_{m:02d}" / f"{s}.wav").is_file()]
        if missing:
            raise SystemExit(f"{audio_dir}: meeting {m} has no track for {', '.join(missing)}")


def tracks_in(root: Path, pid: str) -> Path | None:
    """Earlier tracks for this project under `root`: `root/<project>/meeting_XX/` or `root/meeting_XX/`."""
    for d in (root / pid, root):
        if (d / "meeting_01").is_dir():
            return d
    return None


def harness_runner(project: Path, system: str, out_root: Path) -> Path:
    from eval.harness import run_trial
    return run_trial(project, system, MODE, out_root=out_root)


def environment(whisper_model: str, device: str) -> dict:
    """What a result needs to name (contract field 7): code commit, packages and models."""
    def version(name):
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None

    def run(cmd):
        try:
            return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None

    return {"started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "git_commit": run(["git", "rev-parse", "HEAD"]), "git_describe": run(["git", "describe", "--tags", "--always", "--dirty"]),
            "python": platform.python_version(), "platform": platform.platform(),
            "gpu": run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]),
            "tts": "Kokoro-82M", "voices": A.VOICES, "stt": f"faster-whisper {whisper_model}", "stt_device": device,
            "packages": {p: version(p) for p in ("kokoro", "faster-whisper", "ctranslate2", "torch", "av", "soundfile")},
            "ollama": run(["ollama", "list"])}


def run_project(project: Path, out: Path, *, systems: tuple[str, ...] = SYSTEMS, n_repeats: int = 3,
                conditions: tuple[str, ...] = CONDITIONS, synth=None, transcribe=None, audio_from: Path | None = None,
                runner: Callable[[Path, str, Path], Path] = harness_runner,
                stt_label: str = f"faster-whisper {A.WHISPER_MODEL}", say=print) -> dict:
    """All steps for one project; returns where everything went."""
    pid = project_id(project)
    audio_dir, stt_dir = out / "audio" / pid, out / "stt" / pid
    earlier = tracks_in(audio_from, pid) if audio_from else None
    if audio_from and earlier is None:
        raise SystemExit(f"--audio-from {audio_from}: no tracks for {pid} (expected {pid}/meeting_01/ or meeting_01/)")
    if earlier is not None:
        check_tracks(earlier, project)
        audio_dir = earlier
        say(f"[{pid}] text to speech: using the tracks in {earlier}")
    elif (audio_dir / "source.json").is_file():
        say(f"[{pid}] text to speech: already done")
    else:
        if audio_dir.exists():          # a stopped run left a partial folder; tts refuses to write into it
            raise SystemExit(f"{audio_dir} exists without source.json (a stopped run?). Remove it and run again.")
        say(f"[{pid}] text to speech")
        A.tts_project(project, audio_dir, synth=synth, say=say)
    if (stt_dir / "audio_condition.json").is_file():
        say(f"[{pid}] speech to text: already done")
    else:
        if stt_dir.exists():
            raise SystemExit(f"{stt_dir} exists without audio_condition.json (a stopped run?). Remove it and run again.")
        say(f"[{pid}] speech to text")
        A.stt_project(audio_dir, project, stt_dir, transcribe=transcribe, stt_label=stt_label, say=say)
    sources = {"written": project, "audio": stt_dir}
    for condition in conditions:
        for system, k in runs_for(systems, n_repeats):
            folder = out / "runs" / condition / f"rep{k}"
            if done_run(folder, sources[condition].resolve().name, system):
                say(f"[{pid}] {condition} {system} repeat {k}: already done")
                continue
            say(f"[{pid}] {condition} {system} repeat {k}")
            folder.mkdir(parents=True, exist_ok=True)
            runner(sources[condition], system, folder)
    return {"project_id": pid, "written": project.resolve().name, "audio": audio_dir, "stt": stt_dir}


def _f1(scores_file: Path) -> float | None:
    return json.loads(scores_file.read_text(encoding="utf-8"))["change_f1"]["all"]["f1"]


def summarize(out: Path, projects: list[tuple[str, str]]) -> dict:
    """The comparison table of both conditions, per-project F1, and WER per project.
    `projects`: (project id, written project folder name) pairs."""
    result: dict = {"pooled": {}, "per_project": [], "wer": []}
    for condition in CONDITIONS:
        reps = sorted((out / "runs" / condition).glob("rep*")) if (out / "runs" / condition).is_dir() else []
        if reps:
            result["pooled"][condition] = repeat_table(reps)
    for pid, written_name in projects:
        names = {"written": written_name, "audio": pid}
        for condition in CONDITIONS:
            for system in SYSTEMS:
                vals = [_f1(r / "scores.json") for rep in sorted((out / "runs" / condition).glob("rep*"))
                        if (r := done_run(rep, names[condition], system))]
                vals = [v for v in vals if v is not None]
                if vals:
                    result["per_project"].append({"project": pid, "condition": condition, "system": system,
                                                  "runs": len(vals), "f1_mean": round(sum(vals) / len(vals), 3),
                                                  "f1_min": min(vals), "f1_max": max(vals)})
        report_file = out / "stt" / pid / "audio_condition.json"
        if report_file.is_file():
            rep = json.loads(report_file.read_text(encoding="utf-8"))
            result["wer"].append({"project": pid, "wer": rep.get("wer", {}).get("wer"),
                                  "wer_raw": rep.get("wer_raw", {}).get("wer"),
                                  "reference_words": rep.get("wer", {}).get("reference_words"),
                                  "events_without_evidence": rep.get("events_without_evidence"),
                                  "lines": sum(m["original_lines"] for m in rep["meetings"]),
                                  "audio_lines": sum(m["audio_lines"] for m in rep["meetings"])})
    return result


def markdown(result: dict) -> str:
    lines = ["# Audio condition: summary", "",
             "Carry-forward. Written = the project's own transcripts; audio = Kokoro speech transcribed back by "
             "faster-whisper. Agent and B2: mean (min-max) over the repeats; B1: one run (no model).", ""]
    for condition, table in result["pooled"].items():
        lines += [f"## Change F1, {condition} transcripts (all projects pooled)", "",
                  "| System | Runs | Precision | Recall | F1 | TP/FP/FN per run |", "|---|---|---|---|---|---|"]
        for t in table:
            lines.append(f"| {t['configuration']} | {t['repeats']} | {t['precision mean (min-max)']} | "
                         f"{t['recall mean (min-max)']} | {t['f1 mean (min-max)']} | {t['tp/fp/fn per repeat']} |")
        lines.append("")
    if result["per_project"]:
        lines += ["## Change F1 per project", "", "| Project | System | Written | Audio |", "|---|---|---|---|"]
        cell = {(r["project"], r["system"], r["condition"]): r for r in result["per_project"]}
        for pid, system in sorted({(r["project"], r["system"]) for r in result["per_project"]}):
            def fmt(c):
                r = cell.get((pid, system, c))
                if not r:
                    return "-"
                return f"{r['f1_mean']:.3f}" + (f" ({r['f1_min']:.3f}-{r['f1_max']:.3f})" if r["runs"] > 1 else "")
            lines.append(f"| {pid} | {system} | {fmt('written')} | {fmt('audio')} |")
        lines.append("")
    if result["wer"]:
        lines += ["## Speech to text", "",
                  "| Project | WER | Raw WER | Words | Lines (written / from audio) | Events without evidence |",
                  "|---|---|---|---|---|---|"]
        for w in result["wer"]:
            lines.append(f"| {w['project']} | {w['wer']} | {w['wer_raw']} | {w['reference_words']} | "
                         f"{w['lines']} / {w['audio_lines']} | {w['events_without_evidence']} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the audio condition on one or more projects, end to end.")
    ap.add_argument("projects", type=Path, nargs="+", help="written project folders (agent_inputs/, answer_keys/)")
    ap.add_argument("--out", type=Path, required=True, help="output folder; an existing one is resumed")
    ap.add_argument("--repeats", type=int, default=3, help="runs of the agent and B2 (B1 always runs once)")
    ap.add_argument("--systems", default="agent,b1,b2", help="comma-separated, from agent, b1, b2")
    ap.add_argument("--skip-written", action="store_true", help="run the audio condition only")
    ap.add_argument("--audio-from", type=Path,
                    help="tracks made earlier (<dir>/<project>/meeting_XX/ or, for one project, <dir>/meeting_XX/): "
                         "no speech is synthesized")
    ap.add_argument("--model", default=A.WHISPER_MODEL, help="faster-whisper model")
    ap.add_argument("--device", default="auto", help="auto, cpu or cuda")
    ap.add_argument("--matcher", choices=("bm25", "nomic"), default=None,
                    help="Task matcher passed through to the harness. Omit for BM25, unless TMA_MATCHER is set. "
                         "nomic stops if Ollama nomic-embed-text is unavailable (no BM25 fallback).")
    a = ap.parse_args(argv)
    systems = tuple(s.strip() for s in a.systems.split(",") if s.strip())
    if not systems or any(s not in SYSTEMS for s in systems):
        ap.error(f"--systems must be taken from {', '.join(SYSTEMS)}")
    try:
        from app.match.select import use_matcher, validate_requested_matcher
        validate_requested_matcher(a.matcher)
    except ValueError as exc:
        ap.error(str(exc))
    from app.match.nomic import NomicMatcherError

    with use_matcher(a.matcher):
        try:
            return _run(a, systems)
        except NomicMatcherError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1


def _run(a, systems: tuple[str, ...]) -> int:
    a.out.mkdir(parents=True, exist_ok=True)
    env_file = a.out / "environment.json"
    env = environment(a.model, a.device)
    env["audio_from"] = str(a.audio_from) if a.audio_from else None
    from app.match.select import NOMIC, selected_matcher
    if selected_matcher() == NOMIC:
        env["matcher"] = "nomic-embed-text"
    history = json.loads(env_file.read_text(encoding="utf-8")) if env_file.is_file() else []
    started = time.monotonic()

    def record_time(finished: bool = False) -> None:
        """One entry per start, with its wall-clock seconds so far: the 30-hour cap of contract field 6 is for the
        whole test run, so this time is added to the held-out runner's elapsed time."""
        env["elapsed_seconds"] = round(time.monotonic() - started, 1)
        env["finished"] = finished
        env_file.write_text(json.dumps(history + [env], indent=2) + "\n", encoding="utf-8")

    record_time()
    synth, transcribe = None, None
    projects = []
    for project in a.projects:
        pid = project_id(project)
        projects.append((pid, project.resolve().name))
        reuse = a.audio_from and tracks_in(a.audio_from, pid)
        if synth is None and not reuse and not (a.out / "audio" / pid / "source.json").is_file():
            synth = A.kokoro_synth()
        if transcribe is None and not (a.out / "stt" / pid / "audio_condition.json").is_file():
            transcribe = A.whisper_transcriber(a.model, a.device)
        run_project(project, a.out, systems=systems, n_repeats=a.repeats,
                    conditions=("audio",) if a.skip_written else CONDITIONS, synth=synth, transcribe=transcribe,
                    audio_from=a.audio_from, stt_label=f"faster-whisper {a.model}")
        record_time()
    result = summarize(a.out, projects)
    result["elapsed_seconds_all_starts"] = round(sum(e.get("elapsed_seconds") or 0 for e in history)
                                                 + time.monotonic() - started, 1)
    record_time(finished=True)
    (a.out / "summary.json").write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    (a.out / "summary.md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
