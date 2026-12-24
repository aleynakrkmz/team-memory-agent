# The audio condition: text to speech and back

Design §1.2, §6.1 and contract field 1: the main evaluation uses transcripts; audio is a secondary condition, so
speech-to-text errors do not mix with agent errors in the main numbers. For the held-out synthetic projects,
Kokoro turns each speaker's lines into a separate audio track, faster-whisper transcribes the tracks, and the
system runs on the transcribed text. The difference from the transcript condition of the same project is the
cost of speech to text. Code: `datagen/audio.py`; tests (no models): `tests/test_audio.py`.

**Status (18 December 2026): run on the held-out synthetic projects from the freeze tag; results in
`docs/heldout_audio_results.md`. Before that, run end to end with the real models on a short sample project (below).**

## First run with the real models: `samples/audio_demo`

A short sample project written for this check (2 meetings, 13 lines, 3 speakers, 5 expected changes; AI-written,
like `samples/demo`, and not part of the development or held-out sets). Kokoro-82M and faster-whisper `small.en`
ran on a MacBook (Apple M5, CPU, int8); the agent and B1 ran with the frozen settings (`qwen3:8b`, 500a1f067a9f).

| Folder | Content |
|---|---|
| `samples/audio_demo/` | the written meetings, answer key, and `audio/meeting_XX.wav` (all speakers mixed, for listening) with `meeting_XX.timings.json` |
| `samples/audio_demo_from_audio/` | the project built by `stt`: transcripts from the audio, remapped evidence, `audio_condition.json` |
| `samples/audio_demo/audio/tracks/` | the input of `stt`: one track per speaker (`meeting_XX/Selin.wav`, `Emre.wav`, `Deniz.wav`, each as long as the meeting, silence while others talk), `meeting_XX/timings.json` and `source.json` (voices) |

- Speech: meeting 1 is 21 s, meeting 2 is 25 s (Kokoro, about 1 minute on the CPU).
- To repeat the speech-to-text step on the same audio:
  `uv run python -m datagen.audio stt samples/audio_demo/audio/tracks --project samples/audio_demo --out <new folder>`.
- Speech to text: 13 of 13 lines back, in the right order, by the right speaker; no event lost its evidence.
  Word differences (punctuation and case ignored): "Okay" → "OK", "7th" → "seventh", "12th" → "twelfth",
  and one real error, "Fine, the 11th" → "Find the eleventh". Every name (Selin, Emre, Deniz) was heard correctly.
- Change F1, carry-forward, one run each:

| System | Written transcript | Transcript from audio |
|---|---|---|
| B1 | 0.333 (1 of 5) | 0.333 (1 of 5) |
| Agent | 0.500 (2 of 5, 1 wrong) | 0.750 (3 of 5) |
| B2 (prompt v2) | 1.000 (5 of 5) | 1.000 (5 of 5) |

  Five changes and one run cannot show an audio effect: the agent's difference is the run-to-run variation seen on
  the development set (one create got its owner and date in one run and not in the other), not better audio.
  B1 and the agent missed the "finished" and the new due date of meeting 2 in both conditions; the agent stopped
  those two cases (`stopped`), so they count as missed. B2 found all five in both conditions, including the due
  date from "Find the eleventh". The point of this run is that the chain works: speech → text → the same
  harness, with evidence following the lines.
- Fix found by this run: on a speaker's track, whisper joined two of that speaker's lines across the silence while
  others talked (meeting 2: "Quick updates please." and "Fine, the 11th ..." 9 s later), which put the second
  line at the first one's time and out of order. The transcriber now uses word timestamps and starts a new line
  after a pause longer than 1 s (`split_on_pauses`, tested in `tests/test_audio.py`).

## A stress sample for the normalization: `samples/audio_stress`

Written on 16 December 2026 to contain the forms the word error rate and the title match must not count as errors,
and names that are hard for an English voice (AI-written, in neither set; 2 meetings, 14 lines, 4 speakers named
Ayşe, Çağrı, Şule and İrem, 7 expected changes). Kokoro made the tracks (`samples/audio_stress/audio/tracks/`, and
the mixed `meeting_XX.wav` for listening); faster-whisper `small.en` gave `samples/audio_stress_from_audio/`
(transcribing the committed tracks again gives the same transcripts).

| | Before (code of `main` on 16 December) | After |
|---|---|---|
| WER | 0.158 | **0.050** (raw 0.153) |
| Agent, written transcript | F1 0.364 | **0.727** |
| B2, written transcript | F1 0.364 | **0.727** |

- WER: what is left are real errors: names said wrong by Kokoro's English voice and written as heard ("Çağrı" ->
  "Sagri", "SAGRI"; "Şule" -> "Shul"; "İrem" -> "I am", twice), one word moved across a pause ("Fine" joined to
  the speaker's line before), and one "And" dropped. "sign-up"/"signup", "e-mail"/"email", "3pm"/"3 pm",
  "prioritise"/"prioritize", "colour"/"color", "OK"/"Okay", "Alright"/"All right" are no longer errors.
- F1 (same runs, scored again): the agent and B2 called the task "E-mail templates" and the key says "Email
  templates"; the old title match saw 1 of 2 words and scored the create and the later reassignment as wrong.
- Effects on the system that the normalization does not remove (they are in the system's code, not the
  measurement): an owner name written as heard ("Sagri") is not a team member, so the agent's creates came
  without an owner (agent F1 from audio 0.333, B2 0.600, B1 0.400, one run each); and the shared date resolver
  (`datagen.common.find_dates`) does not read spelled ordinals ("by the eighteenth"), which whisper writes for
  some dates. Both are reported as audio effects, not changed before the freeze.

**The same meetings with easier names: `samples/audio_stress_easy`** (23 December 2026, for trying Live Mode; not used
in any reported result). The text and the answer key are those of `audio_stress` with the names replaced: Ayşe → Zeynep
(coordinator), Çağrı → Erdem, Şule → Selin, İrem → Deniz. Kokoro made new tracks, one per speaker. In a Live Mode trial
on a Mac, `small.en` still misheard three names in meeting 1 ("Erdom", "Selen", "Denny's") and none in meeting 2; they
can be corrected in the transcript before the run. There are no mixed `meeting_XX.wav` files for this copy.

## Install

The two models are not project dependencies; install them where the audio is made (a Colab T4 is enough):

```bash
uv pip install kokoro soundfile faster-whisper
```

Two install problems seen on macOS (12 December 2026):

- PyAV: `av` 16 and newer fails to build on some Macs, and `faster-whisper` 1.2.1 fails at run time with PyAV 19
  (`open() got an unexpected keyword argument 'metadata_errors'`). Pin the last good release first
  (`av==15.1.0`), then install the three packages. The same failure happens on Linux (Colab), so
  `requirements-audio.txt` pins `av==15.1.0` on every platform, together with the versions the audio condition was
  checked with (`faster-whisper==1.2.1`, `kokoro==0.9.4`, and Kokoro's spaCy model `en_core_web_sm` 3.8.0, which
  it would otherwise download at first use); `./init_env.sh --with-audio` installs it.
- Colab (checked 17 December 2026): Colab's own Python is 3.13, and Kokoro 0.9.4 needs Python 3.12, so install into
  the project's `.venv` (`uv sync`, then `uv pip install --python .venv/bin/python -r requirements-audio.txt`).
  A plain `uv pip install` on Colab goes to the system Python and `uv run` then cannot import the packages.
- torch (found on the held-out run, 18 December 2026): Kokoro does not pin torch, and torch 2.16.0 (released
  17 December) removes `torch.jit.script`, which Kokoro needs through spaCy (`curated_transformers`); text to speech
  fails at start. `requirements-audio.txt` now pins `torch==2.15.0`, the version of every earlier check.
- faster-whisper on a Colab GPU (same day): it needs `libcublas.so.12`, which the CUDA 13 build of torch does not
  ship, so speech to text fails with `--device cuda`. The held-out run used `--device cpu` (int8, about 1 minute per
  meeting on Colab); Kokoro still uses the GPU, since `--device` sets faster-whisper only.
- The same tracks can give a transcript that differs by a word between machines: on `samples/audio_demo`, a Mac
  (ARM CPU) wrote "settings screen" where Colab (x86 CPU) wrote "setting screen", with the same pinned versions
  (WER 0.010 against 0.020). The committed `*_from_audio` transcripts were made on a Mac. Run every step of the
  held-out audio condition on one machine, and keep its `environment.json`.
- espeak-ng (used by Kokoro) cuts long data paths, so a virtual environment in a deep folder fails with
  `Error processing file '.../site-packages//phontab'`. Copy `espeakng_loader/espeak-ng-data` to a short path
  (for example `~/.cache/espeak-ng-data`) and call
  `phonemizer.backend.espeak.wrapper.EspeakWrapper.set_data_path(...)` with it before the run. Colab paths are
  short enough.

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
- **Word error rate.** `audio_condition.json` also holds the WER of every meeting and of the whole project:
  substitutions, deletions and insertions of a minimum word-level edit, divided by the words of the written
  meeting. Before counting, both sides are put in one written form (`datagen/normalize.py`, tested in
  `tests/test_normalize.py`): case, punctuation and accents ("Gözde" = "Gozde"); contractions ("I'll" = "I will");
  hyphens and open compounds ("follow-up" = "follow up" = "followup", "log in" = "login"); dotted acronyms and
  times ("A.P.I." = "API", "3pm" = "3 p.m."); fillers dropped ("um", "uh"); British and American spelling
  ("colour" = "color", "prioritise" = "prioritize"); numbers ("eleventh" = "11th", "twenty twenty six" = "2026",
  "a hundred and twenty" = "120", "December eleventh" = "December 11"); symbols ("50%" = "fifty percent",
  "$500" = "five hundred dollars"). A word that was heard right and only written differently is then not an
  error, as in the usual normalized WER; a word heard wrong ("Fine" -> "Find") still is. Word order is not
  changed ("the 11th of December" against "December 11" stays different). The **raw WER**,
  without that step, is reported next to it (`wer_raw`). Each speaker's words are compared with that speaker's
  words (the tracks are per speaker), and the project's WER sums the errors over all meetings before dividing
  (not a mean of rates).
  For an audio project that already exists, no model is needed:
  `uv run python -m datagen.audio wer <audio_project> --project <project>`.
  On `samples/audio_demo`: WER 0.010 (1 substitution in 99 words: "Fine" heard as "Find"); raw WER 0.051
  (also "Okay"/"OK", "7th"/"seventh", "12th"/"twelfth", "11th"/"eleventh").

## All steps in one command

```bash
uv run python eval/audio_run.py datagen/out/test/test01 datagen/out/test/test02 --out runs/audio --device cuda
```

`eval/audio_run.py` runs, for every project: text to speech, speech to text (with WER), then carry-forward runs in
both conditions (the written transcripts and the transcripts from audio): agent and B2 `--repeats` times (3 by
default), B1 once. It writes `summary.md` and `summary.json` (change F1 per condition and system, mean and range
over the repeats; F1 per project; WER and events without evidence per project) and `environment.json` (code commit,
package and model versions). Run it again after a stop: finished steps are skipped and nothing is overwritten.
`--skip-written` runs the audio condition only. Tests without the models: `tests/test_audio_run.py`.
`--audio-from <dir>` uses tracks made earlier instead of making new ones (for the sample project:
`--audio-from samples/audio_demo/audio/tracks`); they are checked to be the audio of the same transcript.
The audio is made once per project and every repeat of every system uses the same transcripts from audio:
Kokoro's output is not bit-identical from one run to the next (seen on `samples/audio_demo`, 16 December 2026:
a second synthesis was heard as "setting screen" where the first was heard as "settings screen").

On Colab: `notebooks/colab_audio_condition.ipynb` (GPU runtime; `REF` is the freeze tag; the held-out synthetic set
is decrypted from the repo with the password typed into a hidden prompt and checked against `SHA256SUMS.txt` and the
manifest hash; Ollama 0.40.23 and torch 2.15.0, the model loaded once before the runs, faster-whisper on the CPU;
outputs kept on Google Drive so a disconnect loses nothing).

## Plan (design §6.6)

Full agent, carry-forward, three repeats, on the held-out synthetic projects; the word error rate and the number
of events whose evidence was lost are reported next to the change F1 of both conditions. B1 (one run) and B2
(three repeats) are run on the same audio projects as well (added 16 December 2026), so all three systems are
compared in both conditions, as on the sample project. If time runs short, the
cut rule of design §2.4 applies: the audio condition is reduced to the demonstration only (one meeting processed
from audio to approved changes).

## Limits

- Synthetic voices are cleaner than real recordings; the result does not show accuracy on real audio (design §7).
- Lines never overlap in time here, so crosstalk is not tested.
- Lines are placed back to back, so the meeting's audio is shorter than a real meeting of the same text.
