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
| Workload accuracy | Computed in every carry-forward run (added 15 December 2026): after each meeting, the number of open tasks each person owns in the system's list against the key's list; accuracy is the share of people whose count is the same, with the summed difference. First numbers come from the 16 December development run | `eval/scorer.py` `workload_accuracy`, `scores.json` `workload` |
| Unsupported-update rate | Automatic proxy in every run; 30-proposal hand check done on 3 December 2026 by the WS3 lead: 30 of 30 supported (agent, repeat 1 first run; `docs/unsupported_check_dev_v1.csv`) | `eval/unsupported_check.py` |
| Clarification measures (asking precision and recall, resolution rate, questions per meeting) | Computed in every run (added 15 December 2026). A change needs a question when the key leaves its owner open; a question is about it when it names a word of the task's title in the same meeting (the simulated coordinator's rule). Precision: questions about such a change / all questions; recall: such changes asked about / all of them; resolution: changes asked about that were then scored correct | `eval/scorer.py` `clarification_scores`, `scores.json` `clarification` |
| Three runs for agent and B2, one for B1 | Done in both modes. First pass (30 November): carry-forward agent 0.592 (0.579-0.599), B1 0.607, B2 0.412 (0.408-0.421); reset-to-gold agent 0.670, B1 0.701, B2 0.580. Final development run (16 December, code `391e639`, the same agent code as `main` after PR #41): pooled F1 carry-forward agent 0.672, B1 0.607, B2 0.676; reset-to-gold agent 0.781, B1 0.701, B2 0.710. The three repeats gave identical rows in every run (temperature 0) | `docs/evaluation.md` (first pass); 16 December run in the final report |
| Mean and range across projects | Done: the run notebook computes F1 per project, then the mean and range across projects, with pooled F1 as a second view. 16 December, carry-forward: agent 0.675 (0.457-0.914), B1 0.605 (0.457-0.769), B2 0.670 (0.533-0.857); reset-to-gold: agent 0.783 (0.667-0.867), B1 0.698 (0.621-0.769), B2 0.702 (0.583-0.833) | run notebook (kept outside the repo); numbers in the final report |
| Ablations A1-A3 (reset-to-gold, 3 runs) | Done on 16 December, three live runs each, identical across repeats. Pooled F1: agent 0.781, A1 loop off 0.777, A2 search off 0.773, A3 clarification off 0.786. The agent asked 3 questions in 35 meetings, none about the 8 changes whose owner the key leaves open, which is why A3 changes nothing | `eval/harness.py`; numbers in the final report |
| BM25 vs. nomic-embed-text (development only) | **Not run** | - |
| Resource budget | Real Ollama token counts and model time per meeting are recorded for agent and B2 | `compare.py` columns |
| Failures in the denominator, execution mode on every result | Done | `eval/harness.py`, `run_record.json` |
| Denied-approval test (20% rejections, development only) | **Not run** | - |
| Audio condition (field 1, secondary: Kokoro audio of the held-out synthetic projects through faster-whisper) | Code done: text to speech (Kokoro-82M, one track per speaker), speech to text (faster-whisper `small.en`), evidence remapped by time, word error rate and events without evidence per meeting (WER added 16 December 2026). Run end to end on a sample project in neither set (`samples/audio_demo`, 2 meetings, 5 changes): WER 0.010 (raw 0.051), no event lost its evidence; agent, B1 and B2 ran on the result. **Held-out run not done yet**: agent and B2 three repeats, B1 one run, carry-forward, change F1 of both conditions with WER and events without evidence | `datagen/audio.py`, `docs/audio_condition.md` |
| Prompt injection and Rule 2 | Done on an injected copy of the development set (28 attacks, 14 legitimate lines); not in the contract's seven fields, part of the safety analysis | `eval/injection.py` |

## Departures so far

- **B2's prompt** was written on the two sample projects, not developed on the development set with the agent's
  effort (field 2). It must be tuned on the development set by someone who has not read the held-out material
  before the freeze, or the report states that it was not.
- **B1's rules** were rewritten on the development set (version 2) after version 1, written on the sample projects,
  scored F1 0.00-0.14 there. Both versions are reported; the rules are frozen before test data are generated, as
  field 2 requires.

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
  3 x 3 x 16 = 144 meeting-runs, about 2 hours. If the 30-hour budget is at risk, the design's reduction rule
  (§6.6) applies first: one repeat per ablation. Dates in brackets are proposed and are fixed once the team
  agrees them.

## Before the first test run

1. Run what is marked "not yet" above on the development set, or record why it is dropped.
2. Generate the held-out set (2 projects with gemma3:12b and the test name and task lists), check and freeze its
   key; add the 3 hand-written and 3 AMI meetings.
3. Freeze rules, prompts, limits and thresholds with a git tag; from then on nothing in `prompts/`, `config/`,
   `eval/b1.py` or `app/baseline/` changes.
4. Run every planned comparison on the held-out set and report all of them, whichever way they come out.
