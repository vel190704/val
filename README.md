# VALORANT Shorts Studio

A local app that turns recorded VALORANT gameplay into edited, captioned, vertical (1080×1920) YouTube Shorts for a funny-moments channel.

Everything runs on your own machine. Nothing is uploaded, and nothing is published automatically.

> **Status:** M1–M6 are done: add a clip → pick the moment → captions from the real comms / typed narration → hooks (cold open, freeze, replay, slow-mo, zoom punch, loop ending) → memes & SFX from your library → crop, HUD remix or two-POV layouts → match roster with agent portraits and per-speaker captions → chat cards (typed or read from the video) and hiding strangers' names → AI edit proposals you accept or reject → hook variants and batch renders → brand kit → render validated 1080×1920 MP4s with a ready-to-paste upload package (the app never uploads by itself). So far it has been tested on generated clips only; real OBS footage is the next test (see [docs/TESTING.md](docs/TESTING.md)).

## What it does

- **Reads OBS recordings in place.** MKV/MP4 files with several audio tracks (game / your mic / voice chat) stay where they are, for example on a Windows partition. The studio keeps only a fingerprint and a small 540p preview.
- **Cleans up the recording:** removes VALORANT's replay control bar (found automatically) while keeping the HUD below it, and trims black borders. Before/after preview.
- **Cuts a clip** and lays it out for 9:16, either as a crosshair-centred crop with zoom or as the full frame over a blurred background.
- **Captions the real comms audio** with faster-whisper word timestamps, split into short readable lines. Lines Whisper is unsure about are flagged for you to check.
- **Optional narration:** you type the exact script and TTS reads it (edge-tts en-IN/ta-IN voices, or espeak offline). Captions are built from your script.
- **Mixes the audio:** per-track gain and mute, music that ducks under comms and narration, fades, and loudness normalised to −14 LUFS / −1 dBTP.
- **Two caption presets:** `gold_omen_clean` and `purple_outline_bold`. Size, colours, outline, shadow, position and animation can be overridden. Captions stay inside the Shorts safe zones.
- **Hook tools:** cold-open teaser with a flash, freeze frames ("wait for it…"), slowed instant replays, speed ramps, zoom punches, and a loop-friendly ending. Transitions (flash, dip, zoom, whip, optional whoosh) where the hooks switch.
- **Intro and outro:** player cards or a title slam over the first seconds, a follow card over the last, drawn on the gameplay so the action starts at once.
- **HUD remix:** float the killfeed, minimap, health bar or score from the recording on top of the gameplay.
- **Two POVs:** your recording and a teammate's, stacked or picture-in-picture, lined up with an offset you set, suggested from the audio, or, for VALORANT replay recordings, read from the replay clock (exact to one frame).
- **Match roster and speakers:** who played which agent. Speaker tags and dialogue cards show the agent portrait + in-game name, never a photo. One voice file per friend (e.g. from a Discord recorder bot) gives captions with the right speaker on each line; otherwise you pick the speaker per line.
- **Chat cards:** in-game chat lines as cards with the sender's agent portrait. Type them, or let local OCR read the chat box and confirm the lines it found. The roster can be filled from a scoreboard screenshot the same way. (OCR runs locally; installed by `make setup`.)
- **Hide non-friends:** anyone who isn't a friend on the roster shows as *Teammate* / *Enemy* / *Player* or with a blurred name. Blur boxes hide names inside the gameplay (killfeed, scoreboard).
- **Moment finder + AI edit:** scan a long recording for likely moments (no AI: loud comms, killfeed changes, laughter). Ask Claude for an edit in plain words and get a reviewable list of changes; nothing changes until you accept, and you can tick just the changes you want. Every edit can be undone (↶ / Ctrl+Z).
- **Hook variants + batch:** 2–3 alternative openings per Short (cold open / freeze + replay / straight), rendered side by side; batch-render several Shorts. Each render comes with a title, description (with credits) and tags to paste into YouTube Studio.
- **Asset library:** memes (images, videos, GIFs), sound effects, music and logos, each with its licence. Every render lists credits.
- **Brand kit and presets:** logo, @handle, caption style, default music and ending applied to every new Short. Presets save any parts of a Short's setup (layout, captions, memes, audio mix, transitions, intro/outro…) under a name and apply them, all or in part, to another.
- **Version history:** autosaves every few minutes, named versions, and a saved copy before every AI edit, preset or brand kit; restore any of them.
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

Open http://localhost:5173. For *AI edit*, also put `ANTHROPIC_API_KEY=...` in `.env` (the containers can't use an `ant auth login` sign-in). Your recordings appear under `/clips` in the file picker, and they're read in place (mounted read-only).
Everything the app writes (DB, proxies, extracts, renders, Whisper models) goes into `./storage/docker`.

With an **NVIDIA GPU** (NVIDIA Container Toolkit on Linux; Docker Desktop with the WSL2 backend on Windows):

```bash
docker compose -f compose.yaml -f compose.gpu.yaml up --build
```

This gives NVENC encoding and CUDA Whisper. Without a usable GPU, the same containers fall back to libx264 and CPU Whisper automatically.

## Setup, step by step (native Linux, e.g. Ubuntu 24.04)

This is the path to follow when you set the studio up on your own machine for the first time. Every step has a check, so you know it worked before going on. On **Windows**, use the Docker quick start above, or follow these steps inside WSL2 (Ubuntu).

**What you need:** about **6 GB free disk** (≈1.5 GB of dependencies, ≈0.5 GB for the Whisper model and Chrome downloaded on first use, plus the 2 GB every job keeps free), 8 GB+ RAM, and an internet connection for the install. An NVIDIA GPU is optional (faster encoding and transcription).

### 1. System tools

```bash
sudo apt update
sudo apt install -y git make curl ffmpeg espeak-ng
```

Check: `ffmpeg -version | head -1` prints a version.

### 2. uv (Python manager; it installs Python 3.12 for the project by itself)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
exec $SHELL -l        # reload PATH
```

Check: `uv --version`. Don't install Python yourself: the project pins 3.12 and uv downloads it on first `make setup`.

### 3. Node.js 22 LTS and pnpm 10

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
exec $SHELL -l
nvm install 22
npm install -g pnpm@10
```

Check: `node --version` (v20 or newer) and `pnpm --version` (10.x).

### 4. Get the code and install everything

```bash
git clone https://github.com/vel190704/val.git valorant-shorts-studio
cd valorant-shorts-studio
make check-tools      # prints "tools ok", or names what's missing
make setup            # Python deps (incl. OCR + AI extras) and JS deps; a few minutes
```

`make setup` installs everything, including the two optional features: **OCR** (RapidOCR, reads chat and scoreboards locally) and **AI edit** (the Anthropic SDK). Re-run `make setup` after every `git pull`.

### 5. Run the tests (recommended once)

```bash
make test
```

This takes a few minutes. It generates tiny test clips, downloads the small Whisper `tiny.en` model (~75 MB) and Remotion's headless Chrome once, then runs about 200 Python tests and the TypeScript tests. It should finish with `passed` and no failures. A test that needs a missing tool is skipped, not failed.

### 6. Configure

```bash
cp .env.example .env
```

Open `.env` and set at least:

- `STUDIO_SOURCE_ROOTS`: the folder(s) with your OBS recordings, e.g. `STUDIO_SOURCE_ROOTS=/home/you/Videos/valorant`. The file picker only shows these folders. Recordings are read in place and never modified.
- If your disk is tight, lower `STUDIO_MIN_FREE_BYTES` (e.g. `524288000` = 500 MB); jobs refuse to start below it.

Every other setting has a working default; `.env.example` explains each one.

### 7. Sign in to Claude (only for *AI edit*)

The AI edit step sends the project's text (captions, overlays, timings; never the video) to the Claude API. It needs a Claude Console account (platform.claude.com), which is separate from a claude.ai subscription and billed per use. Pick one:

- **Browser sign-in (recommended):** install Anthropic's `ant` CLI (macOS: `brew install anthropics/tap/ant`; Linux/WSL: the install command on the [CLI quickstart](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart); with Go: `go install github.com/anthropics/anthropic-cli/v2/cmd/ant@latest`), then run `ant auth login` and approve in the browser. Check with `ant auth status`. If `ant` prints `Buildfile: build.xml does not exist!`, that's Apache Ant: call Anthropic's by its full path.
- **API key:** create one at https://platform.claude.com/keys/api-keys and put `ANTHROPIC_API_KEY=...` in `.env`. Never commit `.env`; it's already in `.gitignore`.

Skip this step and everything else still works; the AI edit button then tells you to sign in.

### 8. Start the studio

```bash
make dev
```

This starts the API (:8000), the job worker and the web app together in one terminal. Open **http://127.0.0.1:5173**. Stop everything with **Ctrl-C**.

### 9. First run: check that it all works (≈10 minutes)

1. **Pipeline without footage:** in a second terminal, `make e2e`. It builds a test clip with spoken comms and renders it to `storage/e2e/short.mp4`. Play it: captions should match the speech.
2. **Your own clip:** *New project → Add clip*, pick a recording from your folder. Wait for the preview, set in/out (10–40 s) and press *Transcribe* in **Captions**. The first transcription downloads the `small` Whisper model (~460 MB) once.
3. **OCR:** in **Chat & privacy**, press *Read chat* on a clip where the chat box shows messages. You should get draft lines to tick.
4. **AI edit** (if you signed in): in **AI edit**, ask e.g. "add a zoom punch on the loudest moment". You get a list of proposed changes to accept or reject.
5. **Render:** in **Render**, press *Render*. The finished MP4 shows a green checklist and a download link.

Something failed? See *Troubleshooting* below, and report it as described in [docs/TESTING.md](docs/TESTING.md).

### Troubleshooting

| You see | Fix |
|---|---|
| `missing: ffmpeg` (or uv / pnpm) from `make check-tools` | redo step 1, 2 or 3; open a new terminal so PATH updates |
| "OCR isn't installed" / "needs the Anthropic SDK" | run `make setup` again (a plain `uv sync` removes the extras), then restart `make dev` |
| "Not signed in to the Claude API" | step 7, then restart `make dev` |
| "Your credit balance is too low" | the Console organization needs credits (Billing at platform.claude.com) |
| a job fails with "Not enough disk space" | free some space, or lower `STUDIO_MIN_FREE_BYTES` in `.env` |
| the file picker doesn't show your recordings | set `STUDIO_SOURCE_ROOTS` in `.env` (step 6) and restart |
| recording "missing" or "changed" | the original was moved or edited since it was added; put it back or add it again |
| `address already in use` on :8000 or :5173 | another `make dev` is still running; stop it (Ctrl-C in its terminal) |
| render is slow / no NVENC | normal without an NVIDIA GPU: libx264 and CPU Whisper are used automatically |
| a Windows partition is read-only | Windows Fast Startup/hibernation; the studio only reads it, so it still works |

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
3. **Layout**: first, under *Clean up the recordings*, press **Scan for a bar / borders**. If it finds the replay bar (from a VALORANT replay) or black borders, **Cut it out** / **Trim them**; the sliders adjust it by hand and *show without cleanup* compares before/after. Then pick *center crop* (move the centre and zoom; the crosshair is in the middle), *blurred fill* (whole frame over a blurred copy), *HUD remix* (gameplay plus floating killfeed/minimap/health panels; adjust their rectangles to your HUD), or *Two POVs* (pick or add a teammate's recording, then set the offset: for two replay recordings **Sync by replay clock** reads the match clock in both and is exact; otherwise **Suggest from audio** proposes one; the ±10/±100 ms buttons fine-tune it until the shots line up). Optional polish: a dividing line between stacked POVs, rounded corners on the picture-in-picture, and a name tag on each POV (a roster player with their agent portrait, or your own text).
4. **Roster & voices**: add the players in this match (from the **Players** list, new, or read from a scoreboard frame/screenshot) and the agent each played. **+ voice file** attaches that player's own voice recording; sync it like a POV.
5. **Captions**: choose the tracks to transcribe (voice chat and voice files are preselected) and press **Transcribe**. Review the draft: fix words, delete lines, adjust times, click words to emphasise, set who said each line, or turn a line into a dialogue card (**→ card**). Lines marked ⚠ are ones Whisper was unsure about. Press **Use these captions**. Under *Swear words*: mask them on screen (f***) and/or silence or bleep them in the voice tracks (uses the word times; extra words of your own can be added).
6. **Chat & privacy**: add chat cards at the playhead, or **Read chat** (OCR) and tick the lines to keep. Turn on *Hide players who aren't friends* and add blur boxes over names in the gameplay.
7. **Hooks**: scrub the preview and add a cold open (teaser of the payoff), freeze frames, replays, slow-mo, zoom punches, and the loop ending. The preview shows the edited Short. Under *Transitions*: a style for each switch between hook pieces and an optional whoosh; under *Intro & outro*: player cards or a title slam at the start, a follow card at the end.
8. **Memes & SFX**: pick from the library (or add a file with its licence) and place them at the playhead. A new meme starts where it covers none of the VALORANT HUD (minimap, killfeed, crosshair, health/ammo) or YouTube's buttons; **move to a free spot** finds one again after you resize it. *Entrance* (pop, bounce, fade, slide up) and *Motion* while shown (bob, shake for impacts, pulse on the music's beat). New memes use the meme style of the last applied preset.
9. **Narration** (optional): type the exact script, pick a voice, **Generate**, listen, then **Use this narration**. The captions come from your text, not from speech recognition.
10. **Audio**: per-track volume and mute, music (from the library, filtered by mood, or a file), ducking under comms and narration. Music gets its tempo found (*find the beat*); then **beat on the playhead** lines a beat up with the moment under the playhead (put it on the kill first), and **snap zoom punches to the beat** moves nearby zoom punches onto beats.
11. **Style**: caption preset, size, colours and position, title bar, logo and @handle, or *Apply brand kit*. *Presets* saves the parts you tick under a name, and applies a saved one (all or some parts) to this Short. Keep *safe-zone guide* on to see what YouTube's UI covers.
12. **AI edit** (optional): describe the change you want; Claude proposes edits as a list you **accept or reject**. It never sees the video, and lists anything it guessed.
13. **Render**: first check the *Before you render* list (overlays that overlap, text under YouTube's buttons/title area, captions too long, a teammate POV that doesn't cover the clip; click a time to see it). Rendering produces the MP4 plus a checklist (size, fps, loudness, full decode; ⚠ warnings for black frames, frozen gameplay and sound/picture alignment), credits for library assets, and a download link. Nothing is uploaded anywhere. Hook variants (from *Hooks → Variants*) get their own render buttons and *Render all*; the **Batch** page renders several Shorts. Each finished render has an *Upload package* to copy into YouTube Studio, and three *cover frame ideas* (pick one; YouTube chooses a Short's cover from its frames, so the package tells you the time). *Upload details* saves your own title, description and tags with the project; empty fields use the generated ones.

The **versions** button (top of the editor) lists autosaves and named versions: *save version* to keep the current state, *restore* to go back (the current state is saved first).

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
