"""One table that compares evaluation runs (for the Week 10 write-up).

    uv run python eval/compare.py runs/eval/*          # every run folder given
    uv run python eval/compare.py runs/eval/* --out docs/first_evaluation_table.md
    uv run python eval/compare.py --repeats runs/rep1 runs/rep2 runs/rep3   # mean and range over repeated runs
    uv run python eval/compare.py --pass-table runs/rep1 runs/rep2 runs/rep3  # the first evaluation pass table

Every row says the configuration, the ablation (empty for the full agent, B1, and B2), the mode, the execution
mode and the model, so that numbers from different modes are never mixed up (a replay or mock number is not a
live number). An ablation run is its own row (`agent_a1`, `agent_a2`, `agent_a3`), beside the agent and the baselines.

Pooled micro F1 stays the second view. Beside it, each table reports the mean and range (min-max) of per-project
F1: the project is the unit of analysis (contract field 4). Workload accuracy (carry-forward) and the clarification
measures (questions asked, asking precision, asking recall, resolution rate) come from `scores.json`. A measure
that was not stored is "not measured", never zero. A reset-to-gold run has no workload score; that cell stays empty.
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
MEETING_TIME_LIMIT_S = 300   # contract field 6: 5 minutes per meeting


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


def _blank(value):
    """An empty cell. None is not printed as the word None."""
    return "" if value is None else value


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _clarification_cells(scores: dict) -> dict:
    clar = scores.get("clarification")
    if not isinstance(clar, dict):
        return {"questions asked": "", "asking precision": "", "asking recall": "", "resolution rate": ""}
    return {
        "questions asked": _blank(clar.get("questions")),
        "asking precision": _blank(clar.get("asking_precision")),
        "asking recall": _blank(clar.get("asking_recall")),
        "resolution rate": _blank(clar.get("resolution_rate")),
    }


def _workload_cells(scores: dict) -> dict:
    load = scores.get("workload")
    if not isinstance(load, dict):
        return {"workload accuracy": "", "workload abs error": ""}
    return {"workload accuracy": _blank(load.get("mean_accuracy")), "workload abs error": _blank(load.get("abs_error"))}


def _over_time(scores: dict):
    """Meetings whose wall-clock time passed the contract's 5 minutes. Missing times are not measured."""
    meetings = scores.get("meetings") or []
    if any(not _number(m.get("seconds")) for m in meetings):
        return "not measured"
    return sum(1 for m in meetings if m["seconds"] > MEETING_TIME_LIMIT_S)


def _mean_range(values: list[float], digits: int = 3) -> str:
    if not values:
        return ""
    mean = sum(values) / len(values)
    return f"{mean:.{digits}f} ({min(values):.{digits}f}-{max(values):.{digits}f})"


def _per_project_f1(rs: list[dict]) -> str:
    """Mean and min-max of per-project F1. Repeats of one project are averaged first (unweighted)."""
    by: dict[str, list[float]] = {}
    for r in rs:
        f1 = r.get("f1")
        if _number(f1):
            by.setdefault(r["project"], []).append(float(f1))
    if not by:
        return ""
    return _mean_range([sum(v) / len(v) for v in by.values()])


def _rate_across_projects(rs: list[dict], key: str) -> str:
    """Unweighted mean of per-project rates. A run with no clarification block makes the cell 'not measured'."""
    if any(r.get("questions asked", "") == "" for r in rs):
        return "not measured"
    by: dict[str, list[float]] = {}
    for r in rs:
        value = r.get(key, "")
        if _number(value):
            by.setdefault(r["project"], []).append(float(value))
    if not by:
        return ""
    return _mean_range([sum(v) / len(v) for v in by.values()])


def _questions_sum(rs: list[dict]):
    if any(r.get("questions asked", "") == "" for r in rs):
        return "not measured"
    return sum(int(r["questions asked"]) for r in rs)


def _workload_mean(rs: list[dict], mode: str) -> str:
    if mode != "carry":
        return ""
    # Both cells empty: the run did not store workload (an older scores.json). None accuracy with an abs error
    # is a real meeting in which nobody held an open task, so that run is left out of the mean.
    if any(r.get("workload accuracy", "") == "" and r.get("workload abs error", "") == "" for r in rs):
        return "not measured"
    by: dict[str, list[float]] = {}
    for r in rs:
        value = r.get("workload accuracy", "")
        if _number(value):
            by.setdefault(r["project"], []).append(float(value))
    if not by:
        return ""
    return _mean_range([sum(v) / len(v) for v in by.values()])


def _workload_abs(rs: list[dict], mode: str):
    if mode != "carry":
        return ""
    if any(not _number(r.get("workload abs error", "")) for r in rs):
        return "not measured"
    return sum(int(r["workload abs error"]) for r in rs)


def _over_time_sum(rs: list[dict]):
    if any(r.get("meetings over 5 min") == "not measured" or r.get("meetings over 5 min", "") == "" for r in rs):
        return "not measured"
    return sum(int(r["meetings over 5 min"]) for r in rs)


def _added_metrics(rs: list[dict], mode: str) -> dict:
    return {
        "f1 per project mean (min-max)": _per_project_f1(rs),
        "workload accuracy mean (min-max)": _workload_mean(rs, mode),
        "workload abs error": _workload_abs(rs, mode),
        "questions asked": _questions_sum(rs),
        "asking precision mean (min-max)": _rate_across_projects(rs, "asking precision"),
        "asking recall mean (min-max)": _rate_across_projects(rs, "asking recall"),
        "resolution rate mean (min-max)": _rate_across_projects(rs, "resolution rate"),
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
            **_workload_cells(scores),
            **_clarification_cells(scores),
            "meetings over 5 min": _over_time(scores),
        })
    return sorted(out, key=lambda x: (x["project"], x["mode"], x["configuration"], x["ablation"], x["run"]))


def totals(table: list[dict]) -> list[dict]:
    """Micro F1 over all projects, one row per configuration, mode, execution mode and model.
    The counts are added first and F1 is computed once, so a large project weighs more than a small one.
    `f1 per project mean (min-max)` is the unweighted mean of each project's F1, then the range across projects."""
    groups: dict[tuple, list[dict]] = {}
    for r in table:
        key = (r["configuration"], r.get("ablation", ""), r["mode"], r["execution"], r["model"])
        groups.setdefault(key, []).append(r)
    out = []
    for (config, ablation, mode, execution, model), rs in sorted(groups.items()):
        tp = fp = fn = 0
        for r in rs:
            a, b, c = (int(x) for x in r["tp/fp/fn"].split("/"))
            tp += a; fp += b; fn += c
        p = round(tp / (tp + fp), 3) if tp + fp else None
        rc = round(tp / (tp + fn), 3) if tp + fn else None
        f1 = round(2 * tp / (2 * tp + fp + fn), 3) if tp else 0.0
        out.append({"configuration": config, "ablation": ablation, "mode": mode, "execution": execution,
                    "model": model, "projects": len(rs),
                    "precision": p, "recall": rc, "f1": f1, "tp/fp/fn": f"{tp}/{fp}/{fn}",
                    **_added_metrics(rs, mode)})
    return out


def _group_rows(run_rows: list[dict]) -> dict[tuple, list[dict]]:
    grouped: dict[tuple, list[dict]] = {}
    for r in run_rows:
        key = (r["configuration"], r.get("ablation", ""), r["mode"], r["execution"], r["model"])
        grouped.setdefault(key, []).append(r)
    return grouped


def repeats(folders: list[Path]) -> list[dict]:
    """One folder per repeat (each holds the runs of one repeat). Micro F1 is computed per repeat over all projects,
    then reported as mean, min and max across the repeats, per configuration and mode.

    `f1 per project mean (min-max)` averages each project's F1 across the repeats that contain it, then takes the
    mean and range of those project means. Workload and clarification use the same per-project step."""
    per: dict[tuple, list[dict]] = {}
    per_rows: dict[tuple, list[dict]] = {}
    for folder in folders:
        run_rows = rows(sorted(p for p in folder.iterdir() if p.is_dir()))
        for t in totals(run_rows):
            per.setdefault((t["configuration"], t.get("ablation", ""), t["mode"], t["execution"], t["model"]), []).append(t)
        for key, rs in _group_rows(run_rows).items():
            per_rows.setdefault(key, []).extend(rs)
    out = []
    for (config, ablation, mode, execution, model), ts in sorted(per.items()):
        def stat(key, rows=ts):
            vals = [t[key] for t in rows if t[key] is not None]
            if not vals:
                return ""
            return f"{sum(vals) / len(vals):.3f} ({min(vals):.3f}-{max(vals):.3f})"
        flat = per_rows.get((config, ablation, mode, execution, model), [])
        out.append({"configuration": config, "ablation": ablation, "mode": mode, "execution": execution,
                    "model": model, "repeats": len(ts),
                    "projects": ts[0]["projects"], "precision mean (min-max)": stat("precision"),
                    "recall mean (min-max)": stat("recall"), "f1 mean (min-max)": stat("f1"),
                    "tp/fp/fn per repeat": ", ".join(t["tp/fp/fn"] for t in ts),
                    **_added_metrics(flat, mode)})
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
            **_added_metrics(rs, mode),
            "meetings over 5 min": _over_time_sum(rs),
        })
    return out


def markdown(table: list[dict]) -> str:
    if not table:
        return "No runs found.\n"
    cols = list(table[0])
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in table]
    return "\n".join(lines) + "\n"


def condition_report(rep_dirs: list[Path]) -> str:
    """Per-run rows, pooled F1 with the per-project mean and range, the repeat summary, and the pass table."""
    existing = [d for d in rep_dirs if d.is_dir()]
    flat: list[dict] = []
    for folder in existing:
        flat += rows(sorted(p for p in folder.iterdir() if p.is_dir()))
    parts = ["Per run:\n\n" + markdown(flat)]
    if flat:
        parts.append("Pooled micro F1, with the mean and range of per-project F1 beside it:\n\n" + markdown(totals(flat)))
    if existing:
        parts.append("Repeated runs (micro F1 over all projects, per repeat):\n\n" + markdown(repeats(existing)))
        parts.append("First evaluation pass (success = expected changes found; cost and latency per meeting; "
                     "failed meetings stay in the denominator):\n\n" + markdown(pass_table(existing)))
    return "\n".join(parts)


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
