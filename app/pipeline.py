"""Preview extract → match → route → agent for one meeting.

Clear cases keep the route proposal. Hard cases go through the read-only
agent. The printed JSON has `proposals` (both kinds, in candidate order) and
`agent_decisions` (the step trace). Nothing here is approved, and nothing is
written to the task list.

Without `--db` the task list comes from a `--tasks` JSON file and the agent
reads the transcripts on disk. With `--db` the meeting is stored in the
project's append-only SQLite database, the task list is read from it, the
agent reads it through `SqliteMemory`, and cases, proposals and a run record
are stored. `--tasks` with `--db` seeds an empty task list.

    uv run python -m app.pipeline samples/demo --meeting 1
    uv run python -m app.pipeline samples/demo --meeting 3 --tasks tasks.json
    uv run python -m app.pipeline samples/demo --meeting 3 --db data/demo/run1/memory.sqlite

`--system b1` runs baseline B1 instead (`eval/b1.py`, the same B1 the
evaluation harness scores): fixed rules read the meeting as a conversation, no
LLM; match and route are the same; B1 has no agent, so a hard case gets a
proposal on the top BM25 task only when the task was merely unclear. Output
and storage are the same, so the agent and B1 can be compared run for run.

    uv run python -m app.pipeline samples/demo --meeting 3 --system b1 --db data/demo/b1/memory.sqlite

`--system b2` runs baseline B2: one prompt with the task list and every
meeting so far (`app/baseline/b2.py`, `prompts/b2.md`). No match, route or
agent; the model picks task ids itself. Its proposals go to the same store,
validator and review list.

Ollama is used only for `--system agent` and only when no client is injected.
Set AGENT_MODEL in .env (qwen3:8b). If extraction fails, the process exits 1
so the meeting controller can fall back to the B1 rules.

``--ablation`` turns off one part of the agent (evaluation contract A1-A3).
It applies only to ``--system agent``. With no ablation the full agent runs.

    uv run python -m app.pipeline samples/demo --meeting 3 --ablation a1 --tasks tasks.json
    uv run python -m app.pipeline samples/demo --meeting 3 --ablation no_search --tasks tasks.json
    uv run python -m app.pipeline samples/demo --meeting 3 --ablation no_clarification --tasks tasks.json

``--matcher nomic`` (or ``TMA_MATCHER=nomic``) ranks open tasks with
``nomic-embed-text`` instead of BM25. The default, with neither set, is BM25.
If Ollama or that model is missing, the process stops and does not fall back
to BM25. See ``docs/matcher_bm25_vs_nomic.md``.

Stage lines go to stderr (`extract...`, `agent case 1/2 step 1...`).
Stdout stays the preview JSON.

``--trace path.jsonl`` appends a live JSONL trace as the run happens.
With ``--db`` and no ``--trace``, the file is written next to the database
(``memory.<run-id>.jsonl``). See docs/tracing.md.
"""

import argparse
import json
import sys
import time
from pathlib import Path

from pydantic import TypeAdapter

from app.agent import DemoMemory, MemoryReader, resolve_hard_cases
from app.agent.ablation import (
    ablation_label,
    clarification_enabled,
    normalize_ablation,
    skips_agent_loop,
)
from app.agent.memory import SimulatedClarification, clarifications_from_file
from app.baseline import B2Error, run_b2
from app.extract import ExtractionError, LLMClient, extract_candidates, ollama_client_from_env
from app.extract.client import usage_summary
from app.match import match_candidates
from app.match.nomic import EXIT_UNAVAILABLE, NomicMatcherError
from app.match.select import NOMIC, selected_matcher, use_matcher, validate_requested_matcher
from app.route import promote_unassigned_creates, route_candidates
from app.schemas import (
    AgentDecision,
    MeetingPreview,
    MeetingTranscript,
    ProposedUpdate,
    RouteKind,
    RoutingDecision,
    TaskRecord,
    TeamProfile,
)
from app.store import SqliteMemory, StoreError
from app.store.session import (
    default_run_id,
    open_or_create,
    prepare_meeting,
    record_failure,
    record_preview,
)
from app.trace.recorder import LiveTracer, activated, client_model, elapsed_ms, token_usage, usage_len
from app.trace.recorder import default_trace_path
from app.trace.stages import (
    input_summary,
    trace_extract_attempt,
    trace_extract_failed,
    trace_extract_result,
    trace_ingest,
    trace_matches,
    trace_agent_skipped,
    trace_routes,
    trace_skipped,
    trace_validation,
)
from app.transcript import find_agent_inputs, load_meeting
from eval.b1 import run_b1

_TASKS = TypeAdapter(list[TaskRecord])
SYSTEMS = ("agent", "b1", "b2")


def run_meeting(
    meeting: MeetingTranscript,
    tasks: list[TaskRecord],
    team: TeamProfile,
    client: LLMClient | None,
    *,
    agent_inputs: Path | None = None,
    reader: MemoryReader | None = None,
    clarifications: list[SimulatedClarification] | None = None,
    system: str = "agent",
    history: list[MeetingTranscript] | None = None,
    run_info: dict | None = None,
    ablation: str | None = None,
) -> MeetingPreview:
    """`system` is "agent" (LLM extraction, agent on hard cases), "b1" (rules, no agent)
    or "b2" (one prompt over `history` plus this meeting). B2 fills `run_info` with
    its calls, the meetings it sent or left out, and the changes it dropped.

    `ablation` is `a1` (no agent loop), `a2` (no search), or `a3` (no clarification),
    including the `no_agent` / `no_search` / `no_clarification` aliases. None is the
    full agent. An ablation applies only to the agent system.
    """
    if system not in SYSTEMS:
        raise ValueError(f"unknown system {system!r}; use one of {', '.join(SYSTEMS)}")
    ablation = normalize_ablation(ablation)
    if ablation and system != "agent":
        raise ValueError("ablations apply only to the agent system")
    if run_info is not None and ablation:
        run_info["ablation"] = ablation
        run_info["ablation_name"] = ablation_label(ablation)
    if system == "b2":
        if client is None:
            raise RuntimeError("B2 needs a model client")
        if history is None:
            history = _history_from_disk(agent_inputs, meeting)
        _progress(f"B2: one prompt with {len(history)} earlier meeting(s)...")
        summary = input_summary(meeting, tasks)
        summary["earlier_meetings"] = len(history)
        model = client_model(client)
        started_at = time.monotonic()
        usage_before = usage_len(client)
        trace_extract_attempt(attempt=1, model=model, input_summary=summary, system="prompts/b2.md")
        try:
            result = run_b2(meeting, history, tasks, team, client)
        except B2Error as exc:
            trace_extract_failed(attempt=exc.attempts, error=str(exc), model=model, system="prompts/b2.md")
            tokens = token_usage(client, usage_before)
            trace_extract_result(
                model=model,
                system="prompts/b2.md",
                candidate_count=0,
                attempts=exc.attempts,
                latency_ms=elapsed_ms(started_at),
                prompt_tokens=tokens["prompt_tokens"],
                output_tokens=tokens["output_tokens"],
                input_summary=summary,
                errors=[str(exc)],
                failed=True,
            )
            raise
        if run_info is not None:
            run_info.update(result.info)
        tokens = token_usage(client, usage_before)
        trace_extract_result(
            model=model,
            system="prompts/b2.md",
            candidate_count=len(result.candidates),
            attempts=int(result.info.get("b2_calls") or 1),
            latency_ms=elapsed_ms(started_at),
            prompt_tokens=tokens["prompt_tokens"],
            output_tokens=tokens["output_tokens"],
            input_summary=summary,
            errors=[],
            failed=False,
        )
        trace_skipped("match", "b2 does not score tasks")
        trace_skipped("route", "b2 does not route")
        trace_skipped("agent", "b2 has no agent")
        preview = MeetingPreview(
            project_id=meeting.project_id,
            meeting_no=meeting.meeting_no,
            meeting_date=meeting.meeting_date,
            candidates=result.candidates,
            matches=[],
            decisions=[],
            proposals=result.proposals,
            agent_decisions=[],
        )
        trace_validation(meeting, team, tasks, preview.proposals)
        return preview
    if system == "b1":
        # The one B1 (eval/b1.py): the same rules, match, route and hard-case handling the harness scores.
        _progress("extract (B1 rules)...")
        started_at = time.monotonic()
        preview = run_b1(meeting, tasks, team)
        trace_extract_result(
            model=None,
            system="eval/b1.py",
            candidate_count=len(preview.candidates),
            attempts=1,
            retries=0,
            latency_ms=elapsed_ms(started_at),
            prompt_tokens=None,
            output_tokens=None,
            input_summary=input_summary(meeting, tasks),
            errors=[],
            failed=False,
        )
        trace_matches(preview.matches)
        trace_routes(preview.decisions)
        trace_skipped("agent", "b1 has no agent")
        trace_validation(meeting, team, tasks, preview.proposals)
        return preview
    else:
        if client is None:
            raise RuntimeError("the agent system needs a model client")
        _progress("extract...")
        meeting_usage_start = usage_len(client)
        candidates = extract_candidates(meeting, client, tasks=tasks)
    _progress("match (nomic-embed-text)..." if selected_matcher() == NOMIC else "match...")
    matches = match_candidates(candidates, tasks, meeting.meeting_date)
    trace_matches(matches)
    _progress("route...")
    decisions = route_candidates(meeting, candidates, matches, tasks, team)
    # B1 and A1/A3 keep a null-owner create on the clear path: B1 cannot ask,
    # and with clarification off the null owner is already an acceptable field.
    # The full agent and A2 ask who owns it.
    if system == "agent" and clarification_enabled(ablation):
        decisions = promote_unassigned_creates(candidates, decisions)
    trace_routes(decisions)
    agent_decisions: list[AgentDecision] = []
    if system == "agent" and any(decision.route == RouteKind.hard for decision in decisions):
        if skips_agent_loop(ablation):
            _skip_hard_cases(decisions, ablation)
        else:
            if reader is None:
                if agent_inputs is None:
                    raise RuntimeError("hard cases need agent inputs so the agent can read past meetings")
                reader = DemoMemory.load(
                    agent_inputs,
                    tasks=tasks,
                    team=team,
                    current_meeting=meeting,
                    clarifications=clarifications,
                )
            agent_decisions = resolve_hard_cases(
                meeting=meeting,
                candidates=candidates,
                matches=matches,
                decisions=decisions,
                tasks=tasks,
                team=team,
                client=client,
                reader=reader,
                usage_start=meeting_usage_start,
                ablation=ablation,
            )
    preview = MeetingPreview(
        project_id=meeting.project_id,
        meeting_no=meeting.meeting_no,
        meeting_date=meeting.meeting_date,
        candidates=candidates,
        matches=matches,
        decisions=decisions,
        proposals=_proposals(decisions, agent_decisions),
        agent_decisions=agent_decisions,
    )
    trace_validation(meeting, team, tasks, preview.proposals)
    return preview


def _history_from_disk(agent_inputs: Path | None, meeting: MeetingTranscript) -> list[MeetingTranscript]:
    """Earlier meetings of the project, read from the transcript files."""
    if agent_inputs is None:
        return []
    earlier = []
    for no in range(1, meeting.meeting_no):
        try:
            earlier.append(load_meeting(agent_inputs, no)[0])
        except (OSError, ValueError):
            continue
    return earlier


def load_tasks(path: Path | None) -> list[TaskRecord]:
    if path is None:
        return []
    return _TASKS.validate_json(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None, *, client: LLMClient | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract task changes, route them, and run the agent on hard cases."
    )
    parser.add_argument("project", type=Path, help="samples/demo, or an agent_inputs/<project> directory")
    parser.add_argument("--meeting", type=int, required=True, help="Meeting number, starting at 1")
    parser.add_argument(
        "--tasks",
        type=Path,
        default=None,
        help="JSON list of current TaskRecord rows. Omit only when the list is still empty.",
    )
    parser.add_argument(
        "--transcript-file",
        type=Path,
        default=None,
        help="Replace the meeting file, for example the injected demo transcript.",
    )
    parser.add_argument(
        "--clarifications",
        type=Path,
        default=None,
        help="Optional simulated coordinator answers. Questions with no match return 'no answer'.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Also write the preview JSON to this path.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Project SQLite database (created if missing), e.g. data/demo/run1/memory.sqlite.",
    )
    parser.add_argument(
        "--system",
        choices=SYSTEMS,
        default="agent",
        help="agent: LLM extraction and the agent (default). b1: baseline B1, fixed rules, no LLM. "
        "b2: baseline B2, one prompt over the whole history.",
    )
    parser.add_argument(
        "--ablation",
        default=None,
        help="Agent ablation: a1 or no_agent (hard cases skip the agent loop), "
        "a2 or no_search (search tools removed), a3 or no_clarification "
        "(clarification removed). Default: the full agent. Only with --system agent.",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Run id for the stored run record. Default: <project>-m<meeting>-<UTC time>.",
    )
    parser.add_argument(
        "--trace",
        type=Path,
        default=None,
        help="Append a live JSONL trace. With --db, the default is a file next to the database.",
    )
    parser.add_argument(
        "--matcher",
        choices=("bm25", "nomic"),
        default=None,
        help="Task matcher. Omit for BM25, unless TMA_MATCHER is set. "
        "nomic calls Ollama nomic-embed-text and stops if that model is unavailable "
        "(no BM25 fallback). Not read from config/.",
    )
    args = parser.parse_args(argv)
    try:
        validate_requested_matcher(args.matcher)
    except ValueError as exc:
        parser.error(str(exc))
    with use_matcher(args.matcher):
        return _main_parsed(parser, args, client)


def _main_parsed(
    parser: argparse.ArgumentParser, args: argparse.Namespace, client: LLMClient | None
) -> int:
    _prepare_ablation(parser, args)
    if args.db is not None:
        return _main_with_store(args, client)
    tracer: LiveTracer | None = None
    try:
        agent_inputs = find_agent_inputs(args.project)
        meeting, team = load_meeting(agent_inputs, args.meeting, transcript_file=args.transcript_file)
        tasks = load_tasks(args.tasks)
        clarifications = clarifications_from_file(args.clarifications) if args.clarifications else None
        if client is None and args.system != "b1":
            client = ollama_client_from_env()
        if args.tasks is None:
            print("warning: no task list was passed; matching against an empty list", file=sys.stderr)
        run_id = args.run_id or default_run_id(team.project_id, meeting.meeting_no, args.system)
        tracer = _start_trace(args, project_id=team.project_id, meeting_no=meeting.meeting_no, run_id=run_id)
        with activated(tracer):
            try:
                trace_ingest(meeting, team, tasks)
                preview = run_meeting(
                    meeting,
                    tasks,
                    team,
                    client,
                    agent_inputs=agent_inputs,
                    clarifications=clarifications,
                    system=args.system,
                    ablation=args.ablation,
                )
                _end_trace(tracer, stop_reason="completed")
            except Exception as exc:
                _end_trace(tracer, stop_reason=_failure_stop(exc), detail=str(exc))
                raise
    except NomicMatcherError as exc:
        return _fail_matcher(exc)
    except (ExtractionError, B2Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if isinstance(exc, RuntimeError) else 1
    return _emit(preview, args.out)


def _main_with_store(args: argparse.Namespace, client: LLMClient | None) -> int:
    """The same run, with the project database as memory and record."""
    try:
        agent_inputs = find_agent_inputs(args.project)
        meeting, team = load_meeting(agent_inputs, args.meeting, transcript_file=args.transcript_file)
        seed = load_tasks(args.tasks) if args.tasks is not None else None
        clarifications = clarifications_from_file(args.clarifications) if args.clarifications else None
        store = open_or_create(args.db, team.project_id)
    except (StoreError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    run_id = args.run_id or default_run_id(team.project_id, meeting.meeting_no, args.system)
    started = time.monotonic()
    with store:
        tracer = _start_trace(args, project_id=team.project_id, meeting_no=meeting.meeting_no, run_id=run_id)
        with activated(tracer):
            try:
                tasks, notes = prepare_meeting(store, agent_inputs=agent_inputs, meeting=meeting, team=team, seed=seed)
            except (StoreError, ValueError) as exc:
                _end_trace(tracer, stop_reason="error", detail=str(exc))
                print(f"error: {exc}", file=sys.stderr)
                return 1
            for note in notes:
                _progress(f"db: {note}")
            _progress(f"db: {len(tasks)} current tasks, run {run_id} ({args.system})")
            trace_ingest(meeting, team, tasks)
            try:
                if client is None and args.system != "b1":
                    client = ollama_client_from_env()
                history = [store.meeting(no) for no in store.meeting_numbers() if no < meeting.meeting_no]
                run_info: dict = {}
                calls_before = len(getattr(client, "usage", []))
                with SqliteMemory(args.db, project_id=team.project_id, clarifications=clarifications) as reader:
                    preview = run_meeting(
                        meeting, tasks, team, client, reader=reader, system=args.system,
                        history=history, run_info=run_info, ablation=args.ablation,
                    )
            except NomicMatcherError as exc:
                _end_trace(tracer, stop_reason="error", detail=str(exc))
                print(f"error: {exc}", file=sys.stderr)
                return EXIT_UNAVAILABLE
            except (ExtractionError, B2Error) as exc:
                stop = _failure_stop(exc)
                _end_trace(tracer, stop_reason=stop, detail=str(exc))
                record_failure(
                    store, run_id=run_id, meeting_no=meeting.meeting_no,
                    stop_reason=stop,
                    detail=str(exc), seconds=time.monotonic() - started, system=args.system,
                    raw_output=exc.last_output, trace_path=_trace_path(tracer),
                )
                print(f"error: {exc}", file=sys.stderr)
                return 1
            except (RuntimeError, ValueError, OSError) as exc:
                detail = f"{type(exc).__name__}: {exc}"
                _end_trace(tracer, stop_reason="error", detail=detail)
                record_failure(
                    store, run_id=run_id, meeting_no=meeting.meeting_no, stop_reason="error",
                    detail=detail, seconds=time.monotonic() - started, system=args.system,
                    trace_path=_trace_path(tracer),
                )
                print(f"error: {exc}", file=sys.stderr)
                return 2 if isinstance(exc, RuntimeError) else 1
            if hasattr(client, "usage"):          # real token counts and model time of this meeting's calls
                run_info["model_usage"] = usage_summary(client.usage[calls_before:])
            _end_trace(tracer, stop_reason="completed")
            if tracer is not None:
                run_info["trace_path"] = str(tracer.path)
                run_info["trace_format"] = "jsonl"
            metrics = record_preview(
                store, preview, run_id=run_id, seconds=time.monotonic() - started, system=args.system, extra=run_info
            )
            _progress(
                f"db: stored {len(preview.decisions)} cases, {metrics['proposals']} proposals, "
                f"run record {run_id}"
            )
    return _emit(preview, args.out)


def _fail_matcher(exc: NomicMatcherError) -> int:
    print(f"error: {exc}", file=sys.stderr)
    return EXIT_UNAVAILABLE


def _emit(preview: MeetingPreview, out: Path | None) -> int:
    payload = preview.model_dump(mode="json")
    if out is not None:
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


def _progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _prepare_ablation(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    try:
        args.ablation = normalize_ablation(args.ablation)
    except ValueError as exc:
        parser.error(str(exc))
    if args.ablation and args.system != "agent":
        parser.error("ablations apply only to --system agent")
    if args.ablation:
        _progress(f"ablation {args.ablation} ({ablation_label(args.ablation)})")


def _skip_hard_cases(decisions: list[RoutingDecision], ablation: str | None) -> None:
    """A1: hard cases stay unresolved. Easy proposals are already on the route."""
    label = ablation_label(ablation)
    reason = f"ablation {ablation} ({label}): hard cases do not enter the agent loop"
    _progress(f"agent skipped ({reason})")
    trace_skipped("agent", reason)
    for decision in decisions:
        if decision.route != RouteKind.hard:
            continue
        trace_agent_skipped(
            decision.candidate_index,
            ablation=ablation or "a1",
            reason=reason,
            outcome="unresolved",
        )


def _start_trace(args: argparse.Namespace, *, project_id: str, meeting_no: int, run_id: str) -> LiveTracer | None:
    path = args.trace
    if path is None and args.db is not None:
        path = default_trace_path(args.db, run_id)
    if path is None:
        return None
    tracer = LiveTracer(path, run_id=run_id, project_id=project_id, meeting_no=meeting_no)
    fields: dict = {
        "system": args.system,
        "project_id": project_id,
        "meeting_no": meeting_no,
        "db": None if args.db is None else str(args.db),
    }
    if args.ablation:
        fields["ablation"] = args.ablation
        fields["ablation_name"] = ablation_label(args.ablation)
    tracer.emit("run", "start", **fields)
    _progress(f"trace: {tracer.path}")
    return tracer


def _end_trace(tracer: LiveTracer | None, *, stop_reason: str, detail: str | None = None) -> None:
    if tracer is None:
        return
    tracer.emit("run", "end", stop_reason=stop_reason, detail=detail)


def _trace_path(tracer: LiveTracer | None) -> str | None:
    return None if tracer is None else str(tracer.path)


def _failure_stop(exc: BaseException) -> str:
    if isinstance(exc, B2Error):
        return "b2_failed"
    if isinstance(exc, ExtractionError):
        return "extraction_failed"
    return "error"


def _proposals(decisions: list[RoutingDecision], agent_decisions: list[AgentDecision]) -> list[ProposedUpdate]:
    by_index = {item.candidate_index: item for item in agent_decisions}
    proposals: list[ProposedUpdate] = []
    for decision in decisions:
        if decision.proposal is not None:
            proposals.append(decision.proposal)
            continue
        agent = by_index.get(decision.candidate_index)
        if agent is not None and agent.proposal is not None:
            proposals.append(agent.proposal)
    return proposals


if __name__ == "__main__":
    raise SystemExit(main())
