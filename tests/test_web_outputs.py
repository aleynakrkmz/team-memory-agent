"""Live Mode outputs (design §3): workload view, who owns a task, and draft meeting notes.

They read the approved list only. The pipeline runs baseline B1, so no model is needed.
"""

from __future__ import annotations

import sqlite3

from tests.test_web import MEETING_ONE, FakeTranscriber, _add, _client, _setup, _wait


def _counts(db) -> dict[str, int]:
    con = sqlite3.connect(db)
    try:
        tables = [row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}
    finally:
        con.close()


def _first_meeting(client, approve=("P1", "P2", "P3")):
    _setup(client)
    for speaker, text in MEETING_ONE:
        _add(client, speaker, text)
    run_id = client.post("/api/runs", json={"system": "b1"}).json()["run_id"]
    assert _wait(client, run_id)["status"] == "completed"
    for proposal_id in approve:
        response = client.post(f"/api/proposals/{proposal_id}/decision", json={"decision": "approve"})
        assert response.status_code == 200, response.text


def test_outputs_need_a_team(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    for path in ("/api/workload", "/api/owner?q=login", "/api/notes"):
        response = client.get(path)
        assert response.status_code == 409, path
        assert response.json()["error"] == "no_session"


def test_workload_counts_open_tasks_per_person(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client)
    load = client.get("/api/workload").json()
    people = {person["name"]: person for person in load["people"]}
    assert load["as_of"] == "2026-12-01"
    assert [person["name"] for person in load["people"]] == ["Zeynep", "Ayşe", "Can"]
    assert people["Ayşe"]["open"] == 1
    assert people["Ayşe"]["tasks"][0]["description"] == "login page"
    assert people["Can"]["open"] == 1
    assert sum(person["open"] for person in load["people"]) + len(load["unassigned"]) == 3

    nxt = client.post("/api/meetings/next", json={"meeting_date": "2026-12-08"})
    assert nxt.status_code == 200, nxt.text
    _add(client, "Zeynep", "The login page is done.")
    run_id = client.post("/api/runs", json={"system": "b1"}).json()["run_id"]
    assert _wait(client, run_id)["status"] == "completed"
    proposal = client.get("/api/proposals").json()["proposals"][0]
    assert client.post(f"/api/proposals/{proposal['proposal_id']}/decision", json={"decision": "approve"}).status_code == 200
    people = {person["name"]: person for person in client.get("/api/workload").json()["people"]}
    assert people["Ayşe"]["open"] == 0
    assert people["Ayşe"]["done"] == 1


def test_unapproved_proposals_are_not_in_the_workload(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client, approve=())
    load = client.get("/api/workload").json()
    assert all(person["open"] == 0 for person in load["people"])
    assert load["unassigned"] == []


def test_who_owns_a_task_cites_the_approved_lines(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client)
    answer = client.get("/api/owner", params={"q": "who has the login page?"}).json()
    assert answer["kind"] == "task"
    assert [item["task"]["task_id"] for item in answer["tasks"]] == ["T1"]
    task, history = answer["tasks"][0]["task"], answer["tasks"][0]["history"]
    assert task["owner"] == "Ayşe"
    assert history[0]["approved_by"] == "Zeynep"
    assert history[0]["meeting_no"] == 1
    texts = [line["text"] for line in history[0]["lines"]]
    assert "Ayşe, can you build the login page?" in texts
    assert all(line["speaker"] for line in history[0]["lines"])

    by_id = client.get("/api/owner", params={"q": "t1"}).json()
    assert [item["task"]["task_id"] for item in by_id["tasks"]] == ["T1"]


def test_who_owns_by_person_and_alias(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client)
    answer = client.get("/api/owner", params={"q": "ayse"}).json()
    assert answer["kind"] == "person"
    assert answer["person"] == "Ayşe"
    assert [task["description"] for task in answer["open"]] == ["login page"]


def test_who_owns_refuses_an_empty_query_and_says_when_nothing_matches(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client)
    empty = client.get("/api/owner", params={"q": "  "})
    assert empty.status_code == 422
    nothing = client.get("/api/owner", params={"q": "marketing budget"}).json()
    assert nothing["kind"] == "none"
    assert nothing["tasks"] == []


def test_meeting_notes_list_decisions_with_their_lines(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _setup(client)
    assert client.get("/api/notes").status_code == 404
    for speaker, text in MEETING_ONE:
        _add(client, speaker, text)
    run_id = client.post("/api/runs", json={"system": "b1"}).json()["run_id"]
    assert _wait(client, run_id)["status"] == "completed"
    assert client.post("/api/proposals/P1/decision", json={"decision": "approve"}).status_code == 200
    assert client.post("/api/proposals/P2/decision", json={"decision": "reject"}).status_code == 200

    notes = client.get("/api/notes").json()
    assert notes["meeting_no"] == 1
    assert notes["present"] == ["Zeynep", "Ayşe", "Can"]
    assert len(notes["decisions"]) == 1 and len(notes["rejected"]) == 1 and len(notes["pending"]) == 1
    decision = notes["decisions"][0]
    assert decision["approved_by"] == "Zeynep"
    assert decision["committed"] == "T1 v1"
    assert "login page" in decision["text"]
    markdown = notes["markdown"]
    assert "## Decisions (approved)" in markdown
    assert "Approved by Zeynep" in markdown
    assert "“Ayşe, can you build the login page?”" in markdown
    assert "## Proposed and rejected" in markdown
    assert "## Not decided yet" in markdown
    assert "Ayşe: login page" in markdown


def test_outputs_write_nothing(tmp_path):
    db, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client)
    before = _counts(db)
    client.get("/api/workload")
    client.get("/api/owner", params={"q": "login page"})
    client.get("/api/owner", params={"q": "Can"})
    client.get("/api/notes")
    assert _counts(db) == before


def test_live_mode_script_has_the_outputs_panel(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    script = client.get("/live.js").text
    for marker in ("Team outputs", "/api/workload", "/api/owner?q=", "/api/notes", "Copy notes"):
        assert marker in script


def test_notes_of_an_earlier_meeting_stay_available(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    _first_meeting(client)
    nxt = client.post("/api/meetings/next", json={"meeting_date": "2026-12-08"})
    assert nxt.status_code == 200, nxt.text
    meetings = {item["meeting_no"]: item for item in client.get("/api/session").json()["meetings"]}
    assert meetings[1]["locked"] is True
    assert meetings[2]["locked"] is False

    assert client.get("/api/notes").status_code == 404
    assert client.get("/api/notes", params={"meeting": 3}).status_code == 404
    earlier = client.get("/api/notes", params={"meeting": 1}).json()
    assert earlier["meeting_no"] == 1
    assert earlier["meeting_date"] == "2026-12-01"
    assert len(earlier["decisions"]) == 3
    assert earlier["markdown"].startswith("# studio · meeting 01 · 2026-12-01")


def test_live_mode_script_has_the_notes_meeting_picker(tmp_path):
    _, client = _client(tmp_path, transcriber=FakeTranscriber())
    script = client.get("/live.js").text
    for marker in ('id="notes-meeting"', "/api/notes?meeting=", "savedMeetings", "(current)"):
        assert marker in script
