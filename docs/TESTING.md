# Testing with real footage

Thanks for testing! This app has only seen synthetic clips so far. Your job is to feed it real VALORANT recordings and tell us what breaks or looks wrong.
Work through the checklist and report what you find as GitHub Issues (template: **Bug report**).

You don't need to read any code.

---

## 1. Record in OBS

The studio expects **three separate audio tracks**, so it can caption the voice comms and mix them independently of the game sound.

**Settings → Output** (set *Output Mode* to **Advanced**) → **Recording** tab:

| Setting | Value |
|---|---|
| Recording format | **Matroska Video (.mkv)**. If OBS crashes, the file survives (MP4 doesn't). |
| Audio track | tick **1, 2 and 3** |
| Video encoder | NVIDIA NVENC H.264 (or x264). H.264, not HEVC/AV1, for now. |
| Rate control | CQP / CRF around 18–20 (high quality; we re-encode later) |

**Settings → Output → Audio** tab: name the tracks exactly like this. The studio pre-labels tracks from these names.

| Track | Name |
|---|---|
| 1 | `game` |
| 2 | `my_mic` |
| 3 | `voice_chat` |

**Settings → Video:** 1920×1080 canvas and output, **constant 60 fps** (or 30).

**Route the audio** (gear icon in the Audio Mixer → **Advanced Audio Properties**):

- *Desktop Audio* (the game) → track **1** only.
- *Mic/Aux* → track **2** only.
- *Voice chat* → track **3** only. VALORANT plays voice chat through the same app as the game, so you have to split it on the VALORANT side:
  1. In VALORANT → Settings → Audio → Voice Chat, set **Output Device** to a different device from the game, e.g. a virtual cable ([VB-Audio Cable](https://vb-audio.com/Cable/)) or a second headset output.
  2. In OBS, add an **Audio Output Capture** for that device and route it to track 3 only.
  3. To still hear your team, enable *Listen to this device* on the cable in Windows sound settings, or set the OBS source's monitoring to *Monitor and Output*.

If you can't split voice chat, record anyway. Tracks can be relabelled in the app, and a clip with only one mixed track still works (captions will just pick up game sounds too).

**Quick check:** record 20 s while someone talks in voice. You're good if `studio probe` (below) shows 3 audio streams with titles `game`, `my_mic`, `voice_chat`.

Clips of 1–2 minutes around the funny moment are ideal (save the replay buffer, or trim in OBS).

---

## 2. Run the app

Follow **Quick start (Docker)** in the [README](../README.md):

```bash
cp .env.example .env     # set CLIPS_DIR=C:/Users/you/Videos/valorant (or a Linux path)
docker compose up --build
# with an NVIDIA GPU:
docker compose -f compose.yaml -f compose.gpu.yaml up --build
```

Open http://localhost:5173.

- [ ] The images built and all three containers stay up (`docker compose ps`). **If the build fails, that's the first issue to report**: paste the last ~50 lines of the build output. Docker hasn't been built on the dev machine yet.
- [ ] GPU users: after your first render, the Render tab shows `encoder h264_nvenc` under the checklist. If it says `libx264`, NVENC wasn't available in the container (report it, with your GPU and driver version).

---

## 3. Make a Short (the main test)

Follow **Make a Short in the web app** in the README. For each clip, tick what worked:

- [ ] **Add clip**: the recording is listed under `/clips`, ingest finishes, and the 3 tracks get the right labels.
- [ ] **Preview** plays smoothly and you can hear each track. Toggling a track mutes it.
- [ ] **Clip**: setting in/out at the playhead lands on the right moment.
- [ ] **Layout**: center crop keeps the crosshair centred; blurred fill looks right.
- [ ] **Captions**: transcription finishes. Note how long it took and roughly how many words were wrong.
  - Indian-English accent, Tamil/Hindi words, game callouts ("one shot", "Raze", "B main", agent names) are exactly what we want feedback on.
  - Are the ⚠ (uncertain) lines actually the wrong ones?
- [ ] **Narration** (try once): generate a line, use it, and the captions match the voice.
- [ ] **Audio**: comms are clearly audible over the game; music ducks when people talk.
- [ ] **Style**: both presets are readable on your phone; nothing important hides under YouTube's buttons (safe-zone guide on).
- [ ] **Hooks**: add a cold open, a freeze at the kill and a replay. The preview plays them in order and the captions still line up with the voices afterwards.
- [ ] **HUD remix**: the killfeed panel actually shows *your* killfeed (adjust the rectangle if your HUD scale differs, and tell us the numbers that worked).
- [ ] **Two POVs** (if a friend sends you their recording of the same round): add it under *Layout → Two POVs*, press **Suggest from audio**. Was the suggested offset right, close, or "unsure"? Note the final offset you used. Try both stacked and picture-in-picture.
- [ ] **Roster & voices**: add your squad with their agents. If you have per-person voice files (e.g. Craig / a Discord recorder bot), attach one, sync it, transcribe, and check every line got the right speaker. Without voice files, set speakers per line and make one dialogue card.
- [ ] **Agent portraits**: add one or two to the Library (kind *Agent portrait*); speaker tags should use them, others fall back to a coloured badge.
- [ ] **Chat cards**: type one, then (if OCR is installed) **Read chat** on a clip where people typed. How many lines did it find, how many were wrong, did the ⚠ marks point at the wrong ones? If it found nothing, adjust *Chat box position* and tell us the numbers that worked for your HUD.
- [ ] **Scoreboard → roster** (OCR): hold Tab in a recording, use *frame at playhead*. Did it list the right names?
- [ ] **Hide non-friends**: turn it on, check enemies/randoms show as *Enemy* / *Player* (or blurred) in the render; add a blur box over a killfeed name.
- [ ] **Find moments**: on a long recording, **Scan recording**. Were the top moments actually the good bits? Which were noise?
- [ ] **AI edit** (if set up): try each idea button once. Was the proposal sensible? Did it invent anything that didn't happen? Were the ⚠ notes useful?
- [ ] **Variants**: *Hooks → suggest 3 variants*, then *Render → Render all*. Which variant would you actually post? Is the payoff point right?
- [ ] **Upload package**: paste title/description/tags into YouTube Studio for one Short (upload it as private). Anything missing or wrong?
- [ ] **Library**: add a meme image, a GIF and a sound effect (with licences). Place them in a Short; the render lists them under Credits.
- [ ] **Brand kit**: set a logo + @handle, then create a new project. It should start branded.
- [ ] **Render** succeeds and every check is ✓. **Watch the MP4 on your phone**: audio in sync, captions in time, nothing cut off.

Try at least: one clip with lots of talking, one with almost none, one 60 fps and one 30 fps (if you can), and one with music added.

---

## 4. What to report

One issue per problem (template: **Bug report**). Please include:

1. **Probe output** of the recording (it's metadata only, no video):
   ```bash
   docker compose exec api studio probe "/clips/<your file>.mkv"
   # native: uv --directory backend run studio probe "/path/to/file.mkv"
   ```
2. **Render report**: the JSON next to the MP4, in `storage/docker/projects/<project id>/renders/<render id>.report.json`. Or a screenshot of the Render tab's checklist.
3. **Screenshots**: of the editor and of the problem frame in the MP4.
4. **Logs** for errors: `docker compose exec api studio jobs` (failed jobs with their first error line) and `docker compose logs --tail 50 worker`.
5. **Timings**: from the render report's `timings_s`, plus transcription time. Mention your CPU/GPU.

Also useful even when nothing breaks: a short issue titled **"Test run: <date>"** with the checklist above copy-pasted and ticked, and anything that felt slow, confusing or ugly.

**Please don't attach the recordings or rendered videos** to issues (the repo is public). If we need a clip to reproduce something, we'll arrange it privately.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `set CLIPS_DIR in .env` when starting | Create `.env` from `.env.example` and set `CLIPS_DIR`. |
| "Not enough free disk space" on a job | Free space, or lower `STUDIO_MIN_FREE_BYTES` in `.env` (default 2 GB). |
| Source shows **missing** / **changed** | The original was moved, renamed or re-saved after adding it. Put it back, or add it again. |
| Transcription is very slow | Use `STUDIO_WHISPER_MODEL=base` (or `small.en`) in `.env`, and the GPU compose file if you have an NVIDIA card. |
| Narration fails | `edge` voices need internet. Set `STUDIO_TTS_PROVIDER=espeak` for an offline (robotic) voice. |
| A render **failed** | The Render step says which stage it stopped in (extract, base, mix, overlay, mux, validate), the encoder, and, for a full disk / GPU encoder / memory problem, what to do. The full error is under it, and in the report JSON (`stage`, `hint`, `timings_s`). Fix it, then **Retry**. |
| The report shows `encoder_fallback` | NVENC refused to encode (another app held it, VRAM was full, the driver reset), so that step was encoded on the CPU (libx264) instead. The Short is fine, just slower. Close OBS / the game to keep NVENC. |
| A render stays "running" after the worker stopped | Start the worker again: a render interrupted by Ctrl-C goes back to the queue; one whose worker was killed shows **failed** (stage *interrupted*). **Retry** it. |
| Disk fills up during testing | Failed and cancelled renders no longer leave scratch files. Extracts are kept for the next render: System → cleanup → *work* removes them. |
| Windows: the clips folder is empty in the app | Check the path in `CLIPS_DIR` uses forward slashes, and that Docker Desktop is allowed to share that drive. |
