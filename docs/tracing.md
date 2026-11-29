# Execution traces

Lecture 9, slides 27–29. A trace is written **as the run happens**. It is not
rebuilt at the end. It is separate from the approval record and from the
evaluation record.

| Record | Where it lives | What it is |
|--------|----------------|------------|
| Execution trace | JSONL file (`--trace`, or next to the database) | Steps, tool calls, inputs, scores, decisions, latency, tokens |
| Approval record | `reviews` in SQLite | The coordinator's approve or reject, after the trace |
| Evaluation record | `eval/` run folder | Scores for a finished configuration. Not this file |

`run_records` is unchanged. A finished or failed run stores `trace_path` and
`trace_format` inside `metrics_json`, and the agent steps stay in `trace_json`
as before. The schema version is still 1.

## What gets written

Each line is one JSON object. `emit` flushes and fsyncs that line before it
returns, so a crash or a timeout keeps every event that finished. The viewer
still prints those lines if the last line was torn.

Stages, in order:

| Stage | What a line records |
|-------|---------------------|
| `ingest` | Meeting number, how many team members, how many tasks were read |
| `extract` | Model, prompt file, input summary, candidate count, attempts, retries, errors, latency, Ollama token counts |
| `match` | Every BM25 score for that candidate, not only the winner |
| `route` | `clear` (shown as easy) or `hard`, and the exact reasons |
| `agent` | Tool name, arguments, observation summary, validity, whether the call ran, latency, tokens, then the outcome |
| `validate` | `valid` / `invalid` / `blocked`, and which rules fired |
| `review` | approve / reject / skip, who decided, which proposal and version |
| `commit` | Whether a new task version was written, or the change was not committed |
| `run` | Start, and the stop reason (`completed`, `error`, `extraction_failed`, `b2_failed`) |

Token counts are the ones Ollama reports (`prompt_eval_count`, `eval_count`),
already stored on `OllamaClient.usage`. A fake client with no usage leaves
them null.

B1 records the rules extractor instead of a model. B2 records its one prompt
and notes that match, route, and the agent did not run.

## How to read a run

```bash
uv run python -m app.pipeline samples/demo --meeting 3 --db data/demo/run1/memory.sqlite --tasks samples/demo/tasks_before_meeting_03.json

uv run python -m app.trace data/demo/run1/memory.r3.jsonl
uv run python -m app.trace --db data/demo/run1/memory.sqlite --run-id <run-id>
```

With `--db` and no `--trace`, the file is `<db-stem>.<run-id>.jsonl` beside
the database. Review appends to that same file when the run record points at
it (`python -m app.review <db> --meeting 3`). Pass `--trace` to either command
to choose the path.

The viewer prints the run in order: what was read, the scores, the route and
its reasons, the proposal and its version, the coordinator's decision, and
whether commit wrote a version. The first line is the stop reason. A case that
stopped for `no_progress` or `budget_exhausted` is called out, so it is not
mistaken for a normal `propose_update`.

The meeting can still finish (`stop_reason: completed`) after one hard case
escalates. The case line carries `no_progress` or `budget_exhausted`. The case
reason text for a step or time limit is still `step budget exhausted` / `time
budget exhausted`.

## Progress check (slide 29)

`app/agent/progress.py`, called from `app/agent/loop.py` before the tool runs.

A call is `(tool, arguments)` with key order ignored and extra space collapsed.
The duplicate is **not executed**.

- The same call as the previous one: stop. Reason starts with `no_progress`.
  The live trace sets `stop_reason` to `no_progress` and `automatic` to true.
- The same cycle back to back (`search`, `get_team_profile`, `search`,
  `get_team_profile`): stop the same way. The reason says `cycle`.
- A call used earlier, then something else, then that call again (`A`, `B`,
  `A`) is allowed. The middle step may be new information. The second copy of
  the cycle is not.
- Invalid JSON is not a tool call. It still uses the existing invalid-output
  limit. It is not labeled `no_progress`.
- Step and time limits still escalate. The live trace labels those
  `budget_exhausted`.

The `AgentTrace.reason` on the case is the same `no_progress: ...` string, so
the case record and the JSONL file agree.
