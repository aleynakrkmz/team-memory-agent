# Live Mode GUI

`gui/index.html` has two modes.

**Replay Mode** is the recorded demo. Open the file directly, or host the `gui/` folder on GitHub Pages. It does not call a server. Arrow keys, play, and the meeting selector behave as they did before Live Mode.

**Live Mode** needs this process:

```bash
uv run python -m app.web --db data/live/memory.sqlite --port 8000
```

Open `http://127.0.0.1:8000` and choose Live Mode. If the page cannot reach the server, Live Mode shows that command and Replay Mode still works.

The database is created when you save the team. It is the same SQLite store as the rest of the project (`MemoryStore`). Meetings, proposals, run records, and committed tasks stay there. Audio files and the editable draft transcript sit next to the database (`data/live/memory-audio/` and `data/live/memory.live.json`) because stored transcript rows are append-only.

## What you can do

1. Save the project id, the coordinator, and the team. The coordinator is the only reviewer.
2. Record from the browser microphone, upload one audio file (`.wav`, `.mp3`, `.webm`, `.m4a`, `.ogg`) with a speaker, or upload one `.wav` track per speaker. Tracks are merged in time order, the same way `datagen/audio.py` orders segments. Each clip can be played back in the page.
3. Add or edit `Speaker: text` lines. You can run a meeting with no audio.
4. Run **Agent** (default), **B1**, or **B2**. B1 needs no model. Agent and B2 use the Ollama model from `.env` (`AGENT_MODEL`, otherwise `qwen3:8b`). The trace streams while the run is going: extract, BM25 match, route, agent steps, validation, latency, and token counts.
5. Approve, reject, or defer each proposal. Approve writes the task version through `app/commit`. Reject stores a review and does not change the task list. Defer leaves the proposal pending so you can decide later.
6. Start the next meeting. It sees the task list after the commits you made.

A meeting can be edited until you run it. The run saves that transcript into SQLite, and the lines stay as they were.

## Optional speech-to-text

`faster-whisper` is not a project dependency. The server and `uv run pytest` work without it. The health check and the upload response say so, and the page tells you that typed lines still work.

```bash
uv pip install faster-whisper
```

The first transcription loads `small.en` (see `docs/audio_condition.md`). Kokoro is only needed to synthesize audio, not to run this server. Tests inject a fake transcriber and never download a model.

Ollama is optional for B1. The status line says when it is down. Agent and B2 fail that run with the error in the trace if the model is missing.
