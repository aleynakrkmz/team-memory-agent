# Design changes and Agent Design Review (second pass)


What changed between the design document of 15 November 2026 and the system frozen on 17 December (tag `freeze-2026-12-17`), and the second pass of the Agent Design Review. Every number comes from the repository's docs and the held-out run. The first pass of the review is section 8 of the design document; this file is the second pass for the frozen system.

## Changes since the design document

The core system was built as designed; the dates moved, several limits and thresholds stayed at their starting values, and most stretch items were not built.

| Planned in the design document | Final system | Why |
| --- | --- | --- |
| System frozen on 2 December | Frozen on 17 December with the tag `freeze-2026-12-17` | The last agent changes, extraction (PR #41) and owner questions (PR #47), went in after the development runs of 16 December |
| Routing thresholds recalibrated on the development set before the freeze | `bm25_tau` 0.5 and `bm25_margin` 1.5, the starting values, never tuned | See Routing thresholds below |
| 5 minutes per meeting, enforced | Enforced per hard case (300 s); per meeting only measured | Changing the loop before the freeze would have changed the system under test; no held-out meeting took more than 196 s |
| Agent asks when an owner or date is unclear | Asked almost never on the development set (3 questions in 35 meetings); PR #47 made it ask who owns a new task with no owner | Asking recall rose from 0 to 0.500 (carry-forward) and 0.643 (reset-to-gold) on the development set, and was 1.000 on the held-out synthetic set in reset-to-gold (0.834 in carry-forward) |
| B1 rules written on the sample projects | Rewritten on the development set (version 2), frozen before test data were generated | Version 1 scored F1 0.00-0.14 on the development set |
| B2 one prompt | Tuned on the development set (version 2) with the agent’s effort; version 3 measured and reverted | The contract asks for equal development effort |
| BM25 against `nomic-embed-text` (core) | Compared for B1 only; BM25 kept; the agent with nomic was not run | B1: 0.701 against 0.704 (reset-to-gold), 0.607 against 0.588 (carry-forward) |
| Command-line review list (core); Streamlit interface (stretch 4) | Command-line review list, plus a local web interface (Live Mode) instead of Streamlit | Live Mode refuses to approve a rule-blocked proposal unless `confirm_blocked` is `yes` (PR #42) |
| An outputs step (design section 3.1): a model-written draft of the meeting notes, answers to “who owns this task now?” with cited lines, and a workload view | All three added to Live Mode on 20 December (PR #69), after the held-out run: a read-only Team outputs panel computed by code from the approved list, with no model call; PR #70 lets the notes panel show any saved meeting | Departure: the notes are a template, not a model call, because the prompts were frozen; a template also cites exactly the lines the coordinator approved. The three views are outside the evaluated system and change no evaluation number |
| Approved message sending (stretch 4) | Not built; the agent still has no sending tool | Stretch item, dropped under the cut rule |
| Parakeet TDT 0.6B v2 comparison (stretch 1) | Not tried; faster-whisper `small.en` only | Stretch item, dropped under the cut rule |
| AMI headset-audio run (stretch 3) | Not run | Stretch item, dropped under the cut rule |
| Audio condition on the held-out synthetic meetings | Run on 18 December, carry-forward only, with four departures: torch 2.15.0, Whisper on CPU, Ollama 0.40.23 kept, a decryption cell (docs/heldout\_audio\_results.md) | torch 2.16.0, released on 17 December, broke Kokoro; the Colab GPU lacked the CUDA 12 library faster-whisper needs |
| Second check of the hand-written and AMI labels on 2 December | Done after the freeze: 17 of 18 agreed, two changes missing from the key; the key was not changed |  |

One core item was not done: the hand-timed rebuild of three meetings (design section 2.1), meant to show how long a coordinator spends rebuilding the task list by hand today. The cost of the manual work in Section 2.1 of the design therefore stays an estimate, not a measurement.

Two safety controls were added that the design did not have: a no-progress guard (a repeated identical tool call ends the case with an automatic escalate) and `store verify`, which lists task versions with no approval behind them (PR #43).

## Routing thresholds

The two routing thresholds were frozen at the design’s starting values without any tuning: `bm25_tau` 0.5 (an update skips the agent only if its top task scores at least this; a new task skips it only if no open task does) and `bm25_margin` 1.5 (the top task must score at least 1.5 times the second).

- **Planned:** recalibrate both on the development set before the freeze, logging every change with its reason (design section 3.5).
- **What happened:** no tuning run was made before the freeze, so the thresholds stayed at the design’s starting values. `config/routing.json` still carries the starting values, and the contract records this as a departure.
- **What it means for the results:** the thresholds decide which cases go to the agent loop and which go straight to the validator. With untuned values, the split between clear and hard cases is the design’s guess, not a measured choice, so the ablation of the loop (A1) measures the loop at that split only.
- **Why not after the freeze:** the contract freezes rules, prompts, limits and thresholds before the test; tuning them afterwards would make the test system a different one. The matcher comparison (`docs/matcher_bm25_vs_nomic.md`) names tuning for any future matcher change as work after the course.

## Agent Design Review, second pass

The second pass answers the same twelve questions for the frozen system, with the evidence the first pass could only promise; the third column says what changed since 15 November.

| Question | Answer for the frozen system | Changed since the first pass |
| --- | --- | --- |
| 1 Task | Keep a small team’s task list up to date across meetings, each change linked to the line that supports it, for the team’s coordinator. | No change. |
| 2 Why an agent? | Clear cases go through code; hard cases (unclear task, missing field, conflict) go to a loop that can search earlier meetings, read task history, ask or abstain. Tested, not assumed: on the held-out set the agent beats the rules everywhere but AMI (synthetic, reset-to-gold 0.724 against 0.231) but not a tuned single prompt (B2 0.737). On hand-written meetings it leads B2 in reset-to-gold (0.857 against 0.700). | Now measured. The answer is weaker than the first pass expected: the loop adds about 0.07 F1 and questions about 0.04 on the synthetic meetings where nothing fell back; search adds nothing. |
| 3 Tools | `search_meetings`, `get_task_history`, `get_team_profile` (read only), `ask_clarification`, `propose_update`, `abstain`, `escalate`. | Same seven tools. |
| 4 Data access | Reads transcripts, task histories and the team profile through its tools; writes nothing itself. Only synthetic and public (AMI) data. | No change. |
| 5 Memory | One append-only SQLite file per project: transcript lines, task versions, proposals, clarifications, approvals. Triggers refuse every update and delete. | `store verify` added: it lists task versions with no approval behind them (PR #43). |
| 6 What can go wrong? | Wrong matching, unsupported changes, injected text, speech-to-text errors, extraction failing. The four moves: ask (owner left open), investigate (search, history), abstain, escalate (contradiction, blocked change, no progress). | Measured: an injected line cited with a real line passes Rule 2 (4 of 28 attacks committed on the development set); extraction fell back to the B1 rules in 2 of 10 held-out synthetic meetings (carry-forward); a no-progress guard was added. Found after the freeze: BM25 scores every task 0 when only two are open, which lost 8 held-out updates (report draft, Results). |
| 7 Least privilege | No writing to the task list, no delete, no sending, no file reading, no internet, no code execution. | No change; message sending was never built. |
| 8 Human approval | Every task-list change needs the coordinator’s approval, bound to one proposal and one task version, used once, checked again at commit. Logs and records are preauthorized internal writes; deleting history and judging a person are prohibited and tested. | Tested: with 20% of approval requests denied, no denied change was ever applied (agent 0 of 25). Live Mode needs a typed `yes` for a rule-blocked proposal (PR #42). The reviewer is still not authenticated (residual risk 3). |
| 9 Success metric | Change F1 per project and pooled; task-state and workload accuracy; unsupported-update rate (automatic proxy and a 30-proposal hand check); asking precision, recall and resolution rate. No LLM judge. | Clarification measures added. Hand check on the held-out set: 20 supported, 5 partly, 5 not supported, 4 of them from meetings where extraction fell back. |
| 10 Cost and latency | Calls, tokens and seconds recorded per meeting; 25 calls and 40,000 tokens enforced per meeting, 300 s per hard case. Largest held-out meeting: 10 calls, 28,917 tokens, 196 s. | The 5-minute limit is enforced per hard case, not per meeting (contract departure). |
| 11 Traces and logging | A JSONL trace is written as the run happens, one line per stage (ingest, extract, match with every BM25 score, route with its reasons, each agent tool call, validate, review, commit, run stop reason), with latency and token counts. Approvals live separately in SQLite. Each evaluation run also writes a run record with the code commit, model digest, and prompt and config hashes. | Run records now carry the model digest and the code commit; saved runs can be scored again by replay, and the replay reproduced every development run. |
| 12 Reproducibility | `uv.lock` and pinned speech packages (PR #61), `.env.example`, no keys in the repository; the test was run from a git tag; at temperature 0 the three repeats of every system gave identical results. | Freeze tag, sealed test set and replay added. |
