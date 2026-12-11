# Held-out test projects: hand-written and AMI

Part of the held-out set fixed in the contract (`docs/evaluation_contract.md`, field 3): 2 projects from
`gemma3:12b` (generated separately), **3 hand-written meetings** and **3 labelled AMI meetings**. This folder
holds the last two, in the same project format as the development set, so `eval/harness.py` runs on them directly:

```bash
uv run python eval/harness.py heldout/hw01 --config b1 --mode carry
```

**Do not run, read or tune against these projects before the freeze tag.** Anyone who has read them makes no
further change to prompts, rules, limits or thresholds (design §6.1).

| Project | Meetings | Expected changes | Source | Labels |
|---|---|---|---|---|
| `hw01` | 3 (5, 12, 19 Jan 2027) | 12 | Hand-written (AI-assisted, edited by WS1) | WS1, AI-assisted |
| `ami01` | 3 (AMI ES2008a, b, c) | 18 | AMI Meeting Corpus, manual annotations 1.6.2 | WS1, AI-assisted |

## hw01

A small team (Aylin, Yusuf, Yasemin, Kemal, Nehir) builds a library room booking app. None of these names or task
titles is used in the development set, the sample projects or the generator's name and task lists. The meetings
contain creates, a handover, a deadline change, completions, a cancellation and one task whose owner is left open
on purpose ("let's figure out who later"), plus statements that are not changes: an offer of help, topics parked
for later, "almost done" and progress reports. Every due date in the key is checked against the shared date
resolver (`datagen.common.find_dates`).

## ami01

Three consecutive meetings of one AMI scenario team (ES2008a-c), converted from AMI's manual word and
dialogue-act annotations with `scripts/ami_convert.py` (one line per speaker turn, in time order) and built with
`scripts/build_ami01.py`. The speakers are named by the first names they give in the first meeting (Rose, Alima,
Iain, Jessy); their AMI roles are aliases. The task-change labels are the team's own (WS1, AI-assisted);
`scripts/build_ami01.py` gives the reason and the cited lines for each label and lists what was left unlabelled
on purpose. AMI's abstractive "actions" summaries were used only to find where assignments happen. As the design
asks, a second member checks these labels after the freeze, and the agreement is reported.

AMI Meeting Corpus, © University of Edinburgh and partners, licensed under CC BY 4.0
(https://groups.inf.ed.ac.uk/ami/corpus/license.shtml).

## Integrity

`manifest.json` lists the SHA-256 of every project file; `manifest.sha256` is the hash of the manifest. The keys
are not changed after this commit; a correction is a new commit that says why.
