# Held-out synthetic test set (v2): encrypted until the freeze

This folder holds the synthetic part of the held-out test set, **encrypted**, and its SHA-256 seal.

- `test_set_v2.zip.enc`: the meetings and answer keys (AES-256, openssl). The WS3 lead keeps the
  password and shares it with the team after the freeze tag (17 December), for the held-out run.
  Until then no one working on the agent, the baselines or the prompts (and no coding assistant
  that reads the repo) can see the meetings.
- `SHA256SUMS.txt`: the hash of every file inside the archive, so anyone can check after
  decrypting that nothing changed since 10 December.

Please do not put the password in the repo, in an issue or in a chat with a coding assistant.

## What the set is

| | |
|---|---|
| Projects | 2 (test01, test02), 5 meetings each, 10 meetings in total |
| Expected changes | 36 |
| Writer model | gemma3:12b (a different model family from the dev set) |
| Checker model | llama3.1:8b |
| Seeds | 9101, 9102 |
| Code | `datagen/generate.py` at commit 8e3a73b |
| Generated | 10 December 2026, Colab T4 |

Each test project has its own people and its own tasks; none of them appear in the dev set.
These lists were set inside the generation notebook only, not in the repo, and are recorded
in the set's `manifest.json` (`overrides`). They are inside the archive.

An earlier version (v1, seeds 9001 and 9002) was replaced on the same day, before any system
was run on it, because its two projects shared people and tasks. v1 was never used.

## Hand check of the answer key

All 36 expected changes were read against the transcripts, and every due date was recomputed
from the meeting dates. 33 were consistent and 3 were not (a deadline said in the meeting but
missing in the key, and two date changes worded in a misleading way). The answer key was not
changed: 5 transcript lines were rewritten by hand to match it, before any system was run.
The checker model had passed all three. Every edited line, before and after, is recorded in
the set's `manifest.json` (`hand_check`) inside the archive.

## How to decrypt and verify (after the freeze)

```
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in test_set_v2.zip.enc -out test_set_v2.zip
unzip test_set_v2.zip -d test_set_v2 && cd test_set_v2
```

The archive's SHA-256 is `6b55a90b2e15507c88f5ffa4d0b3f9e095ed2e0117591177467c332690542333`.
Inside, run:

```
sha256sum -c SHA256SUMS.txt
```

Every line must say `OK`. The manifest hash after the hand check is
`c7166a2ed1d254956ab722ee8bda2ac3fb86302e51492962861f82c8c5d815e7`.
