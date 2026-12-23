"""Live session: team, draft transcripts, and saved recordings.

The task list, stored meetings, proposals, and run records live in the
project SQLite database (`MemoryStore`). A meeting transcript can still be
edited until the agent runs. The store is append-only, so that run freezes
the lines. Draft text and audio paths sit in a sidecar next to the database
(`memory.sqlite` -> `memory.live.json`) because those rows cannot be updated.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from pydantic import ValidationError

from app.schemas import MeetingTranscript, TeamMember, TeamProfile, Utterance
from app.store import MemoryStore, StoreError
from app.transcript import SPEAKER_LINE
from app.web.errors import ApiError


# How many bad lines of a pasted transcript one refusal lists.
SHOWN_PROBLEMS = 5


def _blank_meeting(day: date) -> dict[str, Any]:
    return {"meeting_date": day.isoformat(), "locked": False, "lines": [], "recordings": []}


def _empty_state() -> dict[str, Any]:
    return {
        "project_id": None,
        "team": None,
        "current_meeting": 1,
        "meetings": {},
        "deferred": {},
    }


def saved_projects(db: Path) -> list[dict[str, Any]]:
    """The projects next to `db`, newest first: one database with its sidecar each."""
    found = []
    for sidecar in db.parent.glob("*.live.json"):
        name = sidecar.name.removesuffix(".live.json")
        path = db.with_name(f"{name}{db.suffix}")
        try:
            state = json.loads(sidecar.read_text(encoding="utf-8"))
            project_id = state["team"]["project_id"]
            meeting_no = int(state["current_meeting"])
            changed = sidecar.stat().st_mtime
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if path.is_file():
            found.append((changed, {"name": name, "project_id": project_id, "meeting_no": meeting_no}))
    return [item for _, item in sorted(found, key=lambda pair: pair[0], reverse=True)]


def new_project_path(db: Path) -> Path:
    """An unused database path next to `db`. The file is only created when a team is saved."""
    stamp = datetime.now().strftime("project-%Y%m%d-%H%M%S")
    path = db.with_name(f"{stamp}{db.suffix}")
    number = 2
    while path.exists() or path.with_suffix(".live.json").exists():
        path = db.with_name(f"{stamp}-{number}{db.suffix}")
        number += 1
    return path


class LiveSession:
    """One project database plus the editable meeting that is not stored yet."""

    def __init__(self, db: Path):
        self.db = Path(db)
        self.sidecar = self.db.with_suffix(".live.json")
        self.audio_root = self.db.parent / f"{self.db.stem}-audio"
        self._lock = threading.RLock()
        self._running = False
        self.state = _empty_state()
        self._load()

    def set_running(self, running: bool) -> None:
        with self._lock:
            self._running = running

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @contextmanager
    def open_store(self) -> Iterator[MemoryStore]:
        if not self.db.exists():
            raise ApiError(409, "no_session", "Set up the team before using the project database.")
        store = MemoryStore.open(self.db)
        try:
            yield store
        finally:
            store.close()

    def setup(
        self,
        *,
        project_id: str,
        coordinator: str,
        members: list[dict[str, Any]],
        meeting_date: date,
    ) -> dict[str, Any]:
        team = _team(project_id, coordinator, members)
        self.db.parent.mkdir(parents=True, exist_ok=True)
        if self.db.exists():
            with self.open_store() as store:
                if store.project_id != team.project_id:
                    raise ApiError(
                        409,
                        "project_mismatch",
                        f"This database belongs to project {store.project_id!r}, not {team.project_id!r}.",
                    )
                _store_team(store, team)
        else:
            store = MemoryStore.create(self.db, team.project_id)
            try:
                store.add_team_profile(team)
            finally:
                store.close()
        with self._lock:
            self.state["project_id"] = team.project_id
            self.state["team"] = team.model_dump(mode="json")
            if not self.state["meetings"]:
                self.state["current_meeting"] = 1
                self.state["meetings"] = {"1": _blank_meeting(meeting_date)}
            else:
                slot = self.state["meetings"].get(str(self.state["current_meeting"]))
                if slot and not slot.get("locked"):
                    slot["meeting_date"] = meeting_date.isoformat()
            self.state.setdefault("deferred", {})
            self._save()
        return self.public()

    def public(self) -> dict[str, Any]:
        with self._lock:
            team = self.state.get("team")
            if not team:
                return {
                    "ready": False,
                    "project_id": None,
                    "coordinator": None,
                    "members": [],
                    "meeting_no": None,
                    "meeting_date": None,
                    "locked": False,
                    "lines": [],
                    "recordings": [],
                    "tasks": [],
                    "meetings": [],
                }
            meeting_no = int(self.state["current_meeting"])
            slot = self.state["meetings"][str(meeting_no)]
            meetings = []
            recordings = []
            for key in sorted(self.state["meetings"], key=lambda item: int(item)):
                item = self.state["meetings"][key]
                meetings.append(
                    {
                        "meeting_no": int(key),
                        "meeting_date": item["meeting_date"],
                        "locked": bool(item.get("locked")),
                        "line_count": len(item.get("lines") or []),
                    }
                )
                for rec in item.get("recordings") or []:
                    recordings.append(_public_recording(rec))
            snapshot = {
                "ready": True,
                "project_id": team["project_id"],
                "coordinator": team["coordinator"],
                "members": team["members"],
                "meeting_no": meeting_no,
                "meeting_date": slot["meeting_date"],
                "locked": bool(slot.get("locked")),
                "lines": [dict(line) for line in slot.get("lines") or []],
                "recordings": recordings,
                "meetings": meetings,
            }
        snapshot["tasks"] = self.tasks()
        return snapshot

    def tasks(self) -> list[dict[str, Any]]:
        if not self.db.exists():
            return []
        with self.open_store() as store:
            return [task.model_dump(mode="json") for task in store.current_tasks()]

    def team(self) -> TeamProfile:
        with self._lock:
            data = self.state.get("team")
            if not data:
                raise ApiError(409, "no_session", "Set up the team first.")
            return TeamProfile.model_validate(data)

    def canonical_speaker(self, name: str, *, filename: str | None = None) -> str:
        team = self.team()
        chosen = (name or "").strip()
        if not chosen and filename:
            chosen = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
        found = team.canonical_member(chosen) if chosen else None
        if found:
            return found
        names = ", ".join(member.name for member in team.members)
        label = filename or chosen or "that speaker"
        raise ApiError(
            400,
            "unknown_speaker",
            f"{label}: {chosen or 'a speaker'} is not on this team. Choose one of: {names}.",
        )

    def add_line(self, speaker: str, text: str, *, start_ms: int | None = None) -> dict[str, Any]:
        speaker = self.canonical_speaker(speaker)
        cleaned = _line_text(text)
        with self._lock:
            slot = self._mutable()
            slot["lines"].append(
                {"id": f"L{len(slot['lines']) + 1}", "speaker": speaker, "text": cleaned, "start_ms": start_ms}
            )
            self._save()
            lines = [dict(line) for line in slot["lines"]]
        return {"lines": lines}

    def import_transcript(self, text: str) -> dict[str, Any]:
        """Append a whole `Speaker: text` transcript to the draft, in the format of the project files.

        Blank lines are skipped. All lines or none are added: a line without a speaker, or with a name that is
        not a team member's name or alias, refuses the import and is listed with its line number.
        """
        team = self.team()
        rows, problems = [], []
        for number, raw in enumerate(text.splitlines(), start=1):
            line = " ".join(raw.replace("\ufeff", "").split())
            if not line:
                continue
            match = SPEAKER_LINE.match(line)
            speaker = team.canonical_member(match.group(1).strip()) if match else None
            if speaker is not None:
                rows.append((speaker, match.group(2).strip()))
            elif match:
                problems.append(f"Line {number}: {match.group(1).strip()} is not on this team.")
            else:
                problems.append(f"Line {number}: no speaker. Write it as Speaker: text.")
        if problems:
            shown = problems[:SHOWN_PROBLEMS]
            if len(problems) > len(shown):
                shown.append(f"… and {len(problems) - len(shown)} more.")
            names = ", ".join(member.name for member in team.members)
            raise ApiError(400, "bad_transcript", "\n".join(["Nothing was added.", *shown, f"Team: {names}."]))
        if not rows:
            raise ApiError(400, "empty_transcript", "Paste or choose a transcript first, one Speaker: text per line.")
        with self._lock:
            slot = self._mutable()
            for speaker, said in rows:
                slot["lines"].append(
                    {"id": f"L{len(slot['lines']) + 1}", "speaker": speaker, "text": said, "start_ms": None}
                )
            self._save()
            lines = [dict(line) for line in slot["lines"]]
        return {"lines_added": len(rows), "lines": lines}

    def edit_line(self, line_id: str, *, speaker: str | None = None, text: str | None = None) -> dict[str, Any]:
        canonical = self.canonical_speaker(speaker) if speaker is not None else None
        cleaned = _line_text(text) if text is not None else None
        with self._lock:
            slot = self._mutable()
            match = next((line for line in slot["lines"] if line["id"] == line_id), None)
            if match is None:
                raise ApiError(404, "unknown_line", f"This meeting has no line {line_id}.")
            if canonical is not None:
                match["speaker"] = canonical
            if cleaned is not None:
                match["text"] = cleaned
            self._save()
            lines = [dict(line) for line in slot["lines"]]
        return {"lines": lines}

    def delete_line(self, line_id: str) -> dict[str, Any]:
        """Remove one draft line. The lines after it move up, so ids stay L1, L2, ... without gaps."""
        with self._lock:
            slot = self._mutable()
            kept = [line for line in slot["lines"] if line["id"] != line_id]
            if len(kept) == len(slot["lines"]):
                raise ApiError(404, "unknown_line", f"This meeting has no line {line_id}.")
            slot["lines"] = _renumber(kept)
            self._save()
            lines = [dict(line) for line in slot["lines"]]
        return {"lines": lines}

    def delete_recording(self, recording_id: str) -> dict[str, Any]:
        """Remove a recording of the current draft meeting, its audio file, and the lines it produced."""
        with self._lock:
            slot = self._mutable()
            rec = next((item for item in slot["recordings"] if item["id"] == recording_id), None)
            if rec is None:
                raise ApiError(404, "unknown_audio", "That recording is not in the current meeting.")
            before = len(slot["lines"])
            slot["recordings"] = [item for item in slot["recordings"] if item["id"] != recording_id]
            slot["lines"] = _renumber([line for line in slot["lines"] if line.get("recording_id") != recording_id])
            self._save()
            path = self._audio_path(rec)
            if path is not None:
                path.unlink(missing_ok=True)
            lines = [dict(line) for line in slot["lines"]]
        return {"lines": lines, "lines_deleted": before - len(lines)}

    def refuse_duplicate_audio(self, filename: str, data: bytes) -> None:
        """The same audio twice would double its lines, so a file already in this meeting is refused."""
        digest = hashlib.sha256(data).digest()
        with self._lock:
            for rec in self._mutable()["recordings"]:
                path = self._audio_path(rec)
                if path is None or path.stat().st_size != len(data):
                    continue
                if hashlib.sha256(path.read_bytes()).digest() == digest:
                    raise ApiError(
                        409,
                        "duplicate_audio",
                        f"{filename} is already in this meeting (as {rec['filename']}). "
                        "Delete that recording first if you want to add it again.",
                    )

    def _audio_path(self, rec: dict[str, Any]) -> Path | None:
        """The stored file of a recording, or None when it is missing or outside the audio folder."""
        path = (self.audio_root / rec["path"]).resolve()
        return path if path.is_relative_to(self.audio_root.resolve()) and path.is_file() else None

    def allocate_audio(self, suffix: str) -> tuple[str, str, Path]:
        with self._lock:
            self._mutable()
            meeting_no = int(self.state["current_meeting"])
        recording_id = uuid.uuid4().hex[:12]
        relative = f"meeting_{meeting_no:02d}/{recording_id}{suffix}"
        dest = self.audio_root / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        return recording_id, relative, dest

    def commit_audio(
        self,
        recordings: list[dict[str, Any]],
        rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Append transcript rows and remember the audio files. One save.

        Each row keeps the id of its recording, so deleting a recording can take its lines with it. Rows are
        matched to files by speaker; if two files of one upload share a speaker, their rows stay unlinked.
        """
        speakers = [rec.get("speaker") for rec in recordings]
        source = {rec.get("speaker"): rec["id"] for rec in recordings if speakers.count(rec.get("speaker")) == 1}
        with self._lock:
            slot = self._mutable()
            meeting_no = int(self.state["current_meeting"])
            stored = []
            for rec in recordings:
                item = {
                    "id": rec["id"],
                    "filename": rec["filename"],
                    "path": rec["path"],
                    "speaker": rec.get("speaker"),
                    "source": rec["source"],
                    "meeting_no": meeting_no,
                }
                slot["recordings"].append(item)
                stored.append(_public_recording(item))
            for row in rows:
                slot["lines"].append(
                    {
                        "id": f"L{len(slot['lines']) + 1}",
                        "speaker": row["speaker"],
                        "text": row["text"],
                        "start_ms": row.get("start_ms"),
                        "recording_id": source.get(row["speaker"]),
                    }
                )
            self._save()
            lines = [dict(line) for line in slot["lines"]]
        added = len(rows)
        if added == 0:
            message = (
                "No speech was detected. The audio is saved so you can play it back. "
                "You can type the line yourself."
            )
        elif added == 1:
            message = f"Added 1 line from {rows[0]['speaker']}."
        else:
            message = f"Added {added} lines in time order."
        return {
            "message": message,
            "lines_added": added,
            "lines": lines,
            "recording": stored[0] if len(stored) == 1 else None,
            "recordings": stored,
        }

    def recording_file(self, recording_id: str) -> tuple[dict[str, Any], Path]:
        with self._lock:
            for slot in self.state["meetings"].values():
                for rec in slot.get("recordings") or []:
                    if rec["id"] != recording_id:
                        continue
                    path = self._audio_path(rec)
                    if path is None:
                        break
                    return rec, path
        raise ApiError(404, "unknown_audio", "That recording is not in this session.")

    def transcript(self) -> MeetingTranscript:
        with self._lock:
            team = self.state.get("team")
            if not team:
                raise ApiError(409, "no_session", "Set up the team first.")
            meeting_no = int(self.state["current_meeting"])
            slot = self.state["meetings"][str(meeting_no)]
            lines = list(slot.get("lines") or [])
            meeting_date = date.fromisoformat(slot["meeting_date"])
            project_id = team["project_id"]
        if not lines:
            raise ApiError(400, "empty_transcript", "Add at least one transcript line before running the agent.")
        utterances = []
        for line in lines:
            extra: dict[str, Any] = {}
            if line.get("start_ms") is not None:
                extra["start_ms"] = line["start_ms"]
            utterances.append(Utterance(id=line["id"], speaker=line["speaker"], text=line["text"], **extra))
        return MeetingTranscript(
            project_id=project_id,
            meeting_no=meeting_no,
            meeting_date=meeting_date,
            utterances=utterances,
        )

    def mark_locked(self, meeting_no: int) -> None:
        with self._lock:
            slot = self.state["meetings"].get(str(meeting_no))
            if slot is None:
                return
            slot["locked"] = True
            self._save()

    def has_completed_run(self, meeting_no: int) -> bool:
        if not self.db.exists():
            return False
        with self.open_store() as store:
            for record in store.run_records():
                if record["meeting_no"] == meeting_no and record["stop_reason"] == "completed":
                    return True
        return False

    def next_meeting(self, meeting_date: date) -> dict[str, Any]:
        with self._lock:
            if not self.state.get("team"):
                raise ApiError(409, "no_session", "Set up the team first.")
            if self._running:
                raise ApiError(409, "busy", "The agent is running. Wait for it to finish.")
            current = int(self.state["current_meeting"])
            slot = self.state["meetings"][str(current)]
            if not slot.get("locked"):
                raise ApiError(
                    409,
                    "meeting_open",
                    "Run this meeting before starting the next one. The transcript is saved to SQLite when the agent runs.",
                )
            nxt = current + 1
            self.state["current_meeting"] = nxt
            self.state["meetings"][str(nxt)] = _blank_meeting(meeting_date)
            self._save()
        return self.public()

    def set_deferred(self, proposal_id: str, note: str | None) -> None:
        with self._lock:
            self.state.setdefault("deferred", {})[proposal_id] = note or ""
            self._save()

    def clear_deferred(self, proposal_id: str) -> None:
        with self._lock:
            self.state.setdefault("deferred", {}).pop(proposal_id, None)
            self._save()

    def deferred(self) -> dict[str, str]:
        with self._lock:
            return {key: value for key, value in (self.state.get("deferred") or {}).items()}

    def _mutable(self) -> dict[str, Any]:
        """The current meeting slot. Caller holds `self._lock`."""
        if not self.state.get("team"):
            raise ApiError(409, "no_session", "Set up the team before editing the transcript.")
        if self._running:
            raise ApiError(409, "busy", "The agent is running. Wait for it to finish.")
        slot = self.state["meetings"].get(str(self.state["current_meeting"]))
        if slot is None:
            raise ApiError(409, "no_meeting", "There is no current meeting. Set up the team first.")
        if slot.get("locked"):
            raise ApiError(
                409,
                "locked",
                "This meeting was saved to SQLite when the agent ran. "
                "The store keeps transcripts append-only, so change lines before you run.",
            )
        return slot

    def _load(self) -> None:
        if self.sidecar.is_file():
            loaded = json.loads(self.sidecar.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.state.update(loaded)
        self.state.setdefault("meetings", {})
        self.state.setdefault("deferred", {})
        if not self.db.exists():
            return
        with MemoryStore.open(self.db) as store:
            self.state["project_id"] = store.project_id
            try:
                self.state["team"] = store.team_profile().model_dump(mode="json")
            except StoreError:
                pass
            numbers = store.meeting_numbers()
            for meeting_no in numbers:
                meeting = store.meeting(meeting_no)
                slot = self.state["meetings"].setdefault(str(meeting_no), {"recordings": []})
                slot["meeting_date"] = meeting.meeting_date.isoformat()
                slot["locked"] = True
                slot["lines"] = [
                    {"id": line.id, "speaker": line.speaker, "text": line.text, "start_ms": line.start_ms}
                    for line in meeting.utterances
                ]
                slot.setdefault("recordings", [])
            if numbers:
                last = max(numbers)
                draft = str(last + 1)
                draft_slot = self.state["meetings"].get(draft)
                if draft_slot and not draft_slot.get("locked"):
                    self.state["current_meeting"] = last + 1
                else:
                    self.state["current_meeting"] = last

    def _save(self) -> None:
        """Caller holds `self._lock`."""
        self.sidecar.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.sidecar.with_name(self.sidecar.name + ".tmp")
        temporary.write_text(json.dumps(self.state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.sidecar)


def _team(project_id: str, coordinator: str, members: list[dict[str, Any]]) -> TeamProfile:
    project_id = (project_id or "").strip()
    if not project_id or "/" in project_id or "\\" in project_id:
        raise ApiError(400, "bad_project", "Project id is required and cannot contain a slash.")
    if not isinstance(members, list) or not members:
        raise ApiError(400, "bad_team", "Add at least one team member.")
    cleaned: list[TeamMember] = []
    seen: set[str] = set()
    for member in members:
        if not isinstance(member, dict):
            raise ApiError(400, "bad_team", "Each team member needs a name and a role.")
        name = str(member.get("name") or "").strip()
        role = str(member.get("role") or "").strip()
        aliases = [str(alias).strip() for alias in (member.get("aliases") or []) if str(alias).strip()]
        if not name or not role:
            raise ApiError(400, "bad_team", "Every member needs a name and a role.")
        if name in seen:
            raise ApiError(400, "bad_team", f"{name} is listed twice.")
        seen.add(name)
        try:
            cleaned.append(TeamMember(name=name, role=role, aliases=aliases))
        except ValidationError as exc:
            raise ApiError(400, "bad_team", "A team member name or role is not valid.") from exc
    try:
        team = TeamProfile(project_id=project_id, coordinator=(coordinator or "").strip() or cleaned[0].name, members=cleaned)
    except ValidationError as exc:
        raise ApiError(400, "bad_team", "The team profile is not valid.") from exc
    canonical = team.canonical_member(team.coordinator)
    if canonical is None:
        names = ", ".join(member.name for member in team.members)
        raise ApiError(400, "bad_coordinator", f"The coordinator must be one of the team members: {names}.")
    if canonical != team.coordinator:
        team = TeamProfile(project_id=team.project_id, coordinator=canonical, members=team.members)
    return team


def _store_team(store: MemoryStore, team: TeamProfile) -> None:
    try:
        current = store.team_profile()
    except StoreError:
        current = None
    if current != team:
        store.add_team_profile(team)


def _renumber(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(line, id=f"L{number}") for number, line in enumerate(lines, start=1)]


def _line_text(text: str | None) -> str:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        raise ApiError(400, "empty_line", "A transcript line needs text.")
    return cleaned


def _public_recording(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": rec["id"],
        "filename": rec["filename"],
        "speaker": rec.get("speaker"),
        "source": rec["source"],
        "meeting_no": rec["meeting_no"],
        "url": f"/api/audio/{rec['id']}",
    }


def parse_date(value: str | None, *, default: date | None = None) -> date:
    if value is None or str(value).strip() == "":
        if default is not None:
            return default
        return date.today()
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ApiError(400, "bad_date", "Meeting date must be YYYY-MM-DD.") from exc
