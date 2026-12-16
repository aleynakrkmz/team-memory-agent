# Porting B2 v2 rules into the extraction prompt

Design §2.2: the agent's prompts and B2's prompt are tuned with the same kind of effort. B2 version 2
(`prompts/b2.md`, `docs/b2_tuning.md`) is the version that was kept. On dev set v1, three repeats on a Colab T4,
its change F1 went from 0.412 to 0.649 (carry-forward) and from 0.580 to 0.734 (reset-to-gold). Those numbers
are B2's, already reported in `docs/evaluation.md`. This page records which of v2's rules were copied into
`prompts/extract.md` on 12 December 2026, before the 17 December freeze. No new dev-set run was made for the
extractor here, and no held-out material was read.

## What was held fixed

`prompts/b2.md` is unchanged. `app/extract/` is unchanged: the candidate JSON schema and the parser are the same
(`candidates[]` of `action`, `description`, `owner`, `due_phrase`, `evidence[].utterance_id`, `evidence[].quote`,
`confidence`). The extractor still does not emit `task_id` and has no `unclear` list. Those two B2 fields are
not ported. Matching and the agent still bind an update to a task.

## What was ported, and why

v2's gain was not a new architecture. Empty `task_id`s were dropped, owners and deadlines sat on a later line,
and descriptions were whole sentences. The same misses show up in the agent as updates the router cannot bind
and as a new task split into a create plus an assign (`docs/evaluation.md`, the task_id fix). v2's field rules
are the part that applies to extraction. The reverted v3 rule ("a new task given to someone is one create,
never an assign") is not ported: on B2 it raised false positives and lowered F1 (0.701 → 0.673 on the M5 run).

| B2 v2 rule | In `prompts/extract.md` |
|---|---|
| `task_id` is required on assign, set_due_date, complete and cancel; copy the id; loose names match a row; null is thrown away; no row means `unclear` | Not an output field. The stand-in is: match a loose name to a list row before choosing create, and for a listed task copy that row's title into `description`, so match can bind it. No row means the task is new. Nothing is dropped into an `unclear` list the schema does not have. |
| `description` is two to five words, not the sentence. For an existing task, copy the list title | Ported. A phrase that fits no row stays the short phrase that was said ("that API thing"), not an invented fuller name. |
| `owner` on create and assign is who is given the task or accepts it, including on the next line. Null when nobody takes it, and for set_due_date, complete and cancel | Ported. The next-line acceptance is the case demo meeting 3 left empty. |
| `due_phrase` on create may be on a later line about that task. On set_due_date it is required. Do not turn it into a date | Ported. Assign, complete and cancel keep `due_phrase` null; a reassignment that also moves the deadline is still two objects. |
| One worked example of a complete against a listed task | Ported, in the candidate schema: `utterance_id` and `confidence`, no `task_id`. Same row as B2's example. |
| One agreement that reassigns and sets a deadline is two changes. Offers, small talk, postponed questions and assistant instructions are not changes | Already in the extractor. Kept, and a second object that only repeats the same agreement is now forbidden. |

Also new, because the agent keeps the extracted action (`prompts/agent.md`) and because a new task split into
create plus assign duplicated the create (evaluation, fix 3, reverted):

- A new task given to someone is one create, even when acceptance is on a later line. Do not also emit an assign
  for that same task. An assign is only a new owner of a task already on the list.
- Evidence cites every line that states the change, including the later acceptance or deadline. `quote` is a
  contiguous span copied character for character, with no words dropped from the middle (the retry already
  rejects those quotes).

## Not ported

- B2's `task_id` and `unclear` outputs, and "report only the latest meeting" (the extractor sees one meeting;
  the task list is already passed in).
- v3's blanket "never an assign". The new sentence only stops a second assign of a task that was just created.

## Next measurement

The prompt is ready for dev set v1, both modes, before the freeze. That run is not done in this change. Do not
treat B2's F1 as the extractor's F1. The later measurement is the 16 December section below.

## 15 December regression and fix

Dev set v1 on 15 December 2026, after PR #38 (merged 13 December, the only change to extraction since 7 December).
Change F1, carry-forward / reset-to-gold:

| System | Change F1 |
|---|---|
| B1 | 0.607 / 0.701 (unchanged) |
| B2 | 0.676 / 0.710 |
| Agent | 0.340 / 0.392 |

Before #38 the agent was 0.592 / 0.670. The eval lead's diagnosis: extraction leaves `owner` and `due_phrase`
null on new tasks. A line such as "Ayşe, search filters are yours, by Thursday" became a create with no owner
and no due date. 58 of 134 expected changes were wrong for that reason. These figures are that 15 December run, on the prompt before PR #41. No new F1 was measured in the commit that wrote this diagnosis. The agent row 0.340 / 0.392 is not the F1 of the fix. B1 (0.607 / 0.701) and B2 (0.676 / 0.710) match the 16 December baselines below: #41 did not change B1 or `prompts/b2.md`. The measured F1 of the fix is the 16 December section.

`app/extract/` and the router were not part of #38 and do not clear a stated owner or deadline. The parser
copies both fields through (a blank string becomes null). A create may keep them null when the meeting did not
state them. The drop is in the prompt #38 wrote:

- The owner rule said the owner is who the task is "given to or who accepts it", with the only illustration a
  question plus "Sure.", and it ended on "Use null when nobody takes it". A direct gift with no acceptance
  line can be read as nobody taking it, so owner stays null.
- `due_phrase` said "Use null for assign, complete and cancel" and told create to look past the first line. It
  did not say to copy a deadline that is already in the line that gives the task. B2 v2 still says null only
  when no deadline was stated.
- The only worked example was a complete with `owner` and `due_phrase` both null. The pre-#38 prompt had no
  JSON example, and its create line still said a task given to someone in the same breath keeps that person
  as owner.

The fix keeps the #38 rules that are still wanted: short titles, copy the list title for an existing task,
loose match to a listed row, one create and no extra assign, and verbatim quotes. The create line states the
case first and in the positive. A new task given to a named person, or taken by that person, has that person
as owner even without an acceptance, including when other tasks are already listed, and a deadline said for
it is copied into `due_phrase`. The owner and due_phrase null lines stay as they were before #38: null when
nobody was named, and null when no deadline was stated. The all-null complete example is not kept.

A worked create with owner and due_phrase filled was tried on `samples/demo` with `qwen3:8b` (thinking off,
temperature 0). That check is not an F1, and the development set is not in this checkout. With the example,
new tasks came out as an assign plus a set_due_date instead of one create, so the shipped prompt has no JSON
example. The same check, without that example, filled owner and due_phrase on the creates in demo meetings 1
and 2. If a later dev run still drops owners and dates, restore `prompts/extract.md` from the parent of #38
(`5783dc1`).

## 16 December: measured dev F1 of PR #41

Gözde measured dev set v1 on 16 December 2026, code `391e639` (PR #41), three repeats, temperature 0. The three repeats gave identical rows. Pooled change F1:

| Mode | Agent | B1 | B2 |
|---|---|---|---|
| carry-forward | 0.672 | 0.607 | 0.676 |
| reset-to-gold | 0.781 | 0.701 | 0.710 |

Ablations, reset-to-gold, same run: A1 0.777, A2 0.773, A3 0.786 (agent 0.781). These figures are that run. They are not a measurement of `main` after PR #47. This checkout does not contain the development set, so they were not remeasured here.

That run asked 3 clarification questions in 35 meetings, and none of them were about the 8 gold changes whose owner the key leaves open. A3 therefore barely moved reset-to-gold F1. Those question counts are the same run, before PR #47. The code after #47 was measured the same evening; see the next section.

## 16 December: final development run after PR #47

Code `e5ca1f2` (PR #47, the same agent code as `main`), dev set v1, one live run (three repeats of the earlier code gave identical rows), temperature 0, measured by Gözde. Pooled change F1:

| Mode | Agent | B1 | B2 |
|---|---|---|---|
| carry-forward | 0.721 (was 0.672) | 0.607 | 0.676 |
| reset-to-gold | 0.798 (was 0.781) | 0.701 | 0.710 |

Ablations: reset-to-gold A1 0.777, A2 0.802, A3 0.792 (agent 0.798); carry-forward A3 0.675 (agent 0.721). Asking now reaches the open-owner changes. Agent, mean over the seven projects:

| Mode | Asking precision | Asking recall | Resolution rate | Questions per meeting |
|---|---|---|---|---|
| carry-forward | 0.329 | 0.500 | 0.750 | 0.63 |
| reset-to-gold | 0.456 | 0.643 | 0.600 | 0.46 |

Task-state accuracy (carry-forward) 0.684 (was 0.691); workload accuracy 0.476 (was 0.419). No meeting failed; extraction fell back to the B1 rules in 9 of 35 meetings (carry-forward) and 7 (reset-to-gold). PR #47 stays. Most questions are still about changes that did not need one (precision below 0.5), often a task the model invented.

## Open-owner changes were never asked about on that run

PR #41 did not remove the cases that should be asked about. A gold change with `ambiguity: owner` is written
so the owner's name does not appear (`datagen/common.py`). Both the pre-#38 extractor and #41 say to leave
`owner` null when nobody was named. #41's positive create rule only fills an owner when a person is named or
commits to the task, which is the case the 15 December run was dropping. #38's wording ("null when nobody
takes it", illustrated only by a question plus "Sure.") made a direct gift look unassigned; #41 restored the
older null rule and stated the named-person case in the positive. `prompts/extract.md` is unchanged by this
fix, so a named assignee and a stated deadline are still extracted.

Asking was rare for a reason that predates #38 and #41. Before PR #47, `prompts/agent.md` had listed `ask_clarification`
since the loop was added (`bc64c84`) and had never said when to call it. `app/route/route.py` had, since
`63f5f85`, treated a create with a null owner as clear (`missing_owner` was only for assign). The open-owner
gold changes are creates ("someone has to run load tests"). They never entered the loop, so the tool could
not fire. The 3 questions in the 16 December run were on other hard cases. #41 can only affect that count
indirectly, if the model invents an owner for a task nobody was given. The prompt forbids that, and PR #47
does not rely on the model inventing an owner.

The scorer accepts either a null owner or the coordinator's answer on an open-owner change
(`eval/scorer.py` `check_fields`). A correct null owner is already a correct field, which is why turning
clarification off does not move F1 even after the agent starts asking. The number that should move is asking
recall. Gözde's dev re-run should report that, plus agent and A3 F1 in both modes, rather than expect F1 to
jump.

What changed, and what did not:

- `promote_unassigned_creates` sends a create with no stated owner into the agent with reason `missing_owner`,
  only when the loop runs and `ask_clarification` is offered (the full agent and A2). B1 still uses
  `route_candidates` alone, so it keeps the clear proposal. A1 and A3 also keep it: with nobody to ask, a
  null owner stays the clear-path field the scorer already accepts.
- A create that already names a team member, including a named assignee and a resolved deadline, stays clear.
- `prompts/agent.md` tells the model to ask before proposing that create. The question must include the task
  title, because the simulated coordinator answers only when a title word appears. If the answer names a team
  member, that person is the owner. If it is "no answer" or names nobody, the create is proposed with owner
  null. The model is not left to remember this: `propose_update` is refused until a question that names the
  task has been answered, and a deadline the router already resolved is copied when the model leaves the date
  out. A3 skips the refusal and can still propose owner null.
- `prompts/extract.md` is not changed. Plan B, if a dev re-run shows named owners or deadlines dropping again,
  or asking recall not rising, is to revert PR #47 (commit `e5ca1f2`) to its parent `5cf25ac`.

### Spot check on `samples/demo` (not an F1)

`qwen3:8b` through Ollama, thinking off, temperature 0, the same client settings as the pipeline. Reset-style
task list from the demo key. No held-out data. One pass on `main` at `5cf25ac` (before PR #47) and one pass on the change that PR #47 merged. The "after" column is current `main`.

| Meeting | Before (`main`) | After |
|---|---|---|
| 1 | 0 questions. Login page Ayşe 2026-11-06, Database schema Can 2026-11-04, Project report draft Zeynep with no date. All three gold creates correct. | Same. 0 questions. Same owners and dates. |
| 2 | 0 questions. Payment API endpoint Ali 2026-11-18 and API documentation Ayşe 2026-11-30 stayed clear and correct. The model also emitted an extra create "Caching layer" with owner null, and the router left it clear. Database schema complete and the login-page date move were missed. | Same correct creates, still with no question. "Caching layer" was routed `missing_owner`. The agent asked "Who will be responsible for implementing the caching layer?" and, with no scripted answer, proposed it with owner null. The two misses were unchanged. |
| 3 | Extraction failed before routing, twice, including a retry: the quote for L8 dropped "One more thing, ". The load-tests case was not reached. | The same extraction failure. `prompts/extract.md` is unchanged, so this is not a difference in the new path. |

Meeting 3 is the demo's real open-owner create. This spot check did not exercise it, because extraction rejected the quote first. Meeting 2 is the live check that a named assignee plus a stated deadline still skips the question, and that a create with no owner now asks.
