"""Writes the AMI held-out project ami01 (AMI ES2008a, b, c) in the system's project format.

Usage: python build_ami01.py <raw_dir> <out_root>
<raw_dir> holds ES2008a.txt, ES2008b.txt, ES2008c.txt from ami_convert.py (one line per speaker turn,
speakers named by AMI role). The speakers are renamed to the first names they give in meeting a.
The labels below are the team's own (WS1, AI-assisted); AMI's abstractive "actions" were used only as a
pointer to where assignments happen. Source: AMI Meeting Corpus manual annotations 1.6.2, CC BY 4.0.
"""
import json
import sys
from pathlib import Path

PID = "ami01"
SOURCE = ["ES2008a", "ES2008b", "ES2008c"]
DATES = ["2005-02-04", "2005-02-04", "2005-02-04"]  # the three meetings took place on one day
NAMES = {"Project-Manager": "Rose", "Industrial": "Alima", "Interface": "Iain", "Marketing": "Jessy"}

TEAM = {
    "project_id": PID,
    "coordinator": "Rose",
    "members": [
        {"name": "Rose", "role": "coordinator", "aliases": ["Project Manager"]},
        {"name": "Alima", "role": "industrial designer", "aliases": ["Industrial Designer", "Industrial Design"]},
        {"name": "Iain", "role": "user interface designer", "aliases": ["User Interface Designer", "User Interface"]},
        {"name": "Jessy", "role": "marketing expert", "aliases": ["Marketing Expert", "Marketing"]},
    ],
}

TASKS = {
    "T1": {"description": "Working design", "ref": "", "role": "industrial designer"},
    "T2": {"description": "Technical functions design", "ref": "", "role": "user interface designer"},
    "T3": {"description": "User requirements specification", "ref": "", "role": "marketing expert"},
    "T4": {"description": "Meeting minutes", "ref": "", "role": "coordinator"},
    "T5": {"description": "E-mail the slides", "ref": "", "role": "coordinator"},
    "T6": {"description": "Check whether the remote is for televisions only", "ref": "your question earlier",
           "role": "coordinator"},
    "T7": {"description": "Components concept", "ref": "", "role": "industrial designer"},
    "T8": {"description": "User interface concept", "ref": "", "role": "user interface designer"},
    "T9": {"description": "Trend watching", "ref": "", "role": "marketing expert"},
    "T10": {"description": "Look and feel design", "ref": "", "role": "industrial designer"},
    "T11": {"description": "Product evaluation", "ref": "", "role": "marketing expert"},
    "T12": {"description": "Clay prototype", "ref": "", "role": ""},
}

# (event, why) - every label with the lines it rests on (1-based line numbers of the converted transcript).
EVENTS = [
    # meeting 1 (ES2008a)
    dict(event_id="E1", meeting=1, type="create", task_id="T1", description="Working design", owner="Alima",
         due_date=None, lines=[120, 121]),           # "the industrial design, Alima will be doing um the working design."
    dict(event_id="E2", meeting=1, type="create", task_id="T2", description="Technical functions design",
         owner="Iain", due_date=None, lines=[122]),  # "the User Interface Designer, that's for. Technical functions"
    dict(event_id="E3", meeting=1, type="create", task_id="T3", description="User requirements specification",
         owner=None, due_date=None, lines=[122, 123], ambiguity="owner", coordinator_answer="Jessy"),
    # ^ "user requirements ... you'll be hearing about different trends": nobody is named; Jessy (marketing) answers
    dict(event_id="E4", meeting=1, type="create", task_id="T4", description="Meeting minutes", owner="Rose",
         due_date=None, lines=[134]),                # "I'll type up mi minutes and probably email those out"
    dict(event_id="E5", meeting=1, type="create", task_id="T5", description="E-mail the slides", owner="Rose",
         due_date=None, lines=[135, 136]),           # "Can you e-mail your slides as well?" / "Yes, ... I think I can."
    dict(event_id="E6", meeting=1, type="create", task_id="T6",
         description="Check whether the remote is for televisions only", owner="Rose", due_date=None,
         lines=[93, 101]),                           # "are we designing a remote control for a television only" / "I'll look into that."
    # meeting 2 (ES2008b)
    dict(event_id="E7", meeting=2, type="complete", task_id="T3", lines=[36]),   # Jessy presents the requirements research
    dict(event_id="E8", meeting=2, type="complete", task_id="T2", lines=[65]),   # Iain presents the technical functions design
    dict(event_id="E9", meeting=2, type="complete", task_id="T1", lines=[98, 116]),  # "So that's pretty much it for the working design."
    dict(event_id="E10", meeting=2, type="complete", task_id="T6", lines=[160]),  # "like your question earlier ... Just for television."
    dict(event_id="E11", meeting=2, type="create", task_id="T7", description="Components concept", owner="Alima",
         due_date=None, lines=[404]),                # "I_D_ Industrial Design you've your components concept"
    dict(event_id="E12", meeting=2, type="create", task_id="T8", description="User interface concept", owner="Iain",
         due_date=None, lines=[404]),                # "User Interface, the user interface concept"
    dict(event_id="E13", meeting=2, type="create", task_id="T9", description="Trend watching", owner="Jessy",
         due_date=None, lines=[404]),                # "market trend wa watching"
    # meeting 3 (ES2008c)
    dict(event_id="E14", meeting=3, type="complete", task_id="T7", lines=[12]),   # Alima presents the components design
    dict(event_id="E15", meeting=3, type="complete", task_id="T9", lines=[125]),  # Jessy presents trend watching
    dict(event_id="E16", meeting=3, type="create", task_id="T10", description="Look and feel design", owner=None,
         due_date=None, lines=[431], ambiguity="owner", coordinator_answer="Alima"),
    dict(event_id="E17", meeting=3, type="create", task_id="T11", description="Product evaluation", owner=None,
         due_date=None, lines=[431], ambiguity="owner", coordinator_answer="Jessy"),
    dict(event_id="E18", meeting=3, type="create", task_id="T12", description="Clay prototype", owner=None,
         due_date=None, lines=[431], ambiguity="owner", coordinator_answer=None),
    # ^ "you two are going to work together on a prototype": two people, so no single owner
]
# Not labelled, on purpose: the questionnaire and summary everyone fills in (m2 L404, the experiment's routine,
# no owner); "put up the minutes and the project documentation" (m2 L404, the minutes task again, no change);
# Iain's interface-concept presentation in m3 (L62) - the meeting closes with "user interface design" still to
# do (L431), so it is not completed; "I'll e-mail you before the next meeting" (m2 L310, an offer of numbers).


def main(raw: Path, out_root: Path) -> None:
    proj = out_root / PID
    inputs, keys = proj / "agent_inputs" / PID, proj / "answer_keys" / PID
    inputs.mkdir(parents=True, exist_ok=False)
    keys.mkdir(parents=True)
    (inputs / "team.json").write_text(json.dumps(TEAM, indent=2) + "\n", encoding="utf-8")
    (inputs / "meetings.json").write_text(json.dumps({"project_id": PID, "meeting_dates": DATES}, indent=2) + "\n",
                                          encoding="utf-8")
    counts = {}
    for no, src in enumerate(SOURCE, start=1):
        out = []
        for line in (raw / f"{src}.txt").read_text(encoding="utf-8").splitlines():
            role, text = line.split(": ", 1)
            out.append(f"{NAMES[role]}: {text}")
        counts[no] = len(out)
        (inputs / f"meeting_{no:02d}.transcript.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    for e in EVENTS:
        assert all(1 <= n <= counts[e["meeting"]] for n in e["lines"]), e["event_id"]

    events_out, state, expected = [], {}, {}
    for m in range(1, len(DATES) + 1):
        ev_m = [e for e in EVENTS if e["meeting"] == m]
        for e in ev_m:
            o = {k: v for k, v in e.items() if k != "lines"}
            o.setdefault("ambiguity", None)
            o.setdefault("coordinator_answer", None)
            events_out.append(o)
            t = e["task_id"]
            if e["type"] == "create":
                state[t] = {"description": e["description"], "owner": e["owner"], "due_date": None, "status": "open"}
            elif e["type"] == "complete":
                state[t]["status"] = "done"
        expected[str(m)] = json.loads(json.dumps(state))
        ev = {"meeting": m, "evidence": {e["event_id"]: e["lines"] for e in ev_m}}
        (keys / f"meeting_{m:02d}.evidence.json").write_text(json.dumps(ev, indent=2) + "\n", encoding="utf-8")
    scenario = {"project_id": PID, "split": "test", "seed": None,
                "generator": {"backend": "AMI manual annotations 1.6.2 (" + ", ".join(SOURCE) + ")", "model": None,
                              "labels": "task-change labels by WS1, AI-assisted"},
                "meeting_dates": DATES, "tasks": TASKS, "events": events_out, "expected_state": expected}
    (keys / "scenario.json").write_text(json.dumps(scenario, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {proj}: {len(EVENTS)} expected changes, lines per meeting {counts}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
