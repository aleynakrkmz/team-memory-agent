# Held-out evaluation

One command runs the comparisons the [evaluation contract](evaluation_contract.md) requires and writes the tables.
It does not change prompts, `config/`, B1, B2, or the scorer. Settings stay the ones frozen in those files.
The model is `config/agent.json` (`qwen3:8b`) unless `AGENT_MODEL` is set; every run records the name it actually used.

Code: `eval/run_heldout.py`. Tables: `eval/compare.py`.

## What one command runs

Text, for every project folder you pass:

| System | Modes | Repeats |
|---|---|---|
| agent | reset-to-gold and carry-forward | 3 |
| B1 | reset-to-gold and carry-forward | 1 (deterministic) |
| B2 | reset-to-gold and carry-forward | 3 |
| A1, A2, A3 | reset-to-gold only | 3 |

Audio, only when that project has per-speaker tracks: speech to text, then the agent, B1 and B2 in carry-forward (agent and B2 three times, B1 once). That is the audio plan in [docs/audio_condition.md](audio_condition.md), plus the two baselines so the audio numbers sit next to the same systems. `--audio-full` runs the text matrix on the transcribed project as well. Ablations stay on the transcript condition unless you pass `--audio-full`.

Tracks are one wav per speaker, not the mixed meeting file:

```text
<project>/audio/tracks/meeting_01/Selin.wav
<project>/audio/tracks/meeting_01/Emre.wav
<project>/audio/tracks/meeting_01/timings.json
```

The speaker name is the file name. `meeting_01.wav` (everyone mixed) is for listening; the runner never sends it to the transcriber. `--audio` uses `<project>/audio/tracks` when that folder exists. A project without it (the hand-written and AMI sets have no tracks) is scored from its transcript and the audio step is skipped.

Speech to text is the existing `datagen.audio stt` step: faster-whisper `small.en`, one track at a time, lines ordered by time. Making the tracks (Kokoro) is a separate step, done before this command; see [docs/audio_condition.md](audio_condition.md).

## Time limit

The contract allows 5 minutes, 25 calls and 40,000 tokens per meeting (B2: 2 calls, 30,000 tokens, 5 minutes). The runner records each meeting's wall-clock seconds, calls and tokens in `budget.json` and counts meetings over 5 minutes. A count the run did not store is `not measured`, never zero. B1's calls and tokens are 0.

The agent loop still stops each hard case at `time_budget_seconds` (300) from `config/agent.json`. That budget is per case, not per meeting. This runner measures the meeting; it does not change the loop. That is a departure from field 6: changing the loop or `config/` before the freeze would change the system under test (`docs/evaluation_contract.md`).

## Whole-run cap (30 hours)

`--max-hours` (default 30) is the contract's cap on the whole run. The clock is wall time spent in this command plus the elapsed time already stored on the same `--out` folder. When the cap is reached, the runner stops starting new runs, writes the ones it did not start to `not_measured.json` as `not measured` (never zero), and still writes the compare tables for the runs that finished. A sample such as `samples/demo` finishes in seconds, so the default does not cut it. `--max-hours 0` turns the cap off.

A run that stops under the cap (a disconnected session, a killed process) resumes with the same command: finished slots are skipped and the rest start while time remains. Once the stored elapsed time is already at the cap, that same `--max-hours` does not start further runs. Continuing is an explicit later command with a higher `--max-hours` or with `--max-hours 0`. The manifest records elapsed time, the cap, and each invocation.

The design's reduction rule is applied by the operator, not by the loop, and the manifest logs the flags (`repeats`, `configs`, `plan`, `invocations`):

| Cut | Command added to the same `--out` |
|---|---|
| Ablations, 3 repeats to 1 | `--repeats 1 --configs a1,a2,a3` |
| Audio, 3 repeats to 1 | `--repeats 1 --audio --configs agent,b2` |
| B2, 3 repeats to 2 | `--repeats 2 --configs b2` |

B1 stays one run. Use the cut while elapsed time is still under the cap. A reduced command does not delete slots that already finished.

## Resume

Run the same command again. A slot that already has `scores.json` and a matching run record is skipped. A slot that failed is tried again. A slot the wall-clock cap did not start stays `not measured` until a later invocation has time left under its cap. One project's failure is written to `failures.json` and the other projects continue. The process exits 1 if anything failed. Reaching the cap is not a failure: the process exits 0, and `not_measured.json` lists the runs that were not started.

## Output

```text
runs/heldout/manifest.json          code commit, model, the plan, each invocation, elapsed time, the cap
runs/heldout/budget.json            per meeting: seconds, calls, tokens, over the contract limits; also elapsed time and the cap
runs/heldout/not_measured.json      runs not started because the wall-clock cap was reached (empty when none)
runs/heldout/failures.json          one entry per failed slot (empty list when everything finished)
runs/heldout/compare/text.md        per run, pooled F1, per-type F1, near misses, per-project mean and range, repeats, pass table
runs/heldout/compare/audio.md       the same tables for the transcribed projects
runs/heldout/audio_quality/<name>.json   word error rate and events whose evidence was lost
runs/heldout/text/repN/<run>/       harness output (scores.json, run_record.json, ...)
runs/heldout/audio/repN/<run>/
runs/heldout/audio_projects/<name>/ the project built from the tracks
```

`compare/text.md` is what `eval/compare.py` reports: pooled micro F1, and beside it the mean and range of per-project F1, per-type F1 (`change_f1.by_type`, the same numbers as each run's `report.md`), near-miss counts (wrong rows from `rows.csv`, field problems from `change_f1.field_problems`), workload accuracy (carry-forward), questions asked, asking precision, asking recall and resolution rate. Workload is empty in reset-to-gold. A measure missing from an older `scores.json` or `rows.csv` is `not measured`, never zero. A stored zero stays zero. A denied-approval run also prints four counts on the per-run rows (approvals requested, approvals denied, denied but applied, re-proposals after denial). The repeat table and the first-pass table do not gain those four columns. `--deny-approvals` is off by default and is not part of the held-out matrix; leave it off for this run. The runner has no `--matcher` flag. Leave `TMA_MATCHER` unset so matching stays BM25. `bm25_tau` 0.5 and `bm25_margin` 1.5 stay the design's starting values; no tuning result is recorded (`docs/evaluation_contract.md`).

Word error rate ignores case and punctuation. It is the distance between the written transcript and the transcribed one, not a change-F1 score.

## Command

Check the matrix without scoring:

```bash
uv run python eval/run_heldout.py heldout/hw01 heldout/ami01 --out runs/heldout --dry-plan
```

The two synthetic project folders are whatever was generated before the freeze tag. Pass them on the same command. `heldout/hw01` and `heldout/ami01` are the hand-written and AMI projects.

```bash
uv run python eval/run_heldout.py \
  heldout/<synthetic-1> heldout/<synthetic-2> heldout/hw01 heldout/ami01 \
  --out runs/heldout \
  --audio
```

`--audio` transcribes `<project>/audio/tracks` when it is there. To point at a tracks folder by hand (one project, or `PROJECT=DIR` for each):

```bash
uv run python eval/run_heldout.py heldout/<synthetic-1> \
  --tracks heldout/<synthetic-1>/audio/tracks \
  --out runs/heldout
```

A smaller run, for a machine check, not the held-out result. The default `--max-hours 30` does not stop it:

```bash
uv run python eval/run_heldout.py samples/demo --out /tmp/heldout_demo --repeats 1 --configs b1
```

To see the cap stop on that same sample, pass a fraction of an hour. The first slot still starts; later slots are `not measured`. Run the command again without the tiny cap to finish them:

```bash
uv run python eval/run_heldout.py samples/demo --out /tmp/heldout_cap --repeats 1 --configs b1 --max-hours 0.00002
```

`--configs` takes `agent`, `b1`, `b2`, `a1`, `a2`, `a3`. The default is the full table above. `--repeats` changes the agent, B2 and the ablations; B1 stays one run. `--max-hours` defaults to 30; `0` disables the cap.

## Colab

No local git. Paste each block into its own cell. *Runtime → Change runtime type → T4 GPU* first. The Ollama cells are the same ones as in the README.

```bash
!git clone -q https://github.com/aleynakrkmz/team-memory-agent
%cd team-memory-agent
!pip -q install uv && uv sync --quiet
```

The runner is on `main`. The clone above is enough.

```bash
!apt-get -qq update > /dev/null && apt-get -qq install -y zstd pciutils > /dev/null
!curl -fsSL https://ollama.com/install.sh | sh > /dev/null
```

```python
import subprocess, time
subprocess.Popen(["ollama", "serve"], stdin=subprocess.DEVNULL, stdout=open("/content/ollama.log", "a"),
                 stderr=subprocess.STDOUT, start_new_session=True)
time.sleep(5)
!ollama pull qwen3:8b
```

Audio only (faster-whisper is not a project dependency; Kokoro is only needed if the tracks still have to be made).
`faster-whisper` 1.2.1 fails at runtime with PyAV 19 (`open() got an unexpected keyword argument 'metadata_errors'`), on Linux as well as macOS, so pin `av==15.1.0` first. See [docs/audio_condition.md](audio_condition.md).

```bash
!uv pip install 'av==15.1.0' faster-whisper
```

Then the held-out run. Replace the two synthetic folder names with the generated ones. This is the run; it is not a sample.

```bash
!uv run python eval/run_heldout.py \
  heldout/<synthetic-1> heldout/<synthetic-2> heldout/hw01 heldout/ami01 \
  --out runs/heldout \
  --audio \
  --whisper-device cuda
```

If the session stops, run that last cell again. Finished slots are skipped. If speech to text stops after creating `runs/heldout/audio_projects/<name>` and that folder has no `audio_condition.json`, delete the folder and run again.
