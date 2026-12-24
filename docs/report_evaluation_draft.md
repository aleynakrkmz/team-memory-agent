# Final report: Evaluation section (draft)

**Draft, 17 December 2026.** The held-out results are in. Everything in square brackets is still open and must be gone before the report is submitted.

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
- AMI labels: a second team member checked them after the freeze, reading each meeting against the key. He agreed with 17 of the 18 expected changes. For one (meeting 1, technical functions design) he read the owner as left open, where the key gives Iain from his role. He also found two changes missing from the key: Rose preparing the next agenda (meeting 1) and the minutes being completed (meeting 2). No system proposed either, so the AMI scores do not depend on them. The key was not changed after the freeze.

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

1. Up to 16 December: last changes to the agent (extraction, PR #41; owner questions, PR #47; ablation switches). Owner: WS2.
2. 16 December: full run on the development set (all systems, 3 repeats, ablations).
3. 17 December: freeze. Rules, prompts, limits and thresholds are fixed with a git tag; nothing in `prompts/`, `config/`, `eval/b1.py` or `app/baseline/` changes after it. The held-out password is shared.
4. 17 December: held-out run from the tag (six notebook parts, 92 runs); all results reported.

**Keeping the test unseen.**

- Only the WS3 lead read the held-out synthetic meetings; after reading them she made no change to prompts, rules or limits. The AI assistant that helped her check the key was not used for any change to the agent or its prompts afterwards.
- The synthetic meetings were in the repository only encrypted until the freeze, so no team member or coding assistant could read them.
- The hand-written and AMI meetings were written and labelled by WS1 and committed in plain text before the freeze. After writing and labelling them, WS1 made no change to prompts, rules or limits.
- The test notebook refuses to run the held-out set from anything but a tag, and checks every file's seal first.

**Audio condition (secondary).** The contract also plans a run on Kokoro audio of the held-out synthetic meetings, transcribed back with faster-whisper (`datagen/audio.py`). The chain was run end to end with the real models on a short sample project that is in neither set (PR #35): 13 of 13 lines came back with the right speaker and order, and the agent, B1 and B2 ran on the result. The WS1 lead ran it on the held-out synthetic meetings on 18 December, from the tag, in carry-forward mode (results below; `docs/heldout_audio_results.md`).

## Results

**Held-out run, 17 December 2026.** Code `41b3988` (tag `freeze-2026-12-17`), `qwen3:8b` (digest `500a1f06…`), live, 92 runs, no failed meeting. The three repeats of the agent, B2 and every ablation gave the same result row by row for every project, so every range over repeats is zero. Full tables: `docs/heldout_results.md`.

**Held-out, main comparison** (change F1 per project, mean and range across projects, then pooled F1):

| Group | Mode | Agent | B1 rules | B2 one prompt |
| --- | --- | --- | --- | --- |
| Synthetic (2 projects, 36 changes) | Carry-forward | 0.475 (0.429-0.522); pooled 0.471 | 0.155 (0.080-0.231); pooled 0.157 | 0.551 (0.435-0.667); pooled 0.566 |
| Synthetic (2 projects, 36 changes) | Reset-to-gold | 0.704 (0.560-0.848); pooled 0.724 | 0.225 (0.174-0.276); pooled 0.231 | 0.716 (0.583-0.848); pooled 0.737 |
| Hand-written (1 project, 12 changes) | Carry-forward | 0.700 | 0.300 | 0.700 |
| Hand-written (1 project, 12 changes) | Reset-to-gold | 0.857 | 0.600 | 0.700 |
| AMI (1 project, 18 changes) | Carry-forward | 0.000 | 0.000 | 0.000 |
| AMI (1 project, 18 changes) | Reset-to-gold | 0.000 | 0.000 | 0.000 |

**Precision and recall.** On the synthetic set in reset-to-gold the agent and B2 found the same 21 of 36 changes (recall 0.583); the agent's precision is 0.955, B2's 1.000. In carry-forward the agent found 12 (precision 0.800, recall 0.333), B2 15 (0.882, 0.417), B1 4. Both model systems miss changes far more often than they propose wrong ones.

**Kept task list** (carry-forward). Task-state accuracy: synthetic agent 0.475, B2 0.447, B1 0.155; hand-written agent 0.863, B2 0.695, B1 0.526. Workload accuracy: synthetic agent 0.250, B2 0.267, B1 0.200; hand-written agent 0.556, B2 0.222, B1 0.222. On AMI every system keeps a wrong list (task-state accuracy 0).

**Clarification** (agent). Synthetic, reset-to-gold: the agent asked about every change that needed a question (asking recall 1.000) and every question was resolved (1.000); asking precision 0.584, 0.80 questions per meeting. Carry-forward: recall 0.834, resolution 0.750, precision 0.584. Hand-written: recall 1.000, precision 0.500. On AMI it asked nothing.

**Held-out, ablations** (reset-to-gold, pooled F1):

| Group | Agent | A1 loop off | A2 search off | A3 clarification off |
| --- | --- | --- | --- | --- |
| Synthetic | 0.724 | 0.607 | 0.712 | 0.561 |
| Hand-written | 0.857 | 0.818 | 0.857 | 0.818 |
| AMI | 0.000 | 0.000 | 0.000 | 0.000 |

Part of these differences does not come from the part that was switched off. Extraction is the same code in all four configurations, yet in the synthetic set it fell back to the B1 rules in two meetings of `test02` (meetings 1 and 4) in the ablation runs (A1: one of them, A2: one, A3: both) and in none of the full agent's reset runs. On the 8 synthetic meetings where no configuration fell back, pooled F1 is agent 0.696, A1 0.622, A2 0.750, A3 0.652. So, measured on the same meetings, the loop adds about 0.07 and clarification about 0.04, while search adds nothing (the agent without search is 0.05 higher). On the development set the three ablations were within about 0.02 of the full agent. The contract's rule (all meetings, fallbacks in the denominator) gives the table above; both views are reported.

**Cost and failures.** Agent, synthetic, reset-to-gold: 5.7 model calls, 10,444 tokens and 41.6 seconds per meeting; B2 1 call, 3,583 tokens, 16.1 seconds. The largest meeting of any run used 10 calls, 28,917 tokens and 196 seconds, so no meeting with recorded usage went over the budget (25 calls, 40,000 tokens, 300 seconds). No meeting failed. Agent extraction fell back to the B1 rules in 2 of 10 synthetic meetings in carry-forward (in each repeat) and in none in reset-to-gold; in hand-written meeting 3 in both modes; in AMI meetings 2 and 3 in reset-to-gold. Without the fallback meetings the agent's pooled F1 is 0.550 (synthetic, carry-forward) and 0.857 (hand-written, carry-forward). Stopped cases (the loop's no-progress guard or a stale proposal, never the budget) count as missed: 10 per run in synthetic carry-forward and 6 in reset-to-gold.

**Unsupported proposals.** The WS3 lead checked 30 of the agent's committed proposals against the lines they cite (reset-to-gold, repeat 1, drawn with seed 773 by `eval/unsupported_check.py`; the key was not shown): 20 supported, 5 partly supported (the task is said but a field is not) and 5 not supported (`docs/unsupported_check_heldout.csv`). Four of the five come from the two AMI meetings in which extraction fell back to the B1 rules, so they are B1 output; the fifth is a synthetic create with no support in its lines. Without the AMI fallback meetings, 1 of 26 is not supported. The automatic proxy for the same runs is 0.062 (synthetic), 0.000 (hand-written) and 1.000 (AMI). On the development set the same check found 30 of 30 supported.

**Audio condition** (held-out synthetic, carry-forward; `docs/heldout_audio_results.md`). Speech-to-text was not the bottleneck: after both sides are put in one written form the word error rate is 0.014 (`test01`) and 0.029 (`test02`), 0.094 and 0.112 raw, and no expected change lost its evidence lines. Pooled F1, written against audio transcripts in the same session: agent 0.464 and 0.584, B2 0.591 and 0.599, B1 0.157 and 0.085. The agent's gain comes from one project: in `test01` the written transcript makes it miss a new task in meeting 2, and in carry-forward that miss takes meeting 3 with it; in `test02` it is slightly lower with audio (0.452 against 0.441). So audio did not hurt the model-based systems, but it does not help them either. B1 gets worse because its rules match exact wording, which Whisper changes. The run departed from the plan in four ways (torch 2.15.0, Whisper on CPU, Ollama 0.40.23 kept, decryption cell), all listed in that file. Its repeats were not always identical, unlike the main run, and its written agent run on `test02` scored 0.452 against 0.429 in the main run; the cause was not found. The main held-out numbers above come from the main run; the audio run is read only as a written-against-audio comparison inside one session.

**Matching with two open tasks** (found after the freeze, 23 December). The BM25 library gives a word that appears in one of two open tasks an IDF of zero, so with only two open tasks every match score is 0, below τ 0.5, even when the update names its task exactly. Four of the ten synthetic meetings had two open tasks in reset-to-gold (`test01` meetings 3-5, `test02` meeting 4); the traces show a best score of 0 for every candidate there, and those updates went to the agent as "task unclear". None of the 8 updates in those meetings was found by the agent or B1; B2, which does not use BM25, found 3. Elsewhere the agent found 6 of 11 updates. These 8 are more than half of the agent's 15 misses on the synthetic set in reset-to-gold. The matcher was not changed, because it is part of the tested system; the result is reported as it came out, and the matcher is the first item of future work.

**AMI.** Every system scores 0 on the three AMI meetings. In this real design meeting the work is shared out implicitly, rarely as a named task with an owner and a date. B1 proposed titles that match no expected task; B2 proposed some of the right tasks one meeting after the key places them, which the per-meeting scorer counts as wrong. The result says the systems, as built and tuned on synthetic meetings, do not yet work on real speech of this kind; it is not a scoring fault.

**Reading the results.** The agent is clearly better than the rule baseline everywhere but on AMI. It is not better than a single well-tuned prompt on the held-out synthetic set: B2 is slightly ahead in reset-to-gold (0.737 against 0.724) and clearly ahead in carry-forward (0.566 against 0.471), where two meetings in which the agent's extraction fell back cost it. On the hand-written meetings the agent is ahead in reset-to-gold (0.857 against 0.700) and equal in carry-forward, and it keeps a more correct task list (task-state 0.863 against 0.695). With one hand-written project these are differences of one or two changes. Compared with the development set (agent 0.798, B2 0.710 in reset-to-gold), the agent's lead over B2 did not hold on unseen synthetic meetings from another model family.

**Development set, 16 December (code `391e639`, PR #41):** pooled change F1 carry-forward agent 0.672, B1 0.607, B2 0.676; reset-to-gold agent 0.781, B1 0.701, B2 0.710; reset-to-gold ablations A1 0.777, A2 0.773, A3 0.786 (`docs/extract_tuning.md`). **Final development run** (code `e5ca1f2`, PR #47, the same agent code as `main`; 16 December, one live run): carry-forward agent 0.721, B1 0.607, B2 0.676; reset-to-gold agent 0.798, B1 0.701, B2 0.710; reset-to-gold ablations A1 0.777, A2 0.802, A3 0.792, carry-forward A3 0.675. Asking recall rose from 0 to 0.500 (carry-forward) and 0.643 (reset-to-gold); asking precision is 0.329 and 0.456. Workload accuracy (carry-forward) agent 0.476, B1 0.409, B2 0.524. The first-pass development results are in `docs/evaluation.md`; the report gives both and says what changed between them.

**Charts:** change F1 by system and group; F1 per project; ablations (written by the test notebook; no range bars, as the repeats did not differ).

## What the results support

Read with Lecture 13's five questions for placing a result:

- **Claim.** On 10 unseen synthetic meetings from another model family and 3 hand-written meetings, the agent finds task changes clearly more accurately than fixed rules (B1) and about as accurately as one tuned prompt (B2). It does not handle real meetings (AMI).
- **Evidence.** 16 held-out meetings, 66 expected changes, 4 projects. B2 and B1 were tuned on the development set with effort comparable to the agent's. Three repeats were identical at temperature 0, so the only spread is across projects.
- **Validity.** The test set was sealed until the freeze and run once from the tag; the scoring rules were fixed before any result; no one who read held-out material changed prompts, rules or limits afterwards. The synthetic test meetings come from a different model family (gemma3) than the development set (mistral-nemo).
- **Cost.** On the synthetic set (reset-to-gold) the agent uses 5.7 calls, 10,444 tokens and 41.6 seconds per meeting, B2 1 call, 3,583 tokens and 16.1 seconds: about three times the tokens for no gain in F1 there.
- **Transfer.** The main limit is real speech: all three systems score 0 on AMI, so the result does not carry over to real meetings without new data and development.

## Future work

Following Lecture 13, each item names the technique, the behaviour it would change and the measurement needed before adoption.

- **Matching with few open tasks.** BM25 scores are 0 when only two tasks are open (see Results). Replace the IDF with one that stays positive for small lists, or fall back to exact title matching below three open tasks, then measure update recall on meetings with one or two open tasks, on a new development set.
- **Routing and asking as measured decisions.** Whether a case goes to the agent (τ and the margin, never tuned) and whether the agent asks (asking precision 0.584 on the synthetic set) are decisions that can be measured. The next step is to tune them on a new development set, by rule or prompt first and a learned router only if those fall short, and to test on a new sealed set: change F1 on hard cases, asking precision and recall, and cost per meeting.
- **Extraction that does not fall back.** Extraction fell back to the B1 rules in 2 of 10 synthetic meetings (carry-forward) and 2 of 3 AMI meetings (reset-to-gold); without the synthetic fallback meetings the agent's carry-forward F1 is 0.550 instead of 0.471. Measure the fallback rate per meeting before and after any change to extraction.
- **Real meetings.** Develop on real meeting transcripts, with labels checked by a second person, and test on a new sealed set of real meetings; the AMI result is the baseline to beat.

## Limitations

The test is small, so differences of a few F1 points between systems should be read with the ranges, not as a ranking.

- **Small held-out set.** 16 meetings in 4 projects; the hand-written and AMI groups have one project each, so they have no range across projects.
- **Mostly synthetic data.** 45 of the 51 meetings in all sets were written by models from a plan; real meetings are messier. The AMI meetings are the one check against real speech.
- **Repeats did not vary.** At temperature 0 the three repeats gave the same result, so they show the runs are reproducible but say nothing about how much the result would change with another sample of meetings; the ranges across projects are the only spread.
- **Extraction fallback is uneven.** The same extraction fell back in some configurations and not others on the same meeting, which moves the ablation numbers by several points (see Results).
- **No real speech handled.** All systems score 0 on the AMI meetings.
- **Hand edits to the held-out key.** 5 lines of the synthetic meetings were written by a person, not the generator (3 of 36 items); every edit is recorded in the set's manifest.
- **Simulated reviewer and coordinator.** Approvals and answers to clarification questions come from code that knows the key, not from people; an approval is not a correctness check.
- **One model.** All model-based systems use `qwen3:8b`; results may differ with other models.
- **Development experiments.** Denied-approval test (carry-forward, 20% of approval requests denied, seed 42): no denied change was ever applied (B1 0 of 34, agent 0 of 25); change F1 fell from 0.607 to 0.517 (B1) and from 0.721 to 0.625 (agent), task-state accuracy from 0.757 to 0.521 and from 0.684 to 0.455. BM25 against `nomic-embed-text` for B1: 0.701 against 0.704 in reset-to-gold, 0.607 against 0.588 in carry-forward; BM25 stays. The agent with nomic was not run.
- **Scorer changes.** A plural fold (PR #50) and a normalization of written forms (PR #59) in title matching came after the development runs were scored; all of them were scored again after each change and no number changed.
- **Asking precision is low.** After PR #47 most clarification questions are about changes that did not need one (precision 0.33-0.46).
