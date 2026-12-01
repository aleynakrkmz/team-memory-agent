# Baseline B1: fixed rules, no LLM

Design §2.2 and §6.5: *"B1: fixed rules with BM25 matching, no LLM; rules are
fixed before test data are generated."*

There is one B1: `eval/b1.py` (version 2, written on dev set v1). The
evaluation harness scores it, and `--system b1` runs the same code through the
pipeline. Its rules are described in [evaluation.md](evaluation.md#b1-evalb1py)
and in the module's docstring; its rule tests are in `tests/test_eval.py`, its
pipeline tests in `tests/test_b1.py`.

Version 1 (`app/baseline/b1.py`, line-by-line patterns written on the two
sample projects) scored F1 0.00–0.14 on dev set v1 and has been removed.

## How it runs

B1 replaces the extraction step and has no agent. Everything else is the
agent's path, so the two systems can be compared run for run:

```
transcript -> B1 rules -> match (BM25) -> route -> proposals -> store -> review -> commit
                          hard case: a proposal on the top BM25 task only when the task was
                          merely unclear or ambiguous; otherwise none (no agent)
```

```bash
# B1, results stored in its own database
uv run python -m app.pipeline samples/demo --meeting 3 --system b1 \
    --db data/demo/b1/memory.sqlite --tasks samples/demo/tasks_before_meeting_03.json

# B1 on a whole project, scored (what the evaluation tables use)
uv run python eval/harness.py samples/demo --config b1 --mode carry
```

No model and no Ollama are needed. Use a separate database for each system
and run, so trials stay isolated (design §6.3). The review list and commit
work on a B1 database the same way.

## What is stored

The same tables as an agent run: meetings, cases (clear or hard, with the
reason), proposals and a run record. The run record's metrics hold
`"system": "b1"` and `candidate_changes`, every extracted candidate including
the ones that did not become a proposal. A default run id names the system:
`demo-b1-m3-<time>`.

## Extraction fallback

When the agent's LLM extraction fails twice, the harness processes the meeting
with `eval/b1.py` and marks it as a fallback (design §3.7).

## Rules freeze

The rules must not change after the test data are generated. The numbers on
the development set are optimistic for B1, because version 2 was written on it.
