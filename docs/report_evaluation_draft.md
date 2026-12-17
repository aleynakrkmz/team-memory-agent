# Final report: Evaluation section (draft)

**Draft, 13 December 2026.** Results are filled in after the held-out run (18-22 December). Everything in square brackets is still open and must be gone before the report is submitted.

## Purpose

The evaluation asks whether the agent keeps a team's task list more correctly than two simpler systems, and which of its parts matter. The contract that fixes how this is measured was written before any result, in the system design document of 15 November 2026 (Section 6.5), and is restated in `docs/evaluation_contract.md`. Every comparison it planned is reported here in the form it planned, whichever way it came out; where the work departs from it, the departure is stated with its reason.

The evaluation answers four questions:

1. Does the agent find the task changes in a meeting (new tasks, new owners, new due dates, completions, cancellations) more accurately than a rule-based system (B1) and a single prompt (B2)?
2. Over a series of meetings, does the task list it keeps stay correct?
3. Which parts of the agent help: the agent loop, search, and clarification questions (ablations A1-A3)?
4. Does it stay within its budget and fail safely: no change without approval, no unsupported change, every failure counted?

## Systems compared

All systems that use a model use the same one, `qwen3:8b` on Ollama (temperature 0, thinking off, 32k context), and the same validator, approval path and database. Only the way changes are found differs.

| System | What it is | Runs |
| --- | --- | --- |
| Agent | Extraction, BM25 matching to existing tasks, routing, an agent loop with search and clarification questions for hard cases, validator, human approval | 3 per project, both modes |
| B1 rules | Fixed rules with BM25 matching, no model; rules frozen before the test data were generated | 1 per project (deterministic), both modes |
| B2 one prompt | One prompt with all transcripts so far and the current task list; prompt tuned on the development set (v2) | 3 per project, both modes |
| A1 loop off | The agent without its loop | 3 per project, reset-to-gold only |
| A2 search off | The agent without search | 3 per project, reset-to-gold only |
| A3 clarification off | The agent without clarification questions | 3 per project, reset-to-gold only |

B2's first prompt was written on the two sample projects. As the contract asks for equal development effort, it was then tuned on the development set (v2, `docs/b2_tuning.md`). Its development numbers are therefore optimistic in the same way as the agent's. It was tuned without seeing any held-out material.

## Data

The systems were developed on one set and tested once on another set that no one working on them could read. The held-out set has 16 meetings from three sources, reported separately.

| Set | Source | Projects | Meetings | Expected changes | Used for |
| --- | --- | --- | --- | --- | --- |
| Development (dev set v1) | `mistral-nemo:12b`, checked by `llama3.1:8b` | 7 | 35 | 134 | Building and tuning all systems |
| Held-out, synthetic (v2) | `gemma3:12b` (another model family), checked by `llama3.1:8b` | 2 | 10 | 36 | Final test |
| Held-out, hand-written | Written by WS1 (AI-assisted, edited) | 1 | 3 | 12 | Final test |
| Held-out, AMI | AMI Meeting Corpus ES2008a-c, labelled by WS1 | 1 | 3 | 18 | Final test |

Each synthetic project has 5 weekly meetings (each held-out project has a team of 4). The generator writes a plan of task changes first, then the meetings from the plan, then checks that every planned change is in the meeting and no other change is. Some changes are hard on purpose: a task named only by a nickname, or a task whose owner is left open, which the agent may ask about.

**Unseen names.** The held-out synthetic projects use people and tasks that appear neither in the development set nor in each other. The two lists were set in the generation notebook only and are recorded in the set's manifest. An earlier version (v1) was replaced on the same day, before any system was run on it, because its two projects shared people and tasks.

**Hand check of the key.** Every expected change in the development set and in the held-out synthetic set was read against its meeting, and every due date was recomputed from the meeting dates.

- Development set: 5 of 134 items were doubtful; 2 were correct and 3 were changes missing from the key (2%). The key was not changed.
- Held-out synthetic set: 33 of 36 items were consistent and 3 were not (a deadline said in the meeting but missing in the key, and two date changes worded in a misleading way). The key was kept as the generator's plan, and 5 meeting lines were rewritten by hand to match it, before any system was run. The checker model had passed all three.
- AMI labels: a second team member checks them after the freeze, and the agreement is reported. \[Result to add.\]

**Integrity.** Each set has a manifest with the SHA-256 of every file. The held-out synthetic set was committed encrypted, with only its seal readable, because the agent's prompts were still changing until the freeze; the password is shared after the freeze tag. The test run checks every seal before it starts.

## Measures and scoring rules

The main measure is change-level F1; the project is the unit of analysis, so F1 is computed per project first and then summarised across projects.

| Measure | What it counts | Mode |
| --- | --- | --- |
| Change F1 (main) | Proposed changes against the key: correct, wrong, missed, extra; micro F1 per project, then mean and range across projects; pooled micro F1 as a second view | Both |
| Near misses, by field | An expected change found for the right task with a wrong or missing owner or due date | Both |
| Task-state accuracy | After each meeting, how many (task, field) pairs of the kept list match the key's list | Carry-forward |
| Unsupported-update rate | Proposals with no support in the meeting: an automatic proxy in every run, plus a 30-proposal hand check | Both |
| Clarification | Questions asked per meeting; answered by a simulated coordinator from the key | Both |
| Cost | Model calls, tokens and seconds per meeting; meetings over the budget | Both |
| Failures | Failed meetings, meetings where extraction fell back to the B1 rules, cases stopped by the budget | Both |

**Rules fixed before any result:**

- Every failure stays in the denominator. A meeting that fails counts all its expected changes as missed; stopped cases count as missed.
- A near miss counts as one false positive and one missed change, and is also reported by field.
- Meetings where extraction fell back to the B1 rules are reported separately, because the agent's row is then partly the baseline.
- Synthetic, hand-written and AMI results are reported separately.
- Anything not measured is written as "not measured", never as zero.
- Every result states its execution mode, the model and its version (digest), and the code commit.

## Protocol

The held-out set is run once, from a frozen version of the code, with every planned comparison in one notebook.

**Two modes.** In *carry-forward* mode each system processes a project's meetings in order and builds on its own earlier output, as it would in use; its mistakes carry over. In *reset-to-gold* mode the task list is reset to the key's list before every meeting, so each meeting is scored on its own.

**Repeats.** Three live runs per project for the agent, B2 and each ablation, one for B1. Each run starts from a fresh database. Results give the mean and the range (min-max) over repeats.

**Budget.** Per meeting: at most 25 model calls, 40,000 tokens and 5 minutes for the agent (B2: 2 calls, 30,000 tokens, 5 minutes); the per-meeting limits are enforced in code. Whole test run: at most 30 hours of compute, on a free Colab T4 with local Ollama, so no money cost.

**Order of work.**

1. 13 December: last changes to the agent (extraction rules, ablation switches). \[Owner: WS2\]
2. 16 December: full run on the development set (all systems, 3 repeats, ablations).
3. 17 December: freeze. Rules, prompts, limits and thresholds are fixed with a git tag; nothing in `prompts/`, `config/`, `eval/b1.py` or `app/baseline/` changes after it. The held-out password is shared.
4. 18-22 December: held-out run from the tag; all results reported.

**Keeping the test unseen.**

- Only the WS3 lead read the held-out synthetic meetings; after reading them she made no change to prompts, rules or limits. The AI assistant that helped her check the key was not used for any change to the agent or its prompts afterwards.
- The synthetic meetings were in the repository only encrypted until the freeze, so no team member or coding assistant could read them.
- The hand-written and AMI meetings were written and labelled by WS1 and committed in plain text before the freeze. \[Open: state whether WS1 changed prompts or rules after writing them.\]
- The test notebook refuses to run the held-out set from anything but a tag, and checks every file's seal first.

**Audio condition (secondary).** The contract also plans a run on Kokoro audio of the held-out synthetic meetings, transcribed back with faster-whisper (`datagen/audio.py`). The chain was run end to end with the real models on a short sample project that is in neither set (PR #35): 13 of 13 lines came back with the right speaker and order, and the agent, B1 and B2 ran on the result. \[Open: who runs it on the held-out synthetic meetings, and when.\]

## Results

&#91;To fill after the held-out run, 22 December. The test notebook writes every table below to `results.md`, with the charts.\]

**Held-out, main comparison** (change F1 per project, mean and range across projects; pooled F1 in brackets):

| Group | Mode | Agent | B1 rules | B2 one prompt |
| --- | --- | --- | --- | --- |
| Synthetic (2 projects) | Carry-forward | \[ \] | \[ \] | \[ \] |
| Synthetic (2 projects) | Reset-to-gold | \[ \] | \[ \] | \[ \] |
| Hand-written (1 project) | Carry-forward | \[ \] | \[ \] | \[ \] |
| Hand-written (1 project) | Reset-to-gold | \[ \] | \[ \] | \[ \] |
| AMI (1 project) | Carry-forward | \[ \] | \[ \] | \[ \] |
| AMI (1 project) | Reset-to-gold | \[ \] | \[ \] | \[ \] |

**Held-out, ablations** (reset-to-gold, all 16 meetings, each group reported separately): agent \[ \], A1 loop off \[ \], A2 search off \[ \], A3 clarification off \[ \].

**Other measures to report from the notebook:** precision and recall; near misses by field; task-state accuracy; unsupported proxy and hand check; calls, tokens and seconds per meeting and meetings over budget; failed, fallback and stopped meetings; F1 without fallback meetings.

**Development set, 16 December (code `391e639`, PR #41):** pooled change F1 carry-forward agent 0.672, B1 0.607, B2 0.676; reset-to-gold agent 0.781, B1 0.701, B2 0.710; reset-to-gold ablations A1 0.777, A2 0.773, A3 0.786 (`docs/extract_tuning.md`). **Final development run** (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run): carry-forward agent 0.721, B1 0.607, B2 0.676; reset-to-gold agent 0.798, B1 0.701, B2 0.710; reset-to-gold ablations A1 0.777, A2 0.802, A3 0.792, carry-forward A3 0.675. Asking recall rose from 0 to 0.500 (carry-forward) and 0.643 (reset-to-gold); asking precision is 0.329 and 0.456. Workload accuracy (carry-forward) agent 0.476, B1 0.409, B2 0.524. The first-pass development results are in `docs/evaluation.md`; the report gives both and says what changed between them.

**Charts:** change F1 by system and group (bar = mean, line = range over repeats); F1 per project; ablations.

## Limitations

The test is small, so differences of a few F1 points between systems should be read with the ranges, not as a ranking.

- **Small held-out set.** 16 meetings in 4 projects; the hand-written and AMI groups have one project each, so they have no range across projects.
- **Mostly synthetic data.** 45 of the 51 meetings in all sets were written by models from a plan; real meetings are messier. The AMI meetings are the one check against real speech.
- **Hand edits to the held-out key.** 5 lines of the synthetic meetings were written by a person, not the generator (3 of 36 items); every edit is recorded in the set's manifest.
- **Simulated reviewer and coordinator.** Approvals and answers to clarification questions come from code that knows the key, not from people; an approval is not a correctness check.
- **One model.** All model-based systems use `qwen3:8b`; results may differ with other models.
- **Development experiments.** Denied-approval test (carry-forward, 20% of approval requests denied, seed 42): no denied change was ever applied (B1 0 of 34, agent 0 of 25); change F1 fell from 0.607 to 0.517 (B1) and from 0.721 to 0.625 (agent), task-state accuracy from 0.757 to 0.521 and from 0.684 to 0.455. BM25 against `nomic-embed-text` for B1: 0.701 against 0.704 in reset-to-gold, 0.607 against 0.588 in carry-forward; BM25 stays. The agent with nomic was not run.
- **Scorer changes.** A plural fold (PR #50) and a normalization of written forms (PR #59) in title matching came after the development runs were scored; all of them were scored again after each change and no number changed.
- **Asking precision is low.** After PR #47 most clarification questions are about changes that did not need one (precision 0.33-0.46).
