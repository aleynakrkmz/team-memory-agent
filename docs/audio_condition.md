# The audio condition: text to speech and back

Design §1.2, §6.1 and contract field 1: the main evaluation uses transcripts; audio is a secondary condition, so
speech-to-text errors do not mix with agent errors in the main numbers. For the held-out synthetic projects,
Kokoro turns each speaker's lines into a separate audio track, faster-whisper transcribes the tracks, and the
system runs on the transcribed text. The difference from the transcript condition of the same project is the
cost of speech to text. Code: `datagen/audio.py`; tests (no models): `tests/test_audio.py`.

**Status (8 December 2026): code and tests written; not yet run with the real models.**

## Install

The two models are not project dependencies; install them where the audio is made (a Colab T4 is enough):

```bash
uv pip install kokoro soundfile faster-whisper
```

On macOS, `faster-whisper` pulls PyAV, and `av` 16 and newer fails to build on some Macs.
Pin the last good release first (`av==15.1.0`), then install the three packages.
`./init_env.sh --with-audio` does that pin on Darwin via `requirements-audio.txt`.

## Step 1: text to speech (Kokoro)

```bash
uv run python -m datagen.audio tts <project> --out <audio_dir>
```

For every meeting of `<project>`:

- every line is spoken by Kokoro-82M (24 kHz) with a fixed voice per speaker, in team order;
- the lines are placed one after another with 0.35 s of silence between them;
- each speaker gets one track as long as the meeting, with their lines at their times and silence elsewhere
  (`<audio_dir>/meeting_XX/<speaker>.wav`), as the design's "one audio track per speaker" input;
- `timings.json` records every line's id, speaker, text, start and end in seconds, and the voices.

## Step 2: speech to text (faster-whisper)

```bash
uv run python -m datagen.audio stt <audio_dir> --project <project> --out <audio_project> [--model small.en] [--device cuda]
```

- Each speaker track is transcribed with faster-whisper (`small.en` by default, English, voice-activity filter on).
- All segments are put in time order; each becomes one line `Speaker: text`.
- `<audio_project>` is a normal project folder (`agent_inputs/`, `answer_keys/`), so the harness runs on it:
  `uv run python eval/harness.py <audio_project> --config agent --mode carry`.
- **Answer-key evidence follows by time** (design §6.1): a transcribed segment inherits the evidence of the
  original lines of the same speaker that it overlaps. An event whose lines were lost in transcription keeps an
  empty evidence list; `audio_condition.json` lists such events and the full line map for every meeting.
- The expected changes themselves (`scenario.json`) do not change: what was said is what is expected.

## Plan (design §6.6)

Full agent, carry-forward, three repeats, on the held-out synthetic projects; the word error rate and the number
of events whose evidence was lost are reported next to the change F1 of both conditions. If time runs short, the
cut rule of design §2.4 applies: the audio condition is reduced to the demonstration only (one meeting processed
from audio to approved changes).

## Limits

- Synthetic voices are cleaner than real recordings; the result does not show accuracy on real audio (design §7).
- Lines never overlap in time here, so crosstalk is not tested.
- Lines are placed back to back, so the meeting's audio is shorter than a real meeting of the same text.
