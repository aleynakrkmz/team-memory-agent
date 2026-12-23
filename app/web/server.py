"""Live Mode server: the static GUI, the session API, and server-sent traces.

    uv run python -m app.web --db data/live/memory.sqlite --port 8000
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.agent.config import resolve_agent_model
from app.commit.commit import CommitError
from app.store import StoreError
from app.web.errors import ApiError
from app.web.outputs import meeting_notes, who_owns, workload
from app.web.review_api import decide, list_proposals
from app.web.runner import RunManager
from app.web.session import LiveSession, new_project_path, parse_date, saved_projects
from app.web.transcribe import (
    CLIP_SUFFIXES,
    MEDIA_TYPES,
    TRACK_SUFFIXES,
    FasterWhisperTranscriber,
    TranscriptionError,
    Transcriber,
    WhisperUnavailable,
    rows_from_segments,
    whisper_status,
)
from datagen.audio import Segment

GUI_DIR = Path(__file__).resolve().parents[2] / "gui"


def create_app(
    db: str | Path,
    *,
    transcriber: Transcriber | None = None,
    whisper: str = "auto",
    client: Any = None,
) -> FastAPI:
    """Build the app. `transcriber` replaces faster-whisper (tests pass a fake).

    `whisper="off"` reports speech-to-text as unavailable even if the package
    is installed, so the UI and the API can be tested without a model.
    """
    if whisper not in {"auto", "off"}:
        raise ValueError("whisper must be 'auto' or 'off'")
    session = LiveSession(Path(db))
    runs = RunManager(session, client=client)
    app = FastAPI(title="Team Memory Live Mode")
    app.state.session = session
    app.state.runs = runs
    app.state.transcriber = transcriber
    app.state.whisper = whisper
    app.state.lazy_transcriber = None

    @app.exception_handler(ApiError)
    def _api_error(_request: Any, exc: ApiError) -> JSONResponse:
        return JSONResponse({"error": exc.code, "message": exc.message}, status_code=exc.status)

    @app.exception_handler(StoreError)
    def _store_error(_request: Any, exc: StoreError) -> JSONResponse:
        return JSONResponse({"error": "store", "message": str(exc)}, status_code=409)

    @app.exception_handler(CommitError)
    def _commit_error(_request: Any, exc: CommitError) -> JSONResponse:
        return JSONResponse({"error": "commit", "message": str(exc)}, status_code=400)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(GUI_DIR / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "ollama": ollama_status(), "whisper": _whisper_report(app)}

    @app.get("/api/session")
    def get_session() -> dict[str, Any]:
        return _session_body(app)

    @app.get("/api/projects")
    def projects() -> dict[str, Any]:
        return {"current": session.db.stem, "projects": saved_projects(session.db)}

    @app.post("/api/projects/open")
    def open_project(body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Show another saved project, or a new empty one when no name is given. Nothing is deleted."""
        nonlocal session, runs
        name = (body or {}).get("name")
        if session.is_running():
            raise ApiError(409, "busy", "The agent is running. Wait for it to finish.")
        if name is None:
            target = new_project_path(session.db)
        elif str(name) in {item["name"] for item in saved_projects(session.db)}:
            target = session.db.with_name(f"{name}{session.db.suffix}")
        else:
            raise ApiError(404, "unknown_project", "That project is not in this folder.")
        session = LiveSession(target)
        runs = RunManager(session, client=client)
        app.state.session = session
        app.state.runs = runs
        return _session_body(app)

    @app.post("/api/session")
    def post_session(body: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ApiError(400, "bad_session", "Session setup must be a JSON object.")
        session.setup(
            project_id=str(body.get("project_id") or ""),
            coordinator=str(body.get("coordinator") or ""),
            members=body.get("members") or [],
            meeting_date=parse_date(body.get("meeting_date")),
        )
        return _session_body(app)

    @app.post("/api/meetings/next")
    def next_meeting(body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body or {}
        session.next_meeting(parse_date(payload.get("meeting_date")))
        return _session_body(app)

    @app.post("/api/transcript/lines")
    def add_line(body: dict[str, Any]) -> dict[str, Any]:
        return session.add_line(str(body.get("speaker") or ""), str(body.get("text") or ""))

    @app.post("/api/transcript/import")
    def import_transcript(body: dict[str, Any]) -> dict[str, Any]:
        return session.import_transcript(str(body.get("text") or ""))

    @app.patch("/api/transcript/lines/{line_id}")
    def edit_line(line_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return session.edit_line(
            line_id,
            speaker=None if "speaker" not in body else str(body.get("speaker") or ""),
            text=None if "text" not in body else str(body.get("text") or ""),
        )

    @app.delete("/api/transcript/lines/{line_id}")
    def delete_line(line_id: str) -> dict[str, Any]:
        return session.delete_line(line_id)

    @app.post("/api/audio/clip")
    def upload_clip(
        file: UploadFile = File(...),
        speaker: str = Form(...),
    ) -> dict[str, Any]:
        here = session  # transcribing takes a while; the lines belong to the project it started in
        engine = _require_transcriber(app)
        filename = Path(file.filename or "recording.webm").name
        suffix = Path(filename).suffix.lower()
        if suffix not in CLIP_SUFFIXES:
            allowed = ", ".join(sorted(CLIP_SUFFIXES))
            raise ApiError(400, "bad_audio", f"Upload a {allowed} file. {filename} is not one of those.")
        chosen = here.canonical_speaker(speaker, filename=filename)
        data = file.file.read()
        if not data:
            raise ApiError(400, "empty_audio", "That audio file is empty.")
        here.refuse_duplicate_audio(filename, data)
        recording_id, relative, dest = here.allocate_audio(suffix)
        dest.write_bytes(data)
        try:
            raw = _transcribe(engine, dest)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        segments = [Segment(chosen, start, end, text) for start, end, text in raw]
        return here.commit_audio(
            [
                {
                    "id": recording_id,
                    "filename": filename,
                    "path": relative,
                    "speaker": chosen,
                    "source": "upload",
                }
            ],
            rows_from_segments(segments),
        )

    @app.post("/api/audio/tracks")
    def upload_tracks(
        files: list[UploadFile] = File(...),
        speakers: str = Form(""),
    ) -> dict[str, Any]:
        here = session  # transcribing takes a while; the lines belong to the project it started in
        engine = _require_transcriber(app)
        if not files:
            raise ApiError(400, "bad_audio", "Choose at least one speaker track (.wav, .mp3 or .m4a).")
        labels = _speaker_labels(speakers, len(files))
        saved: list[Path] = []
        recordings: list[dict[str, Any]] = []
        segments: list[Segment] = []
        try:
            for upload, label in zip(files, labels, strict=True):
                filename = Path(upload.filename or "track.wav").name
                suffix = Path(filename).suffix.lower()
                if suffix not in TRACK_SUFFIXES:
                    allowed = ", ".join(sorted(TRACK_SUFFIXES))
                    raise ApiError(400, "bad_audio", f"Speaker tracks must be {allowed} files. {filename} is not.")
                chosen = here.canonical_speaker(label, filename=filename)
                data = upload.file.read()
                if not data:
                    raise ApiError(400, "empty_audio", f"{filename} is empty.")
                here.refuse_duplicate_audio(filename, data)
                recording_id, relative, dest = here.allocate_audio(suffix)
                dest.write_bytes(data)
                saved.append(dest)
                raw = _transcribe(engine, dest)
                segments.extend(Segment(chosen, start, end, text) for start, end, text in raw)
                recordings.append(
                    {
                        "id": recording_id,
                        "filename": filename,
                        "path": relative,
                        "speaker": chosen,
                        "source": "tracks",
                    }
                )
            return here.commit_audio(recordings, rows_from_segments(segments))
        except Exception:
            for path in saved:
                path.unlink(missing_ok=True)
            raise

    @app.get("/api/audio/{recording_id}")
    def play_audio(recording_id: str) -> FileResponse:
        rec, path = session.recording_file(recording_id)
        media = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, media_type=media, filename=rec["filename"], content_disposition_type="inline")

    @app.delete("/api/audio/{recording_id}")
    def delete_audio(recording_id: str) -> dict[str, Any]:
        return session.delete_recording(recording_id)

    @app.post("/api/runs")
    def start_run(body: dict[str, Any]) -> dict[str, Any]:
        system = str(body.get("system") or "agent")
        return runs.start(system)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        return runs.view(run_id)

    @app.get("/api/runs/{run_id}/events")
    def stream_run(run_id: str) -> StreamingResponse:
        runs.view(run_id)

        def generate():
            sent = 0
            while True:
                view = runs.view(run_id)
                events = view["events"]
                while sent < len(events):
                    yield _sse(events[sent])
                    sent += 1
                if view["status"] in {"completed", "failed"}:
                    yield _sse(
                        {
                            "stage": "stream",
                            "event": "end",
                            "status": view["status"],
                            "error": view.get("error"),
                        }
                    )
                    return
                time.sleep(0.05)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/proposals")
    def proposals() -> dict[str, Any]:
        return list_proposals(session)

    @app.post("/api/proposals/{proposal_id}/decision")
    def decision(proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        note = body.get("note")
        return decide(
            session,
            proposal_id,
            str(body.get("decision") or ""),
            None if note is None else str(note),
            confirm_blocked=body.get("confirm_blocked"),
        )

    @app.get("/api/tasks")
    def tasks() -> dict[str, Any]:
        return {"tasks": session.tasks()}

    # Read-only outputs (design §3): computed by code from the approved list, no model call.
    @app.get("/api/workload")
    def workload_view() -> dict[str, Any]:
        return workload(session)

    @app.get("/api/owner")
    def owner(q: str = "") -> dict[str, Any]:
        return who_owns(session, q)

    @app.get("/api/notes")
    def notes(meeting: int | None = None) -> dict[str, Any]:
        return meeting_notes(session, meeting)

    if GUI_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(GUI_DIR), html=True), name="gui")
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the Team Memory GUI and the Live Mode API.")
    parser.add_argument("--db", type=Path, required=True, help="Project SQLite database. Created when the team is saved.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    uvicorn.run(create_app(args.db), host=args.host, port=args.port, log_level="info")
    return 0


def _session_body(app: FastAPI) -> dict[str, Any]:
    body = app.state.session.public()
    body["run"] = app.state.runs.latest(body.get("meeting_no"))
    return body


def _whisper_report(app: FastAPI) -> dict[str, object]:
    return whisper_status(forced_off=app.state.whisper == "off", injected=app.state.transcriber is not None)


def _require_transcriber(app: FastAPI) -> Transcriber:
    if app.state.transcriber is not None:
        return app.state.transcriber
    report = _whisper_report(app)
    if not report["available"]:
        raise ApiError(503, "whisper_unavailable", str(report["message"]))
    if app.state.lazy_transcriber is None:
        app.state.lazy_transcriber = FasterWhisperTranscriber()
    return app.state.lazy_transcriber


def _transcribe(engine: Transcriber, path: Path) -> list[tuple[float, float, str]]:
    try:
        raw = engine.transcribe(path)
    except WhisperUnavailable as exc:
        raise ApiError(503, "whisper_unavailable", str(exc) or str(_whisper_message())) from exc
    except TranscriptionError as exc:
        raise ApiError(502, "transcription_failed", str(exc)) from exc
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError(502, "transcription_failed", f"Transcription failed: {exc}") from exc
    return [(float(start), float(end), str(text).strip()) for start, end, text in raw]


def _whisper_message() -> str:
    return str(whisper_status(forced_off=True)["message"])


def _speaker_labels(raw: str, count: int) -> list[str]:
    text = (raw or "").strip()
    if not text:
        return [""] * count
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ApiError(400, "bad_speakers", "Speaker labels must be a JSON list, one name per file.") from exc
    if not isinstance(parsed, list):
        raise ApiError(400, "bad_speakers", "Speaker labels must be a JSON list, one name per file.")
    labels = ["" if item is None else str(item) for item in parsed]
    if len(labels) != count:
        raise ApiError(400, "bad_speakers", f"Got {len(labels)} speaker labels for {count} audio files.")
    return labels


def _sse(payload: dict[str, Any]) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def ollama_status() -> dict[str, Any]:
    try:
        model = resolve_agent_model()
    except Exception as exc:
        return {"available": False, "model": "", "message": str(exc)}
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.4) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        detail = exc.__class__.__name__
        if isinstance(exc, urllib.error.URLError):
            detail = "not reachable"
        return {
            "available": False,
            "model": model,
            "message": (
                f"Ollama is {detail}. Agent and B2 need a running Ollama server with {model}. "
                "B1 runs with no model."
            ),
        }
    names = [item.get("name", "") for item in data.get("models", []) if isinstance(item, dict)]
    present = any(name == model or name.split(":")[0] == model.split(":")[0] for name in names)
    if present:
        return {"available": True, "model": model, "message": f"Ollama is running and {model} is available."}
    if names:
        return {
            "available": True,
            "model": model,
            "message": f"Ollama is running, but {model} is not pulled yet. B1 does not need it.",
        }
    return {
        "available": True,
        "model": model,
        "message": "Ollama is running, but no models are pulled yet. B1 does not need a model.",
    }
