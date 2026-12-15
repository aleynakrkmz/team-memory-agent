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
treat B2's F1 as the extractor's F1.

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
and no due date. 58 of 134 expected changes were wrong for that reason. These figures are that dev run. No new
F1 was measured for this fix.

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
