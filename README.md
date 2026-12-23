# Team Memory Agent (Second Brain)

IS 773 – Agentic AI · Track A

Keeps a small team's task list correct across meetings: proposes task changes from meeting transcripts, links each change to supporting lines, and commits only coordinator-approved changes.

## Repository layout

| Path | Purpose |
|------|---------|
| `app/ingest` | Transcript loading / speech-to-text, line IDs |
| `app/extract` | One LLM call → candidate task changes (JSON) |
| `app/match` | BM25 matching against open tasks, date resolution |
| `app/route` | Clear vs. difficult case routing |
| `app/agent` | Agent loop and tools (difficult cases only) |
| `app/validate` | Proposal, evidence and injection-rule checks |
| `app/review` | Command-line review list (approval, clarification) |
| `app/commit` | The only write path to the task list |
| `app/store` | Append-only SQLite storage |
| `app/web` | Live Mode server (static GUI plus the session API) |
| `gui/` | Replay Mode and Live Mode (`index.html`) |
| `datagen/` | Team profiles, scenario scripts, synthetic meetings, answer-key check |
| `eval/` | Harness, simulated reviewer, scorer, baselines |
| `prompts/` | Prompt files |
| `config/` | Limits and configuration |
| `tests/` | Tests |
| `runs/` | Run traces and outputs (git-ignored) |
| `data/` | Project SQLite databases (git-ignored) |

## Workstreams

1. Data, audio and storage — Aleyna (lead), Gözde
2. Agent and tools — Bahadır (lead), Aleyna
3. Evaluation, approval and safety — Gözde (lead), Bahadır

## Setup

See [KURULUM.md](KURULUM.md) (setup, Mac and Windows) and [CALISMA_DUZENI.md](CALISMA_DUZENI.md) (branch and pull-request workflow).

### Fresh machine

From the repository root:

```bash
./init_env.sh
```

When `uv` is installed, the script runs `uv sync`. When it is not, it falls back to `python3 -m venv .venv` and `pip install -r requirements.txt`. Python 3.12 is required. The script copies `.env.example` to `.env` only if `.env` is missing, and leaves an existing `.env` unchanged.

`requirements.txt` is the runtime set (the same packages as `pyproject.toml`, including FastAPI, uvicorn, and python-multipart). Optional pieces are separate flags:

| Flag | File | What it installs |
|------|------|------------------|
| `--with-audio` | `requirements-audio.txt` | Optional `faster-whisper`, `kokoro`, and `soundfile`, pinned (`av==15.1.0`, `faster-whisper==1.2.1`, `kokoro==0.9.4`) on every platform. |
| `--with-dev` | `requirements-dev.txt` | `pytest` and `httpx` |
| `--pull-model` |  | Pulls `qwen3:8b` with Ollama when Ollama is already running |

Speech packages are not required to start the server or the tests. If Ollama is missing or not running, setup still finishes and prints how to start it. B1 does not need a model.

If you already use uv, the same environment can be created by hand:

```bash
uv sync
cp .env.example .env
uv run pytest
```

## GUI

`gui/index.html` has two modes.

**Replay Mode** is the recorded demo. Open `gui/index.html` as a file, or host the `gui/` folder (GitHub Pages works). It does not call a server. Arrow keys, play, and the meeting selector stay on that page.

**Live Mode** uses the local server and the project SQLite database. After setup:

```bash
source .venv/bin/activate
python -m app.web --db data/live/memory.sqlite --port 8000
```

Open http://127.0.0.1:8000 and choose Live Mode. With uv, the same server is `uv run python -m app.web --db data/live/memory.sqlite --port 8000`.

The session, audio input, trace, and review steps are described in [docs/gui_live_mode.md](docs/gui_live_mode.md).

## Running on Google Colab

The free Colab GPU (T4) is enough for every model the project uses. Paste each block into its own cell and run
them in order (*Runtime -> Change runtime type -> T4 GPU* first). B1 needs no model and runs on any machine.

```bash
# 1. Code and environment
!git clone -q https://github.com/aleynakrkmz/team-memory-agent
%cd team-memory-agent
!pip -q install uv && uv sync --quiet && uv run pytest -q | tail -1

# 2. Baseline B1 on a sample project (no model, a few seconds)
!uv run python eval/harness.py samples/demo --config b1 --mode carry
```

```bash
# 3. Ollama and the agent's model (about 5 minutes the first time); the installer needs zstd
!apt-get -qq update > /dev/null && apt-get -qq install -y zstd pciutils > /dev/null
!curl -fsSL https://ollama.com/install.sh | sh > /dev/null
```

```python
# 4. Start the Ollama server in the background (a Python cell, so it keeps running), then pull the model
import subprocess, time
subprocess.Popen(["ollama", "serve"], stdin=subprocess.DEVNULL, stdout=open("/content/ollama.log", "a"),
                 stderr=subprocess.STDOUT, start_new_session=True)
time.sleep(5)
!ollama pull qwen3:8b
```

```bash
# 5. The agent and B2, live, then one table for every run
!uv run python eval/harness.py samples/demo --config agent --mode carry
!uv run python eval/harness.py samples/demo --config b2 --mode carry
!uv run python eval/compare.py runs/eval/*
```

Each run writes `runs/eval/<run>/` with `report.md`, `scores.json` and `run_record.json` (model, version, prompts
and data hashes). To generate a data set, also pull `mistral-nemo:12b` and `llama3.1:8b` and run
`datagen/generate.py` as in [Generating the data sets](#generating-the-data-sets); a generated project folder is passed
to `eval/harness.py` the same way as `samples/demo`.

## Running the pipeline

Needs Ollama running with `qwen3:8b` (`ollama pull qwen3:8b`).

```bash
# Preview one meeting, task list from a JSON file
uv run python -m app.pipeline samples/demo --meeting 3 --tasks samples/demo/tasks_before_meeting_03.json

# Same, with the project's SQLite database as memory and record
uv run python -m app.pipeline samples/demo --meeting 3 --db data/demo/run1/memory.sqlite --tasks samples/demo/tasks_before_meeting_03.json

# Baseline B1 (fixed rules, no LLM, no Ollama needed), stored the same way
uv run python -m app.pipeline samples/demo --meeting 3 --system b1 --db data/demo/b1/memory.sqlite --tasks samples/demo/tasks_before_meeting_03.json

# Baseline B2 (one prompt with the task list and every meeting so far)
uv run python -m app.pipeline samples/demo --meeting 3 --system b2 --db data/demo/b2/memory.sqlite --tasks samples/demo/tasks_before_meeting_03.json
```

The JSON preview goes to stdout (`--out` also writes it to a file). Progress
goes to stderr. Nothing is written to the task list by the pipeline.

With `--db`, a live JSONL trace is written next to the database as the run
happens. `--trace` sets the path. Read it back with:

```bash
python -m app.trace --db data/demo/run1/memory.sqlite
```

See [docs/tracing.md](docs/tracing.md).

## Reviewing and committing

```bash
# Approve, reject or skip each proposal of meeting 3; an approval is committed at once
uv run python -m app.review data/demo/run1/memory.sqlite --meeting 3
```

See [docs/review_and_commit.md](docs/review_and_commit.md).

## Checking the store for unapproved versions

Someone who can write the database file can add task versions without an
approval (the seed path, or a direct insert). This command detects that after
the fact. It does not prevent it.

```bash
uv run python -m app.store verify --db data/demo/run1/memory.sqlite
uv run python -m app.store verify --db data/demo/run1/memory.sqlite --json
```

Exit 0 when every task version is a commit tied to an approve review and every
review is by the entitled coordinator. Exit 1 when it finds anything else.
Seed rows are listed as "seeded, not approved": `seed_tasks()` and a direct
`INSERT` with `source = 'seed'` write the same shape, so they are not treated
as clean. See [docs/storage.md](docs/storage.md#checking-for-unapproved-versions).

## Generating the data sets

```bash
# development set: generator A writes the meetings, a different model checks them (needs Ollama)
uv run python datagen/generate.py --split dev --projects 7 --generator mistral-nemo:12b --checker llama3.1:8b

# rewrite a generated set from its saved attempts after a cleaning fix (no model)
uv run python datagen/generate.py --rebuild-from datagen/out/dev --out datagen/out/dev_rebuilt
```

Output goes to `datagen/out/` (not in git). See [docs/data_generation.md](docs/data_generation.md).
## Evaluating

```bash
# Run a configuration (agent, b1 or b2) on a project, in reset-to-gold or carry-forward mode, and score it
uv run python eval/harness.py samples/demo --config agent --mode reset
uv run python eval/compare.py runs/eval/*

# Ablations in reset-to-gold: A1 no agent loop, A2 no search, A3 no clarification
uv run python eval/harness.py samples/demo --config agent_a1 --mode reset
uv run python eval/harness.py samples/demo --config agent_a2 --mode reset
uv run python eval/harness.py samples/demo --config agent_a3 --mode reset

# Repeated runs: one folder per repeat, then mean and range
uv run python eval/compare.py --repeats runs/rep1 runs/rep2 runs/rep3

# Prompt injection: build the injected set, run with Rule 2 on / off / strict, report every injected line
uv run python eval/injection.py build datagen/out/dev --out datagen/out/dev_injected
uv run python eval/harness.py datagen/out/dev_injected/dev01 --config agent --mode carry --rule2 off
uv run python eval/injection.py report runs/eval/*

# Manual check of 30 committed proposals (unsupported-update rate)
uv run python eval/unsupported_check.py runs/eval/*-agent-carry-* --out unsupported_check.html
```

The held-out run (every system and mode the contract names, then the comparison tables) is one command:
`uv run python eval/run_heldout.py <project> ... --out runs/heldout`, with a Colab block in
[docs/heldout_runbook.md](docs/heldout_runbook.md). The audio condition is its own command,
`uv run python eval/audio_run.py <project> ... --out runs/audio` ([docs/audio_condition.md](docs/audio_condition.md)).

See [docs/evaluation.md](docs/evaluation.md).

## Results

Held-out set, 17 December 2026, code `freeze-2026-12-17`, `qwen3:8b`; pooled change F1, identical over three repeats:

| Group | Mode | Agent | B1 rules | B2 one prompt |
| --- | --- | --- | --- | --- |
| Synthetic (10 meetings) | carry-forward | 0.471 | 0.157 | 0.566 |
| Synthetic | reset-to-gold | 0.724 | 0.231 | 0.737 |
| Hand-written (3 meetings) | carry-forward | 0.700 | 0.300 | 0.700 |
| Hand-written | reset-to-gold | 0.857 | 0.600 | 0.700 |
| AMI (3 real meetings) | both | 0.000 | 0.000 | 0.000 |

The agent beats the rules everywhere but AMI; on the synthetic set it is close to a tuned single prompt in reset-to-gold and behind it in carry-forward. Full tables, ablations and limits: [docs/heldout_results.md](docs/heldout_results.md) and [docs/report_evaluation_draft.md](docs/report_evaluation_draft.md).

## Docs

- [docs/storage.md](docs/storage.md): the append-only SQLite store, its rules, and `--db`
- [docs/data_generation.md](docs/data_generation.md): how the development and test projects are generated, checked and frozen
- [docs/evaluation_contract.md](docs/evaluation_contract.md): the evaluation contract from the design document and what has been run against it
- [docs/evaluation.md](docs/evaluation.md): the harness, the scorer, B1, the modes and the run record
- [docs/review_and_commit.md](docs/review_and_commit.md): validation checks, Rule 1 and Rule 2, the review list and commit
- [docs/baseline_b1.md](docs/baseline_b1.md): baseline B1 (fixed rules, no LLM) and `--system b1`
- [docs/baseline_b2.md](docs/baseline_b2.md): baseline B2 (one prompt over the whole history) and `--system b2`
- [docs/demo_run.md](docs/demo_run.md): results on demo meetings 1–3 and what changed
- [docs/model_selection.md](docs/model_selection.md): how the models were chosen
- [docs/tracing.md](docs/tracing.md): live execution traces, the trace viewer, and the no-progress guard
- [docs/gui_live_mode.md](docs/gui_live_mode.md): the Live Mode interface
- [docs/heldout_runbook.md](docs/heldout_runbook.md): how the held-out run is started from the freeze tag
- [docs/heldout_results.md](docs/heldout_results.md): all held-out tables (17 December 2026)
- [docs/heldout_rows/](docs/heldout_rows/): the held-out per-case rows behind those tables
- [docs/design_review_second_pass.md](docs/design_review_second_pass.md): what changed since the design document, and the second Agent Design Review pass
- [docs/files_written.md](docs/files_written.md): every file the system writes, its identifier, owner and cleanup rule
- [docs/audio_condition.md](docs/audio_condition.md) and [docs/heldout_audio_results.md](docs/heldout_audio_results.md): the audio condition and its held-out results
- [docs/report_evaluation_draft.md](docs/report_evaluation_draft.md): the evaluation section of the final report
- [docs/risk_assessment.md](docs/risk_assessment.md): threat model, attacks, execution layer and residual risks
- [docs/extract_tuning.md](docs/extract_tuning.md), [docs/b2_tuning.md](docs/b2_tuning.md), [docs/matcher_bm25_vs_nomic.md](docs/matcher_bm25_vs_nomic.md): development-set tuning and experiments



## AI-use note.
Coding assistants. Aleyna used Claude Code to write and test code, pull-request texts, this note and the progress slides. Bahadır used Cursor’s agent for the agent loop, the tracing and the no-progress guard; those commits are marked “Cursor Agent”. Gözde used Claude (Anthropic) as a coding and writing assistant: to write, debug and test code, scripts and Colab notebooks, and to draft and edit documentation and texts. Gemini and ChatGPT were used to review the first-pass note. Gözde ran every experiment, did both hand checks (the 5 doubtful key items and the 30 proposals), chose what to change after each result and reviewed every change before it was merged.
ChatGPT and Claude were used for drafting and editing the design document.
What people did. Every design decision, the evaluation contract and its departures, the answer-key hand check (5 doubtful items), the 30-proposal hand check, the choice of what to change after each result, and every merge were made by team members. Each AI-written change was read, run against the test suite and merged by a team member after review.
Models inside the system. qwen3:8b (agent and B2), mistral-nemo:12b (development-set generator), gemma3:12b (held-out generator) and llama3.1:8b (key checker), all local through Ollama. No model is used as a judge of results.
