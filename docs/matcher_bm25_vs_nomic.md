# BM25, and the optional nomic matcher

BM25 is the matcher the system freezes with. `nomic-embed-text` is available as an opt-in alternative so it can be compared with BM25 on the development set. The comparison is not measured yet. Nothing in this note is a reason to change the default before the freeze.

The opt-in matcher is cosine similarity of Ollama embeddings, not a blend with BM25. A blend would need a weight, and that weight would be a new threshold. One run is either BM25 or nomic. Routing is unchanged: it still applies `bm25_tau` 0.5 and `bm25_margin` 1.5 from `config/routing.json`. Those numbers were chosen for BM25 scores. This change does not edit `config/`.

## Run it (Colab)

From the project directory in Colab, the same place the other `eval/harness.py` commands run. Ollama is already the one the notebooks start (`ollama serve` on `127.0.0.1:11434`). The flag is on `main`; no feature-branch checkout. The development projects are `datagen/out/dev/dev01` through `dev07`. Do not point these commands at a held-out folder.

```bash
ollama pull nomic-embed-text
```

BM25, one repeat, reset-to-gold. B1 uses the same matcher as the agent and does not call the chat model, so this is the comparison of the matcher itself:

```bash
for p in datagen/out/dev/dev0{1..7}; do
  uv run python eval/harness.py "$p" --config b1 --mode reset --matcher bm25 --out runs/matcher/bm25
done
```

The same seven projects with nomic. If Ollama is down or `nomic-embed-text` is not pulled, the run stops and does not score with BM25:

```bash
for p in datagen/out/dev/dev0{1..7}; do
  uv run python eval/harness.py "$p" --config b1 --mode reset --matcher nomic --out runs/matcher/nomic
done

uv run python eval/compare.py runs/matcher/bm25/* runs/matcher/nomic/*
```

`--matcher` wins over the environment. The same switch without the flag is `TMA_MATCHER=nomic` in front of the command. Omitting both leaves BM25, and the output of that run is the ordinary BM25 run.

The full agent is the same loop with `--config agent` instead of `--config b1`. That also needs the agent model (`qwen3:8b`, the same Ollama). One repeat is enough for this check. It is a development-set run, not a held-out run.

`python -m app.pipeline` takes the same `--matcher` flag. `eval/audio_run.py` does too. `TMA_MATCHER` is read inside matching, so a B1 call from the harness follows it as well.

## Why BM25 stays

The freeze is 17 December 2026; the held-out run, planned for 18–22 December, ran on 17 December from the tag. The contract freezes rules, prompts, limits and thresholds, with a git tag, before the first test run (`docs/evaluation_contract.md`). The system that tag names is the one that already ran on the development set. BM25 is that matcher. Switching the default the day before the freeze would make the held-out run a different system, with no development measurement of the new one and no time to retune the two routing numbers, which are on the BM25 scale.

Nomic adds a second Ollama model and an embedding call on every match. The Python package is already the one the chat client uses; the new piece is the model (`ollama pull nomic-embed-text`) and the requirement that Ollama be up. B1 is fixed rules and BM25, and a B1 run records no model call. Putting nomic on the default path would make B1 depend on Ollama. The default path does not.

Using a positive result would itself be another development run: dev set v1 again, and the A ablations, because a different score changes which cases are hard and which stay on the clear path. That run is not part of switching a flag. After the freeze the default cannot be changed for the held-out window anyway.

BM25 fits the wording this matcher actually sees. It ranks a candidate description against the open task titles. It does not see task ids. Titles in `samples/demo` are short noun phrases: "Login page", "Database schema", "Project report draft", "Payment API endpoint", "API documentation", "Load tests before the release". The meetings repeat those words ("the login page by the 6th", "the database schema is finished", "the payment API endpoint by the 18th", "we're dropping the project report draft"). `app/match/match.py` turns length normalisation off (`b=0`) because a title is only a few words, and it drops a short stop list that includes "that" and "thing", so the content words remain.

The one vague phrase in the sample, "that API thing from last week", is the case the matcher is supposed to refuse. "API" also appears in two open titles ("Payment API endpoint" and "API documentation"). A word that sits in half of the open tasks has an IDF of zero in rank-bm25, so it does not separate them, the two scores tie, and routing sends the case to the agent (`tests/test_match_route.py`). The scenario records that phrase as a pointer at the payment task, and the test requires the two scores to be equal and the route to be hard. The tie is the design: the agent looks, rather than the matcher guessing. Embeddings would be for paraphrases that do not reuse the title. These meetings reuse the title.

## If a later round needed it

Keep BM25 for the held-out run. After that, on the development set only: either a hybrid (BM25 score plus cosine, so the existing τ and margin still mean what they mean) or a retune of those two numbers for cosine, then run dev set v1 again in reset mode for B1 and the agent, and rerun ablations A1–A3, because the set of hard cases would change. Keep the failure as it is now: a missing model stops the run.

## Measured result

Measured on 16 December 2026 for B1, code `046ee25`, dev set v1, one run each (B1 is deterministic). Nomic is no better than BM25: about the same in reset-to-gold and 0.019 lower in carry-forward. BM25 stays the default. The agent with nomic was not run.

| Run | Precision | Recall | F1 | Where |
|---|---|---|---|---|
| BM25, dev set v1, B1, reset, one repeat | 0.752 | 0.657 | 0.701 | dev run, 16 December |
| nomic-embed-text, dev set v1, B1, reset, one repeat | 0.748 | 0.664 | 0.704 | dev run, 16 December |
| BM25, dev set v1, B1, carry-forward, one repeat | 0.664 | 0.560 | 0.607 | dev run, 16 December |
| nomic-embed-text, dev set v1, B1, carry-forward, one repeat | 0.649 | 0.537 | 0.588 | dev run, 16 December |
| BM25, dev set v1, agent, reset, one repeat | 0.868 | 0.739 | 0.798 | final dev run, 16 December (`docs/extract_tuning.md`) |
| nomic-embed-text, dev set v1, agent, reset, one repeat | not measured (not run) | not measured | not measured | — |
