# VALORANT Shorts Studio

A local app that turns recorded VALORANT gameplay into edited, captioned, vertical (1080×1920) YouTube Shorts for a funny-moments channel.

Everything runs on your own machine. Nothing is uploaded, and nothing is published automatically.

> **Status:** M0 (foundation) is done. The M1 pipeline (clip → captions/narration → render) works end to end from the **CLI and the API**. The M1 editing screens in the web app (range picker, caption editor, style, live preview) are in progress. The web app currently covers adding clips, metadata, audio-track labels and proxy playback.

## What it does

- **Reads OBS recordings in place.** MKV/MP4 files with several audio tracks (game / your mic / voice chat) stay where they are, for example on a Windows partition. The studio keeps only a fingerprint and a small 540p preview.
- **Cuts a clip** and lays it out for 9:16, either as a crosshair-centred crop with zoom or as the full frame over a blurred background.
- **Captions the real comms audio** with faster-whisper word timestamps, split into short readable lines. Lines Whisper is unsure about are flagged for you to check.
- **Optional narration:** you type the exact script and TTS reads it (edge-tts en-IN/ta-IN voices, or espeak offline). Captions are built from your script.
- **Mixes the audio:** per-track gain and mute, music that ducks under comms and narration, fades, and loudness normalised to −14 LUFS / −1 dBTP.
- **Two caption presets:** `gold_omen_clean` and `purple_outline_bold`. Size, colours, outline, shadow, position and animation can be overridden. Captions stay inside the Shorts safe zones.
- **Renders and validates** the MP4 (size, fps, duration, audio, loudness, full decode) and writes a JSON report next to it.

Every AI output (transcript captions, TTS captions) is a **draft** that you review and edit before it goes into the project.

## How it works

One validated JSON document, `project.json`, describes the Short. The UI edits it, the renderer executes it.

```
project.json ──► FFmpeg: CFR extract ─► base video (layout, no text) ─┐
              └► FFmpeg: audio mix (gain, ducking, loudnorm) ─────────┤
                                                                       ▼
                 Remotion (React): captions, title, logo over base ─► FFmpeg mux ─► validate ─► MP4 + report.json
```

The same Remotion components drive the in-browser preview, so the preview matches the export.

| Part | Tech |
|---|---|
| Backend / API | Python 3.12, FastAPI, SQLModel on SQLite (WAL) |
| Jobs | DB-backed queue + one `studio worker` process (no Redis) |
| Media | FFmpeg (NVENC when available, libx264 otherwise) |
| Captions / overlays | Remotion 4 (React/TypeScript) |
| Speech | faster-whisper (CUDA → CPU fallback), edge-tts / espeak-ng |
| Web | React + Vite + TypeScript |

Repository layout: `backend/` (Python package `studio`), `packages/composition/` (Remotion), `web/` (Vite app), `scripts/`, `docs/`.

## Setup (native Linux)

Requirements: **ffmpeg**, **Node 20+**, **pnpm 10**, **uv**. Optional: an NVIDIA GPU (NVENC encoding; CUDA Whisper needs the CUDA 12 runtime libraries) and `espeak-ng` (offline TTS; the tests also use it).

```bash
sudo apt install ffmpeg espeak-ng   # Ubuntu
make setup                          # uv sync + pnpm install
make test                           # generates tiny test clips, runs the test suite
make dev                            # API :8000 + worker + web :5173
```

Then open http://127.0.0.1:5173.

Configuration comes from environment variables or a `.env` file in the repo root. The most useful ones:

| Variable | Default | Meaning |
|---|---|---|
| `STUDIO_STORAGE_DIR` | `./storage` | proxies, extracts, renders, DB, models |
| `STUDIO_SOURCE_ROOTS` | your home dir | folders the app may read clips from (`:`-separated; `;` on Windows) |
| `STUDIO_MIN_FREE_BYTES` | 2 GB | jobs refuse to start below this much free disk |
| `STUDIO_WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3` (or `*.en`) |
| `STUDIO_WHISPER_DEVICE` | `auto` | `auto` (CUDA, falling back to CPU), `cuda`, `cpu` |
| `STUDIO_TTS_PROVIDER` | `edge` | `edge` (online) or `espeak` (offline) |
| `STUDIO_FORCE_ENCODER` | – | `libx264` to skip NVENC |

A Docker Compose setup (CPU by default, optional NVIDIA GPU) and a full `.env.example` are coming with the M1 handoff.

## Make a Short from the command line

```bash
cd backend

# 1. inspect a recording (streams, fps / VFR, audio tracks)
uv run studio probe "/path/to/VALORANT 2026-12-07.mkv"

# 2. register it in a project and process it (reference mode: the file is not copied)
uv run studio add "/path/to/VALORANT 2026-12-07.mkv" --title "bro what"
uv run studio worker --until-idle

# 3. render a project.json headlessly (paths are relative to the JSON)
uv run studio render tests/fixtures/project_m1.json -o /tmp/short.mp4
```

`tests/fixtures/project_m1.json` is a complete example. It uses blurred fill, purple captions, comms + game audio, and a music loop that ducks under comms. Run `make fixtures` first to generate the media it uses.

## Recording tips (OBS)

- Record **MKV** with **3 named audio tracks**: `game`, `my_mic`, `voice_chat`. The studio pre-labels tracks from these names.
- Use a constant frame rate of 30 or 60 fps. Variable frame rate is detected and fixed when a clip is cut, but CFR is simpler.

## Development

| Command | What it does |
|---|---|
| `make test` | backend tests (unit, ffmpeg integration, golden-frame SSIM, Whisper tiny.en, Remotion renders) |
| `make lint` | ruff + TypeScript typecheck |
| `make gen-types` | regenerate TS types from the Pydantic schema (`make check-types` in CI) |
| `make fixtures` | regenerate the tiny synthetic test clips (never committed) |

- Architecture decisions: [docs/decisions.md](docs/decisions.md).
- Conventions and gotchas: [CLAUDE.md](CLAUDE.md).

## Licences

- Fonts: Montserrat and Anton (SIL Open Font License, via @fontsource).
- Remotion is free for individuals and companies of up to 3 people; larger teams need a [company licence](https://www.remotion.dev/license).
