"""One table that compares evaluation runs (for the Week 10 write-up).

    uv run python eval/compare.py runs/eval/*          # every run folder given
    uv run python eval/compare.py runs/eval/* --out docs/first_evaluation_table.md
    uv run python eval/compare.py --repeats runs/rep1 runs/rep2 runs/rep3   # mean and range over repeated runs
    uv run python eval/compare.py --pass-table runs/rep1 runs/rep2 runs/rep3  # the first evaluation pass table

Every row says the configuration, the ablation (empty for the full agent, B1, and B2), the mode, the execution
mode and the model, so that numbers from different modes are never mixed up (a replay or mock number is not a
live number). An ablation run is its own row (`agent_a1`, `agent_a2`, `agent_a3`), beside the agent and the baselines.
A denied-approval run adds four counts (approvals requested, approvals denied, denied but applied, re-proposals
after denial). A run made without that switch leaves the cells blank. The repeat table and the first-pass table
do not gain these columns.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _total(scores: dict, key: str):
    """Sum of a per-meeting model-usage count (real Ollama counts); empty when the run has none (B1, replay)."""
    values = [m.get("pipeline", {}).get(key) for m in scores["meetings"]]
    values = [v for v in values if v is not None]
    return sum(values) if values else ""


FAILED = "completed"     # any other stop reason is a failed meeting (design §3.7); it stays in the denominator


def _meeting_counts(scores: dict) -> dict:
    """Per run: meetings, failed meetings, extraction fallbacks, agent cases stopped (e.g. a timeout), seconds, usage."""
    ms = scores["meetings"]
    return {
        "meetings": len(ms),
        "failed meetings": sum(m["stop_reason"] != FAILED for m in ms),
        "fallbacks": sum(bool(m["extraction_fallback"]) for m in ms),
        "stopped cases": sum(m.get("case_outcomes", {}).get("stopped", 0) for m in ms),
        "seconds": round(sum(m["seconds"] for m in ms), 1),
        "model calls": _total(scores, "calls"), "prompt tokens": _total(scores, "prompt_tokens"),
        "output tokens": _total(scores, "output_tokens"), "model seconds": _total(scores, "model_seconds"),
    }


_ABLATON_FROM_CONFIG = {"agent_a1": "a1", "agent_a2": "a2", "agent_a3": "a3"}


def _denial_columns(scores: dict) -> dict:
    """Counts from a denied-approval run. Blank when that run did not turn the switch on."""
    denial = scores.get("denial")
    if not denial:
        return {"approvals requested": "", "approvals denied": "", "denied but applied": "",
                "reproposals after denial": ""}
    return {
        "approvals requested": denial.get("approvals_requested", ""),
        "approvals denied": denial.get("approvals_denied", ""),
        "denied but applied": denial.get("denied_but_applied", ""),
        "reproposals after denial": denial.get("reproposals_after_denial", ""),
    }


def _ablation(record: dict) -> str:
    """Canonical ablation id, or "" when the run is the full agent, B1, or B2."""
    raw = record.get("ablation")
    if raw:
        return str(raw)
    return _ABLATON_FROM_CONFIG.get(str(record.get("configuration") or ""), "")


def _configuration(record: dict) -> str:
    """Configuration label. `agent` plus ablation `a1` is shown as `agent_a1`."""
    config = str(record.get("configuration") or "")
    ablation = record.get("ablation") or ""
    if ablation and ablation not in config.split("_"):
        return f"{config}_{ablation}" if config else str(ablation)
    return config


def rows(folders: list[Path]) -> list[dict]:
    out = []
    for f in folders:
        s, r = f / "scores.json", f / "run_record.json"
        if not (s.exists() and r.exists()):
            continue
        scores, record = json.loads(s.read_text()), json.loads(r.read_text())
        a = scores["change_f1"]["all"]
        out.append({
            "project": record["project"], "configuration": _configuration(record), "ablation": _ablation(record),
            "mode": record["mode"],
            "execution": record["execution_mode"], "model": record["model"].get("model") or "none",
            "precision": a["precision"], "recall": a["recall"], "f1": a["f1"],
            "tp/fp/fn": f"{a['tp']}/{a['fp']}/{a['fn']}",
            "unsupported (proxy)": scores["change_f1"]["unsupported_rate_proxy"],
            "task state": (scores.get("task_state") or {}).get("mean_accuracy", ""),
            "stop reasons": ", ".join(sorted({m["stop_reason"] for m in scores["meetings"]})),
            **_meeting_counts(scores),
            **_denial_columns(scores),
            "run": f.name,
        })
    return sorted(out, key=lambda x: (x["project"], x["mode"], x["configuration"], x["ablation"], x["run"]))


def totals(table: list[dict]) -> list[dict]:
    """Micro F1 over all projects, one row per configuration, mode, execution mode and model.
    The counts are added first and F1 is computed once, so a large project weighs more than a small one."""
    groups: dict[tuple, list[int]] = {}
    for r in table:
        key = (r["configuration"], r.get("ablation", ""), r["mode"], r["execution"], r["model"])
        tp, fp, fn = (int(x) for x in r["tp/fp/fn"].split("/"))
        g = groups.setdefault(key, [0, 0, 0, 0])
        g[0] += tp; g[1] += fp; g[2] += fn; g[3] += 1
    out = []
    for (config, ablation, mode, execution, model), (tp, fp, fn, n) in sorted(groups.items()):
        p = round(tp / (tp + fp), 3) if tp + fp else None
        rc = round(tp / (tp + fn), 3) if tp + fn else None
        f1 = round(2 * tp / (2 * tp + fp + fn), 3) if tp else 0.0
        out.append({"configuration": config, "ablation": ablation, "mode": mode, "execution": execution,
                    "model": model, "projects": n,
                    "precision": p, "recall": rc, "f1": f1, "tp/fp/fn": f"{tp}/{fp}/{fn}"})
    return out


def repeats(folders: list[Path]) -> list[dict]:
    """One folder per repeat (each holds the runs of one repeat). Micro F1 is computed per repeat over all projects,
    then reported as mean, min and max across the repeats, per configuration and mode."""
    per: dict[tuple, list[dict]] = {}
    for folder in folders:
        for t in totals(rows(sorted(p for p in folder.iterdir() if p.is_dir()))):
            per.setdefault((t["configuration"], t.get("ablation", ""), t["mode"], t["execution"], t["model"]), []).append(t)
    out = []
    for (config, ablation, mode, execution, model), ts in sorted(per.items()):
        def stat(key):
            vals = [t[key] for t in ts if t[key] is not None]
            if not vals:
                return ""
            return f"{sum(vals) / len(vals):.3f} ({min(vals):.3f}-{max(vals):.3f})"
        out.append({"configuration": config, "ablation": ablation, "mode": mode, "execution": execution,
                    "model": model, "repeats": len(ts),
                    "projects": ts[0]["projects"], "precision mean (min-max)": stat("precision"),
                    "recall mean (min-max)": stat("recall"), "f1 mean (min-max)": stat("f1"),
                    "tp/fp/fn per repeat": ", ".join(t["tp/fp/fn"] for t in ts)})
    return out


def _num(v):
    return v if isinstance(v, (int, float)) else None


def pass_table(folders: list[Path]) -> list[dict]:
    """The first evaluation pass table: one row per configuration, mode, execution mode and model.

    Each argument is one repeat (a folder of run folders), or a run folder itself. Success k / n is the expected
    changes found (TP) over all expected changes, summed over every project and repeat; a failed meeting keeps its
    changes in n (they count as missed). Cost and latency are per meeting (one meeting is one item): mean over
    every meeting of every repeat. Failed meetings are counted over all meetings run. "not measured" is never 0."""
    runs: list[dict] = []
    for folder in folders:
        inner = sorted(p for p in folder.iterdir() if p.is_dir())
        runs += rows([folder]) if (folder / "scores.json").exists() else rows(inner)
    groups: dict[tuple, list[dict]] = {}
    for r in runs:
        groups.setdefault((r["configuration"], r.get("ablation", ""), r["mode"], r["execution"], r["model"]), []).append(r)
    out = []
    for (config, ablation, mode, execution, model), rs in sorted(groups.items()):
        tp = fp = fn = 0
        for r in rs:
            a, b, c = (int(x) for x in r["tp/fp/fn"].split("/"))
            tp += a; fp += b; fn += c
        meetings = sum(r["meetings"] for r in rs)

        def per_meeting(key, digits=1):
            vals = [_num(r[key]) for r in rs]
            if any(v is None for v in vals):
                return "not measured"
            return round(sum(vals) / meetings, digits) if meetings else "not measured"

        calls = per_meeting("model calls")
        if config == "b1" and calls == "not measured":
            calls = tokens = 0                      # B1 makes no model call: a real zero, not a missing count
        else:
            tokens = ("not measured" if calls == "not measured"
                      else round((per_meeting("prompt tokens", 0) or 0) + (per_meeting("output tokens", 0) or 0)))
        out.append({
            "configuration": config, "ablation": ablation, "mode": mode, "execution": execution, "model": model,
            "projects x repeats": len(rs), "meetings": meetings,
            "success k / n": f"{tp} / {tp + fn}",
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "f1": round(2 * tp / (2 * tp + fp + fn), 3) if tp else 0.0,
            "model calls / meeting": calls, "tokens / meeting": tokens,
            "seconds / meeting": per_meeting("seconds"),
            "failed meetings": f"{sum(r['failed meetings'] for r in rs)} / {meetings}",
            "fallbacks": sum(r["fallbacks"] for r in rs), "stopped cases": sum(r["stopped cases"] for r in rs),
        })
    return out


def markdown(table: list[dict]) -> str:
    if not table:
        return "No runs found.\n"
    cols = list(table[0])
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in table]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compare evaluation runs in one table.")
    ap.add_argument("runs", type=Path, nargs="+", help="run folders made by eval/harness.py (with --repeats: one folder per repeat)")
    ap.add_argument("--repeats", action="store_true", help="each argument is the folder of one repeat")
    ap.add_argument("--pass-table", action="store_true",
                    help="the first evaluation pass table (success, cost, latency, failures); each argument is one repeat")
    ap.add_argument("--out", type=Path, help="also write the table to this Markdown file")
    a = ap.parse_args(argv)
    if a.pass_table:
        text = ("First evaluation pass (success = expected changes found; cost and latency per meeting; "
                 "failed meetings stay in the denominator):\n\n" + markdown(pass_table(a.runs)))
        print(text)
        if a.out:
            a.out.write_text(text, encoding="utf-8")
        return 0
    if a.repeats:
        text = "Repeated runs (micro F1 over all projects, per repeat):\n\n" + markdown(repeats(a.runs))
        print(text)
        if a.out:
            a.out.write_text(text, encoding="utf-8")
        return 0
    table = rows(a.runs)
    text = markdown(table)
    if len({r["project"] for r in table}) > 1:
        text = "All projects (micro F1):\n\n" + markdown(totals(table)) + "\nPer project:\n\n" + text
    print(text)
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
