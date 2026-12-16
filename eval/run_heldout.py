"""Run the held-out evaluation the contract describes, then write the comparison tables.

    uv run python eval/run_heldout.py PROJECT [PROJECT ...] --out runs/heldout
    uv run python eval/run_heldout.py PROJECT --out runs/heldout --audio
    uv run python eval/run_heldout.py PROJECT --tracks path/to/tracks --out runs/heldout
    uv run python eval/run_heldout.py --dry-plan PROJECT --out runs/heldout --audio

Text condition, every project (contract fields 2 and 5):

- agent and B2, reset-to-gold and carry-forward, three repeats each
- B1, both modes, one repeat (it is deterministic)
- ablations A1, A2, A3, reset-to-gold only, three repeats each

Audio condition, when per-speaker tracks are given (design §6.6): speech to text with the existing
`datagen.audio stt` step (faster-whisper, one track per speaker; the speaker name is the file name; the mixed
meeting wav is not used), then the agent, B1 and B2 in carry-forward. `--audio-full` runs the text matrix on
the transcribed project as well.

Nothing here changes prompts, config, or the scorer. The harness applies the frozen settings. This runner
records the code commit, the model, and the wall-clock time of every meeting, and flags a meeting that passes
the contract's 5 minutes. The agent loop still stops each hard case at its own 5-minute budget; that limit is
not a per-meeting stop, and this runner does not change it.

A finished slot (scores.json and a matching run record) is skipped, so the same command resumes. A project
that fails is recorded in failures.json and the other projects continue. The process exits 1 when anything failed.

`--max-hours` (default 30, the contract's whole-run cap) stops the runner starting new runs once wall-clock
time reaches the cap. Elapsed time is the sum of this command and earlier invocations on the same `--out`
folder. Runs that were not started are written as "not measured", never as zero (`not_measured.json`).
`--max-hours 0` disables the cap. A sample run finishes in seconds, so the default does not cut it. The
design's reduction (ablations 3 repeats to 1, audio 3 to 1, B2 3 to 2) is not applied inside the loop: the
operator passes `--repeats` and `--configs`, and the manifest logs that choice.

`--deny-approvals` is off by default. It is the development-only denied-approval check (`eval/denial.py`),
not part of the held-out matrix. A denial run is a different slot from an approve-all run, so a resume does
not reuse one for the other.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.transcript import find_agent_inputs  # noqa: E402
from eval.compare import condition_report, markdown  # noqa: E402
from eval.denial import DenialPolicy  # noqa: E402
from eval.harness import model_identity, run_trial  # noqa: E402

MEETING_TIME_LIMIT_S = 300
DEFAULT_MAX_HOURS = 30
REDUCTION_NOTE = (
    "Whole-run wall-clock cap is --max-hours (default 30; 0 disables it). "
    "When elapsed time reaches the cap, new runs are not started and are recorded as "
    "\"not measured\", never zero. Finished slots are kept, so the same command resumes. "
    "The design's reduction rule is applied by the operator with --repeats and --configs, "
    "and this manifest logs that choice: ablations 3 repeats to 1 "
    "(--repeats 1 --configs a1,a2,a3), audio 3 to 1 (--repeats 1 --audio --configs agent,b2), "
    "B2 3 to 2 (--repeats 2 --configs b2). B1 stays one run."
)
AGENT_MAX_CALLS = 25
AGENT_MAX_TOKENS = 40_000
B2_MAX_CALLS = 2
B2_MAX_TOKENS = 30_000
TIME_LIMIT_NOTE = (
    "Contract field 6 limits a meeting to 5 minutes (300 seconds), 25 calls and 40,000 tokens "
    "(B2: 2 calls and 30,000 tokens). Wall-clock seconds in this report are the whole meeting. "
    "The agent loop still applies config time_budget_seconds (300) to each hard case, not to the meeting; "
    "this runner measures the meeting and does not change that limit. "
    "A count that was not stored is \"not measured\", never zero. B1 makes no model call, so its calls and tokens are 0."
)

_CONFIG_ALIASES = {
    "a1": "agent_a1", "no_agent": "agent_a1",
    "a2": "agent_a2", "no_search": "agent_a2",
    "a3": "agent_a3", "no_clarification": "agent_a3",
}


@dataclass(frozen=True)
class RunSpec:
    configuration: str
    mode: str
    repeats: int


def text_plan(repeats: int = 3) -> list[RunSpec]:
    """The transcript-condition matrix. B1 stays one run; ablations stay reset-to-gold."""
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    return [
        RunSpec("agent", "reset", repeats),
        RunSpec("agent", "carry", repeats),
        RunSpec("b1", "reset", 1),
        RunSpec("b1", "carry", 1),
        RunSpec("b2", "reset", repeats),
        RunSpec("b2", "carry", repeats),
        RunSpec("agent_a1", "reset", repeats),
        RunSpec("agent_a2", "reset", repeats),
        RunSpec("agent_a3", "reset", repeats),
    ]


def audio_plan(repeats: int = 3, *, full: bool = False) -> list[RunSpec]:
    """Speech-to-text condition. The design's plan is the full agent, carry-forward, three repeats.

    B1 and B2 are included in carry-forward so the audio numbers sit next to the same baselines.
    `full` runs the transcript matrix on the transcribed project instead.
    """
    if full:
        return text_plan(repeats)
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    return [
        RunSpec("agent", "carry", repeats),
        RunSpec("b1", "carry", 1),
        RunSpec("b2", "carry", repeats),
    ]


def select_plan(plan: list[RunSpec], configs: list[str] | None) -> list[RunSpec]:
    if not configs:
        return list(plan)
    wanted = set()
    for name in configs:
        key = name.strip().lower().replace("-", "_")
        wanted.add(_CONFIG_ALIASES.get(key, key))
    known = {spec.configuration for spec in text_plan()}
    unknown = {name for name in wanted if name not in known}
    if unknown:
        raise ValueError(f"unknown configuration {sorted(unknown)}; use agent, b1, b2, a1, a2, a3")
    return [spec for spec in plan if spec.configuration in wanted]


def limits_for(configuration: str) -> tuple[int, int]:
    """(call limit, token limit) for the contract's per-meeting budget. B1's zeros are real."""
    if configuration == "b1":
        return 0, 0
    if configuration == "b2":
        return B2_MAX_CALLS, B2_MAX_TOKENS
    return AGENT_MAX_CALLS, AGENT_MAX_TOKENS


def _usage_number(pipeline: dict, *keys):
    for key in keys:
        value = pipeline.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return None


def assess_meeting(meeting: dict, configuration: str) -> dict:
    """One meeting against the contract budget. Missing model counts stay 'not measured'."""
    call_limit, token_limit = limits_for(configuration)
    seconds = meeting.get("seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        over_time: bool | str = "not measured"
        seconds_out: float | str = "not measured"
    else:
        seconds_out = seconds
        over_time = seconds > MEETING_TIME_LIMIT_S
    pipeline = meeting.get("pipeline") or {}
    if configuration == "b1":
        calls: int | str = 0
        tokens: int | str = 0
        over_calls: bool | str = False
        over_tokens: bool | str = False
    else:
        calls_n = _usage_number(pipeline, "calls", "b2_calls")
        prompt = _usage_number(pipeline, "prompt_tokens")
        output = _usage_number(pipeline, "output_tokens")
        tokens_n = prompt + output if prompt is not None and output is not None else None
        calls = calls_n if calls_n is not None else "not measured"
        tokens = tokens_n if tokens_n is not None else "not measured"
        over_calls = calls_n > call_limit if calls_n is not None else "not measured"
        over_tokens = tokens_n > token_limit if tokens_n is not None else "not measured"
    return {
        "meeting": meeting.get("meeting"),
        "seconds": seconds_out,
        "over_time_limit": over_time,
        "calls": calls,
        "tokens": tokens,
        "call_limit": call_limit,
        "token_limit": token_limit,
        "over_call_limit": over_calls,
        "over_token_limit": over_tokens,
        "time_limit_seconds": MEETING_TIME_LIMIT_S,
    }


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def word_error_rate(reference: str, hypothesis: str) -> float | None:
    """Word error rate, case and punctuation ignored. None when the reference has no words."""
    ref, hyp = _words(reference), _words(hypothesis)
    if not ref:
        return None
    previous = list(range(len(hyp) + 1))
    for i, left in enumerate(ref, start=1):
        current = [i]
        for j, right in enumerate(hyp, start=1):
            cost = 0 if left == right else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return round(previous[-1] / len(ref), 3)


def _transcript(project: Path, meeting_no: int) -> str | None:
    try:
        inputs = find_agent_inputs(project)
    except FileNotFoundError:
        return None
    path = inputs / f"meeting_{meeting_no:02d}.transcript.txt"
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


def audio_quality(source: Path, transcribed: Path) -> dict:
    """Word error rate and events whose evidence was lost, from the stt report. Not a change-F1 score."""
    report_path = transcribed / "audio_condition.json"
    if not report_path.is_file():
        return {"project": source.name, "word_error_rate_mean": "not measured", "events_without_evidence": [],
                "meetings": [], "stt": "not measured"}
    report = json.loads(report_path.read_text(encoding="utf-8"))
    meetings = []
    lost: list[str] = []
    for item in report.get("meetings") or []:
        number = int(item["meeting"])
        ref = _transcript(source, number)
        hyp = _transcript(transcribed, number)
        if ref is None or hyp is None:
            wer: float | str = "not measured"
        else:
            rate = word_error_rate(ref, hyp)
            wer = rate if rate is not None else "not measured"
        missing = list(item.get("events_without_evidence") or [])
        lost.extend(missing)
        meetings.append({"meeting": number, "word_error_rate": wer, "events_without_evidence": missing,
                         "original_lines": item.get("original_lines"), "audio_lines": item.get("audio_lines")})
    rates = [m["word_error_rate"] for m in meetings if isinstance(m["word_error_rate"], float)]
    return {
        "project": source.name,
        "stt": report.get("stt") or "not measured",
        "meetings": meetings,
        "events_without_evidence": lost,
        "word_error_rate_mean": round(sum(rates) / len(rates), 3) if rates else "not measured",
    }


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def code_identity() -> dict:
    commit = _git("rev-parse", "HEAD")
    dirty = _git("status", "--porcelain")
    return {
        "git_commit": commit or "not recorded",
        "uncommitted_changes": bool(dirty) if dirty is not None else "not measured",
    }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _denial_matches(record: dict, denial: DenialPolicy | None) -> bool:
    """An approve-all slot and a denial slot are different runs of the same configuration."""
    stored = record.get("denial") or {}
    if denial is None or not denial.enabled:
        return not stored.get("enabled")
    return (stored.get("enabled") is True and stored.get("seed") == denial.seed
            and stored.get("rate") == denial.rate)


def _completed(rep_dir: Path, project_name: str, configuration: str, mode: str,
               denial: DenialPolicy | None = None) -> Path | None:
    if not rep_dir.is_dir():
        return None
    for folder in sorted(p for p in rep_dir.iterdir() if p.is_dir()):
        record_path, scores_path = folder / "run_record.json", folder / "scores.json"
        if not (record_path.is_file() and scores_path.is_file()):
            continue
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if (record.get("project") == project_name and record.get("configuration") == configuration
                and record.get("mode") == mode and _denial_matches(record, denial)):
            return folder
    return None


def tracks_for(project: Path, explicit: dict[str, Path], auto: bool) -> Path | None:
    """Per-speaker tracks for one project. The mixed meeting wav is never chosen."""
    chosen = explicit.get(project.name)
    if chosen is None and auto:
        candidate = project / "audio" / "tracks"
        if candidate.is_dir() and any(p.is_dir() and p.name.startswith("meeting_") for p in candidate.iterdir()):
            chosen = candidate
    return chosen


def ensure_stt(project: Path, tracks: Path, dest: Path, *, model: str, device: str, transcribe=None, say=print) -> str:
    """Build the audio project, or reuse one that already has audio_condition.json. Returns 'reused' or 'transcribed'."""
    if (dest / "audio_condition.json").is_file():
        say(f"speech to text already done: {dest}")
        return "reused"
    if dest.exists():
        raise RuntimeError(f"{dest} exists without audio_condition.json; remove that folder to transcribe again")
    from datagen.audio import stt_project, whisper_transcriber
    fn = transcribe or whisper_transcriber(model, device)
    say(f"speech to text: {tracks} -> {dest} ({model}, {device})")
    stt_project(tracks, project, dest, transcribe=fn, stt_label=f"faster-whisper {model}", say=say)
    return "transcribed"


def _run_slot(project: Path, rep_dir: Path, spec: RunSpec, repeat: int, *, client, say,
              denial: DenialPolicy | None = None) -> tuple[Path, bool]:
    done = _completed(rep_dir, project.name, spec.configuration, spec.mode, denial)
    if done is not None:
        say(f"skip {project.name} rep {repeat} {spec.configuration} {spec.mode}: {done.name}")
        return done, True
    say(f"run {project.name} rep {repeat} {spec.configuration} {spec.mode}")
    folder = run_trial(project, spec.configuration, spec.mode, out_root=rep_dir, client=client, say=say,
                       denial=denial)
    return folder, False


def _budget_from_run(folder: Path, *, condition: str, repeat: int, source: str) -> list[dict]:
    scores = json.loads((folder / "scores.json").read_text(encoding="utf-8"))
    record = json.loads((folder / "run_record.json").read_text(encoding="utf-8"))
    configuration = str(record.get("configuration") or "")
    rows = []
    for meeting in scores.get("meetings") or []:
        item = assess_meeting(meeting, configuration)
        item.update({
            "condition": condition,
            "source_project": source,
            "project": record.get("project"),
            "configuration": configuration,
            "mode": record.get("mode"),
            "repeat": repeat,
            "run": str(folder),
            "commit": (record.get("code") or {}).get("git_commit") or "not recorded",
            "model": (record.get("model") or {}).get("model") or "none",
        })
        rows.append(item)
    return rows


def _scan_budget(out: Path) -> list[dict]:
    rows = []
    for condition in ("text", "audio"):
        root = out / condition
        if not root.is_dir():
            continue
        for rep_dir in sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("rep")):
            try:
                repeat = int(rep_dir.name.removeprefix("rep"))
            except ValueError:
                continue
            for folder in sorted(p for p in rep_dir.iterdir() if p.is_dir()):
                if not ((folder / "scores.json").is_file() and (folder / "run_record.json").is_file()):
                    continue
                record = json.loads((folder / "run_record.json").read_text(encoding="utf-8"))
                source = Path(str(record.get("project_path") or record.get("project") or "")).name
                rows.extend(_budget_from_run(folder, condition=condition, repeat=repeat, source=source))
    return rows


def _prior_elapsed(out: Path) -> tuple[float, list]:
    """Cumulative wall-clock seconds already recorded on this output folder, and the invocation log."""
    path = out / "manifest.json"
    if not path.is_file():
        return 0.0, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0.0, []
    elapsed = data.get("elapsed_seconds")
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or elapsed < 0:
        elapsed = 0.0
    invocations = data.get("invocations")
    if not isinstance(invocations, list):
        invocations = []
    return float(elapsed), list(invocations)


def _not_measured_row(project: str, condition: str, spec: RunSpec, repeat: int) -> dict:
    return {
        "project": project,
        "condition": condition,
        "configuration": spec.configuration,
        "mode": spec.mode,
        "repeat": repeat,
        "status": "not measured",
        "f1": "not measured",
        "reason": "wall-clock cap",
    }


def run_heldout(
    projects: list[Path],
    out: Path,
    *,
    repeats: int = 3,
    configs: list[str] | None = None,
    audio: bool = False,
    tracks: dict[str, Path] | None = None,
    audio_full: bool = False,
    whisper_model: str = "small.en",
    whisper_device: str = "auto",
    client=None,
    transcribe=None,
    say=print,
    deny_approvals: bool = False,
    denial_seed: int = 42,
    denial_rate: float = 0.2,
    max_hours: float = DEFAULT_MAX_HOURS,
    clock=None,
) -> int:
    """Run the contract matrix. Returns 0 when every slot finished or the cap stopped new ones, 1 when any project failed."""
    if isinstance(max_hours, bool) or not isinstance(max_hours, (int, float)):
        raise ValueError("max_hours must be a number of hours; 0 disables the cap")
    if max_hours < 0:
        raise ValueError("max_hours must be >= 0; 0 disables the cap")
    projects = [p.resolve() for p in projects]
    if not projects:
        raise ValueError("give at least one project folder")
    denial = DenialPolicy(denial_seed, denial_rate) if deny_approvals else None
    out.mkdir(parents=True, exist_ok=True)
    prior, invocations = _prior_elapsed(out)
    clock = clock or time.monotonic
    origin = clock()
    limit_s = None if max_hours == 0 else float(max_hours) * 3600

    def elapsed() -> float:
        return prior + max(0.0, clock() - origin)

    def over_cap() -> bool:
        return limit_s is not None and elapsed() >= limit_s
    explicit = {name: path.resolve() for name, path in (tracks or {}).items()}
    text_specs = select_plan(text_plan(repeats), configs)
    audio_specs = select_plan(audio_plan(repeats, full=audio_full), configs)
    failures: list[dict] = []
    not_measured: list[dict] = []
    cap_reached = False
    invocation = {
        "started_at": _now(),
        "repeats": repeats,
        "configs": configs if configs else "all",
        "max_hours": max_hours,
        "audio": audio or bool(explicit),
    }
    invocations = [*invocations, invocation]
    manifest = {
        "started_at": invocation["started_at"],
        "code": code_identity(),
        # Configured model name only. A live run_record.json stores the digest; the finished manifest copies it.
        "model": model_identity("agent", "mock"),
        "repeats": repeats,
        "configs": invocation["configs"],
        "max_hours": max_hours,
        "elapsed_seconds": round(elapsed(), 3),
        "cap_reached": False,
        "reduction_note": REDUCTION_NOTE,
        "time_limit_seconds": MEETING_TIME_LIMIT_S,
        "time_limit_note": TIME_LIMIT_NOTE,
        "projects": [str(p) for p in projects],
        "plan": {"text": [asdict(s) for s in text_specs], "audio": [asdict(s) for s in audio_specs]},
        "audio": audio or bool(explicit),
        "audio_full": audio_full,
        "invocations": invocations,
        "not_measured": [],
    }
    if denial is not None:
        manifest["denial"] = {"enabled": True, "seed": denial.seed, "rate": denial.rate}

    def publish() -> None:
        manifest["elapsed_seconds"] = round(elapsed(), 3)
        manifest["cap_reached"] = cap_reached
        manifest["not_measured"] = list(not_measured)
        invocation["elapsed_seconds"] = round(max(0.0, elapsed() - prior), 3)
        invocation["cap_reached"] = cap_reached
        _write(out / "manifest.json", manifest)
        _write(out / "not_measured.json", not_measured)

    publish()

    def mark_not_measured(project_name: str, condition: str, spec: RunSpec, repeat: int) -> None:
        nonlocal cap_reached
        cap_reached = True
        not_measured.append(_not_measured_row(project_name, condition, spec, repeat))
        say(f"not measured {project_name} rep {repeat} {spec.configuration} {spec.mode}: wall-clock cap")
        publish()

    def start_slot(project: Path, rep_dir: Path, spec: RunSpec, repeat: int, condition: str) -> None:
        done = _completed(rep_dir, project.name, spec.configuration, spec.mode, denial)
        if done is not None:
            say(f"skip {project.name} rep {repeat} {spec.configuration} {spec.mode}: {done.name}")
            return
        if over_cap():
            mark_not_measured(project.name, condition, spec, repeat)
            return
        try:
            _run_slot(project, rep_dir, spec, repeat, client=client, say=say, denial=denial)
        except (Exception, SystemExit) as exc:
            fail(project.name, condition, traceback.format_exc(), configuration=spec.configuration,
                 mode=spec.mode, repeat=repeat, error_type=type(exc).__name__)
        publish()

    def fail(project: str, condition: str, message: str, **extra) -> None:
        item = {"project": project, "condition": condition, "error": message, **extra}
        failures.append(item)
        _write(out / "failures.json", failures)
        say(f"FAILED {project} {condition}: {message.splitlines()[-1] if message else message}")

    for project in projects:
        if not project.is_dir():
            fail(project.name, "text", f"project folder does not exist: {project}")
            continue
        for spec in text_specs:
            for repeat in range(1, spec.repeats + 1):
                start_slot(project, out / "text" / f"rep{repeat}", spec, repeat, "text")
        tracks_path = tracks_for(project, explicit, auto=audio or bool(explicit))
        if tracks_path is None:
            if explicit or audio:
                say(f"no per-speaker tracks for {project.name}; audio condition skipped")
            continue
        if not audio_specs:
            say(f"audio tracks for {project.name} left unused; the selected configurations are not in the audio plan")
            continue
        dest = out / "audio_projects" / project.name
        if over_cap():
            for spec in audio_specs:
                for repeat in range(1, spec.repeats + 1):
                    start_slot(dest, out / "audio" / f"rep{repeat}", spec, repeat, "audio")
            continue
        try:
            ensure_stt(project, tracks_path, dest, model=whisper_model, device=whisper_device,
                       transcribe=transcribe, say=say)
            quality = audio_quality(project, dest)
            _write(out / "audio_quality" / f"{project.name}.json", quality)
        except (Exception, SystemExit) as exc:
            fail(project.name, "audio", traceback.format_exc(), step="stt", error_type=type(exc).__name__)
            continue
        for spec in audio_specs:
            for repeat in range(1, spec.repeats + 1):
                start_slot(dest, out / "audio" / f"rep{repeat}", spec, repeat, "audio")

    compare_dir = out / "compare"
    compare_dir.mkdir(parents=True, exist_ok=True)
    for condition in ("text", "audio"):
        root = out / condition
        rep_dirs = sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("rep")) if root.is_dir() else []
        text = condition_report(rep_dirs)
        held = [row for row in not_measured if row["condition"] == condition]
        if held:
            text += ("\nNot measured (wall-clock cap reached before these runs started; not zero):\n\n"
                     + markdown(held))
        (compare_dir / f"{condition}.md").write_text(text, encoding="utf-8")
        say(f"wrote {compare_dir / f'{condition}.md'}")
    budget = {
        "time_limit_seconds": MEETING_TIME_LIMIT_S,
        "note": TIME_LIMIT_NOTE,
        "max_hours": max_hours,
        "elapsed_seconds": round(elapsed(), 3),
        "cap_reached": cap_reached,
        "meetings": _scan_budget(out),
    }
    over = [m for m in budget["meetings"] if m["over_time_limit"] is True]
    budget["meetings_over_time_limit"] = len(over)
    _write(out / "budget.json", budget)
    _write(out / "failures.json", failures)
    manifest["finished_at"] = _now()
    invocation["finished_at"] = manifest["finished_at"]
    manifest["failures"] = len(failures)
    manifest["meetings_over_time_limit"] = len(over)
    recorded = _recorded_model(out)
    if recorded:
        manifest["model"] = recorded
    publish()
    return 1 if failures else 0


def _recorded_model(out: Path) -> dict | None:
    """Model block from the first run record, including the digest a live run stored."""
    if not out.is_dir():
        return None
    for path in sorted(out.rglob("run_record.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        model = record.get("model")
        if isinstance(model, dict) and model.get("model"):
            return model
    return None


def _parse_tracks(items: list[str], projects: list[Path]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for item in items:
        if "=" in item:
            name, raw = item.split("=", 1)
            name = name.strip()
            if not name or not raw.strip():
                raise SystemExit(f"--tracks {item!r} must be PROJECT=DIR")
            found[name] = Path(raw.strip())
            continue
        if len(projects) != 1:
            raise SystemExit("--tracks DIR is only allowed with one project; use PROJECT=DIR for each")
        found[projects[0].name] = Path(item)
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the held-out evaluation (text, and audio when tracks are given) and compare.")
    ap.add_argument("projects", type=Path, nargs="+", help="project folders with agent_inputs/ and answer_keys/")
    ap.add_argument("--out", type=Path, required=True, help="output folder (created if needed); rerunning resumes")
    ap.add_argument("--repeats", type=int, default=3, help="repeats for the agent, B2 and the ablations (B1 stays 1)")
    ap.add_argument("--max-hours", type=float, default=DEFAULT_MAX_HOURS,
                    help="stop starting new runs after this many hours of wall-clock time "
                         "(default 30, the contract's whole-run cap; 0 disables it). "
                         "Runs not started are \"not measured\", never zero. Finished slots are kept")
    ap.add_argument("--configs", default="",
                    help="subset, comma-separated: agent, b1, b2, a1, a2, a3. Default: the full contract matrix")
    ap.add_argument("--audio", action="store_true",
                    help="also run the audio condition when <project>/audio/tracks/meeting_XX/ exists")
    ap.add_argument("--tracks", action="append", default=[],
                    help="per-speaker tracks: DIR with one project, or PROJECT=DIR. Not the mixed meeting wav")
    ap.add_argument("--audio-full", action="store_true",
                    help="run the full text matrix on the transcribed project (default: agent, B1, B2, carry-forward)")
    ap.add_argument("--whisper-model", default="small.en")
    ap.add_argument("--whisper-device", default="auto", help="auto, cpu or cuda")
    ap.add_argument("--dry-plan", action="store_true", help="print the matrix and exit; no model call and no scoring")
    ap.add_argument("--deny-approvals", action="store_true",
                    help="development only: deny a fixed fraction of valid proposals. Off by default, and not part "
                         "of the held-out matrix")
    ap.add_argument("--denial-seed", type=int, default=42)
    ap.add_argument("--denial-rate", type=float, default=0.2)
    a = ap.parse_args(argv)
    configs = [part for part in a.configs.split(",") if part.strip()] or None
    try:
        tracks = _parse_tracks(a.tracks, a.projects)
        text_specs = select_plan(text_plan(a.repeats), configs)
        audio_specs = select_plan(audio_plan(a.repeats, full=a.audio_full), configs)
    except (SystemExit, ValueError) as exc:
        if isinstance(exc, SystemExit):
            raise
        ap.error(str(exc))
    if a.dry_plan:
        preview = []
        for project in a.projects:
            chosen = tracks_for(project, {name: path for name, path in tracks.items()}, auto=a.audio or bool(tracks))
            preview.append({
                "project": str(project),
                "text": [asdict(s) for s in text_specs],
                "audio_tracks": str(chosen) if chosen else None,
                "audio": [asdict(s) for s in audio_specs] if chosen else [],
                "max_hours": a.max_hours,
            })
        print(json.dumps(preview, indent=2))
        return 0
    if a.max_hours < 0:
        ap.error("max-hours must be >= 0; 0 disables the cap")
    if a.deny_approvals:
        try:
            DenialPolicy(a.denial_seed, a.denial_rate)
        except ValueError as exc:
            ap.error(str(exc))
    return run_heldout(
        a.projects, a.out, repeats=a.repeats, configs=configs, audio=a.audio, tracks=tracks,
        audio_full=a.audio_full, whisper_model=a.whisper_model, whisper_device=a.whisper_device,
        deny_approvals=a.deny_approvals, denial_seed=a.denial_seed, denial_rate=a.denial_rate,
        max_hours=a.max_hours,
    )


if __name__ == "__main__":
    raise SystemExit(main())
