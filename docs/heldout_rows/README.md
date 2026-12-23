# Held-out per-case results

One CSV per system, mode and project from the held-out run of 17 December 2026 (tag `freeze-2026-12-17`), repeat 1. The three repeats of every system gave the same rows, so repeat 1 stands for all three. File names are `<system>_<mode>_<project>.csv`; A1-A3 ran in reset-to-gold only.

Each row is one expected change, one proposal, or both when they matched: `meeting`, `event_id`, `gold_task`, `expected`, `proposal_index`, `proposed`, `action`, `result` (`correct`, `wrong` for a near miss, `missed`, `extra`), `problems` (the field that differed), `supported` and `committed`. The aggregate tables in `docs/heldout_results.md` are computed from these rows, so a regression inside an improving total can be found here.
