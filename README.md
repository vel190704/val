# VALORANT Shorts Studio

A local app that turns recorded VALORANT gameplay into edited, captioned, vertical (1080×1920) YouTube Shorts for a funny-moments channel.

Everything runs on your own machine. Nothing is uploaded, and nothing is published automatically.

> **Status:** M1–M6 are done: add a clip → pick the moment → captions from the real comms / typed narration → hooks (cold open, freeze, replay, slow-mo, zoom punch, loop ending) → memes & SFX from your library → crop, HUD remix or two-POV layouts → match roster with agent portraits and per-speaker captions → chat cards (typed or read from the video) and hiding strangers' names → AI edit proposals you accept or reject → hook variants and batch renders → brand kit → render validated 1080×1920 MP4s with a ready-to-paste upload package (the app never uploads by itself). So far it has been tested on generated clips only; real OBS footage is the next test (see [docs/TESTING.md](docs/TESTING.md)).

## What it does

- **Reads OBS recordings in place.** MKV/MP4 files with several audio tracks (game / your mic / voice chat) stay where they are, for example on a Windows partition. The studio keeps only a fingerprint and a small 540p preview.
- **Cuts a clip** and lays it out for 9:16, either as a crosshair-centred crop with zoom or as the full frame over a blurred background.
- **Captions the real comms audio** with faster-whisper word timestamps, split into short readable lines. Lines Whisper is unsure about are flagged for you to check.
- **Optional narration:** you type the exact script and TTS reads it (edge-tts en-IN/ta-IN voices, or espeak offline). Captions are built from your script.
- **Mixes the audio:** per-track gain and mute, music that ducks under comms and narration, fades, and loudness normalised to −14 LUFS / −1 dBTP.
- **Two caption presets:** `gold_omen_clean` and `purple_outline_bold`. Size, colours, outline, shadow, position and animation can be overridden. Captions stay inside the Shorts safe zones.
- **Hook tools:** cold-open teaser with a flash, freeze frames ("wait for it…"), slowed instant replays, speed ramps, zoom punches, and a loop-friendly ending.
- **HUD remix:** float the killfeed, minimap, health bar or score from the recording on top of the gameplay.
- **Two POVs:** your recording and a teammate's, stacked or picture-in-picture, lined up with an offset you set (or let the app suggest from the audio).
- **Match roster and speakers:** who played which agent. Speaker tags and dialogue cards show the agent portrait + in-game name, never a photo. One voice file per friend (e.g. from a Discord recorder bot) gives captions with the right speaker on each line; otherwise you pick the speaker per line.
- **Chat cards:** in-game chat lines as cards with the sender's agent portrait. Type them, or let local OCR read the chat box and confirm the lines it found. The roster can be filled from a scoreboard screenshot the same way. (OCR is an optional install, see below.)
- **Hide non-friends:** anyone who isn't a friend on the roster shows as *Teammate* / *Enemy* / *Player* or with a blurred name. Blur boxes hide names inside the gameplay (killfeed, scoreboard).
- **Moment finder + AI edit:** scan a long recording for likely moments (no AI: loud comms, killfeed changes, laughter). Ask Claude for an edit in plain words and get a reviewable list of changes; nothing changes until you accept.
- **Hook variants + batch:** 2–3 alternative openings per Short (cold open / freeze + replay / straight), rendered side by side; batch-render several Shorts. Each render comes with a title, description (with credits) and tags to paste into YouTube Studio.
- **Asset library:** memes (images, videos, GIFs), sound effects, music and logos, each with its licence. Every render lists credits.
- **Brand kit:** logo, @handle, caption style, default music and ending applied to every new Short.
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

## Quick start (Docker: Linux, or Windows with Docker Desktop)

```bash
cp .env.example .env        # set CLIPS_DIR to the folder with your OBS recordings
docker compose up --build   # first build takes a while (Chrome, ffmpeg, Python deps)
```

Open http://localhost:5173. Your recordings appear under `/clips` in the file picker, and they're read in place (mounted read-only).
Everything the app writes (DB, proxies, extracts, renders, Whisper models) goes into `./storage/docker`.

With an **NVIDIA GPU** (NVIDIA Container Toolkit on Linux; Docker Desktop with the WSL2 backend on Windows):

```bash
docker compose -f compose.yaml -f compose.gpu.yaml up --build
```

This gives NVENC encoding and CUDA Whisper. Without a usable GPU, the same containers fall back to libx264 and CPU Whisper automatically.

## Setup (native Linux)

Requirements: **ffmpeg**, **Node 20+**, **pnpm 10**, **uv**. Optional: an NVIDIA GPU (NVENC encoding; CUDA Whisper needs the CUDA 12 runtime libraries) and `espeak-ng` (offline TTS; the tests also use it).

Optional AI edit: `uv --directory backend pip install anthropic`, then `ant auth login` (or set `ANTHROPIC_API_KEY`). It sends the project text, never the video, to the Claude API.

Optional OCR (reading chat and scoreboards from the video): `uv --directory backend pip install rapidocr-onnxruntime` (about 100 MB, runs locally), then restart the worker. Without it everything else works and chat cards can be typed by hand.

```bash
sudo apt install ffmpeg espeak-ng   # Ubuntu
make setup                          # uv sync + pnpm install
make test                           # generates tiny test clips, runs the test suite
make dev                            # API :8000 + worker + web :5173
```

Then open http://127.0.0.1:5173.

Configuration comes from environment variables or a `.env` file in the repo root ([.env.example](.env.example) documents every setting). The most useful ones:

| Variable | Default | Meaning |
|---|---|---|
| `STUDIO_STORAGE_DIR` | `./storage` | proxies, extracts, renders, DB, models |
| `STUDIO_SOURCE_ROOTS` | your home dir | folders the app may read clips from (`:`-separated; `;` on Windows) |
| `STUDIO_MIN_FREE_BYTES` | 2 GB | jobs refuse to start below this much free disk |
| `STUDIO_WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3` (or `*.en`) |
| `STUDIO_WHISPER_DEVICE` | `auto` | `auto` (CUDA, falling back to CPU), `cuda`, `cpu` |
| `STUDIO_TTS_PROVIDER` | `edge` | `edge` (online) or `espeak` (offline) |
| `STUDIO_FORCE_ENCODER` | – | `libx264` to skip NVENC |

## Make a Short in the web app

1. **New project** → **Add clip**: browse to a recording (or upload one). Ingest makes a 540p preview, a contact sheet and one preview track per audio stream. Check the audio labels under *Recording & audio tracks* (`game`, `my_mic`, `voice_chat`, `music`, `ignore`).
2. **Clip**: scrub the preview, then set in/out (buttons take the playhead) or type times. 10–40 s works best. **Scan recording** lists likely moments (loud comms, killfeed changes, laughter) with a one-click clip around each.
3. **Layout**: *center crop* (move the centre and zoom; the crosshair is in the middle), *blurred fill* (whole frame over a blurred copy), *HUD remix* (gameplay plus floating killfeed/minimap/health panels; adjust their rectangles to your HUD), or *Two POVs* (pick or add a teammate's recording, then set the offset: **Suggest from audio** proposes one, and the ±10/±100 ms buttons fine-tune it until the shots line up).
4. **Roster & voices**: add the players in this match (from the **Players** list, new, or read from a scoreboard frame/screenshot) and the agent each played. **+ voice file** attaches that player's own voice recording; sync it like a POV.
5. **Captions**: choose the tracks to transcribe (voice chat and voice files are preselected) and press **Transcribe**. Review the draft: fix words, delete lines, adjust times, click words to emphasise, set who said each line, or turn a line into a dialogue card (**→ card**). Lines marked ⚠ are ones Whisper was unsure about. Press **Use these captions**.
6. **Chat & privacy**: add chat cards at the playhead, or **Read chat** (OCR) and tick the lines to keep. Turn on *Hide players who aren't friends* and add blur boxes over names in the gameplay.
7. **Hooks**: scrub the preview and add a cold open (teaser of the payoff), freeze frames, replays, slow-mo, zoom punches, and the loop ending. The preview shows the edited Short.
8. **Memes & SFX**: pick from the library (or add a file with its licence) and place them at the playhead.
9. **Narration** (optional): type the exact script, pick a voice, **Generate**, listen, then **Use this narration**. The captions come from your text, not from speech recognition.
10. **Audio**: per-track volume and mute, add music, ducking under comms and narration.
11. **Style**: caption preset, size, colours and position, title bar, logo and @handle, or *Apply brand kit*. Keep *safe-zone guide* on to see what YouTube's UI covers.
12. **AI edit** (optional): describe the change you want; Claude proposes edits as a list you **accept or reject**. It never sees the video, and lists anything it guessed.
13. **Render**: produces the MP4 plus a checklist (size, fps, loudness, full decode), credits for library assets, and a download link. Nothing is uploaded anywhere. Hook variants (from *Hooks → Variants*) get their own render buttons and *Render all*; the **Batch** page renders several Shorts. Each finished render has an *Upload package* to copy into YouTube Studio.

Set up the **Library** (memes, SFX, music, logos, agent portraits), **Players** and the **Brand kit**; render many Shorts from **Batch** from the top bar once; every project can use them. Agent portraits are not included (they're Riot's artwork): add the ones you have the right to use, otherwise a coloured badge is shown.

Try it without any footage: `make e2e` generates a synthetic clip with spoken comms and runs the whole pipeline (ingest → extract → transcribe → captions → render → validate) into `storage/e2e/short.mp4`.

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
# a hook variant of a project:  uv run studio render project.json -o v.mp4 --variant v_cold_open
```

`tests/fixtures/project_m2.json` shows every M2 feature (HUD remix, cold open, freeze, replay, speed ramp, memes, SFX, loop ending). `tests/fixtures/project_m1.json` is the simpler M1 example. It uses blurred fill, purple captions, comms + game audio, and a music loop that ducks under comms. Run `make fixtures` first to generate the media it uses.

## Recording tips (OBS)

- Record **MKV** with **3 named audio tracks**: `game`, `my_mic`, `voice_chat`. The studio pre-labels tracks from these names.
- Use a constant frame rate of 30 or 60 fps. Variable frame rate is detected and fixed when a clip is cut, but CFR is simpler.

## Development

| Command | What it does |
|---|---|
| `make e2e` | whole pipeline on a generated speech clip → `storage/e2e/short.mp4` |
| `make test` | backend tests (unit, ffmpeg integration, golden-frame SSIM, Whisper tiny.en, Remotion renders) |
| `make lint` | ruff + TypeScript typecheck |
| `make gen-types` | regenerate TS types from the Pydantic schema (`make check-types` in CI) |
| `make fixtures` | regenerate the tiny synthetic test clips (never committed) |

- Testing with real footage / reporting bugs: [docs/TESTING.md](docs/TESTING.md).
- Architecture decisions: [docs/decisions.md](docs/decisions.md).
- Conventions and gotchas: [CLAUDE.md](CLAUDE.md).

## Licences

- Fonts: Montserrat and Anton (SIL Open Font License, via @fontsource).
- Remotion is free for individuals and companies of up to 3 people; larger teams need a [company licence](https://www.remotion.dev/license).
