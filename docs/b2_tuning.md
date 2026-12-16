# Tuning the B2 prompt on dev set v1

Design §2.2 and §6.5 (contract field 2): B2's prompt *"is developed on the development set with the same effort
as the agent's"*. The first evaluation pass listed this as a departure: `prompts/b2.md` was still the first
version, written on the two sample projects, while the agent's prompts had been revised on dev set v1. This page
records how B2's prompt was tuned, so the comparison with the agent is fair and can be checked.

## Why the prompt had to change

An untuned baseline makes the agent look better than it is. The design keeps B2 as a genuine best-effort
alternative ("if B2 wins, we report that as the result"), so B2 gets the same kind of work the agent got: read its
errors on the development set, change the prompt, measure again, keep what helps, revert what does not.

The errors of version 1 showed one dominant failure that has nothing to do with B2's design (one prompt over the
whole history) and everything to do with how the prompt asked for the output:

- **Updates without a task id.** In 53 changes, B2 found a change to an existing task (assign, complete,
  set_due_date, cancel), named the task with its exact title from the list, and left `task_id` null. The pipeline
  drops such a change (`unknown task id None`, `app/baseline/b2.py`), so each one became a missed change. Example:
  in dev01 meeting 2 it returned `complete "Search filters"` and `complete "Database schema"` while the task list
  showed them as T1 and T2.
- **Creates with fields left out**: 7 without the owner who accepted the task on the next line, 8 without the
  deadline said a line later, and descriptions copied as whole sentences ("We need a new icon set").

The agent had the same empty-task-id failure and was fixed for it (PR #26). Leaving B2 with it would compare a
fixed agent with an unfixed baseline.

## What was held fixed

Only `prompts/b2.md` changed. The code (`app/baseline/b2.py`, main at `4bbb3e7`), the response schema, the model
(`qwen3:8b`, digest 500a1f067a9f, temperature 0, thinking off, 32k context), B2's ceilings (2 calls, 30,000 tokens,
5 minutes per meeting), the validator, the simulated reviewer and the scorer are the same in every run. Every run
used dev set v1 only, unchanged (all 92 files match the SHA-256 manifest); no held-out material was read.

## Versions and results

Dev set v1 (7 projects × 5 meetings, 134 expected changes), carry-forward mode, one live run per version, on an
Apple M5 (8 December 2026), `eval/harness.py --config b2 --mode carry`.

| Version | Change to the prompt | TP / FP / FN | Precision | Recall | Change F1 (pooled) | F1 per project: mean (range) |
|---|---|---|---|---|---|---|
| v1 | The first version (sample projects) | 47 / 14 / 87 | 0.770 | 0.351 | 0.482 | 0.469 (0.231–0.688) |
| **v2** | Rules below | **74 / 3 / 60** | **0.961** | **0.552** | **0.701** | **0.688 (0.500–0.919)** |
| v3 | v2 plus "a new task given to someone is one create, never an assign" | 71 / 6 / 63 | 0.922 | 0.530 | 0.673 | 0.669 (0.516–0.788) |

v2 is better than v1 in **every one of the 7 projects**, not only on average:

| Project | dev01 | dev02 | dev03 | dev04 | dev05 | dev06 | dev07 |
|---|---|---|---|---|---|---|---|
| v1 F1 | 0.533 | 0.606 | 0.522 | 0.370 | 0.231 | 0.333 | 0.688 |
| v2 F1 | 0.621 | 0.727 | 0.692 | 0.688 | 0.667 | 0.500 | 0.919 |

Where the gain comes from (v1 → v2):

- Changes dropped for an empty task id: 53 → 42. Correct updates to existing tasks: 5 → 26 (complete 3 → 14).
- False positives: 14 → 3. Creates with a missing owner or deadline: 15 → 1 (plus one with a wrong owner).
- Cost is unchanged: 1.0 model call per meeting; about 2,400 tokens (v1) and 2,700 (v2) per meeting.

**v2's changes** (all in "Rules for the fields", plus one example):

1. `task_id` is required for assign, set_due_date, complete and cancel: find the task in the task list and copy the
   id from the first column; the speakers may name it loosely; a change with a null id is thrown away; if no row
   fits, use `unclear`.
2. `description` is a short title of two to five words, not the sentence.
3. `owner` for create and assign is the person the task is given to or who accepts it, also when the acceptance
   is on the next line.
4. `due_phrase` for create may be on a later line about the task; for set_due_date it is required.
5. One worked example of a complete with its task id.

**v3 was reverted.** It targeted the 25 assign changes that v2 still sent without a task id, many of which were new
tasks labelled as assign. Dropped changes barely moved (42 → 41) while false positives rose (3 → 6) and F1 fell
(0.701 → 0.673). The repository keeps v2.

## Limits

- One run per version. On the T4 the first-pass B2 repeats ranged 0.408–0.421, so differences of about 0.03, such
  as v2 against v3, may be run-to-run variation; the v1 → v2 gain (+0.22, every project) is far larger.
- These runs are on an Apple M5; the first-pass numbers are from a Colab T4, and the same settings can give
  different answers on different hardware (v1 here: 0.482; on the T4: 0.412). The numbers to report are three
  repeats of v2 on the T4 in both modes, next to the agent and B1 measured the same way.
- The worked example uses a task title and a name that occur in dev01. dev01 improved less than the other
  projects (0.533 → 0.621), so the example did not make B2 learn that project.
- 42 changes are still dropped for an empty task id, most of them assigns. No further version was tried, so that
  the effort stays comparable to the agent's (three versions measured, one kept).
- The prompt is frozen with the system at the freeze tag and is not changed after the held-out set is generated.

## Ported into the agent extractor

On 12 December 2026 the v2 field rules above, not the reverted v3 rule, were copied into `prompts/extract.md`
and adapted to the candidate schema (no `task_id`, no `unclear` list). `prompts/b2.md` is unchanged. What moved,
what did not, and why is in `docs/extract_tuning.md`. Gözde later measured the extractor on dev set v1 (16 December, code `391e639`, PR #41). Those pooled F1 figures are in that page: carry-forward agent 0.672, B1 0.607, B2 0.676; reset-to-gold agent 0.781, B1 0.701, B2 0.710; ablations A1 0.777, A2 0.773, A3 0.786. They are not the B2 tuning numbers on this page, and they are not a measurement of `main` after PR #47.
