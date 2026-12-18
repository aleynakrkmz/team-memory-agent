# Held-out results: audio condition (18 December 2026)

The secondary condition of contract field 1: the held-out synthetic projects turned into speech with Kokoro, transcribed back with faster-whisper, and run through the same systems as the written transcripts. The main held-out results (transcript condition) are in `docs/heldout_results.md`; the method is in `docs/audio_condition.md`.

## Setup

- **Code:** `41b3988` (tag `freeze-2026-12-17`), run with `eval/audio_run.py`. The tests at the tag passed on the run machine (414 passed, 1 skipped).
- **Data:** held-out synthetic v2 (`test01`, `test02`, 10 meetings, 36 expected changes), decrypted on the run machine. The archive hash (`6b55a90b…`), all 29 lines of `SHA256SUMS.txt` and the manifest hash (`c7166a2e…`) were checked before anything ran.
- **Model:** `qwen3:8b`, digest `500a1f067a9f`, temperature 0, thinking off, 32k context; Ollama 0.40.23 (the version of the main held-out run); Colab T4.
- **Speech:** Kokoro-82M (one track per speaker, made once and kept); faster-whisper `small.en` on CPU, int8.
- **Runs:** carry-forward only. Agent and B2 three times, B1 once, in both conditions, all in the same session: 28 runs, all finished, no failed meeting.
- **Packages:** kokoro 0.9.4, faster-whisper 1.2.1, ctranslate2 4.9.4, torch 2.15.0, av 15.1.0.

## Speech to text

The word error rate is computed after both sides are put in one written form (`datagen/normalize.py`). The raw rate is shown next to it.

| Project | WER | Raw WER | Reference words | Lines (written / from audio) | Events without evidence |
|---|---|---|---|---|---|
| test01 | 0.014 | 0.094 | 1,439 | 195 / 194 | 0 of 17 |
| test02 | 0.029 | 0.112 | 1,674 | 179 / 179 | 0 of 19 |

Per meeting, WER ranges from 0.008 to 0.021 in `test01` and from 0.021 to 0.039 in `test02`. Every expected change kept its evidence lines after the time-based remapping.

## Change F1

All projects pooled. Agent and B2: mean over three repeats (min-max); B1: one run.

| System | Written | Audio | Difference |
|---|---|---|---|
| Agent | 0.464 (0.429-0.481) | 0.584 (0.566-0.593) | +0.120 |
| B2 one prompt | 0.591 (0.566-0.604) | 0.599 (0.556-0.621) | +0.008 |
| B1 rules | 0.157 | 0.085 | -0.072 |

Precision and recall:

| System | Written precision | Written recall | Audio precision | Audio recall |
|---|---|---|---|---|
| Agent | 0.681 | 0.352 | 0.887 | 0.435 |
| B2 one prompt | 0.921 | 0.435 | 0.823 | 0.472 |
| B1 rules | 0.267 | 0.111 | 0.182 | 0.056 |

### Per project

| Project | System | Written | Audio |
|---|---|---|---|
| test01 | Agent | 0.481 (0.400-0.522) | 0.714 (0.714-0.714) |
| test01 | B2 | 0.435 (0.435-0.435) | 0.562 (0.455-0.615) |
| test01 | B1 | 0.231 | 0.091 |
| test02 | Agent | 0.452 (0.452-0.452) | 0.441 (0.400-0.462) |
| test02 | B2 | 0.711 (0.667-0.733) | 0.625 (0.625-0.625) |
| test02 | B1 | 0.080 | 0.080 |

### Every run

| Condition | Repeat | Project | System | TP / FP / FN | F1 | Fallback meetings |
|---|---|---|---|---|---|---|
| written | 1 | test01 | Agent | 5 / 3 / 12 | 0.400 | 1 |
| written | 2 | test01 | Agent | 6 / 0 / 11 | 0.522 | 0 |
| written | 3 | test01 | Agent | 6 / 0 / 11 | 0.522 | 0 |
| written | 1 | test01 | B1 | 3 / 6 / 14 | 0.231 | 0 |
| written | 1-3 | test01 | B2 | 5 / 1 / 12 | 0.435 | 0 |
| written | 1-3 | test02 | Agent | 7 / 5 / 12 | 0.452 | 2 |
| written | 1 | test02 | B1 | 1 / 5 / 18 | 0.080 | 0 |
| written | 1 | test02 | B2 | 10 / 1 / 9 | 0.667 | 0 |
| written | 2-3 | test02 | B2 | 11 / 0 / 8 | 0.733 | 0 |
| audio | 1-3 | test01 | Agent | 10 / 1 / 7 | 0.714 | 0 |
| audio | 1 | test01 | B1 | 1 / 4 / 16 | 0.091 | 0 |
| audio | 1 | test01 | B2 | 5 / 0 / 12 | 0.455 | 0 |
| audio | 2-3 | test01 | B2 | 8 / 1 / 9 | 0.615 | 0 |
| audio | 1 | test02 | Agent | 5 / 1 / 14 | 0.400 | 2 |
| audio | 2-3 | test02 | Agent | 6 / 1 / 13 | 0.462 | 2 |
| audio | 1 | test02 | B1 | 1 / 5 / 18 | 0.080 | 0 |
| audio | 1-3 | test02 | B2 | 10 / 3 / 9 | 0.625 | 0 |

## Task state, workload and time

Mean over all runs of a row, both projects.

| Condition | System | Task-state accuracy | Workload accuracy | Seconds / meeting | Fallback meetings |
|---|---|---|---|---|---|
| written | Agent | 0.408 (0.151-0.582) | 0.222 | 42.0 | 7 of 30 |
| audio | Agent | 0.644 (0.519-0.755) | 0.250 | 36.9 | 6 of 30 |
| written | B2 | 0.455 (0.345-0.548) | 0.355 | 14.0 | 0 of 30 |
| audio | B2 | 0.650 (0.548-0.697) | 0.439 | 12.6 | 0 of 30 |
| written | B1 | 0.155 (0.149-0.162) | 0.200 | 0.3 | 0 of 10 |
| audio | B1 | 0.103 (0.044-0.162) | 0.150 | 0.2 | 0 of 10 |

## Reading the results

- **Transcription is not the bottleneck.** With a normalized WER of 1-3% and no event losing its evidence, the transcripts from audio carry the same content as the written ones. The raw WER (9-11%) is mostly written form: numbers, contractions and spelling.
- **The model-based systems do not get worse with audio.** B2 is about the same (0.591 against 0.599). The agent is higher with audio (0.464 against 0.584), but the gain comes from one project. In `test01`, with the written transcript, the agent proposes nothing for the new task in meeting 2 ("App store screenshots"). In carry-forward that miss carries on, and the whole of meeting 3 is missed. With the transcript from audio, the same meeting 2 is handled, and the later meetings follow. In `test02` the agent is slightly lower with audio (0.452 against 0.441). With two projects, this reads as "audio did not hurt the agent", not as "audio helps".
- **B1 gets worse with audio** (0.157 against 0.085). Its rules match exact wording, and Whisper writes some words differently (numbers, dates, punctuation).

## Agreement with the main held-out run

The written condition repeats the transcript condition of `docs/heldout_results.md` with the same code, model, Ollama version and GPU type. It is used here as a check of the run machine.

| Project | System | Main held-out run | This run, written |
|---|---|---|---|
| test01 | B1 | 0.231 | 0.231 |
| test02 | B1 | 0.080 | 0.080 |
| test01 | B2 | 0.435 | 0.435 (all repeats) |
| test02 | B2 | 0.667 | 0.667 (repeat 1), 0.733 (repeats 2-3) |
| test01 | Agent | 0.522 | 0.522 (repeats 2-3), 0.400 (repeat 1) |
| test02 | Agent | 0.429 | 0.452 (all repeats) |

- **B1 is the same in both runs.** It is deterministic, so the data and the code are the same.
- **Agent repeat 1 on `test01` (0.400) is a cold start.** The model was loaded onto the GPU during the first meeting. That meeting's extraction call passed the 120-second limit per call (`config/agent.json`) and fell back to the B1 rules. The same happened with Ollama 0.40.24 before the switch, with the same 0.400. With the model loaded (repeats 2-3), the result equals the main run.
- **Repeats are not always identical in this session.** B2 `test02` (written), B2 `test01` (audio) and agent `test02` (audio) differ between repeat 1 and repeats 2-3. The main run reports identical repeats. The agent on `test02` is 0.452 here against 0.429 in the main run, the same in every repeat. The cause was not found. Both runs use temperature 0, so the remaining difference most likely comes from GPU arithmetic in Ollama, not from the code.

## Departures from the plan

1. **torch 2.15.0 instead of 2.16.0.** torch 2.16.0 was released on 17 December, 15:29 UTC, after the audio set-up was tested. It removes `torch.jit.script`, which Kokoro needs through spaCy (`curated_transformers`). The run machine was set back to 2.15.0, the version of every earlier test. `requirements-audio.txt` did not pin torch at the tag.
2. **Whisper on CPU instead of GPU.** On the Colab GPU, faster-whisper (ctranslate2) needs `libcublas.so.12`, which the CUDA 13 build of torch does not ship. Whisper ran on CPU (int8), the set-up tested on Mac and Colab on 17 December. Kokoro still ran on the GPU. About 1 minute per meeting.
3. **Ollama 0.40.23 instead of the newest.** The install script first gave 0.40.24 (released 17 December, 22:05 UTC, after the main run). The 2 runs finished with it are kept apart in `discarded_runs_ollama_0.40.24/` and not used. All 28 runs above use 0.40.23. The change made no difference to the runs that were repeated.
4. **The decryption cell replaced the upload cell of the notebook.** The archive in the repo was decrypted on the run machine, with the password typed into a hidden prompt. The notebook at the tag was not changed; the set-up of this run is recorded in the notebook on `main` separately.

## Time (contract field 6)

Wall clock from the first start to the end: about 1 hour 25 minutes (12:05-13:29 UTC). This includes the failed starts and the runs set aside. `environment.json` records 3,607 seconds for the last start only, because the earlier starts stopped before a project was finished. Added to the main held-out run, the whole test run stays far below 30 hours.

## Where the results are

- **Google Drive** (account of the WS1 lead): `MyDrive/team-memory-agent/audio_run_heldout_2026-12-18/`. Everything, including the speech tracks.
- **Download without the speech tracks:** `audio_run_heldout_2026-12-18_results.zip` (640 KB). It holds `summary.md`, `summary.json`, `environment.json`, the speech-to-text projects with `audio_condition.json`, every run folder and the run log.
