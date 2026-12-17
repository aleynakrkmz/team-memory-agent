"""Speech-to-text for Live Mode.

`faster-whisper` is optional, the same way `docs/audio_condition.md` installs it.
The server and the test suite run when it is missing. Pass a transcriber into
`create_app` to fake recognition in tests.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from datagen.audio import WHISPER_MODEL, Segment, segments_to_lines

WHISPER_UNAVAILABLE = (
    "Speech-to-text is unavailable because faster-whisper is not installed. "
    "Install it with: uv pip install faster-whisper. "
    "You can still type transcript lines by hand and run a text-only meeting."
)

CLIP_SUFFIXES = {".wav", ".mp3", ".webm", ".m4a", ".ogg"}
TRACK_SUFFIXES = {".wav", ".mp3", ".m4a"}   # one file per speaker; mp3 and m4a are decoded by faster-whisper (PyAV)

MEDIA_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".webm": "audio/webm",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}


class Transcriber(Protocol):
    """One audio file to `(start_seconds, end_seconds, text)` segments."""

    def transcribe(self, path: Path) -> list[tuple[float, float, str]]:
        """Transcribe `path`. Empty text segments should be omitted by the caller."""


class WhisperUnavailable(RuntimeError):
    """faster-whisper is not installed, or could not be imported."""


class TranscriptionError(RuntimeError):
    """The transcriber ran and failed. The message is safe to show."""


def whisper_installed() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def whisper_status(*, forced_off: bool = False, injected: bool = False) -> dict[str, object]:
    if injected:
        return {
            "available": True,
            "message": "A speech-to-text transcriber is ready.",
        }
    if forced_off or not whisper_installed():
        return {"available": False, "message": WHISPER_UNAVAILABLE}
    return {
        "available": True,
        "message": "faster-whisper is installed. The model loads the first time you transcribe audio.",
    }


class FasterWhisperTranscriber:
    """Lazy faster-whisper adapter. Uses the same helper as `datagen/audio.py`."""

    def __init__(self, model: str = WHISPER_MODEL, device: str = "auto"):
        self.model = model
        self.device = device
        self._fn = None

    def transcribe(self, path: Path) -> list[tuple[float, float, str]]:
        if self._fn is None:
            try:
                from datagen.audio import whisper_transcriber
            except ImportError as exc:
                raise WhisperUnavailable(WHISPER_UNAVAILABLE) from exc
            try:
                self._fn = whisper_transcriber(self.model, self.device)
            except ImportError as exc:
                raise WhisperUnavailable(WHISPER_UNAVAILABLE) from exc
            except Exception as exc:
                raise TranscriptionError(f"Transcription failed: {exc}") from exc
        try:
            raw = self._fn(Path(path))
        except ImportError as exc:
            raise WhisperUnavailable(WHISPER_UNAVAILABLE) from exc
        except WhisperUnavailable:
            raise
        except Exception as exc:
            raise TranscriptionError(f"Transcription failed: {exc}") from exc
        return [(float(start), float(end), str(text).strip()) for start, end, text in raw]


def rows_from_segments(segments: list[Segment]) -> list[dict]:
    """Time-ordered transcript rows. Same ordering as `datagen/audio.py`."""
    rows = []
    for segment in segments_to_lines(segments):
        text = segment.text.strip()
        if not text:
            continue
        rows.append(
            {
                "speaker": segment.speaker,
                "text": text,
                "start_ms": int(round(segment.start * 1000)),
            }
        )
    return rows
