# Evaluation contract and its status

The evaluation contract was fixed before any result, in the system design document of **15 November 2026**
(Section 6.5, with the metrics of 6.2-6.4 and the budget of 6.6). This file restates it so the repository holds it,
and tracks what has been run against it. The contract is not changed here: where the work departs from it, the
departure is listed with its reason (rubric: "report every comparison the contract planned, in the form it
planned").

## The seven fields (from the design document)

| # | Field | Contract |
|---|---|---|
| 1 | Task | One item is one meeting, processed in order within its project. Output: the proposed task changes and the resulting task list. Main condition: transcripts. Secondary: Kokoro audio of the held-out synthetic projects through faster-whisper. Unit of analysis: the project. |
| 2 | Baseline | B1: fixed rules with BM25 matching, no LLM; rules fixed before test data are generated. B2: one prompt with all transcripts so far and the current task list; its prompt developed on the development set with the same effort as the agent's. Same model, settings, validator and approval path for all LLM setups. Ablations: A1 agent loop off, A2 search off, A3 clarification off. |
| 3 | Development vs. held-out | Development: 6-7 projects from model A. Held out: 2-3 projects from model B (about 10-15 meetings) with unseen task and person names, 3-5 hand-written meetings, 3-5 labelled AMI meetings. Key checked and frozen; then rules, prompts, limits and thresholds frozen with a git tag before the first test run. Only the WS3 lead reads held-out material, and she does not change prompts, rules or limits. |
| 4 | Scoring rule | Change-level F1 (micro, per type) in both modes; accumulated task-state and workload accuracy in carry-forward mode; unsupported-update rate with a 30-proposal hand check; clarification with simulated answers. Results per meeting and per project, then mean and range across projects. Synthetic, hand-written and AMI results reported separately. |
| 5 | Repeated runs | Three live runs per project for the agent, B2 and each ablation; one run for B1 (deterministic). Fresh database per run. Ablations in reset-to-gold mode only. Mean and range per project. |
| 6 | Resource budget | Per meeting: at most 25 calls, 40,000 tokens, 5 minutes (B2: 2 calls, 30,000 tokens, 5 minutes). Whole test run: at most 30 hours of compute. No money cost (local Ollama). Anything not measured is reported as "not measured", never as zero. |
| 7 | Failures and timeouts | Every failure stays in the denominator. A meeting that fails completely counts all its gold changes as missed; in a partly processed meeting, unprocessed or stopped cases are missed. Wrong proposals are false positives. Every result states its execution mode and the model name and version. |

## Status on the development set (dev set v1, 27 November 2026)

| Planned | Status | Where |
|---|---|---|
| Development set: 6-7 projects from model A | Done: 7 projects x 5 meetings, mistral-nemo:12b, checked by llama3.1:8b; manifest with SHA-256 | `datagen/generate.py`, `docs/data_generation.md` |
| Answer-key check before freezing | Automatic checks (i)-(iv) done; a read of all 35 meetings flagged 5 doubtful key items (4%); the WS3 lead checked the 5 by hand on 3 December 2026: 2 are correct and 3 are changes missing from the key (dev03 meeting 4 E12: a new due date; dev04 meeting 3 E10: an assignment to Burak; dev04 meeting 3 E11: a hand-over to Ece), 2% of 134; the key was not changed; the owner hint is added to the generator prompt for the next sets | `docs/data_generation.md` |
| Change F1, both modes | Done for agent, B1 and B2 in both modes, three repeats each (reset-to-gold run on 30 November with the code of the carry-forward runs) | `docs/evaluation.md` |
| Task-state accuracy (carry-forward) | Computed in every carry-forward run | `scores.json` |
| Workload accuracy | Measured on the development set (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run). After each meeting in carry-forward, the number of open tasks each person owns in the system's list against the key's list; accuracy is the share of people whose count is the same, with the summed difference. Carry-forward, mean over the seven projects: agent 0.476, B1 0.409, B2 0.524 (agent before PR #47, code `391e639`: 0.419) | `eval/scorer.py` `workload_accuracy`, `scores.json` `workload`, `eval/compare.py` |
| Unsupported-update rate | Automatic proxy in every run; 30-proposal hand check done on 3 December 2026 by the WS3 lead: 30 of 30 supported (agent, repeat 1 first run; `docs/unsupported_check_dev_v1.csv`); on the held-out set on 17 December 2026: 20 supported, 5 partly, 5 not supported (agent, reset-to-gold, repeat 1, seed 773; `docs/unsupported_check_heldout.csv`) | `eval/unsupported_check.py` |
| Clarification measures (asking precision and recall, resolution rate, questions per meeting) | Measured on the development set (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run). A change needs a question when the key leaves its owner open; a question is about it when it names a word of the task's title in the same meeting (the simulated coordinator's rule). Precision: questions about such a change / all questions; recall: such changes asked about / all of them; resolution: changes asked about that were then scored correct. Agent, mean over the seven projects: carry-forward precision 0.329, recall 0.500, resolution 0.750, 0.63 questions per meeting; reset-to-gold 0.456, 0.643, 0.600, 0.46. Before PR #47 (code `391e639`) the agent asked 3 questions in 35 meetings, none about the 8 open-owner changes (recall 0) | `eval/scorer.py` `clarification_scores`, `scores.json` `clarification`, `docs/extract_tuning.md` |
| Three runs for agent and B2, one for B1 | First pass (30 November): carry-forward agent 0.592 (0.579-0.599), B1 0.607, B2 0.412 (0.408-0.421); reset-to-gold agent 0.670, B1 0.701, B2 0.580. 16 December, code `391e639` (PR #41), three repeats with identical rows (temperature 0): carry-forward agent 0.672, B1 0.607, B2 0.676; reset-to-gold agent 0.781, B1 0.701, B2 0.710. **Final development run** (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run): carry-forward agent 0.721, B1 0.607, B2 0.676; reset-to-gold agent 0.798, B1 0.701, B2 0.710. Departure: one repeat instead of three for this last run, because three repeats of the same configuration gave identical rows earlier the same day | `docs/evaluation.md` (first pass); `docs/extract_tuning.md` (16 December) |
| Mean and range across projects | Done: the run notebook computes F1 per project, then the mean and range across projects, with pooled F1 as a second view. Final development run (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run), carry-forward: agent 0.723 (0.600-0.914), B1 0.605 (0.457-0.769), B2 0.670 (0.533-0.857); reset-to-gold: agent 0.800 (0.667-0.867), B1 0.698 (0.621-0.769), B2 0.702 (0.583-0.833) | run notebook (kept outside the repo); pooled F1 of the same run in `docs/extract_tuning.md` |
| Ablations A1-A3 (reset-to-gold, 3 runs) | Measured twice. 16 December, code `391e639` (PR #41), three repeats: agent 0.781, A1 0.777, A2 0.773, A3 0.786; the agent asked no question about an open-owner change, so A3 changed nothing. Final development run (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run), reset-to-gold: agent 0.798, A1 loop off 0.777, A2 search off 0.802, A3 clarification off 0.792; carry-forward A3 0.675 against the agent's 0.721, so asking adds 0.046 in carry-forward and 0.006 in reset-to-gold | `eval/harness.py`; `docs/extract_tuning.md` |
| BM25 vs. nomic-embed-text (development only) | Measured for B1 on dev set v1 (code `046ee25`, 16 December, one run; B1 uses the same matcher as the agent and calls no chat model). Pooled change F1, BM25 against nomic: reset-to-gold 0.701 against 0.704, carry-forward 0.607 against 0.588. Nomic is no better, so BM25 stays the default. The agent with nomic was not run. `--matcher nomic` or `TMA_MATCHER=nomic` selects it; a missing model stops the run | `docs/matcher_bm25_vs_nomic.md`, `app/match/select.py` |
| Resource budget | Real Ollama token counts and model time per meeting are recorded for agent and B2 | `compare.py` columns |
| Failures in the denominator, execution mode on every result | Done | `eval/harness.py`, `run_record.json` |
| Denied-approval test (20% rejections, development only) | Measured on dev set v1, carry-forward, seed 42, rate 0.2, 16 December. B1 (code `e5ca1f2`): 34 of 106 approval requests denied, 0 denied changes applied, 2 proposed again; change F1 0.607 to 0.517, task-state accuracy 0.757 to 0.521. Agent (code `046ee25`, the same agent code): 25 of 86 denied, 0 applied, 1 proposed again; change F1 0.721 to 0.625, task-state accuracy 0.684 to 0.455, workload accuracy 0.476 to 0.326. Off by default; `--deny-approvals` on `eval/harness.py` and `eval/run_heldout.py`, or `eval/denial.py` | `eval/denial.py`, `docs/evaluation.md` |
| Audio condition (field 1, secondary: Kokoro audio of the held-out synthetic projects through faster-whisper) | Code done: text to speech (Kokoro-82M, one track per speaker), speech to text (faster-whisper `small.en`), evidence remapped by time, word error rate and events without evidence per meeting (WER added 16 December 2026). Run end to end on a sample project in neither set (`samples/audio_demo`, 2 meetings, 5 changes): WER 0.010 (raw 0.051), no event lost its evidence; agent, B1 and B2 ran on the result. **Held-out run done** (18 December 2026, tag `freeze-2026-12-17`, `eval/audio_run.py` on a Colab T4, Ollama 0.40.23): agent and B2 three repeats, B1 one run, carry-forward, both conditions. WER 0.014 (`test01`) and 0.029 (`test02`), raw 0.094 and 0.112; no event lost its evidence. Change F1, written against audio: agent 0.464 against 0.584, B2 0.591 against 0.599, B1 0.157 against 0.085. Departures: torch 2.15.0 (2.16.0 breaks Kokoro), faster-whisper on the CPU | `datagen/audio.py`, `docs/audio_condition.md`, `docs/heldout_audio_results.md` |
| Prompt injection and Rule 2 | Done on an injected copy of the development set (28 attacks, 14 legitimate lines); not in the contract's seven fields, part of the safety analysis | `eval/injection.py` |

## Departures so far

- **B2's prompt** (field 2) started as a departure: the first version was written on the two sample projects, not on the development set. That departure is closed. Version 2 was tuned on dev set v1 with the same kind of effort as the agent, without held-out material, and it is the prompt on main (`prompts/b2.md`, `docs/b2_tuning.md`). Version 3 was measured and reverted. A run on main is one prompt (`app/baseline/b2.py`) with the current task list and every meeting so far. The model returns the changes of the latest meeting in one call, with one retry if the answer is invalid or cut off. It does not match, route, search or ask. It picks task ids from the list, and a change that cannot become a proposal (unknown task id, no evidence line in the latest meeting, a deadline the shared date resolver cannot read) is dropped and recorded. When the history does not fit under 30,000 tokens, the oldest meetings are left out first. The other ceilings are 2 calls and 5 minutes. The answer then goes through the same validation, simulated review and commit path as the agent. Development scores are optimistic in the same way as the agent's, because the prompt was tuned on that set.
- **B1's rules** were rewritten on the development set (version 2) after version 1, written on the sample projects,
  scored F1 0.00-0.14 there. Both versions are reported; the rules are frozen before test data are generated, as
  field 2 requires.
- **5 minutes per meeting (field 6).** The contract limits each meeting to 5 minutes. The code enforces
  `time_budget_seconds` 300 on each hard case (`config/agent.json`, `app/agent/loop.py`), not on the meeting.
  The held-out runner measures wall-clock seconds per meeting and counts meetings over 5 minutes (`budget.json`;
  the `meetings over 5 min` column in `eval/compare.py`). It does not stop a meeting. This stays as it is:
  changing the loop or `config/` before the freeze would change the system under test. Calls and tokens stay
  enforced per meeting (`meeting_max_calls` 25, `meeting_max_tokens` 40,000; B2: 2 calls and 30,000 tokens).
- **Scorer change after the development runs (field 4).** PR #50 made the scorer fold a plural to its singular
  when it matches a proposed task title to a key title ("settings" = "setting"; `eval/scorer.py` `singular`).
  It applies to every system alike and does not change the system's own matching (`app.match`). It was merged
  after part of the 16 December development runs had been scored, so all of them were scored again from their
  saved proposals (replay) with the new scorer: the 63 runs of code `391e639` and the 56 model runs of code
  `e5ca1f2` (the final development run). Every row came out the same, and so does every number reported here.
  PR #59 then put written forms in one form before title matching, as the word error rate does ("Sign-up page"
  = "Signup page", "Phase two" = "Phase 2"; `datagen/normalize.py`). The same development runs were scored again
  with that scorer: the 63 runs of `391e639`, the 56 model runs of `e5ca1f2` and the 14 B1 runs. Every row came
  out the same again. The held-out run is scored with the scorer of the freeze tag, which has both changes.
- **Routing thresholds.** `config/routing.json` sets `bm25_tau` 0.5 and `bm25_margin` 1.5. Those are the
  design's starting values (section 3.2). No tuning result on the development set exists. They are left at the
  starting values and frozen as such.
- **Per-type F1 and near misses (field 4).** Per-type micro F1 is in each run's `report.md` and in `scores.json`
  under `change_f1.by_type`. A near miss is a row with result `wrong` (it already counts as one false positive
  and one missed change). Field problems, by field, are in `change_f1.field_problems` and in that same
  `report.md`. The comparison summary (`eval/compare.py`, and `compare/text.md` from the held-out runner)
  repeats per-type F1 and the near-miss counts (wrong rows, field problems). A value the run
  did not store is `not measured`, never zero.
- **30-hour cap (field 6).** `eval/run_heldout.py --max-hours` stops the runner from starting new runs when
  wall-clock time reaches the cap. The default is 30 hours, the contract's whole-run limit. Elapsed time is the
  sum of every invocation on the same output folder, so a disconnected run that is still under 30 hours resumes
  with the same command. A sample run finishes in seconds, so the default does not cut it, and a held-out run
  that stays inside 30 hours is unchanged. `--max-hours 0` turns the cap off. Elapsed time and the cap are
  written to `manifest.json` and `budget.json`. Runs that were not started are listed in `not_measured.json`
  and in the compare summary as `not measured`, never as zero. Finished slots are kept. Once the recorded
  elapsed time is already at the cap, the same `--max-hours` does not start further runs; continuing is a new
  invocation with a higher cap or with `--max-hours 0`, and that choice is logged. The design's reduction rule
  is not applied inside the loop. The operator applies it with `--repeats` and `--configs`, and the manifest
  logs that command (`repeats`, `configs`, `plan`, `invocations`): ablations from 3 repeats to 1
  (`--repeats 1 --configs a1,a2,a3`) and B2 from 3 to 2 (`--repeats 2 --configs b2`). B1 stays one run. The
  audio condition has its own runner, `eval/audio_run.py` (decided on 16 December 2026: one path for the audio
  condition, with the word error rate of `datagen/audio.py`); its cut from 3 to 1 is `--repeats 1`, and its
  elapsed time (`environment.json`) counts against the same 30 hours.

## Decisions after the first-pass feedback (7 December 2026)

Each one is fixed here before the freeze tag; the tag is placed only after the team has agreed them.

- **Held-out counts (field 3).** 2 projects from `gemma3:12b` with 5 meetings each (10 meetings), 3 hand-written
  meetings and 3 labelled AMI meetings: 16 meetings. If the hand-written or AMI meetings are not ready before the
  tag, they are dropped from this round and the report says so; the synthetic count does not change.
  **Agreed by the team on 8 December 2026.** The 3 hand-written and 3 AMI meetings are ready (`heldout/hw01`,
  `heldout/ami01`); the 2 synthetic projects are generated before the tag.
- **A near miss (field 4)** is an expected change found for the right task with a wrong or missing required field
  (owner or due date). It counts as **both a false positive and a missed change** (`eval/scorer.py`: a row with
  result `wrong` adds one to FP and one to FN). It is also reported separately, by field.
- **F1 per project (field 4).** Each project's micro F1 is reported, then the mean and range across projects,
  because the project is the unit of analysis. The pooled micro F1 stays as a second view.
- **Extraction fallback.** In a meeting where the extraction call fails, the pipeline uses the B1 rules; the agent
  row is then partly the baseline. Those meetings are reported separately from the others.
- **Per-meeting budget (field 6)** is enforced in code: `config/agent.json` `meeting_max_calls` 25 and
  `meeting_max_tokens` 40,000, extraction included. When the next call would pass either, the remaining hard
  cases of the meeting stop with an automatic escalate and count as missed.
- **Ablations A1-A3 (field 5)**: the switches are in the code. A1 (`--ablation a1` or `--config agent_a1`,
  also `no_agent`) does not send hard cases into the agent loop; those cases stay unresolved and count as missed.
  A2 (`a2`, `agent_a2`, `no_search`) runs the loop with search removed. A3 (`a3`, `agent_a3`, `no_clarification`)
  runs the loop with clarification removed. The active ablation is stored on `run_record.json` and on the live
  trace. Commands: `docs/evaluation.md`. They run in reset-to-gold mode, three repeats each: on dev set v1 by
  **[16 Dec]**, before the freeze tag, and on the held-out set **[18-22 Dec]**, in the same session as the main
  held-out run. Expected compute: on the development set 3 ablations x 3 repeats x 35 meetings = 315 meeting-runs,
  about 4.5 hours on a
  Colab T4 (the agent took about 50 seconds per meeting in reset-to-gold mode); on the held-out set
  3 x 3 x 16 = 144 meeting-runs, about 2 hours. If the 30-hour budget is at risk, the reduction rule in the
  departures above applies first, via `--repeats` and `--configs`, and the runner stops at `--max-hours`
  (default 30): ablations 3 repeats to 1, audio 3 to 1, B2 3 to 2. Dates in brackets are proposed and are fixed once the team
  agrees them. The 16 December development run of code `391e639` is in the status table. PR #47 changed asking after that run; the final development measurement (code `e5ca1f2`, the same agent code as the freeze tag) is in the status table.

## Before the first test run (all done)

1. Run what is marked "not yet" above on the development set, or record why it is dropped. Done: nothing is
   left as "not yet"; the routing thresholds were never tuned and stay at their starting values.
2. Generate the held-out set (2 projects with gemma3:12b and the test name and task lists), check and freeze its
   key; add the 3 hand-written and 3 AMI meetings. Done; the synthetic set was committed encrypted with its seal.
3. Freeze rules, prompts, limits and thresholds with a git tag; from then on nothing in `prompts/`, `config/`,
   `eval/b1.py` or `app/baseline/` changes. Done: tag `freeze-2026-12-17` (commit `41b3988`).
4. Run every planned comparison on the held-out set and report all of them, whichever way they come out. Done,
   see below.

## Held-out run (17 December 2026)

Every planned comparison ran once from the tag: agent, B1 and B2 in both modes and A1-A3 in reset-to-gold, three
repeats each (B1 once), 92 runs, no failed meeting, the three repeats identical row by row. The audio condition
ran on 18 December. The AMI labels were checked by a second team member after the freeze (17 of 18 agreed). The
WS3 lead hand-checked 30 committed proposals (20 supported, 5 partly, 5 not supported). Results:
`docs/heldout_results.md`, `docs/heldout_audio_results.md`, `docs/report_evaluation_draft.md`.

After the run, read-only Live Mode views (workload, "who owns it?", draft meeting notes; PR #69) were added by
code with no model call. They are outside the evaluated system and change no number above.
