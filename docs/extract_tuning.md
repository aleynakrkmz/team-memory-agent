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
