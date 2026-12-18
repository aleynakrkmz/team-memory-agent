# Held-out results (test run, 17 December 2026)

The full tables of the one held-out run. The report section that reads them is `docs/report_evaluation_draft.md` (Results); the rules are in `docs/evaluation_contract.md`.

- **Code:** `41b3988` (tag `freeze-2026-12-17`), no uncommitted changes; prompts sha `4bf38abb57de1638`, config sha `f1d11fb20827b7ac`. All 92 runs record the same values.
- **Model:** `qwen3:8b`, digest `500a1f067a9f…b8b41`, temperature 0, thinking off, 32k context; local Ollama on a free Colab T4. Execution mode: live (B1: live, no model).
- **Data:** held-out synthetic v2 (`test01`, `test02`, 10 meetings, 36 expected changes), hand-written (`hw01`, 3 meetings, 12), AMI (`ami01`, 3 meetings, 18). Every seal was checked before each part ran.
- **Runs:** 92 in all, every one finished, no failed meeting. B1 once per project and mode; agent and B2 three times per project and mode; A1-A3 three times per project in reset-to-gold. The test notebook was run in six parts, all from the tag, between 16:00 and 18:25 UTC on 17 December.
- **Repeats:** the three repeats of every system gave the same row-level result for every project (checked row by row), so the ranges over repeats are zero and every number below is the same in each repeat.

Columns: F1 is computed per project and then averaged across projects (range in brackets); pooled F1 adds the counts of all projects in a group. A near miss counts as one false positive and one missed change. "Without fallback meetings" leaves out the meetings in which the agent's extraction fell back to the B1 rules. Task-state and workload accuracy are measured in carry-forward only. B1, B2 and A3 cannot ask, so the asking measures are n/a for them.

## Change F1

| group | system | mode | repeats | F1 across projects: mean (range) | pooled F1 mean (min-max) | precision | recall | found k / n (mean over repeats) | near misses / run | pooled F1 without fallback meetings |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| synthetic | Agent | carry | 3 | 0.475 (0.429-0.522) | 0.471 | 0.800 | 0.333 | 12.0 / 36 | 0.5 (0.0-1.0) | 0.550 |
| synthetic | Agent | reset | 3 | 0.704 (0.560-0.848) | 0.724 | 0.955 | 0.583 | 21.0 / 36 | 0.5 (0.0-1.0) | same (no fallback) |
| synthetic | B1 rules | carry | 1 | 0.155 (0.080-0.231) | 0.157 | 0.267 | 0.111 | 4.0 / 36 | 1.5 (1.0-2.0) | same (no fallback) |
| synthetic | B1 rules | reset | 1 | 0.225 (0.174-0.276) | 0.231 | 0.375 | 0.167 | 6.0 / 36 | 2.0 | same (no fallback) |
| synthetic | B2 one prompt | carry | 3 | 0.551 (0.435-0.667) | 0.566 | 0.882 | 0.417 | 15.0 / 36 | 1.0 | same (no fallback) |
| synthetic | B2 one prompt | reset | 3 | 0.716 (0.583-0.848) | 0.737 | 1.000 | 0.583 | 21.0 / 36 | 0.0 | same (no fallback) |
| synthetic | A1 loop off | reset | 3 | 0.594 (0.500-0.688) | 0.607 | 0.850 | 0.472 | 17.0 / 36 | 1.0 | 0.667 |
| synthetic | A2 search off | reset | 3 | 0.710 (0.692-0.727) | 0.712 | 0.913 | 0.583 | 21.0 / 36 | 0.5 (0.0-1.0) | 0.778 |
| synthetic | A3 clarification off | reset | 3 | 0.553 (0.500-0.606) | 0.561 | 0.762 | 0.444 | 16.0 / 36 | 1.0 | 0.652 |
| hand-written | Agent | carry | 3 | 0.700 | 0.700 | 0.875 | 0.583 | 7.0 / 12 | 1.0 | 0.857 |
| hand-written | Agent | reset | 3 | 0.857 | 0.857 | 1.000 | 0.750 | 9.0 / 12 | 0.0 | 0.857 |
| hand-written | B1 rules | carry | 1 | 0.300 | 0.300 | 0.375 | 0.250 | 3.0 / 12 | 3.0 | same (no fallback) |
| hand-written | B1 rules | reset | 1 | 0.600 | 0.600 | 0.750 | 0.500 | 6.0 / 12 | 1.0 | same (no fallback) |
| hand-written | B2 one prompt | carry | 3 | 0.700 | 0.700 | 0.875 | 0.583 | 7.0 / 12 | 1.0 | same (no fallback) |
| hand-written | B2 one prompt | reset | 3 | 0.700 | 0.700 | 0.875 | 0.583 | 7.0 / 12 | 1.0 | same (no fallback) |
| hand-written | A1 loop off | reset | 3 | 0.818 | 0.818 | 0.900 | 0.750 | 9.0 / 12 | 0.0 | 0.800 |
| hand-written | A2 search off | reset | 3 | 0.857 | 0.857 | 1.000 | 0.750 | 9.0 / 12 | 0.0 | 0.857 |
| hand-written | A3 clarification off | reset | 3 | 0.818 | 0.818 | 0.900 | 0.750 | 9.0 / 12 | 0.0 | 0.800 |
| AMI | Agent | carry | 3 | 0.000 | 0.000 | not measured | 0.000 | 0.0 / 18 | 0.0 | same (no fallback) |
| AMI | Agent | reset | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | 0.000 |
| AMI | B1 rules | carry | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | same (no fallback) |
| AMI | B1 rules | reset | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | same (no fallback) |
| AMI | B2 one prompt | carry | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | same (no fallback) |
| AMI | B2 one prompt | reset | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | same (no fallback) |
| AMI | A1 loop off | reset | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | 0.000 |
| AMI | A2 search off | reset | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | 0.000 |
| AMI | A3 clarification off | reset | 3 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 / 18 | 0.0 | 0.000 |

## Task state, workload, asking, unsupported proposals

| group | system | mode | task-state accuracy (carry) | workload accuracy (carry) | asking precision | asking recall | resolution rate | questions / meeting | unsupported (proxy) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| synthetic | Agent | carry | 0.475 (0.369-0.582) | 0.250 (0.000-0.500) | 0.584 (0.500-0.667) | 0.834 (0.667-1.000) | 0.750 (0.500-1.000) | 0.50 (0.40-0.60) | 0.167 (0.000-0.333) |
| synthetic | Agent | reset |  |  | 0.584 (0.500-0.667) | 1.000 | 1.000 | 0.80 (0.40-1.20) | 0.062 (0.000-0.125) |
| synthetic | B1 rules | carry | 0.155 (0.149-0.162) | 0.200 (0.100-0.300) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.555 (0.444-0.667) |
| synthetic | B1 rules | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.416 (0.333-0.500) |
| synthetic | B2 one prompt | carry | 0.447 (0.345-0.548) | 0.267 (0.233-0.300) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.046 (0.000-0.091) |
| synthetic | B2 one prompt | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.000 |
| synthetic | A1 loop off | reset |  |  | not measured | 0.000 | not measured | 0.00 | 0.038 (0.000-0.077) |
| synthetic | A2 search off | reset |  |  | 0.375 (0.000-0.750) | 0.500 (0.000-1.000) | 1.000 | 0.60 (0.40-0.80) | 0.035 (0.000-0.071) |
| synthetic | A3 clarification off | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.107 (0.000-0.214) |
| hand-written | Agent | carry | 0.863 | 0.556 | 0.500 | 1.000 | 1.000 | 0.67 | 0.000 |
| hand-written | Agent | reset |  |  | 0.500 | 1.000 | 1.000 | 0.67 | 0.000 |
| hand-written | B1 rules | carry | 0.526 | 0.222 | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.250 |
| hand-written | B1 rules | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.125 |
| hand-written | B2 one prompt | carry | 0.695 | 0.222 | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.000 |
| hand-written | B2 one prompt | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.000 |
| hand-written | A1 loop off | reset |  |  | not measured | 0.000 | not measured | 0.00 | 0.100 |
| hand-written | A2 search off | reset |  |  | 0.500 | 1.000 | 1.000 | 0.67 | 0.000 |
| hand-written | A3 clarification off | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 0.100 |
| AMI | Agent | carry | 0.000 | 0.000 | not measured | 0.000 | not measured | 0.00 | not measured |
| AMI | Agent | reset |  |  | not measured | 0.000 | not measured | 0.00 | 1.000 |
| AMI | B1 rules | carry | 0.000 | 0.278 | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 1.000 |
| AMI | B1 rules | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 1.000 |
| AMI | B2 one prompt | carry | 0.000 | 0.000 | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 1.000 |
| AMI | B2 one prompt | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 1.000 |
| AMI | A1 loop off | reset |  |  | not measured | 0.000 | not measured | 0.00 | 1.000 |
| AMI | A2 search off | reset |  |  | not measured | 0.000 | not measured | 0.00 | 1.000 |
| AMI | A3 clarification off | reset |  |  | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | n/a (cannot ask) | 1.000 |

## Cost and failures

Per meeting, over all runs of a row. Calls and tokens are "not measured" where some meetings of the row fell back to the B1 rules, as those meetings record no model usage. Over all model runs the largest meeting used 10 calls, 28,917 tokens and 196 seconds, under the budget of 25 calls, 40,000 tokens and 300 seconds; no meeting with recorded usage went over it, and no fallback meeting took more than 300 seconds. "Stopped cases" are agent cases ended by the loop's no-progress guard (a repeated tool call) or because the proposal went stale; none was stopped by the budget. They count as missed.

| group | system | mode | calls / meeting | tokens / meeting | seconds / meeting | failed meetings | fallback meetings | stopped cases |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| synthetic | Agent | carry | not measured | not measured | 42.7 | 0 / 30 | 6 | 30 |
| synthetic | Agent | reset | 5.7 | 10444 | 41.6 | 0 / 30 | 0 | 18 |
| synthetic | B1 rules | carry | 0 | 0 | 0.3 | 0 / 10 | 0 | 0 |
| synthetic | B1 rules | reset | 0 | 0 | 0.7 | 0 / 10 | 0 | 0 |
| synthetic | B2 one prompt | carry | 1.0 | 3583 | 17.1 | 0 / 30 | 0 | 0 |
| synthetic | B2 one prompt | reset | 1.0 | 3583 | 16.1 | 0 / 30 | 0 | 0 |
| synthetic | A1 loop off | reset | not measured | not measured | 30.0 | 0 / 30 | 3 | 0 |
| synthetic | A2 search off | reset | not measured | not measured | 39.2 | 0 / 30 | 3 | 24 |
| synthetic | A3 clarification off | reset | not measured | not measured | 43.5 | 0 / 30 | 6 | 24 |
| hand-written | Agent | carry | not measured | not measured | 31.3 | 0 / 9 | 3 | 0 |
| hand-written | Agent | reset | not measured | not measured | 68.5 | 0 / 9 | 3 | 0 |
| hand-written | B1 rules | carry | 0 | 0 | 0.4 | 0 / 3 | 0 | 0 |
| hand-written | B1 rules | reset | 0 | 0 | 0.9 | 0 / 3 | 0 | 0 |
| hand-written | B2 one prompt | carry | 1.0 | 2117 | 13.6 | 0 / 9 | 0 | 0 |
| hand-written | B2 one prompt | reset | 1.0 | 2130 | 13.9 | 0 / 9 | 0 | 0 |
| hand-written | A1 loop off | reset | not measured | not measured | 60.2 | 0 / 9 | 3 | 0 |
| hand-written | A2 search off | reset | not measured | not measured | 64.9 | 0 / 9 | 3 | 0 |
| hand-written | A3 clarification off | reset | not measured | not measured | 61.7 | 0 / 9 | 3 | 0 |
| AMI | Agent | carry | 1.0 | 9413 | 11.2 | 0 / 9 | 0 | 0 |
| AMI | Agent | reset | not measured | not measured | 95.2 | 0 / 9 | 6 | 0 |
| AMI | B1 rules | carry | 0 | 0 | 0.4 | 0 / 3 | 0 | 0 |
| AMI | B1 rules | reset | 0 | 0 | 0.8 | 0 / 3 | 0 | 0 |
| AMI | B2 one prompt | carry | 1.0 | 16877 | 33.3 | 0 / 9 | 0 | 0 |
| AMI | B2 one prompt | reset | 1.0 | 16940 | 33.5 | 0 / 9 | 0 | 0 |
| AMI | A1 loop off | reset | not measured | not measured | 90.8 | 0 / 9 | 6 | 0 |
| AMI | A2 search off | reset | not measured | not measured | 82.6 | 0 / 9 | 6 | 0 |
| AMI | A3 clarification off | reset | not measured | not measured | 82.6 | 0 / 9 | 6 | 0 |

## F1 per project

| group | system | mode | project | F1 mean (min-max over repeats) | repeats |
| --- | --- | --- | --- | --- | --- |
| synthetic | Agent | carry | test01 | 0.522 | 3 |
| synthetic | Agent | carry | test02 | 0.429 | 3 |
| synthetic | Agent | reset | test01 | 0.560 | 3 |
| synthetic | Agent | reset | test02 | 0.848 | 3 |
| synthetic | B1 rules | carry | test01 | 0.231 | 1 |
| synthetic | B1 rules | carry | test02 | 0.080 | 1 |
| synthetic | B1 rules | reset | test01 | 0.174 | 1 |
| synthetic | B1 rules | reset | test02 | 0.276 | 1 |
| synthetic | B2 one prompt | carry | test01 | 0.435 | 3 |
| synthetic | B2 one prompt | carry | test02 | 0.667 | 3 |
| synthetic | B2 one prompt | reset | test01 | 0.583 | 3 |
| synthetic | B2 one prompt | reset | test02 | 0.848 | 3 |
| synthetic | A1 loop off | reset | test01 | 0.500 | 3 |
| synthetic | A1 loop off | reset | test02 | 0.688 | 3 |
| synthetic | A2 search off | reset | test01 | 0.692 | 3 |
| synthetic | A2 search off | reset | test02 | 0.727 | 3 |
| synthetic | A3 clarification off | reset | test01 | 0.500 | 3 |
| synthetic | A3 clarification off | reset | test02 | 0.606 | 3 |
| hand-written | Agent | carry | hw01 | 0.700 | 3 |
| hand-written | Agent | reset | hw01 | 0.857 | 3 |
| hand-written | B1 rules | carry | hw01 | 0.300 | 1 |
| hand-written | B1 rules | reset | hw01 | 0.600 | 1 |
| hand-written | B2 one prompt | carry | hw01 | 0.700 | 3 |
| hand-written | B2 one prompt | reset | hw01 | 0.700 | 3 |
| hand-written | A1 loop off | reset | hw01 | 0.818 | 3 |
| hand-written | A2 search off | reset | hw01 | 0.857 | 3 |
| hand-written | A3 clarification off | reset | hw01 | 0.818 | 3 |
| AMI | Agent | carry | ami01 | 0.000 | 3 |
| AMI | Agent | reset | ami01 | 0.000 | 3 |
| AMI | B1 rules | carry | ami01 | 0.000 | 1 |
| AMI | B1 rules | reset | ami01 | 0.000 | 1 |
| AMI | B2 one prompt | carry | ami01 | 0.000 | 3 |
| AMI | B2 one prompt | reset | ami01 | 0.000 | 3 |
| AMI | A1 loop off | reset | ami01 | 0.000 | 3 |
| AMI | A2 search off | reset | ami01 | 0.000 | 3 |
| AMI | A3 clarification off | reset | ami01 | 0.000 | 3 |

## Near misses by field

Summed over all runs of a row (three repeats for the agent, B2 and the ablations).

| group | system | mode | field | count |
| --- | --- | --- | --- | --- |
| hand-written | Agent | carry | type cancel, expected complete | 3 |
| hand-written | B1 rules | carry | owner missing | 2 |
| hand-written | B1 rules | carry | type cancel, expected complete | 1 |
| hand-written | B1 rules | reset | owner missing | 1 |
| hand-written | B2 one prompt | carry | type complete, expected cancel | 3 |
| hand-written | B2 one prompt | reset | due_date missing | 3 |
| synthetic | A1 loop off | reset | due_date missing | 6 |
| synthetic | A1 loop off | reset | owner missing | 3 |
| synthetic | A2 search off | reset | due_date wrong | 3 |
| synthetic | A3 clarification off | reset | due_date missing | 6 |
| synthetic | A3 clarification off | reset | owner missing | 3 |
| synthetic | Agent | carry | type assign, expected complete | 3 |
| synthetic | Agent | reset | owner wrong | 3 |
| synthetic | B1 rules | carry | due_date missing | 2 |
| synthetic | B1 rules | carry | owner missing | 1 |
| synthetic | B1 rules | reset | due_date missing | 2 |
| synthetic | B1 rules | reset | owner missing | 1 |
| synthetic | B1 rules | reset | type assign, expected complete | 1 |
| synthetic | B2 one prompt | carry | owner wrong | 3 |
| synthetic | B2 one prompt | carry | type cancel, expected set_due_date | 3 |
