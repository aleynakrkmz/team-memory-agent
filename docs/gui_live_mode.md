# Live Mode GUI

`gui/index.html` has two modes.

**Replay Mode** is the recorded demo. Open the file directly, or host the `gui/` folder on GitHub Pages. It does not call a server. Arrow keys, play, and the meeting selector behave as they did before Live Mode.

**Live Mode** needs a local environment. On a fresh machine, from the repository root:

```bash
./init_env.sh
source .venv/bin/activate
python -m app.web --db data/live/memory.sqlite --port 8000
```

`init_env.sh` uses `uv sync` when `uv` is installed, and otherwise `python3 -m venv` plus `pip install -r requirements.txt`. Python 3.12 is required. On Debian/Ubuntu the pip path also needs the `python3.12-venv` package. The script copies `.env.example` to `.env` only when `.env` is absent.

| Flag | Effect |
|------|--------|
| `--with-dev` | Install `pytest` and `httpx` (`requirements-dev.txt`) |
| `--with-audio` | Install optional `faster-whisper`, `kokoro`, and `soundfile` (`requirements-audio.txt`), pinned on every platform (`av==15.1.0`, `faster-whisper==1.2.1`, `kokoro==0.9.4`) |
| `--pull-model` | Pull `qwen3:8b` when Ollama is already running |

`requirements.txt` is the runtime set (FastAPI, uvicorn, python-multipart, and the rest of `pyproject.toml`). Speech packages stay out of that file. If Ollama is missing or not running, setup still finishes and tells you how to start it. B1 does not need a model.

If the environment already exists, the same server command is:

```bash
uv run python -m app.web --db data/live/memory.sqlite --port 8000
```

Open `http://127.0.0.1:8000` and choose Live Mode. If the page cannot reach the server, Live Mode shows that command and Replay Mode still works.

The database is created when you save the team. It is the same SQLite store as the rest of the project (`MemoryStore`). Meetings, proposals, run records, and committed tasks stay there. Audio files and the editable draft transcript sit next to the database (`data/live/memory-audio/` and `data/live/memory.live.json`) because stored transcript rows are append-only.

## Try it with the sample recordings

`samples/audio_demo/audio/trial_formats/meeting_01/` holds meeting 1 of the audio sample in three formats:
`Selin.wav`, `Emre.m4a` and `Deniz.mp3` (the same speech as `samples/audio_demo/audio/tracks/meeting_01/`, converted
for this check). Save a team with Selin (coordinator), Emre and Deniz, drop the three files on the speaker-track area,
and press Transcribe: six lines come back in order, by the right speakers, and the agent proposes the two tasks of
meeting 1 (search service for Emre by the 5th, settings screen for Deniz by the 7th). Rename one file to something
that is not a team member's name to see the speaker menu ask for a choice.

## What you can do

1. Save the project id, the coordinator, and the team. The coordinator is the only reviewer.
2. Upload one audio file (`.wav`, `.mp3`, `.webm`, `.m4a`, `.ogg`) with a speaker, or add one track per speaker (`.wav`, `.mp3` or `.m4a`): drag the files onto the drop area or choose them. Each track is listed with its length, a player and a speaker: the file name when it is a team member's name or alias (`Emre.wav` → Emre), otherwise you choose one. Names are matched exactly, with no accent or spelling tolerance. The tracks are transcribed only when every file has a speaker and no speaker has two files; a team member without a track is shown as a note. The tracks must be the recordings of one meeting, all started at the same moment (for example a per-participant export from Zoom, Teams or Meet), because the lines are merged in time order, the same way `datagen/audio.py` orders segments. Each clip can be played back in the page.
3. Add, edit or delete `Speaker: text` lines. You can run a meeting with no audio: paste a whole transcript, or choose or drop a `.txt` file, under **Paste or upload a transcript** (the format of the project files, one `Speaker: text` per line; blank lines are skipped). All of its lines are added or none: a line with no speaker, or a name that is not a team member's name or alias, is listed with its line number. Until the run you can also delete a recording: its audio file and the lines it produced go with it, and the remaining lines are renumbered. Both ask for a second click. A file that is already in the meeting is refused, so its lines are not doubled. Upload the tracks of one meeting together: only the files of one upload are merged in time order.
4. Run **Agent** (default), **B1**, or **B2**. B1 needs no model. Agent and B2 use the Ollama model from `.env` (`AGENT_MODEL`, otherwise `qwen3:8b`). The trace streams while the run is going: extract, BM25 match, route, agent steps, validation, latency, and token counts.
5. Approve, reject, or defer each proposal. A proposal that validation marks valid is approved with one click, and that writes the task version through `app/commit`. A proposal blocked by Rule 1 or Rule 2 is shown as blocked, with the reason. Its Approve button asks you to type `yes`. The server commits that approval only when the request includes `confirm_blocked` set to exactly `yes`; any other approve is refused and the task list is unchanged. The approval note and the trace record that this was a blocked proposal approved with that explicit override, and which rule blocked it. Reject stores a review and does not change the task list. Defer leaves the proposal pending so you can decide later. The recorded reviewer is still the team's coordinator.
6. Start the next meeting. It sees the task list after the commits you made. The date is set to one week later; change it if needed.
7. **New project** (top of the page) opens an empty project without restarting the server; the **Project** list goes back to an earlier one. Each project is its own database in the folder of `--db`, and nothing is deleted. Not available while the agent is running.

A meeting can be edited until you run it. The run saves that transcript into SQLite, and the lines stay as they were.

## Team outputs

The **Team outputs** panel under the task list holds the three outputs of design §3. All three are read-only:
they are computed by code from the approved task list and the stored proposals, reviews and transcript lines
(`app/web/outputs.py`), call no model, and write nothing. A proposal that is not approved is not part of them.

- **Workload** (`GET /api/workload`): for each team member, the open tasks, how many are due within 7 days of the
  current meeting's date, how many are overdue, and how many are done; open tasks with no owner are listed apart.
  Effort hours are not recorded in the task list, so the view counts tasks and does not weight them.
- **Who owns it?** (`GET /api/owner?q=…`): type a task (its title words or its id, such as `T2`) or a person's name
  or alias. For a task, the answer is its current owner, due date and status, then every approved version with the
  meeting, who approved it and the transcript lines it cites (and any stored answer to a clarification question).
  For a person, it lists the tasks they own.
- **Meeting notes (draft)** (`GET /api/notes?meeting=N`, default the current meeting): who spoke, the approved
  decisions with the lines behind them, what was rejected or is not decided yet, open clarification questions, and
  the open tasks per person. **Copy notes** copies the Markdown; nothing is sent. A list next to the heading picks the meeting: every saved meeting is there, the current one by default (or the last saved one while the current meeting is still a draft). The design planned the notes as a
  model call; they are written by code instead, because the prompts are frozen at `freeze-2026-12-17` and a template
  cites exactly the lines the coordinator approved, with nothing added.

## Optional speech-to-text

`faster-whisper` is not a project dependency. The server and `uv run pytest` work without it. The health check and the upload response say so, and the page tells you that typed lines still work.

```bash
uv pip install faster-whisper
```

The first transcription loads `small.en` (see `docs/audio_condition.md`). Kokoro is only needed to synthesize audio, not to run this server. Tests inject a fake transcriber and never download a model.

Ollama is optional for B1. The status line says when it is down. Agent and B2 fail that run with the error in the trace if the model is missing.
