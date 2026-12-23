# Files the system writes

Brief section 7 asks that every file the system writes has a stable identifier that includes the run, an owner,
and a cleanup rule. Everything the system writes goes under two git-ignored folders, `runs/` and `data/`
(`.gitignore`), so nothing it writes is ever committed by accident.

| What | Where and identifier | Written by | Owner | Cleanup rule |
| --- | --- | --- | --- | --- |
| Evaluation run | `runs/eval/<run_id>/`, where `run_id` is `<project>-<config>-<mode>-<execution mode>-<UTC timestamp>` (for example `test01-agent-reset-live-20261217T160952Z`) | `eval/harness.py` | the person who started the run; evaluation runs belong to WS3 | delete the run folder; nothing outside it refers to it, and a new run never writes into an old one |
| Inside a run folder | `run_record.json` (model and digest, prompt and config hashes, package versions, data snapshot, git commit, execution mode), `scores.json`, `rows.csv` (one row per expected or proposed change), `report.md`, `previews/` (the proposals, for replay), `m<N>.sqlite` (one database per meeting in reset-to-gold) and their traces | `eval/harness.py` | as the run | goes with the run folder |
| Trace of a pipeline run | next to its database, `<db stem>.<run_id>.jsonl` (`app/trace/recorder.py`); the run id ends in the meeting, e.g. `-m3` | the pipeline and the agent loop | as the database | deleted with the database's folder; the trace viewer reads it only |
| Project database (memory and record) | one SQLite file per project, e.g. `data/demo/run1/memory.sqlite`; Live Mode uses `data/live/memory.sqlite` | the store, review and commit | the coordinator of that project | append-only while in use (no update or delete, by trigger); to start again, delete the whole folder; there is no partial deletion (residual risk 10) |
| Held-out run | one `--out` folder per run of `eval/run_heldout.py`, with a `runs/` tree, `progress.csv` and, if the time cap is reached, `not_measured.json` | `eval/run_heldout.py` | WS3 | kept until the report is submitted, then deleted; the numbers are in `docs/heldout_results.md` and the per-case rows in `docs/heldout_rows/` |

Sample runs in the README each write to their own folder, so one run never reads another's output.

Tooling outside the system follows the same rule: generated data sets go to `datagen/out/` and the hand-check page to the path given with `--out`; both are git-ignored or written where the user points, and are deleted by deleting that path.
