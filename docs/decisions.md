# Decisions log

ADR-style, newest last. Each entry: context → decision → consequence. Decisions in the master
prompt's Section 3 are taken as given and not repeated here unless amended.

## D-001 Repo root is `vals/` (2026-12-07)
The prompt's tree shows `valorant-shorts-studio/`; the workspace folder is `vals/`. We use it as the
repo root rather than nesting.

## D-002 No whole-file CFR normalization at ingest (2026-12-07) — amends Section 3 "Time"
**Context:** OBS output is normally CFR already; re-encoding a whole recording costs disk and time before the creator has even picked a range. Disk is tight.
**Decision (creator-approved):**
- Ingest = copy original into storage + probe + 540p H.264 faststart proxy + contact sheet.
- When clip in/out is set, extract `[in − 2 s, out + 2 s]` re-encoded to CFR with NVENC (libx264 fallback), keeping all audio streams. Rendering (and transcription) work from this extract.
- Project timeline ms stay relative to the original source; the extract records its own `start_ms` offset so mapping is a subtraction.
**Consequence:** changing in/out beyond the padded window triggers a new extract job.

## D-003 Free-space guard (2026-12-07)
Every job checks free space on the storage volume before starting and fails with a clear error below 2 GB (`STUDIO_MIN_FREE_BYTES`).

## D-004 Storage in repo (2026-12-07)
`storage/` lives in the repo (gitignored), overridable via `STUDIO_STORAGE_DIR`. Clips are expected to be 1–2 min, 200–800 MB.

## D-005 Python 3.12 pinned via uv (2026-12-07)
System Python is 3.14; the backend pins `>=3.12,<3.13` and `.python-version` so uv uses its managed 3.12.

## D-006 Typer for the CLI (2026-12-07)
Well-maintained, typed, small. Entry point `studio = studio.cli:app`.

## D-007 No Alembic in M0 (2026-12-07)
Tables via `SQLModel.metadata.create_all`. Add Alembic once there is data worth migrating.

## D-008 Reference ingest is the default (2026-12-07) — amends D-002/D-004
**Context:** Recording happens on Windows (VALORANT is Windows-only); clips live on the NTFS partition mounted under Linux. Copying would fill the tight Linux disk.
**Decision:** `ingest` references the original in place by default and stores absolute path + size + mtime_ns + partial hash (BLAKE2b of size + 3×1 MiB samples: head/middle/tail). `--copy` (`mode="copy"`) keeps the old behaviour. Proxy, contact sheet, extracts and renders always go to `storage/`. Nothing is ever written next to a referenced source, so read-only mounts work.
**Source status:** `ok | missing | changed`. Stat-only check for listings; stat + partial hash before any job reads the source (`require_source`).
**Consequence:** if the mount point changes (e.g. udisks `/media/<user>/<label>` vs `/mnt/win`), sources show `missing`. A "relink" action (new path, same fingerprint) is planned when needed.

## D-009 Free-space estimate counts only bytes the job writes (2026-12-07) — amends D-003
Reference ingest: proxy estimate (~4 Mb/s + 128 kb/s per audio track, ×1.5, + 2 MB). Copy ingest: that + source size. Extract: unchanged estimate (bitrate × window × 2 + PCM audio).

## D-010 Job queue semantics (2026-12-07)
- Claim = select oldest `queued` id, then `UPDATE … WHERE id=? AND status='queued'`, success iff rowcount==1. Portable to Postgres (could become `FOR UPDATE SKIP LOCKED` later).
- `max_attempts` defaults to 1: media jobs fail deterministically, so automatic retries mostly waste time. The creator re-queues from the UI.
- Single worker ⇒ at startup every `running` job is an orphan and is recovered (requeued if attempts remain, else failed with "worker died").
- Ctrl-C/SIGTERM requeues the current job without counting the attempt. ffmpeg runs in its own session so the signal reaches Python first; Python then terminates ffmpeg.
- Progress writes are throttled to 2/s and double as the heartbeat.
- Every job runs `ensure_free_space` before its handler.

## D-011 Job types in M0: ingest, extract (real), render (placeholder) (2026-12-07)
`extract` (clip window → CFR work file) is its own job type because M1's render, transcription and preview all need it. `render` exists with its Render-row lifecycle but fails with "arrives in M1" until the pipeline is built.

## D-012 Storage-relative paths in the DB (2026-12-07)
Files under `storage/` are stored relative to `STUDIO_STORAGE_DIR` so the folder can move. Referenced originals are stored absolute. `services.storage_abs/storage_rel/source_abs_path` are the only converters.

## D-013 API shape (2026-12-07)
- Primary way in: `POST /api/projects/{id}/media/local {path}` (reference mode). Browser upload (`POST …/media/upload?filename=`, raw octet-stream body streamed to disk, no multipart temp spooling) is the secondary path.
- Local paths and the `/api/fs` folder browser are restricted to `STUDIO_SOURCE_ROOTS` (os.pathsep-separated; default = home dir; `/clips` in Docker). Paths are resolved before the check, so `..` and symlinks can't escape.
- Proxy/contact sheet/render files are served with Starlette `FileResponse` (supports Range → 206 for scrubbing).
- Error mapping: NotFound→404, InsufficientDiskSpace→507, SourceUnavailable→409.
- Jobs: retry (failed/cancelled → queued with one more attempt), cancel (queued only).

## D-014 Composition schema conventions (2026-12-07)
- Timeline: integer ms, 0 == `clip.in_ms`. Captions, narration, overlays and asset audio tracks are positioned on it. Source-relative times only appear in `clip` and source audio stream refs.
- Every schema object is `extra="forbid"` so typos in project.json fail loudly.
- `sources[].path` / `audio.tracks[].path` / `music.path` exist for headless `studio render` (paths relative to project.json). The app uses `media_id` / `asset_id`.
- Audio: one `AudioTrack` model with `kind` (source | narration | sfx | speaker) rather than a union, which keeps the spec's example shape (source tracks omit `kind`).
- `narration` block stores the TTS text/provider/voice/rate (product rule: store voice, rate and text with every generated file).
- Overlays: discriminated union on `type` with all M2–M4 types stubbed; M1 renders none.

## D-015 TS types from Pydantic serialization schema (2026-12-07)
`scripts/gen_types.sh` exports `Composition.model_json_schema(mode="serialization")` with `json_schema_serialization_defaults_required`, so TS fields are required: the renderer and preview always receive a fully populated, backend-validated document. Field-level titles are stripped so json2ts doesn't emit alias types. Committed: `packages/composition/schema/project.schema.json` + `src/types.generated.ts`; `make check-types` (CI) fails if stale.

## D-016 JS toolchain pins (2026-12-07)
Remotion 4.0.549 (all `remotion`/`@remotion/*` pinned to the same exact version, as Remotion requires), React 19.3, Vite 8, TypeScript 5.9.3. TS 7 (native) exists but 5.9 is the safe choice for Remotion's bundler and json2ts. CI uses `--frozen-lockfile`.

## D-017 Speech stack (2026-12-07)
- **Transcription:** faster-whisper with word timestamps, VAD filter (300 ms silences), `condition_on_previous_text=False` (comms are short, unrelated lines). We feed it a numpy array decoded by ffmpeg (16 kHz mono) instead of a path: its PyAV decoder breaks on PyAV ≥ 15 (`metadata_errors`), and ffmpeg is already our decoder.
- **Device:** `STUDIO_WHISPER_DEVICE=auto` tries CUDA float16 and falls back to CPU int8 on any CUDA/cuBLAS/cuDNN error (remembered per process). Native Linux without the CUDA 12 runtime libs therefore runs on CPU; the Docker GPU image ships them.
- **Models** download to `<storage>/models/whisper` (Docker volume). Default `small`; tests use `tiny.en`.
- **Uncertainty:** a caption line is `uncertain` if mean word confidence < 0.55 or any word < 0.25, and the UI highlights it (rule 6: flag uncertainty).
- **TTS:** `TTSProvider` interface; `edge` (online, en-IN/ta-IN, returns word boundaries → caption timings) and `espeak` (offline; `espeak-ng` CLI or libespeak-ng via ctypes). Every output WAV gets a sidecar JSON with text/provider/voice/rate. Scripts without word boundaries get proportional word timings (`script_words`).
- **Speech fixture:** `speech_720p30_3a.mkv` = synthetic video + `game` (brown noise) / `my_mic` (silence) / `voice_chat` (espeak lines at 0.8 s, 4.2 s, 8.2 s), plus a JSON sidecar with the ground truth. Generated by `make fixtures`, never committed.

## D-018 FFmpeg base layer + audio mix (2026-12-07)
- Layout geometry (crop rect, blur-fill panel) is computed in Python from probed dimensions → explicit `crop=`/`scale=`/`overlay=` values. The web preview mirrors the same math (`packages/composition/src/layout.ts`).
- `blurred_fill` blurs at quarter resolution (270×480) then upscales: visually identical for a heavy blur, ~16× cheaper. Background dim = `lutyuv=y=val*(1-dim)`.
- The base video is encoded at high quality (CQ/CRF 16) because Remotion re-encodes it once more with captions. Generational loss at CRF 16→18 is invisible.
- Audio: every track → 48 kHz stereo float, `adelay` for timeline position, `apad`+`atrim` to the exact clip length, gain, fades. Source streams share one seeked input. Music loops with `-stream_loop -1`.
- Ducking: `sidechaincompress` keyed by the tracks whose kind or label is in `duck_under`. A compressor's reduction depends on the sidechain's level, so `music_gain_ducked` is approximate: the ratio is derived assuming comms around −20 dBFS. Tested: a band-isolated music tone drops > 4 dB under comms.
- Loudness: two-pass `loudnorm` (measure → linear normalise) to −14 LUFS / −1 dBTP. Silent mixes skip normalisation. Validation tolerates ±1.5 LU and +0.8 dB true-peak overshoot after AAC encoding (amended by D-043: the encoded Short is measured and fixed, +0.1 dB tolerance).
- Golden frames: 270×480 PNGs in `backend/tests/golden/`, compared with ffmpeg's SSIM (≥ 0.95, so NVENC vs libx264 in CI still passes). Regenerate with `STUDIO_UPDATE_GOLDENS=1`.

## D-019 Render pipeline + Remotion bridge (2026-12-07)
- `scripts/render.mjs` (Node) uses `@remotion/bundler` + `@remotion/renderer` directly rather than the CLI: the bundle is cached by a hash of `src/` + package.json (`storage/cache/remotion/`), and the render's work dir is served by a tiny local HTTP server with Range support. Props reference files as `asset:<name>`, rewritten to that server's URLs, so one cached bundle serves every render. Progress arrives as JSON lines on stdout.
- Remotion renders **muted** (`x264 medium`, CRF = min(output.crf_or_cq, 23), bt709, yuv420p). FFmpeg then muxes the loudness-normalised `mix.wav` as AAC (`-c:v copy`), so Remotion never touches the audio.
- Extracts are reused when an existing `<asset>.<start>-<end>.mkv` window covers the clip.
- `<output>.report.json` is written next to every render: stage timings, encoder, extract window, loudness measurement, every validation check.
- Captions are centred in the caption-safe box (x 60…900), which is ~60 px left of the canvas centre. That's deliberate, to clear the Shorts button column.
- Fonts: Montserrat 800/900 and Anton via @fontsource (OFL), bundled, and awaited with `delayRender` before any frame is captured.
- Measured on the dev laptop (RTX 4060, 22 threads): 10.2 s 1080×1920@30 Short in ~27 s, of which Remotion is ~20 s.

## D-020 M1 app wiring (2026-12-07)
- Drafts, not edits: the `transcribe` and `tts` jobs return proposed caption segments in their job result. They never write project.json. The editor applies them when the creator chooses (product rule 4).
- `POST /projects/{id}/composition/init {media_id, in_ms?, out_ms?}` builds a default project.json from an ingested clip: tracks from the audio labels (game −6 dB, unlabelled tracks muted), output fps = source fps, the comms tracks (`voice_chat`, `player:*`) preselected for transcription, and a default clip of the first 20 s.
- `PUT /projects/{id}/composition` validates with the Pydantic schema *and* checks that referenced media belongs to the project and the clip lies within the source (422 with a list of errors).
- Preview audio: ingest writes one small AAC file per audio stream (`proxy/<asset>.a<idx>.m4a`) in the same pass as the video proxy, so the browser can mix tracks with their gain and mute. The preview doesn't simulate ducking or loudness normalisation; the export does both.
- Music is an audio asset (`kind=music`, reference or copy). TTS narration is an asset (`kind=narration`) stored under `assets/`, with its text, voice and rate in `MediaAsset.meta` and a sidecar JSON.
- New nullable columns are added to existing SQLite databases automatically at startup (`_add_missing_columns`), so testers don't lose their DB across updates. Non-additive changes still need Alembic.

## D-021 Web editor (2026-12-10)
- One page per project: Remotion `<Player>` preview (same `ShortComposition` as the renderer, fed the 540p proxy + per-track preview audio) on the left, step tabs on the right: Clip → Layout → Captions → Narration → Audio → Style → Render.
- Edits mutate a local copy of project.json and are saved with a debounced (600 ms) `PUT`; 422 errors from the backend are shown inline. The backend stays the single validator.
- Transcription and TTS results appear as drafts with an explicit "Use these captions" step; uncertain lines are outlined and marked ⚠. Clicking a word toggles emphasis.
- Verified headlessly: every tab renders with no console errors, and a render started from the UI finishes with all validation checks green.

## D-022 `make e2e` (2026-12-10)
`python -m studio.devtools.e2e` drives the real FastAPI app in-process (TestClient) and runs jobs inline, so it needs no server or worker. It uses its own `storage/e2e/` (wiped each run) and leaves `storage/e2e/short.mp4` + `short.report.json`. Defaults to whisper `tiny.en` and a 500 MB free-space floor so it runs on small disks. The source filename contains a space on purpose.

## D-023 Docker Compose (2026-12-10)
- `compose.yaml`: `api` (uvicorn), `worker` (`studio worker`), `web` (built app served by `vite preview`, which proxies `/api` to `api:8000`, the same single path as native dev, so still no CORS). Only the web port is published.
- One backend image for api + worker: `node:22-bookworm-slim` + uv-managed Python 3.12 + Debian ffmpeg + espeak-ng + Remotion's pinned headless Chrome (`remotion browser ensure` at build time).
- GPU: `compose.gpu.yaml` builds with `WITH_CUDA=1` (pip `nvidia-cublas-cu12` + `nvidia-cudnn-cu12`, on `LD_LIBRARY_PATH`, the approach faster-whisper documents) and reserves the NVIDIA GPU for the worker with the `video` capability for NVENC. CPU fallback is the code's own: the NVENC test encode fails → libx264; CUDA whisper fails → CPU int8.
- `CLIPS_DIR` (required, from `.env`) is mounted **read-only** at `/clips` and is the only source root; storage is a bind mount (`STORAGE_DIR`, default `./storage/docker`, separate from native storage because the DB holds container paths).
- `STUDIO_FORCE_ENCODER` and `STUDIO_NODE_BIN` now go through Settings, so `.env` works for them too.
- **Not built locally** (the dev laptop has ~2 GB free). Validated with `docker compose config` only. Debian's ffmpeg is 5.1 vs 8.0 natively; all filters used exist in 5.1. The first real build is part of the tester checklist.
- **Built 2026-12-14 (D-043, E7):** both CPU images build (backend 4.0 GB, web 0.8 GB). Inside the backend image, `studio render` of a generated dual-POV Short with captions came out VALID on Debian's ffmpeg 5.1 (loudness −14.0 LUFS, true peak −12.9 dBTP, A/V +0/−1 ms). The GPU variant (`compose.gpu.yaml`, CUDA libraries) and the full `docker compose up` stack are still unbuilt.

## D-024 Hooks = an edit list, authored on the clip timeline (2026-12-10)
- Cold open, freeze frames, instant replays and speed ramps change *time*, so they live in `hooks` (not `overlays`). FreezeFrame/Replay were moved out of the overlay union: no saved project used them (M1 rendered none).
- Everything (captions, overlays, asset audio, hooks) stays on the **clip timeline**. `build_edit_list` turns hooks into ordered pieces (`teaser | main | freeze | replay`, each a clip range at a speed; 0 = held frame). Rules: teaser first, then the main pass front to back; at one cut point freezes come before replays; replays are inserted right after their `to_ms`.
- Clip → output mapping goes through the main pass only (`map(t, side)`: starts land after an insert, ends before it). So captions/memes appear once, and a caption spanning a freeze stretches over it. Teasers and replays re-show picture + source audio, not captions/memes.
- Implemented twice (Python for audio/durations/validation, TS for Remotion/preview) and pinned by `packages/composition/src/timeline.cases.json`, which pytest regenerates/compares and `node --test` checks. TS mirrors Python's banker's rounding.
- Video edits run in Remotion over the clip-timeline FFmpeg base (`<Sequence>` per piece, `<OffthreadVideo playbackRate>`, `<Freeze>`), so preview and export share one implementation. Audio edits run in FFmpeg: each source track is split per piece (`atrim` + chained `atempo`, `aevalsrc` silence for freezes) and concatenated, *before* gain/ducking/loudnorm, so comms still duck music.
- Loop ending: the first output frame cross-fades in over the last `crossfade_ms` (video only; the master audio fade-out already ends the loop softly).
- Known limits: a zoom punch on `hud_remix` also scales the HUD panels (they're baked into the base layer); speed ramps change pitch-preserved audio tempo only between 0.25× and 4×.

## D-025 HUD remix layout (2026-12-10)
`layout.type = "hud_remix"`: a center-crop or blurred-fill background plus HUD panels, each a source rectangle (fractions of the frame) scaled onto the canvas with an optional solid border (FFmpeg `crop,scale,pad` + `overlay`; CSS mirror in `layout.ts::hudPanelGeom`). Presets assume VALORANT's default 16:9 HUD (killfeed, minimap, health/abilities, score/timer); the creator adjusts the rectangles because HUD scale/minimap size are user settings. Rounded corners were skipped (no cheap FFmpeg equivalent; preview must match export). Golden frame `layout_hud_remix.png`.

## D-026 Asset library + brand kit (2026-12-10)
- `library_items` table, shared by all projects; files are **always copied** into `storage/library/` (small, must not vanish), max 200 MB each. Kinds: `meme_image`, `meme_video`, `sfx`, `music`, `logo`. A licence string is **required**; source URL, credit line, notes and tags are optional. Every render's report carries `credits` for the library items it used, and the Render tab shows them as paste-ready lines.
- GIFs are converted to H.264 MP4 on import: Remotion can't render GIFs frame-accurately through `<Img>`.
- Overlays and music reference library items by id, just like project media. Validation accepts either, the resolver and preview URLs dispatch by table.
- Brand kit = one JSON row in `app_settings` (branding, caption preset + overrides, title-bar style, default music, loop ending). New projects start from it; *Apply brand kit* restyles an existing project without touching its content.

## D-027 Dual POV + sync offsets (2026-12-10)
- `layout.type = "dual_pov"` puts a teammate's recording next to yours: **stacked** (top/bottom, `split` = top's height share, 25–75 %) or **picture-in-picture** (inset centre + width + border). `swap` puts the teammate on top / full screen. Each POV has its own crop. The teammate is another `Source` (`role: teammate_pov`, any ingested video in the project); `layout.dual.second_source_id` names it.
- **Sync semantics:** `sync_offset_ms` = that recording's time − the main clip's time at the same moment (positive = the same moment happens later in its file). One number for the whole clip; no drift correction (not measured yet: worth checking on long real recordings).
- FFmpeg base takes two inputs. The second is seeked to `in + offset`; if that is before its start, it gets a black `tpad` lead-in, and a cloned last frame if it ends early, so the base always covers the clip. Preview uses the second proxy with the same offset (`PreviewMedia.second`). Golden frames `layout_dual_top_bottom.png`, `layout_dual_pip.png`.
- **Suggest from audio** (`POST /projects/{id}/sync-suggest {source_id | track_id}` → `sync` job): onset-envelope cross-correlation (mono 8 kHz, 10 ms log-energy frames, positive first difference = onsets, z-normalised; up to 60 s of the clip, lags up to the longer recording's length). A teammate POV is matched game track ↔ game track (gunfire and abilities are what both POVs hear); a voice file is matched against the main recording's `voice_chat` track (the same voice is in both). The first track is used when no track has that label. Returns `offset_ms` + `confidence` = best peak / next-best peak outside ±100 ms. At ≥ 1.5 the UI applies it and says so; below that it only shows the guess, flagged "unsure", with a "use it anyway" button. Either way the number stays editable with ±10/±100 ms nudges. Onsets rather than raw waveforms, because the two recordings have different volumes and mixes.
- The editor resolves "the clip" from the composition's `my_pov` source, not "the latest video", so adding a teammate recording doesn't swap the editor to it.

## D-028 Players, roster and identity (2026-12-10)
- Three separate identities, never merged: **player** (a person, by in-game name: `players` table, shared across projects), **agent** (what they played in *this* match: `roster.players[].agent_id`, per Short), **POV** (a recording: a `Source`). A player can play a different agent every Short.
- Overlays show the agent portrait + username, never a photo of the person. **Portraits are not bundled** (Riot artwork); the creator adds one per agent to the library (`agent_portrait` kind, `agent_id` column, licence required like everything else). Without one, a badge in the agent's colour with the first two letters of the agent's name is drawn.
- Dialogue cards (`player_dialogue` overlay) quote a roster player: portrait + name + text, clip-timeline times like every other overlay.

## D-029 Speakers instead of diarization (2026-12-10)
- Automatic speaker diarization was **not** added: comms audio is short, overlapping and noisy, and a wrong label puts words in a friend's mouth, which the spec forbids. Two explicit mechanisms instead:
  1. **Per-speaker voice files** (e.g. a Discord recorder bot's one-file-per-user output): `audio.tracks[]` with `kind: "speaker"`, `label: "player:<id>"` and its own `sync_offset_ms` (same semantics and "suggest" job as D-027). Transcribing it attributes every line to that player. Speaker tracks follow the edit list like source audio.
  2. **Manual per-line speaker** in the Captions tab for mixed comms tracks; any line can become a dialogue card ("→ card").
- `captions.speaker_labels` (on by default) shows the speaker's agent portrait + username above their lines; lines without a speaker look as before.
- Transcription runs one Whisper pass per group: each speaker file (attributed to its player) and each `player:<id>`-labelled source track, then the remaining comms tracks unattributed. Segments are merged in time order.

## D-030 Chat cards + OCR drafts (2026-12-13)
- `chat_card` overlay: sender name + optional `sender_player_id` (roster link), message, channel (`team` / `all` / `party`, each with its own colour), highlight, position. Cards visible at the same time at one position stack like a chat log, oldest on top. Rule 3: a roster sender shows agent portrait + username; an unknown sender shows the name with a neutral "?" badge.
- **OCR is local and optional.** RapidOCR (PP-OCR models on onnxruntime, which faster-whisper already pulls in) is not a declared dependency yet: it adds ~100 MB and the install needs the owner's OK. Without it the jobs fail with an install hint; everything else works, and chat cards can always be typed by hand. The engine sits behind a small `OcrEngine` protocol, so tests use a fake one and another engine can be swapped in.
- **Chat from video** (`POST /projects/{id}/ocr/chat` → `chat_ocr` job): samples the chat box of the source at 2 fps (cropped, 2× upscaled), OCRs each frame, joins boxes on one text line, parses `(Team) Name: msg` / `Name (Team): msg` (tolerating OCR-mangled tags like "Tearn"), merges repeated readings (≥ 0.85 similar) keeping the most confident one, and matches senders to the roster (fuzzy, #TAG ignored). Returns **drafts only**. Lines without a channel tag (kill notices, system text) are dropped on purpose: missing a line is better than inventing one (rule 6). Drafts seen in a single frame or under 85 % confidence are marked ⚠ and start unticked.
- The default chat region (`x 0.01, y 0.55, w 0.36, h 0.30` of the frame) is a guess for VALORANT's default HUD; the editor exposes it because chat position/size are user settings.
- **Real footage (E7, 2026-12-14):** the only real recordings so far are VALORANT *replays*, which don't show the chat. On both (29 frames each, ~31 s of OCR for 14.5 s) the region caught the replay clock and a nameplate; every row was rejected (no channel tag), so 0 drafts and nothing invented. Reading real chat is still unverified: it needs a live (non-replay) recording with chat. In replay recordings the default region also overlaps the replay bar.
- **Roster from scoreboard** (`POST /projects/{id}/ocr/scoreboard {at_ms | path}`): a frame of the recording or a screenshot under a source root. Each OCR box is one candidate (joining boxes into rows glued header words onto names); headers and numbers are dropped; names are matched against the Players list, one candidate per player. Agents aren't read: that would mean matching Riot's icon art. The creator picks agents.

## D-031 Hide non-friends + blur boxes (2026-12-13)
- `privacy.hide_non_friends` with `mode: rename | blur`. "Friend" = on the roster with `is_friend`. Everyone else (roster enemies, non-friend teammates, unknown chat senders) is shown as **Enemy** / **Teammate** / **Player** (from roster team, else chat channel) or with a blurred name, in chat cards, dialogue cards and speaker tags. One resolver (`identity.ts::resolveSpeaker`) applies it everywhere.
- Names *inside the gameplay picture* (killfeed, scoreboard, nameplates) can't be found reliably without per-frame OCR + tracking, so they get a manual `blur_box` overlay: a canvas rectangle + time range + strength. It's a CSS `backdrop-filter` in Remotion, the same in preview and render, and it zooms with the gameplay. A render test checks the blur survives headless capture, with a negative control.

## D-032 Highlight signals (2026-12-13)
- `POST /media/{id}/highlights` → `highlights` job over the **whole recording**, streamed through ffmpeg pipes (`stream_ffmpeg`), so memory stays flat for hour-long files. Three cheap signals, each kept with its evidence text:
  - `comms_spike`: comms tracks (`voice_chat`, `my_mic`, `player:*`) mixed to 8 kHz mono, RMS per 100 ms; ≥ 300 ms at ≥ 12 dB above the rolling 20 s median (floored at −60 dBFS) and above −40 dBFS.
  - `killfeed`: the killfeed region (HUD preset rectangle) at 4 fps, 96×64 gray; frame-to-frame change above median + 6 × MAD. It says "the killfeed changed", never "a kill happened" (rule 6): reading who killed whom means matching Riot's icons.
  - `laughter`: transcript lines matching laugh patterns, only where captions already exist. Audio laughter detection needs a trained model; not added.
- Signals within 4 s merge into a moment; score = Σ weight × score, × 1.5 per extra kind that agrees. Each moment suggests `[first − 10 s, last + 5 s]` as a clip. The Clip step shows them with "use" buttons. Changing the clip now trims overlays and hooks as well as captions, so a shorter clip still validates.

## D-033 Edit-by-chat (2026-12-13)
- `POST /projects/{id}/assist {brief}` → `assist` job: Claude proposes an **RFC 6902 JSON Patch** to project.json; the editor shows the summary, a line per operation and the model's "uncertain" list; **Accept all** posts it to `POST /projects/{id}/composition/patch {patch, base_hash}`, which re-applies it with the same validation as a manual edit (409 if the project changed since the proposal). Originally accept-all-or-nothing, because patch operations on arrays shift indexes; *superseded by D-040*: individual changes can be accepted (`select_ops` re-addresses them by item id).
- **Model:** `claude-opus-5-5` at effort `high` (`STUDIO_LLM_MODEL`, `STUDIO_LLM_EFFORT`), through the official `anthropic` SDK, with server-side refusal fallbacks on (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`). The system prompt (rules + the Composition JSON Schema) never changes, so it is prompt-cached. Credentials: `ant auth login` or `ANTHROPIC_API_KEY`.
- The SDK is an **optional install** (like OCR, D-030): not added as a dependency without the owner's OK. Without it the job fails with the install hint; the rest of the app is unaffected.
- **What the model sees:** the brief, project.json (word timings dropped), the latest highlight moments inside the clip, and the meme/SFX library list. Never the video or audio. The panel says so.
- **Guard rails, checked on the patched result** (so replacing a parent object can't sneak changes through): identity, sources, output, roster, privacy, narration, music, audio-track identity fields, transcript track ids, the swear filter and upload details (D-041), and the clip's source and start (`clip.source_id`, `clip.in_ms`, E2: moving the start would have to move every timed item; `clip.out_ms` may change) must be unchanged; new asset ids must exist in the library; the result must pass the schema + project validation. A rejected patch is sent back to the model once with the error; then the job fails.
- Not built: multi-turn chat (each brief is one proposal), and vision input (the spec puts vision LLM "only on top of" the cheap signals).

## D-034 Hook variants (2026-12-13)
- `composition.variants`: up to 6 `{id, name, hooks, title_text}`; rendering a variant = the same Short with those hooks (and title text) swapped in (`Composition.with_variant`). They live in project.json, so `studio render --variant <id>` works headlessly and the assistant/validation see them like any other field. Each variant's hooks are validated against the clip.
- **Suggest 3 variants** (`POST /projects/{id}/variants/suggest`, not saved until the creator keeps them): *Cold open* (teaser −1.5 s/+1 s around the payoff), *Freeze + replay* (1 s freeze on the payoff, the 2.5 s lead-up replayed at 0.5×), *Straight* (no tricks), all with the loop ending. The payoff = strongest highlight moment inside the clip, else the last emphasised caption word, else 70 % in; the UI says which. Deterministic presets, not AI: cheap, predictable, editable.
- Editing a variant reuses the normal hook tools: **edit** loads its hooks into the main hooks, **save from above** stores them back.

## D-035 Batch renders + upload package; YouTube upload not built (2026-12-13)
- Renders record `variant_id`/`variant_name` and an optional `batch_id`. `POST /renders/batch {items | all_variants_of}` validates everything first, then queues up to 100 renders; the single worker still renders one at a time (16 GB RAM / 8 GB VRAM). `GET /batches/{id}` gives counts + rows. The Render step has a button per variant and *Render all*; the **Batch** page does several Shorts at once.
- `GET /renders/{id}/package`: title (+ " #Shorts" when it fits, ≤ 100 chars), description (handle, credits for every library asset, hashtags incl. agent names) and tags (≤ 500 chars), with copy buttons and a short pre-upload checklist. Usernames are deliberately left out.
- **The YouTube upload itself is not implemented.** It needs a Google Cloud OAuth client created by the channel owner, a new dependency, and it publishes publicly: that's the owner's decision, not a default. Until then the package makes a manual upload in YouTube Studio a copy-paste job. If it gets built: YouTube Data API v3 resumable upload, OAuth installed-app flow with the token stored locally, uploads default to **private**, and only from an explicit per-render "Upload" click (rule 4).

## D-036 Lessons from the first real Short (2026-12-13)
The first Short made with the app (two exported MP4s, dual POV, a meme, an AI-added caption) rendered "ok" but was **silent** and the caption **never showed**:
- **Single unlabelled track starts audible.** Unlabelled tracks started muted so OBS's mixed track 1 wouldn't double the separate tracks. A plain MP4 has one unnamed track: the whole game sound. Now only unlabelled tracks of *multi-track* files start muted.
- **Silence is reported.** `has_audio` only proved an audio stream existed. Validation now measures every render and adds an `audible` check (integrated loudness > −60 LUFS). It's a *warning* (⚠ with a hint), not a failure, because a deliberately silent Short is possible. The Render step also warns before rendering when nothing in the edit can make a sound.
- **AI caption edits turn captions on.** The assistant added a segment while `captions.enabled` was false, so nothing appeared. The prompt now says so, and `propose` appends `replace /captions/enabled true` (a visible operation the creator can reject, with a note in the summary) whenever a patch adds or edits segments while captions are off.

## D-037 Recording cleanup: replay bar and borders (2026-12-13)
Both POVs of the first Short were VALORANT *replay* recordings, with the replay control bar (play/pause, `00:14:29 / 00:29:07`, round `9 / 18`, `1.0x`) across the picture at ~77–85 % height, just above the HUD (health, abilities, ammo).
- **Per-source `cleanup`** in project.json (`Source.cleanup`): `trim` (left/top/right/bottom, 0–0.4 of the frame) and an optional `cut_band {y0, y1}` (1–30 % of the height). Applied **before any layout**: the band is cut out and the rows below it move up (split → crop → vstack), so the HUD under the bar stays. Cropping above the bar would have lost the HUD; blurring or covering it would leave a visible patch. Layouts (centre, zoom, HUD rectangles, dual POV) then work on the cleaned frame, so their numbers mean "of the cleaned picture".
- **Same geometry in the preview:** `layout.ts::cleanupGeom` mirrors `cleanup.py::cleanup_geom` (even pixels, floor not round, because Python's and JS's rounding differ on halves); `cleanup.cases.json`, written by the Python tests, pins both. The preview draws each kept part as its own clipped `<Video>` of the proxy.
- **Detection (`cleanup_scan`, a draft the creator applies):** 24 grey 424×240 frames across the clip; per row, the median absolute change over time (robust to the bar hiding for a moment) in the middle 30–70 % of the width, plus brightness. A run of still rows is a *bar* when it is ≥ 25 % darker than the picture around it; a still edge is trimmed only when it is black (mean < 24), because a still but bright edge is usually HUD. With too little motion (a static menu) nothing is suggested. The suggested band gets a margin (1.2 % above for the playhead knob, 0.4 % below). If OCR is installed, the band is read and labelled *VALORANT's replay controls* when it shows a round counter or a speed.
- **Not done:** removing the bar when it is drawn *over* the HUD (no clean rows to cut) and bars that move during the clip (one fixed band per recording). Black-border detection uses the same scan rather than ffmpeg `cropdetect` (one pass for both).

## D-038 Replay-clock POV sync (2026-12-13)
VALORANT's replay viewer shows the match time (`00:14:29 / 00:29:07`, H:MM:SS). Two replay recordings of the same match can be lined up exactly from it: while the replay plays at 1.0x, match time = recording time + c (a constant per recording), and `sync_offset_ms = c_main − c_other`.
- **`POST /projects/{id}/sync-suggest {source_id, method: "replay_clock"}`** (teammate POVs only; `audio` stays the default). The editor's *Sync by replay clock* applies the result when it's sure and otherwise shows it as "unsure" with a *use it anyway* link, as for audio. The evidence line and any notes are shown.
- **How:** full-frame OCR (upscaled to ~2000 px wide) finds the clock box. In a 480p export that text is ~14 px tall and blurry, so reading every frame with OCR is unreliable and slow. Instead, the **tick frames come from pixel change** in that crop, restricted to the columns that change most (the seconds digits). The change signal is folded at `fps` frames (one tick per second at 1.0x) to find the phase from all ticks together; then each tick is pinned to the biggest change within ±2 frames. **Which second** each tick is comes from 5 full-frame OCR readings taken 750 ms after a tick, decided by majority. Compression leaves a ghost of the old digit for a few hundred ms after a tick ("25" read as "26" in the first Short's footage).
- **Sure** = ≥ 3 ticks and ≥ 80 % of them within 1.5 frames of the median, rate within 5 % of 1.0x, and a strict majority of ≥ 2 readings. Otherwise the result comes with notes: a paused/scrubbed replay, a slow-motion replay, or readings that disagree.
- **The other recording's window** is found from one rough reading (±1 s) of its clock, so the recordings can start at different match times. Their recording must contain the clip's match time.
- **First Short:** −333 ms, sure (13/13 and 14/14 ticks within a frame). Audio cross-correlation gave −320 ms, but only at confidence 1.47 (below auto-apply).
- **Deferred:** round banners (`ROUND WON`, `BUY PHASE`) as sync markers. A 10–40 s clip rarely contains one, live (non-replay) POVs already have audio sync, and banner timing differs per client by network latency.

## D-039 QA warnings (2026-12-13)
Two kinds of check, both **warnings** (shown with a hint; never fail a render, never block it):
- **Before rendering, on the edit** (`packages/composition/src/qa.ts`, pure TypeScript, run live in the editor; the Render step lists them with a time to jump to, and the step tab shows ⚠N):
  - overlays overlapping in space and time (meme / chat stack / dialogue / title bar / logo / captions; > 15 % of the smaller box for ≥ 200 ms), once per pair;
  - text under YouTube's UI zones (top bar, right-hand buttons, title area); memes > 30 % under them or > 25 % off screen;
  - captions that wrap onto 3+ lines;
  - dual POV: the teammate's recording starts after / ends before the clip (their half is black).
  The boxes reuse the overlay components' fixed geometry; text widths are estimates (average glyph width per font, no font measuring), so messages say "may". TypeScript, not Python, because the components own the geometry: a Python copy would drift.
- **After rendering, measured** (`studio/render/qa.py`, in the validation report):
  - `black_frames`: whole frame ≥ 98 % near black for ≥ 0.25 s (`blackdetect`), in the full-decode pass that already ran (no extra decode);
  - `frozen_gameplay`: `freezedetect` (−50 dB, ≥ 1 s) on each POV's own source window, so freeze-frame hooks don't count; ranges reported in output time. Found 2.97–4.53 s for a 3.0–4.5 s freeze in compressed real footage, nothing in the untouched recording;
  - `av_sync`: audio starts within 45 ms and ends within 100 ms of the video (container level). Lip-sync drift *inside* a recording can't be measured without a reference; extracts are CFR, and the mix and the overlay use the same edit list.
- First Short (dual POV, 14.5 s): all clean, `av_sync` +0 / −18 ms; validation adds ~2 s.

## D-040 Editing comfort: undo/redo, picking AI changes, layout polish (2026-12-14)
- **Undo / redo** (`web/src/editor/history.ts`, pure, `node --test`): snapshots of the whole composition, kept in the browser for the open editor only (not saved; reloading clears it). Edits within 700 ms merge into one step (a slider drag is one undo), whole replacements (AI accept, variants) never merge; 100 steps. ↶/↷ next to the save state, Ctrl/Cmd+Z, Ctrl+Shift+Z, Ctrl+Y; skipped while typing in a field so text boxes keep their own undo. Undo saves like any edit. Snapshots are recorded outside React state updaters (StrictMode runs those twice).
- **Accept some AI changes** (`assistant.select_ops`): each change has a checkbox; *Accept N selected* sends `keep` (indices) to `POST /composition/patch`. Array paths in a patch are positional, so leaving out an earlier insert/remove would shift what later ones point at. `select_ops` replays the full patch, remembers the item `id` behind every index, then re-addresses the kept changes by id on the current document. A kept change that edits an item a left-out change adds (or removes) is refused with a message naming the change to keep as well. `protected_changes` still runs on the result.
- **Layout polish** (Two POVs):
  - `separator_px` / `separator_color` (stacked): drawn by a Remotion overlay (`overlays/DualDecor.tsx`) on the seam, so preview and render match exactly; 0 = off (old projects unchanged).
  - `pip.radius_px`: in the render an alpha mask (`layout_ffmpeg.round_mask`, a `geq` distance-to-corner formula on a single looped frame) rounds both the inset and its border; the preview uses CSS `border-radius`. Tested with real ffmpeg: the main POV shows in the cut corners.
  - `labels`: optional tag per POV. A roster player gives name + agent portrait and goes through `resolveSpeaker`, so *hide non-friends* applies; a text overrides the name. Placed next to the seam (stacked) or by the inset, moved above it when it would reach the bottom UI area. The tags are QA'd like other text (D-039).
- Layout presets moved to D: one preset system (layout + captions + memes) is better than a layout-only one now.

## D-041 Content quality: music beats, meme motion + HUD, swear filter, covers, upload details (2026-12-14)
- **Music beats** (`studio/beats.py`): spectral-flux onsets of the first 2 min (mono 11 kHz) → tempo from the autocorrelation (60–200 BPM, mild preference for ~120) → tempo and phase refined together (a 0.5 % tempo error drifts a whole beat over two minutes). One steady tempo; half/double tempo is possible and harmless for alignment (every beat is still on the grid), so the UI says "≈". Synthetic drum loops: tempo exact, first beat within 5 ms (a measured 15 ms flux lead is corrected). Energy (tempo + loudness + hit density) → calm / medium / hype, shown next to your own tags; "recommendation" is a mood filter, not an automatic pick.
  - The result is stored **in the composition** (`audio.music.bpm`, `beat_offset_ms`), not looked up at render time: project music is project media, not a library item, and headless renders need it too. Library items keep a copy (found on import) for the picker.
  - Uses: *beat on the playhead* moves the music's start by less than one beat so a beat hits that output moment; *snap zoom punches* moves punches within 0.25 s of a beat onto it; memes can *pulse* on the beat (`beatGrid` prop; 120 BPM from the meme's start without one). After a loop the grid isn't modelled (the UI says so).
- **Meme motion**: `enter` gains `bounce`; new `motion` while shown: `bob`, `shake` (strong for ~0.5 s, then a tremble; deterministic sines, so render = preview), `pulse`.
- **Don't cover the HUD** (`hud.ts`): VALORANT's default HUD areas (minimap, score/timer, killfeed, crosshair, health/abilities/ammo) as fractions of a 16:9 frame, mapped through each POV's cleanup and the layout to the canvas (HUD-remix panels and a PiP inset count as zones too). QA warns (`hud`) when an overlay hides ≥ 25 % of a zone; only for 16:9-ish recordings (other footage has no known HUD). New memes start at the nearest free spot (no HUD, no YouTube UI, nothing else on screen then); *move to a free spot* does it again. Default positions: custom HUD layouts aren't detected. On the first real project it flagged the meme over the teammate's ammo bar and a caption over the crosshair, both visible in the frames.
- **Swear filter** (`profanity.ts` ↔ `profanity.py`, pinned by `profanity.cases.json`; the Python test also checks the word lists are equal): strong words only (stems like *fuck* anywhere in a word, short words like *ass* whole, common endings), plus the creator's `extra_words` (names, slurs). *Mask* stars the letters after the first in captions, cards and the title (and the generated upload title). *Mute* / *tone* silence the transcribed voice tracks (`captions.transcript_track_ids` + speaker/narration tracks) over each word's time ±40 ms, every time that moment plays (teaser, replays); game sound and music keep playing. Lines without word times can't be bleeped and are counted, not guessed. The preview mutes; only the render adds the tone (the `sine` source is 1/8 amplitude by default, so the tone is an explicit `aevalsrc`). Off by default; the AI may not change it.
- **Cover ideas** (`render/cover.py`): after validation, the Short is scored at 3 fps on small frames: sharpness (Laplacian), colourfulness, little motion, not dark/blown, not the first/last 0.6 s; hooks (freeze, replay, zoom punch) get a bonus. Three picks ≥ 1.5 s apart as JPEGs next to the MP4. YouTube chooses a Short's cover from its own frames, so the time is what matters; *use* saves it in `publish.cover_ms` and the upload checklist names it. A failure here never fails a render.
- **Upload details** (`composition.publish`): title / description / tags / cover time saved with the project; empty = the generated draft (`GET /projects/{id}/publish-draft`). The package warns if a saved description lacks a credit. Protected from AI edits.

## D-042 Scale: version history, presets, transitions, intro/outro (2026-12-14)
- **Version history** (`studio/versions.py`, table `composition_versions`): whole-composition snapshots in the DB.
  - *Autosaves*: on a save, the composition as it was is kept if the newest version is ≥ 5 min old. Identical documents are skipped, and only the newest 30 autosaves are kept.
  - *Named versions*: *save version* in the editor's **versions** panel. Kept until you delete them.
  - Before every bulk change (accepting AI changes, applying the brand kit or a preset, restoring), the current state is saved with a label ("before AI edit", …), so these are undoable across reloads. Browser undo/redo (D-040) stays for small steps.
  - Restore validates the old document against today's schema (409 if it no longer fits), saves it, and the editor replaces its state.
  - Snapshots are taken server-side in `compose.save_composition`, so every save path gets them.
- **Presets** (`studio/presets.py`, table `presets`): named bundles of composition *parts*: layout, caption style, meme style, audio mix, music, branding, transitions, intro/outro, loop ending, swear filter. Save from the current project with the parts ticked; apply all or some parts to another project (Style → Presets).
  - Project-specific fields never travel: the teammate's source id, the POV tag players/texts, captions' text and timing, clip times, roster.
  - A two-POV layout preset on a project without a teammate recording is refused with a message instead of half-applying.
  - The audio mix is stored by track *label* (game / my_mic / voice_chat …), not track id, so it fits any recording.
  - Meme style = defaults for new memes (`meme_defaults`) and the entrance/motion of the memes already there.
  - The brand kit stays as the "new project" defaults. Presets are a separate, named and partial way to reuse more.
- **Transitions** (`composition.transition`, `transitions.ts`): at every point where the edit switches piece kind (teaser → main, main → replay, freeze …; `switch_times` in `timeline.py` ↔ `timeline.ts`), so they mark the hooks.
  - Styles: cut (none), flash, dip to black, zoom, whip. Each is a transform/blur on the base plus a white/black layer, drawn in Remotion, so preview = render.
  - The whip shifts at most 240 px and scales up just enough to cover the gap (no black edges).
  - The optional whoosh is a library SFX placed by the mix at each switch.
  - Transitions live on the Composition, not inside `hooks`, so hook variants (which replace `hooks`) keep the same transition.
- **Intro / outro** (`composition.intro` / `outro`, `introOutro.ts`, `overlays/IntroOutro.tsx`): drawn **over** the first/last seconds of the gameplay, never added before them. A Short that opens on a card loses viewers in the first second.
  - Intro: *player cards* (roster with agent colours and portraits; `resolveSpeaker`, so hide-non-friends applies) or a *title slam* (the intro text, else the title bar).
  - Outro: a *follow card* (logo, text, @handle) over the last seconds; it doesn't fight the loop ending.
  - The title slam stays inside the caption-safe width. Its height is chosen off every crosshair (`hud.ts`; a stacked dual POV has one at y≈530) and the "wait for it…" label band.
  - Intro/outro texts go through the swear-filter mask.
- **QA** (D-039) also checks the intro/outro boxes and the hook labels ("wait for it…", "REPLAY") as text items. The QA box for the label was wrong: a centred flex item with `marginTop: −380` moves up 190 px, not 380, so its centre is y≈770; now fixed.
- Checked on a copy of the first real project (cold open + replay + whip + title slam + follow card): render valid, no QA warning from the new parts. The frames confirmed the whip has no black edges and the slam clears the label and crosshair.

## D-043 Reliability, timeline integrity, editing QA (Phase E, 2026-12-14)
Fixes for what the Phase D audit found, each with a regression test.
- **E1 True peak after AAC** (`audio_mix.encode_peak_safe`). The −1 dBTP ceiling held on the WAV, but AAC encoding overshot: the first real Short measured +0.3 dBTP after encoding.
  - The muxed Short is now measured and fixed in up to 6 passes. First the loudnorm ceiling is lowered and the premix re-normalised (up to 3 steps, at most 6 dB). That keeps loudness closer than plain attenuation: ceiling −3 gave −15.8 LUFS, attenuation −16.7. If that runs out, the encoded audio is turned down.
  - The report records `encoded {passes, true_peak_dbtp, ceiling_db, gain_db}`.
  - Validation allows +0.1 dB over the target now (was +0.8). When the Short had to be turned down to meet the peak, missing the loudness target is a warning, not a failure.
  - Fixture: quiet noise bursts at ≈ −37 LUFS, which need +23 dB and limiting.
  - Real project copy: +0.3 → −2.2 dBTP at −15.2 LUFS, 2 passes.
- **E1 Whoosh parity.** Preview and render place the transition whoosh the same way: `transition_sfx` ↔ `transitionSfx`, centred on the switch, at most 1.5 s, pinned in `timeline.cases.json`. SFX overlays and meme-video audio stop at their overlay's end in the preview too, as in the mix.
- **E1 Track labels.** OBS track titles `music` / `bgm` / `spotify` map to the `music` label.
- **E2 Moving the clip** (`rebase.ts` ↔ `rebase.py`, pinned by `rebase.cases.json`). Changing the clip start shifts everything on the clip timeline so it stays on the same moment of the recording: captions and word times, overlays, hooks (variants too), narration/SFX tracks, music and the cover time. Source-relative fields (source tracks, sync offsets) don't move.
  - Items cut at either end are clipped and keep a minimum length: cold open 300 ms, replay 200 ms, speed ramp 100 ms.
  - A word stays if its midpoint is inside the clip; the line's text is rebuilt from the remaining words.
  - An SFX whose start is cut is dropped.
  - Music that would start before the clip gets a later `source_offset_ms` instead.
  - The cover time moves through the edit list (null if it's gone).
  - It's one undo step with notes on what was shortened or dropped. The AI may not change `clip.in_ms` / `source_id`.
- **E3 Teammate POV timing** (`pov_window` ↔ `pov.ts`, pinned by `pov.cases.json`). The preview now does what the render does: black until the teammate's recording starts, its last frame held after it ends, audio silent before it starts. Before, the preview clamped the start to 0 and played out of sync.
  - **Render bug found by the new frame test:** in the dual-POV base, the two inputs reached `vstack`/`overlay` with different timebases. ms-rounded MKV timestamps on one side, `fps` + `tpad` on the other. Framesync then repeated and dropped main-POV frames, stalling it where the teammate's recording ended. Both chains are now `fps=<out>,setpts=PTS-STARTPTS`.
  - `test_pov_frames` checks every output frame's identity (±0) and compares preview stills with render frames. It fails with the fix reverted. **Dual-POV Shorts rendered before this should be rendered again.**
- **E4 Library references** (`studio/references.py`). A library item can't be deleted while a project, preset, saved version or the brand kit uses it. `DELETE` answers 409 with the dependents, and the Library page lists them with links and delete buttons.
  - Presets keep library files only: project music, logos and whooshes are left out with a note, never a project path.
  - Audio-mix presets match tracks by label. An `(unlabelled)` entry covers unlabelled tracks; older presets fall back to their source/speaker entry.
  - Apply returns `{composition, notes}` saying what matched.
- **E5 One geometry** (`geometry.ts`). Overlay positions and sizes (captions, chat stack, dialogue, title bar, logo/handle, meme, hook labels) are constants and box functions that both the components and the QA use. Intro/outro (`introOutro.ts`) and POV tags (`povLabels.ts`) already worked this way.
  - Found on the way: the web app's stylesheet sets `box-sizing: border-box` and the headless render has none. Padded boxes with a max width came out wider in the render than in the preview (a chat card at its 900 px limit: 935 px). The components now set it explicitly.
  - The hook label is positioned explicitly (centre y 770) instead of a flex margin.
  - `textWidth` counts spaces as 0.28 em, measured against rendered text.
  - `test_geometry` renders each overlay and checks its drawn bounding box against the QA box. Edges are within ~15 px; wrapped text widths are within 15 %.
- **E6 Auto Fix** (`autofix.ts`, Render step → *Suggest fixes*). For what QA finds, concrete changes, each shown as from → to with its reason:
  - a meme moves to the nearest free spot (no HUD, YouTube UI or other overlay then);
  - captions get the cheapest position/offset that clears the HUD and UI;
  - with a teammate POV, the clip range shrinks to where their recording exists (via the E2 rebase, with its notes).
  - A suggestion is only offered if it reduces the warnings it targets. QA warnings now carry `ids` naming the items involved.
  - Nothing changes until the creator ticks fixes and applies them. A version "before Auto Fix" is saved first, and the change is one undo step.
  - On the first real project (with the D-038 sync and cut bands) the three suggestions cleared every QA warning.
- **E7 Real footage.**
  - Chat OCR: see D-030. The real recordings are replays without chat.
  - Long-recording drift: not measurable yet. The only real recordings are 14.5 s; over them, replay-clock ticks stayed within one frame (D-038). A one-number offset (D-027) is still unverified for long recordings.
  - Docker: the CPU images build and render a valid dual-POV Short with ffmpeg 5.1 (see D-023). The GPU image is still unbuilt.

## D-044 Phase F architecture; F1a: HUD text events (2026-12-14)
**Phase F plan.** Analysis results are *evidence*, kept in the DB, never written into project.json until the creator accepts a proposal.
- Order: F1a (local HUD text + scene cuts, evidence store, review UI) → F1b (`VisionProvider` interface, opt-in Claude vision on candidate windows only, a cost estimate and approval per run) → F2 incidents (cross-POV via sync offsets, transcripts, highlights) → F3 ranking with creator feedback → F4 POV choice → F7 proposal skeleton → F5 memes → F6 music/SFX → F7 complete.
- Not added yet: GPU OCR (`onnxruntime-gpu`, +1 GB of CUDA libraries), a local vision-language model (3–6 GB disk, 4–6 GB VRAM), torch embeddings. ~10 GB of disk is free.

**F1a** (`studio/analysis/`). Probing the real replays showed that the useful VALORANT events are *text*, which local OCR reads well:
- round banners (`DEFENDERS WON`);
- `SPIKE DEFUSED` / `PLANTED`;
- `<name> DEFUSING` / `PLANTING`;
- `BUY PHASE`;
- killfeed rows (names);
- minimap callouts (`C Long`);
- the health number (noisier).

So F1a reads those, no vision model needed.
- **Sampling** (`scan.py`): one streamed decode at 2 fps, 1280 px wide.
  - Each HUD region (`hud_text.REGIONS`, fractions of a 16:9 frame) is OCR'd only when its pixels changed, and at most once a second (callouts every 3 s). An unchanged crop repeats the previous readings without OCR, so a banner that stays up is one observation spanning it.
  - Sources under 600 px tall get their crops upscaled 2× (an 848×478 recording lost its killfeed rows otherwise).
- **OCR speed:** RapidOCR's default detector scales the *shortest* side up to 736 px, so a 50×384 crop took ~1 s. The `crops` profile limits the longest side instead: 55–100 ms a read, same text. The chat, scoreboard and replay-clock jobs keep the default profile.
- **Parsing** (`hud_text.py`, pure): letters-only fuzzy matching (OCR drops spaces and misreads letters: "DEFEND ERSWON", "BUYPHASE", "YOUOIAVETHE SPIKE").
  - `<name> DEFUSING` keeps the name *as read*; matching it to a player is F2's job.
  - A killfeed row needs two names in separate OCR boxes (name | weapon icon | name). That drops cooldown numbers and one-box overlays like "Shooting Error". It records which names the row shows, never who killed whom.
  - Health is the last number of the row ("50 100" = shield, health); glued digits are dropped.
- **Observations** (`events.py`): repeated readings merge into one observation (fuzzy for killfeed rows and callouts).
  - Confidence = mean OCR confidence, ×0.6 when read in a single frame.
  - `basis: observed`, except `health_drop` (between two *stable* readings, so one misread digit can't fake a hit), which is `interpreted`.
  - Scene cuts = frame differences far above the recording's usual motion.
- **Store:** tables `analysis_runs` (cache key = recording fingerprint + analyzer version + params; a re-run with nothing changed costs nothing) and `observations` (verdict none / confirmed / rejected / corrected, plus the corrected value).
- **API:** `POST /media/{id}/analyse` (job `analyse`), `GET /media/{id}/observations`, `PATCH /observations/{id}`.
- **UI:** Clip step → *Gameplay evidence*: each line has time, icon, plain words, confidence and "(inferred)" where it applies; ✓ / ✗ / ✎; *use* sets the clip from 8 s before to 2 s after. The raw OCR text is in the tooltip.
- **Real footage** (both POVs of the first project, 14.5 s each):
  - POV 1: defusing 0–6 s, round over (defenders) 6–12 s, spike defused 10–12 s, buy phase 14 s, plus a killfeed row and two health drops.
  - POV 2: round over 7–12 s, two killfeed rows, "you have the spike" at 14 s.
  - Took 6.7 s (1280×720) and 13 s (848×478, upscaled crops) for 14.5 s of footage, CPU only, about 1 GB RAM.
- **Not yet:** the round timer and score, agent recognition, plant/defuse *progress* bars and non-default HUD layouts. Live (non-replay) recordings are untested; they may place the banner differently.

## D-045 F2: incidents from every POV; no VisionProvider yet (2026-12-14)
**VisionProvider: not built, and F1b is deferred.**
- No Claude vision adapter, no local vision model, and no recording or frame leaves the machine.
- An interface with one implementation (local OCR) would add nothing.
- The seam already exists: observations carry their analyzer, version, `basis` and evidence, and incidents read observations without caring which analyzer made them. A second provider adds observation rows, not a new path.
- F1b in D-044's order moves to "when a second provider is approved".

**Model** (`studio/analysis/incidents.py`, pure). Evidence → facts → incidents.
- **Evidence** = one original piece, with:
  - `source` (`hud_ocr`, `highlight` = comms spike or laughter, `transcript` = a caption line);
  - its recording and **recording time**, plus `main_ms` on the main recording;
  - kind, value, and the **raw OCR text**;
  - confidence, `basis` (observed / inferred / uncertain) and the creator's verdict.
- **Fact** = evidence of the same event merged across POVs.
- **Incident:**
  - time span (main recording), kind, title, confidence, basis;
  - facts, evidence, contradictions;
  - summary sentences, each with the ids of its evidence;
  - suggested clip with a reason.
- Table `incidents` adds `status` (candidate / confirmed / rejected), `override` (title / summary / clip) and a `signature` of the inputs. The evidence is copied in, so it survives a re-scan.

**Correlation.**
- Main time = recording time − that source's `sync_offset_ms`, the same convention as everywhere else. Recordings not in the composition have no offset: they're left out, with a note.
- *Global* HUD (round banners, spike planted / defused, `<name> DEFUSING`, killfeed rows, callout banners) read in two POVs within 1.5 s is **one** fact. Killfeed rows need equal name counts, each name alike (≥0.6) and alike on average (≥0.7), so "A · B" and "A · C" stay two rows.
- Personal HUD (health, "you have the spike") is never merged across POVs.
- Grouping:
  - salient facts chain while gaps are ≤5 s, and a `BUY PHASE` between them starts a new incident;
  - locations, scene cuts, phases and health readings attach as context and never make an incident;
  - comms spikes, laughter and caption lines attach within 3 s;
  - pixel-change killfeed signals from highlights are ignored, because OCR reads the same pixels.

**Confidence.**
- **Per fact:** c₁ + 0.3·(1 − c₁)·c₂, using the best reading per POV. Two POVs at 0.9 give 0.927, where independent witnesses would give 0.99. Two OCR passes over the same on-screen text are correlated: they share font, timing and sometimes the same misread. Repeated frames already count inside an observation (F1a), so they add nothing here.
- **Verdicts:** confirmed → 1.0; rejected → left out; corrected → the creator's value at 1.0, raw text kept.
- **Per incident:** the strongest anchor fact, never a sum.
  - Inferred facts (health drops) are already discounted at the observation, so they aren't discounted again.
  - Each contradiction ×0.6.
  - "Read in one POV but not in another that was analysed and covered that moment" is a minor note: ×0.9 once. It only applies to round banners and spike states, which every teammate's screen shows, and not when the creator confirmed the fact.
- **Basis:**
  - uncertain: confidence < 0.5 or any contradiction;
  - observed: an observed fact ≥ 0.6;
  - inferred: everything else.

**Contradictions:**
- different round winners;
- round win vs loss (teammates are on one team);
- spike defused and detonated in one incident;
- the minor note above.

**Words.**
- Template sentences only, from facts, each listing its evidence ids.
- Names appear exactly as read, with "possibly `<roster name>` (name match 0.86)" from `ocr.match_player`.
- A killfeed row "showed A · B": no "killed", and no fact is said to cause another.

**Clip suggestion:** 5 s before the first salient fact to 2 s after the last, extended over a reaction up to 4 s later. Then 6–60 s long, clamped to the main recording.

**API:**
- `POST /projects/{id}/incidents/build`: synchronous, milliseconds.
- `GET /projects/{id}/incidents`: returns incidents, notes, sources, and `stale` when a run, a verdict, a sync offset, the captions or the clip start changed.
- `PATCH /incidents/{id} {status, override}`.
- A rebuild carries status and override to the new incident of the same kind covering ≥50% of the old one.

**UI:** Clip step → *Incidents*, above *Gameplay evidence*.
- "Read the HUD of N POVs" runs the `analyse` jobs, then builds.
- Each row: title, POV chips, confidence (and the basis when not observed), serious contradictions as warnings, ✓ / ✗ / ✎ (title + summary), and *use* (sets the clip through `rebaseClip`).
- Expanding a row shows the summary, minor notes, the clip reason, and every piece of evidence: POV, source, its own recording time and the main time, confidence, raw text, verdict.

**Real footage** (scratch, in memory, both POVs at −333 ms): one incident.
- "`<name>` defusing · spike defused · round banner: defenders won", 0–14.3 s, 88%, observed.
- The round banner merged across both POVs at 98%.
- "Spike defused" was read only in your POV, so a minor note says it wasn't read in the teammate's.
- Health drops are marked inferred, and the caption line is attached.
- One killfeed row read as "`<a>` · `<b>`" in one POV and with both names badly mangled in the other (second-name similarity 0.53) stays two lines rather than risking merging two real rows.
- The suggested clip is the whole 0–14.5 s recording.

**Not yet:** several rounds per recording are only split by `BUY PHASE` (no round timer or score reading). No agent or team detection, so "you vs teammate on opposite teams" is a contradiction message rather than resolved.

## D-046 F3: moment candidates, event confidence apart from entertainment (2026-12-14)
**What exists to build on.** The audit (`docs/decisions.md` D-030, D-033, D-044, D-045 and the code) showed which signals are real:
- HUD OCR observations (F1a) and F2 incidents, over whole recordings;
- comms spikes (M5), only on tracks labelled `voice_chat` / `my_mic` / `player:*`;
- laughter only as *text* in captions;
- transcripts only for the current clip;
- the creator's hooks.

No audio laughter or emotion detection, no kill attribution, no shot or visual understanding.

**Model** (`studio/analysis/moments.py`, pure; table `moment_candidates`).
- Seeds:
  - F2 incidents not rejected;
  - comms spikes from the latest highlights scan (any POV in the Short, moved onto the main clock);
  - caption lines that read like a reaction (laughter pattern, a swear via `profanity.is_profane`, or a short fixed exclamation list), **only when captions are a transcript**: typed or TTS captions are not what anybody said;
  - hooks (replay / freeze / cold open = a payoff the creator chose).
- Grouping:
  - events merge only with events they overlap by ≥50%, so two rounds stay two;
  - reactions and hooks join within 3 s, and a reaction up to 4 s after an event;
  - an incident under 50% with nothing else around isn't offered (counted in the notes) unless the creator confirmed it.
- Each candidate carries:
  - references to every piece of evidence: incident, observation (with raw OCR text, POV, recording time and main time), comms spike, caption, hook;
  - `uncertain[]`: contradictions, weak readings, unsure transcriptions, teammate coverage.

**Two numbers.**
- **`event_confidence`:** F2's incident confidence, never recomputed or summed (correlated POVs were handled in D-045). 1.0 when the creator confirmed the incident; `None` when no gameplay is claimed (reaction only, or the creator's mark).
- **`entertainment.score`:** 0–100, a sum of capped factor points, each × `min(1, conf / 0.6)` of its evidence.

| Factor | Max points |
|---|---|
| Loud comms (12, +4 per extra spike) | 25 |
| Laughter in captions | 25 |
| Swearing or exclamation | 10 |
| Talk burst (a line ≥ 2× the clip's word rate) | 10 |
| Round decided on screen | 12 |
| Defuse / plant, or a hit before the round ended | 10 |
| ≥ 3 killfeed rows within 10 s | 10 |
| CLUTCH / ACE / … banner read | 15 |
| Creator's hook | 15 |

- Gameplay factors top out at about 45 and reactions weigh most, so a sure event alone scores low.
- Missing signal families (comms not scanned or not labelled, no transcript or none for this part, no HUD read) add and subtract nothing. They're listed, with the coverage ("2 of 4 signal families").
- The weights are starting values. The creator's ✓ / ✗ are the first labels for tuning them.

**Boundaries** (main recording):
- **In:**
  - 1.5 s before the first event when there is setup evidence before the payoff;
  - otherwise a 4 s lead-up (marked heuristic).
- **Out:**
  - the end of a reaction within 6 s of the last event + 0.5 s;
  - otherwise 2 s after the last event (heuristic).
- **Then:**
  - widened so no transcript line is cut;
  - at least 5 s, at most 45 s (setup trimmed first);
  - clamped to the recording;
  - a note when a teammate POV covers only part of the window.
- Every edge records its basis and reason.

**Rebuilds:** "Find candidates" rebuilds incidents first (their verdicts carry over), then candidates. A candidate's status and edits (title, in, out) carry to the new one with the same anchor (event / reaction / hook) covering ≥50% of it; otherwise the notes say which verdict was dropped. `stale` when a reading, verdict, sync offset, captions, comms scan, hooks or incident review changed.

**UI:** Clip step → *Moment candidates* first. The comms scan, incidents and HUD readings move into a collapsed "Signals and evidence".
- Each row: range, title, top reasons, "fun N" (with * when signal families are missing), "event N%" or "no gameplay claim", ✓ / ✗ / ✎ (title, in, out), and *use*. Only *use* changes the clip (through `rebaseClip`, one undo step).
- Expanding a row shows the breakdown, missing families ("counts neither way"), uncertain notes, edge reasons (rule-of-thumb edges marked) and every piece of evidence.

**Real footage** (both POVs, in memory, no writes): one candidate.
- "`<name>` defusing · spike defused · round banner: defenders won".
- Event 88% (observed). Entertainment 22: +12 round decided, +10 defuse on screen.
- Coverage 2 of 4: no comms track, and the only caption is typed.
- Uncertain: "spike defused" was read only in your POV, and the teammate POV starts 0.3 s into the window.
- Clip 0–14.5 s: in = 1.5 s before the first event (evidence), out = end of the recording.

The "funny" side (comms, transcript reactions) is demonstrated only on generated test data: these replays have neither.

**Not done:** laughter or emotion from audio, whole-recording transcription, kill attribution, visual events. The weights are untuned.

**Intermittent render tests** (investigated during F3).
- **`test_pov_frames`:** CI run 49248913050 failed. The teammate half of a headless *preview* still showed the video's frame 0, while the render had the right frame (51).
  - Preview mode uses HTML `<Video>`, which Remotion documents as frame-inaccurate in renders; the real render uses `OffthreadVideo` and was correct.
  - The test now retakes a mismatching preview still up to twice. A deliberate one-frame offset still fails all three tries.
- **`test_headless_render_project_m2_hooks`:** failed twice locally (2026-12-10, and 2026-12-14 while an interrupted suite was probably still running). Only a truncated `studio.r…` summary was kept both times.
  - It didn't reproduce in 15 later runs: alone, with the other render tests, three full-module runs, two full suites, and two suites rendering at the same time.
  - The cause is unknown. Full test output (`--tb=long`) is now kept when investigating, so the next failure names its error.

## D-047 F4a: POV recommendation for the whole clip (2026-12-14)
**What it answers:** for a window on the main recording (the current clip or an F3 candidate), which recording tells it best: your POV, a teammate's, or both. It's a **usefulness** score (0–100 per POV), kept apart from F2's event confidence and F3's entertainment score. There's no vision: it knows coverage, sync and what the HUD text said, not what the picture shows.

**Coverage** (`studio/analysis/pov.py`):
- a recording spans [−offset, duration − offset] on the main clock and is never extrapolated;
- per POV: covered fraction, gaps, and coverage of the key moment (the last round banner or spike state in the window, ±1 s), the setup before it and the aftermath after it.

**Sync certainty**, from the latest succeeded `sync` jobs for that source:
- *sure*: the composition's offset equals a suggestion that was sure (replay clock `sure`, or audio confidence ≥ 1.5);
- *unsure*: it equals a suggestion that wasn't sure;
- *manual*: the offset differs from every suggestion, or was set without one. The note names the last suggestion, so an unapplied one shows.
- *never*: offset 0 with no sync job.

**Evidence categories**, per POV, inside the window and before any buy phase that follows the key moment (that's the next round):
- **Personal:** this recording's own HUD (`health_drop`, "you have the spike").
- **Unique:** a global HUD line read only in this POV, while another *analysed* POV covered that time and read nothing of the same kind within 1.5 s. A mangled duplicate isn't unique.
  - It means the indicator was *visible in this recording*: "`<name>` DEFUSING" is never read as the owner defusing.
- **Shared:** read in several POVs; doesn't separate them.
- **Uncompared:** no other analysed POV to compare with.
- **Conflicting:** a round banner or spike state read differently in another POV; neither counts.

**Usefulness points** (per category, never per observation; each × `min(1, conf / 0.6)`):

| Factor | Points |
|---|---|
| Key moment covered | 30 × fraction (the whole window when there's no key moment) |
| Setup covered | 10 × fraction |
| Aftermath covered | 10 × fraction |
| Personal evidence | 25 |
| Unique evidence | 10 |
| The POV's labelled player name fuzzily matches a name in a killfeed row (a name on screen, not who killed whom) | 10 |

- An unanalysed POV's evidence is *unknown* and doesn't count against it.

**Recommendation** (thresholds in `pov.T`, starting values):
- **Dual**, checked first, when:
  - both POVs cover ≥ 80% of the window and of the key moment;
  - the teammate's sync is sure;
  - both have personal or unique evidence.
  - Stacked when the scores are within 15 points, otherwise picture-in-picture with the stronger POV full-screen.
- **Teammate** when it covers ≥ 95%, is ≥ 20 points ahead and its sync is sure.
- **Otherwise your POV**, which wins ties.
- Every rejected option says why (`blocked`).

**API:** `POST /projects/{id}/pov/recommend {in_ms?, out_ms?}`, read-only.

**UI:** a Layout-step card (shown when the Short has more than one source):
- pick the window (current clip or a candidate);
- recommendation and reasons; conflicts;
- per-POV coverage bar with the key moment marked, sync, usefulness with its factors, evidence by category;
- why the alternatives weren't recommended.
- **Apply**:
  - a version "before POV recommendation" is saved, then one `update()` (one undo step);
  - for a candidate window it also sets the clip through `rebaseClip`; **Apply layout only** keeps the clip;
  - layout mapping:
    - *main* = turn dual into one POV (crop around the crosshair) or leave it;
    - *dual* = `dual_pov` with the arrangement and `swap`;
    - *teammate* = picture-in-picture with the teammate full-screen until F4b's cuts allow the teammate alone.
  - Other layout settings are kept.
- **Dismiss** is remembered in the browser per window, never in project.json.

**Real footage** (in memory, read-only DB):
- **As saved:** the teammate's offset is **0 ms**, but the replay-clock sync suggested **−333 ms (sure)** and it was never applied. So the teammate counts as *manual / unverified* and the recommendation is **your POV**:
  - usefulness 85 vs 60: your health drops 72→28→2 are personal evidence; "spike defused" was read only in yours;
  - dual and teammate are blocked by the unverified sync.
- **With −333 ms applied** (a what-if, nothing saved): **dual, picture-in-picture, your POV full-screen** (85 vs 60).
  - The teammate's only distinguishing evidence is one killfeed row (`<a>` · `<name>` at 12.3 s) that your POV didn't read. That's thin.
  - "You have the spike" at 14 s is after the buy phase and isn't counted.

## D-048 F4b: mid-clip POV switching (2026-12-14)
**What it is:** single-POV layouts (centre crop, blurred fill, HUD remix) can switch the picture between recordings mid-clip. The audio doesn't switch: the mix is unchanged (your POV's tracks, as set in the Audio step).

**Schema:** `layout.pov_cuts: [{id, at_ms, source_id}]`, default `[]`, so existing projects load and render as before (their FFmpeg arguments are byte-identical; checked against the previous code for every layout, with and without cleanup).
- `at_ms` is clip time. Each cut switches to `source_id` from then on.
- `Composition._check_pov_cuts` rejects:
  - duplicate ids;
  - unknown sources;
  - cuts at or after the clip's end;
  - cuts out of time order or at the same moment;
  - a cut to the POV already showing;
  - a piece shorter than 2.5 s (`POV_CUT_MIN_SEGMENT_MS`), including the last one. A first cut at 0 is allowed: the teammate for the whole clip.
- `dual_pov` ignores cuts. They are still validated and kept, and QA says they're ignored.
- `pov.ts::povCutProblems` applies the same rules, so the editor refuses an invalid edit before the server does (parity cases in `povcuts.cases.json`).

**Render:** `timeline.pov_cut_segments` gives the clip-time pieces. The pipeline syncs every recording that a piece uses (`sync_source`: seek, black lead-in, held last frame, as for dual). `layout_ffmpeg.pov_cuts_graph` then:
- lays out each recording on its own (its own size, cleanup, crop and HUD panels; labels prefixed per copy);
- takes `trim=start_frame:end_frame` of each piece on the clip's exact 1/fps grid;
- joins the pieces with `concat`.

The cut frame is `ms_to_frame(at_ms)` (= `props.ts::msToFrame`; the same values as JS for 0–20 s at 24/25/30/50/60 fps). Remotion's `RenderBase` still maps the edit list over the base video, so hooks see the cuts at clip time.

**Preview:** `PreviewBase` splits each edit-list piece where the POV changes, in frames, as the render does.
- Output frame k of a piece shows clip frame `startF + k·speed`, so a cut at clip frame C starts at `k = ceil((C − startF)/speed)`. A freeze shows the POV at its frame.
- Each part is laid out from its own recording (`media.others[source_id]` from the preview payload; a recording without a proxy shows black).
- `povcuts.test.ts` checks every output frame against the base video's POV through cold open, freeze, replay and speed ramp.

`test_pov_cut_frames.py` renders flat-coloured clips and checks:
- every rendered frame: right source, right frame, black before the teammate starts, its last frame held, nothing repeated or dropped;
- preview stills at and around every cut, and in a half-speed replay across a cut.

Known, and older than F4b: at half frames in slow motion (clip frame 89.5) the browser `<Video>` shows frame 90 and the render 89, with or without cuts. The test compares only the source there.

**Recommender (`pov.suggest_cuts`, thresholds in `pov.T`).** Conservative, because there is no vision: the system can't tell whether a switch helps the picture, only whether the HUD gives a reason. A switch needs all of:
- the teammate's **personal** evidence (its own health readout dropped, "you have the spike"). Unique global lines never switch on their own: they say a line was readable, not that the picture is better;
- your POV has **no evidence of its own** in that segment (otherwise it already tells it);
- **sure sync**;
- **coverage** of the whole segment ± 0.5 s;
- a usefulness gain of **≥ 10** over your POV for the segment.

Segment shape:
- the segment is the evidence − 1.5 s … + 2 s, at least 2.5 s;
- it is widened to a window edge when less than 2.5 s would be left there;
- **no cut within the payoff ± 1 s**, and the key moment stays on your POV (main wins ties);
- one teammate's nearby segments merge, never across the key moment;
- cuts are ≥ 4 s apart; the better switch wins an overlap.

Output:
- every cut carries its reason and evidence ids; `cut_notes` say why there is no switch (or why a candidate was dropped);
- suggested for *main* and *dual* recommendations (for dual as an alternative with a single layout); not for *teammate*, which already means the teammate throughout.

**QA (`qa.ts`):**
- HUD collisions per POV piece, using that recording's size and cleanup (an overlay over the teammate's minimap only warns while the teammate is on screen);
- invalid cuts; cuts a dual layout ignores;
- a recording missing for its piece;
- black lead-in / held frame inside a piece;
- unverified sync (the preview payload's `others[sid].sync` = `pov.sync_status`).

The intro title keeps off the crosshairs of the POV on screen at 0. Render QA checks frozen gameplay per piece, only where each recording is on screen.

**Rebase (`rebase.py` ↔ `rebase.ts`, `rebase.cases.json`):** cuts move with the clip (they mark gameplay moments).
- A cut before the new start becomes a cut at 0 (note *moved*).
- Cuts at or after the new end go (note *dropped*).
- A piece left shorter than 2.5 s is given to the piece before it (the first piece to the one after).
- Neighbours on the same POV merge (the later cut goes).
- The result always validates; moving back and forth is exact.

**Presets:** never carry cuts (moments and source ids of one project); applying a layout preset keeps the project's own.

**UI (Layout step, more than one source):**
- **POV cuts** section:
  - a bar of the pieces coloured by recording (click to seek) and the pieces as text;
  - per cut: time, recording, *to playhead*, *go*, delete (a switch back that becomes pointless goes with it);
  - *Add cut at playhead*;
  - an invalid edit is refused with the reason; every edit is one `update()` = one undo step.
- The recommendation card lists the suggested cuts with reasons (evidence ids on hover) and *Apply cuts*: a version "before POV recommendation" is saved first, then one `update()`. The clip is set to the window when it differs.
- Applying a *teammate* recommendation now means a single layout with one cut at 0 (F4a used picture-in-picture until this existed). Applying *main* removes existing cuts and says so.

**Real footage** (the real project untouched: read-only DB, scratch storage, recordings only read):
- **Suggestions:** in every scenario (as saved with offset 0; −333 ms applied; partial coverage as a −5 s what-if, unverified and as if sure), the teammate has no evidence from its own HUD, only a killfeed row also readable as a global line. So **no switch is justified**, and the notes say so.
  - With −333 ms, F4a still recommends dual picture-in-picture with your POV full-screen (cuts aren't needed for that).
  - A candidate with personal evidence in both POVs doesn't exist in this footage; that case is covered by tests only.
- **Renders with manual cuts:** offset 0 and −333 ms (cuts at 4 s and 9 s), a 3 s cut into a teammate that starts at 5 s (black 3–5 s, flagged by render QA), and a teammate that ends at 11.5 s (held).
  - At every cut, the preview (540p proxies) matches the render on F−1, F and F+1. The mean grey difference is ≈ 5 on the same frame against 40–138 across the cut, so the cut lands on the same frame.
  - The `audible: silent` check failed because the saved Short's only audio track is muted; the same render without cuts fails the same way.

**Limitations:**
- No vision: "a switch improves the visual narrative" is approximated by HUD evidence only.
- The audio stays on your POV's tracks.
- A teammate's offset changed in the editor reaches the preview after the save refresh, as for dual.
- Pieces shorter than 2.5 s aren't possible.

## D-049 — F5: context-aware meme suggestions (2026-12-14)

**What the moment is (`analysis/context.py`, pure):** each F3 candidate in the clip gets a `MomentContext`: payoff, outcome, the first reaction after it, and categories, each with a confidence, *observed* or *inferred*, a reason and evidence ids.
- Observed: callout banners (CLUTCH → clutch + impressive; ACE / TEAM ACE / FLAWLESS → impressive + celebration), laughter in the transcript (funny communication).
- Outcome only from this recording's own "ROUND WON / LOST". A side-only banner ("ATTACKERS WIN") gives *unknown* and says why: whose side the recorder was on isn't read.
- Inferred, capped low: win + reaction → celebration, loss + exclamation → frustration, loss + laughter → embarrassing failure, exclamation / comms spike within 1.5 s of the payoff → surprise, ≤10 HP then the round ends → unexpected outcome (worded "if the reading is right"), talk burst before the payoff → panic, busy fight → impressive.
- Awkward silence only when comms were scanned *and* there is a transcript, and nothing reacted within 4 s. Missing information never counts as silence.
- Never detected, and listed as such: teammate betrayal, missed opportunity, confusion (they need intent or what should have happened).
- Rejected incidents are ignored.

**Library metadata:** `description`, `emotions` (from the same 14 categories), `transparent` (alpha from ffprobe at import). The Library page edits description and "for moments of…"; with none set, emotions come from tag synonyms (`memes.SYNONYMS`) and the item shows "(from tags)". A meme with neither is listed as unmatched.

**Matching (`memes.py`):**
- Fit = the strongest category the asset is for × that category's confidence (explicit emotions weigh 1.0, tag-derived 0.7). Below 0.25 nothing is suggested; no category → no meme ("a random one could contradict what happened").
- An asset whose emotions contradict a category held at ≥ 0.4 (a celebration meme on a lost round) is left out, with the reason.
- **Unknown licence (empty / unknown / ? / none / n/a) is never suggested** and the notes name those items.
- Repeats rank lower: 0.5 per use in this Short, up to 0.3 for uses in the 10 most recently edited other Shorts.
- Timing: on the reaction if there is one, else 300 ms after the payoff, else mid-moment; 1.2–3 s long. Enter/motion from the category (celebration bounce + pulse, surprise pop + shake, …).
- At most 3 suggested memes per Short, 6 s apart, never over an existing meme.
- A meme without audio gets a matching library SFX if one fits. An opaque image (no alpha) carries a warning.
- Top pick + up to 2 alternatives per moment, each with reasons and evidence ids.

**API:** `POST /projects/{id}/memes/recommend` is read-only. It uses the saved incidents and moments, or builds them in memory (with a note) when not built yet.

**UI (Memes step):** *Suggest memes* lists each moment with its top categories (confidence, observed/inferred, reason), what can't be told from the footage, and the suggestions (▶ preview, *Apply*, *not this* remembered per project in the browser). *Apply* saves a version "before meme suggestion", then adds the meme (and its SFX if ticked) in one `update()` = one undo step, placed with the same free-spot search as a meme added by hand. `memeChoice.ts` is pure and tested.

**Real footage** (scratch copy of the DB, HUD scanned into scratch storage, recordings only read): one moment over the whole clip (defusing, round banner, 4 killfeed rows). Category: *unexpected outcome* 0.45, inferred: this POV's health read 2 while the round ended, "if the reading is right". Outcome *unknown*: the banner names the defenders, not whether the recorder won. The library's only meme (tag "trash" → embarrassing failure) doesn't fit, so nothing is suggested and the card says why. That is the intended behaviour: no meme is better than one that contradicts what happened. Before the scan, the endpoint returned only notes ("HUD not read yet").

**Limitations:** no vision, so "what it shows" and whether a meme suits the scene comes only from the library's words; categories are as good as the HUD reading and transcript; no per-user taste yet (I1).

## D-050 — F6: music and sound suggestions (2026-12-14)

**Mood (`audio_suggest.short_mood`):** from F5's categories (confidence ≥ 0.3), each moment counting its best category per mood: *hype* (clutch, impressive, celebration, unexpected success), *tense* (panic, surprise), *comedic* (funny, embarrassing, awkward silence, unexpected outcome, frustration). No supported category → no mood → no music suggestion, and the notes say why.

**Suggestions (pure, `POST /projects/{id}/audio/recommend`, read-only).** Each one is separate and explained, with evidence ids where they exist:
- **Music:** library tracks with a known licence whose analysed energy (`mood_auto` from C's beat analysis) or emotions / tags fit the mood; ranked lower when used in recent Shorts. The file start is chosen so a beat lands on the strongest payoff. The licence line (licence · attribution · source) is shown. **The creator's music is never replaced silently:** an alternative is marked `requires_confirm`, and the UI asks before replacing.
- **Beat alignment** of the current (analysed) music: a new `source_offset_ms` that puts a beat on the payoff, never negative, with how many switches land on a beat before and after. Switches more than 60 ms off a beat are listed with the shift that fixes them (information + seek; hook boundaries aren't moved for you).
- **Drops:**
  - *comedic drop*: the music cuts out on the payoff of a fail / unexpected outcome / frustration, 1.2 s or up to the reaction (≤ 2.5 s);
  - *silence before a punchline*: 600 ms before to 200 ms into a reaction on a funny / embarrassing / awkward moment.
  
  At most 2, never over an existing drop; marked `needs_music` when there's no music yet.
- **SFX:** library sound effects (known licence) whose emotions fit the moment, on the payoff, at most 3, not within 1.5 s of another SFX.
- **Level / speech clarity:** music level by mood (hype 0.5, tense 0.4, comedic 0.35, calm 0.3). When someone talks (an unmuted mic / comms / speaker / narration track, or transcript captions): ≤ 0.35, ducking on, ducked level ≤ 0.15, and the speaking tracks' labels added to `duck_under` (the default list doesn't include `my_mic`).

**Music drops (`audio.music.drops`, schema `MusicDrop` 0.1–4 s, clip time):**
- `timeline.music_drop_ranges` ↔ `musicDropRanges` map them through the main pass. The render mutes the music there (mix `mute_ranges`, ffmpeg-tested); the preview uses the same mute path (`Mute.byId`).
- Rebase moves / trims / drops them like overlays (`rebase.cases.json`).
- Picking another music keeps them.

**UI (Audio step):** *Suggest audio* shows the mood with its reason, whether speech was found, your music with its licence, the notes, and each suggestion (reason, licence, evidence on hover, ▶, *Apply* / *Replace…*). Apply saves a version first, then one `update()` = one undo step. The Short's drops are listed with remove. `audioChoice.ts` is pure and tested.

**Real footage** (scratch copy, HUD scanned there): mood *comedic* 45% (inferred close call), no music suggested (the library has none, and the notes say so), one drop on the payoff (needs music), no speech (the only track is muted).

**Limitations:**
- Music mood is only beats.py's energy or the creator's words; no genre or key.
- Drops are hard mutes (a comedic cut on purpose); no fades.
- SFX choice depends on library emotions / tags.

## D-051 — G1: story construction (2026-12-14)

Roadmap order: G1 (story) before F7 (proposals), so F7 can bundle a story plan with the meme / audio suggestions.

**`studio/story.py` (pure):** a moment candidate (F3, with the creator's in/out / title when set) plus its context (F5) gives a `StoryPlan`:
- the clip;
- the sections the evidence supports: hook, context, buildup, payoff, punchline, reaction, ending, each *evidence* or *heuristic*, with a reason and evidence ids;
- the hooks that serve them;
- a decision list (what, decision, reason, basis);
- the sections that are missing and why;
- the output length against a target for the mood (hype 12–35 s, comedic 8–25 s, tense 10–30 s, otherwise 10–30 s).

**Rules:**
- **Chronology kept:** only a cold-open teaser plays out of order.
- **Nothing invented:** no reaction section without a comms spike / transcript reaction. The missing list says so, and names unscanned comms.
- **Clip:** F3's edges. Longer than 45 s → cut to 20 s before the payoff … reaction + 2.5 s (heuristic, said).
- **Selective effects: at most one emphasis**, and only when a category is held at ≥ 40 %:
  - *teaser* when the payoff is more than 6 s in (on the reaction for a funny moment, else payoff −1.2 s … +0.8 s; "wait for it…" for fails / funny);
  - *freeze* 0.9 s just before a fail's payoff (only without a teaser);
  - *slowed replay* (0.5×, payoff −1.8 s … +0.4 s) for clutch / impressive / celebration / unexpected success (a teaser may come with it);
  - *slow motion* (0.5× ±0.3 s) for panic / surprise.
  
  Nothing strong → "no effect: it plays as it happened".
- **Fast-forward 2×** over stretches of ≥ 5 s between the context and the payoff with no evidence of any kind. When comms weren't scanned the reason says to check nobody talks there.
- **Loop ending** on unless the Short ends on a reaction (looping would cut it mid-line).

**API:** `POST /projects/{id}/story/suggest` (read-only) returns the best 3 plans (0.5 × event confidence + 0.5 × entertainment ÷ 100, F3 scores 0–100). `moment_candidates()` is now shared by the meme, audio and story suggestions.

**UI (Hooks step, *Story* card):** per plan:
- the sections as a line (heuristic ones greyed, reasons / evidence on hover);
- the decisions with their reasons ("rule of thumb" for heuristics);
- what isn't in the footage;
- checkboxes per part (clip, teaser, freeze, replay, speed changes, loop).

*Apply* saves a version, then one `update()`. A new clip goes through `rebaseClip` (its notes are shown). Ticked kinds replace that kind of hook; the rest of the creator's hooks stay. Hooks without their clip are refused, since they're timed for it. `storyChoice.ts` is pure and tested; `@studio/composition/rebase` is exported for node tests.

**Real footage** (scratch copy):
- One plan: clip 0–14.5 s (edges: 1.5 s before the first event, end of the recording).
- Teaser 12.8–14.5 s first: the payoff (the inferred close call) comes 14 s in. It is the only emphasis, so no freeze.
- Loop on; 16.3 s, inside the comedic 8–25 s.
- Missing: "reaction: … (comms not scanned, no transcript)".

**Limitations:**
- The replay uses the same POV (an alternate-angle replay is G2).
- Buildup/context are spans, not chosen shots.
- Targets are rules of thumb, not learned (I1).

## D-052 — F7: proposals (2026-12-14)

**`studio/proposal.py`:** one editable proposal per strong moment (best 3, ranked like G1), assembled only from what the earlier phases produce. Nothing new is guessed.
- **Header:** the incident summaries with evidence ids, the candidate's strongest evidence, event confidence (F2), entertainment (F3, shown 0–1), mood.
- **Clip + hooks + ending:** the G1 story plan.
- **POV arrangement:** F4's recommendation for the proposal's window, only with more than one recording.
- **Meme:** F5's top match. **Music / beat alignment / drop / SFX / level:** F6. Only the best music is included; alternatives stay in the Audio step.
- **Transition style** for the switches the hooks create, only when the transition is still a plain cut: hype → zoom, comedic → flash, tense → dip.
- **Title** (intro `title_slam`) **only from a banner that was on screen** (CLUTCH, ACE, TEAM ACE, FLAWLESS, THRIFTY). An inferred moment gets no title, and the reason says why.
- **Captions** are never written: the proposal says whether the clip's lines are a transcript (they stay as heard), typed, or missing ("transcribe the comms").
- **Uncertainty**, gathered in one list: the candidate's uncertain notes, the context notes, the story's missing sections, and the meme / audio / POV notes.

Every item is computed on the proposal's clip (the composition rebased to it in memory), so clip times are right once the clip is taken. Items timed on that clip carry `needs_clip`.

**API:** `POST /projects/{id}/proposals` (read-only).

**UI (AI edit step, *Proposals* above the chat):** per proposal, the header, the evidence (collapsed), the items with a checkbox, first reason and warnings (licence, conflicts, reasons on hover), the captions line, and the uncertainty (collapsed). Everything starts ticked except a music change when the Short already has music; replacing it asks first. *Apply* saves a version and applies the ticked items in a safe order (clip → hooks → layout → meme → audio → transition → title) as one `update()`:
- clip-timed items without the clip are refused;
- a drop / alignment without music is refused.

Memes are placed with the same free-spot search as in the Memes step (`memePlacer`, now shared). `proposalChoice.ts` is pure and tested.

**Real footage** (scratch copy): one proposal over 0–14.5 s, mood comedic, event 98 %, entertainment 22 %. Items:
- hooks: teaser 12.8–14.5 s + loop;
- layout: your POV (75 usefulness, wins ties);
- a music drop on the payoff (needs music);
- a flash transition.

No title: the close call is inferred. No meme or music: the library has none that fit, and the uncertainty says so. Captions: "typed, not transcribed".

**Fixed on the way:** F3's entertainment score is 0–100; G1's ranking now divides it by 100 (it was mixing scales).

## D-053 — G2: replay from another POV's angle (2026-12-14)

The editing patterns G2 lists mostly exist already:
- simultaneous dual POV, and full-screen switches main → teammate → main (F4b cuts);
- picture-in-picture (dual pip);
- freeze then replay (hooks).

What was missing is the **alternate-angle replay**, and a sequence proposal that uses it only when it adds something.

**Schema:** `Replay.source_id` (None = the picture as it was). Validated against the sources, for the hooks and every variant. Edit-list pieces carry `source_id` (`timeline.cases.json` regenerated); `replay_key` ↔ `replayKey` name the replay's base video.

**Render:** `pipeline._replay_bases` renders, per alternate replay, a small base video of that recording alone over the replay's clip range (frame-aligned start). It goes through F4b's per-source graph with all pieces from the other POV, so sync offset, black lead-in, held last frame and cleanup are the same code. A dual layout becomes a centre crop inside the replay. The unused main stream goes to `nullsink` (ffmpeg refuses unconnected outputs). Remotion's `RenderBase` plays `replayBases[key]` from its first frame for that piece.

**Preview:** `PreviewBase` draws an alternate replay from that recording's proxy (`drawOther`, same black / held rules), in both the cut and no-cut paths.

**QA (`qa.ts::altReplayQa`):** a replay from a recording with no video; black because it starts later; held because it ends early; sync not verified ("the other angle can be off by a few frames").

**Proposal (F7):** the replay switches angle only when another POV:
- covers the key moment,
- is synced for sure (`sync == "sure"`),
- and shows something of its own (personal HUD, or a line only it saw) within 2.5 s of the payoff (`proposal.alt_angle`).

Otherwise the reason says why it stays: redundant (shared evidence), unverified sync, partial coverage, or one recording.

**Manual:** each replay in the Hooks step has a *from* picker (as shown / another POV) when the Short has more than one recording.

**Tests:**
- `test_pov_cut_frames[alt_angle_replay]` renders a half-speed replay from a teammate that starts 100 ms into it. Every output frame has the right source and frame (black, then teammate frames), and the preview matches the render on the stills.
- QA + edit-list keys in `povcuts.test.ts`; `alt_angle` rules in `test_proposal.py`.

**Real footage** (scratch copy, recordings only read): the real clip with a 0.5× replay of 9–11 s from the teammate. Output 18.6 s (14.55 + 4). A frame inside the replay differs from the replay base by 6 (grey mean: label + encoding) and from your POV at the same moment by 41.6, so it shows the other angle. `audible` fails only because the saved Short's one track is muted (as before).

**Limitations:**
- The replay's audio is the clip's audio as before; the teammate's comms aren't switched in.
- Zoom/punch-ins and speed ramps inside the alternate replay are G3.

## D-054 — G3: evidence-gated effects (2026-12-14)

What G3 lists already exists in parts:
- slow motion and speed ramps, freeze frames, replays (hooks; chosen by G1 with one emphasis at most);
- alternate-angle replays (G2);
- zoom punches (B);
- player identification (roster cards, dual labels, speaker tags);
- transition styles (D).

G3 adds what was missing, each tied to evidence.

**Callout overlay** (`type: "callout"`, text ≤ 24, clip time, `evidence_ids` = where it came from):
- A word slammed in at a moment, drawn by the intro's `TitleSlam` (now exported) through `Callouts`.
- `introOutro.ts::calloutBox` places it with the slam geometry, clear of the crosshairs and the hook label. QA treats it as a text box (overlaps, safe zone).
- Overlays already map / rebase generically, so nothing else changed.
- Checked: drawn y 441–549 against the box's 440 + 109; nothing before its start.

**Proposal effects (F7):**
- *Callout:* only from a banner that was on screen (CLUTCH, ACE, TEAM ACE, FLAWLESS, THRIFTY), at the time of its observation, 1.5 s.
- *Punch-in on the crosshair:* for an observed hype moment, payoff −150 … +600 ms, 1.35×. **Unticked by default** (`Item.default_on`), since the proposal already has its one emphasis. The web resolves "crosshair" to the crosshair box of the POV on screen (`crosshairs`, now exported).

**Editor:** Hooks step: a *Callouts* list (text, times, ▶, remove; evidence on hover) and *+ Callout at playhead*. Transitions: presets Clean (cut), Punchy (zoom 220 ms), Comic (flash 160 ms), Cinematic (dip 420 ms), Hype (whip 260 ms).

**Not done:** "better motion graphics" beyond the slam and the existing components; animated player identification beyond what exists (roster cards at the intro, dual labels). There's nothing to anchor a name to a player on screen without vision.

## D-055 — G4: multi-turn editing with the assistant (2026-12-14)

Before G4, each brief to the assistant (M5) stood alone. The model never saw what it had proposed or what the creator kept. So "make that meme smaller" could only be guessed.

**Model:**
- An `assist_sessions` row is one conversation. An `assist_turns` row is one brief → proposal → decision. Statuses:
  - pending, proposed, failed;
  - accepted, partial (kept indexes stored);
  - rejected;
  - superseded (a new brief came before a decision);
  - undone.
- `POST /projects/{id}/assist` adds the brief as the next turn of the latest session. It starts a new session when asked (`new_session`) or when the latest one was undone. `conversation: false` keeps the old one-off behaviour.

**What the model gets** (`studio/conversation.py`, pure):
- *History:* the last 8 turns. For each: the brief, its summary, the outcome, the kept / left-out / rejected change lines, and the error for failures.
- *Items index:* every addressable item (overlays, freeze frames, replays, speed ramps, audio tracks, POV cuts, music drops) with its current JSON pointer, id, kind, times, label and asset. Each item also carries `added_in_turn`, worked out from the kept `add` / `replace` ops of accepted turns.
- *A rule in the system prompt:* resolve "that / it / the one you added" to an item in the index. If more than one item fits, change nothing and ask in `uncertain`. Don't re-propose what was rejected or left out. Earlier changes are already applied.
- The schema and the rest of the prompt are unchanged.

**Accepting:**
- `POST /composition/patch` takes `turn_id`. The turn must be `proposed`; that is checked before anything is applied, so a turn is accepted once.
- The first accept in a session snapshots "before AI session" and stores its version id on the session. Later accepts snapshot "before AI edit" as before.
- `PATCH /assist/turns/{id}` rejects a turn.
- `POST /assist/sessions/{id}/undo` restores the "before AI session" version. Hand edits made since are undone too. The current state is kept first ("before undoing an AI session"), so nothing is lost. The turns are marked undone.

**Editor:** the AI edit step's assistant is a conversation:
- the turns with their outcome; the open proposal with ticks; earlier changes folded, with left-out ones crossed;
- *Reply*, *New conversation*, and *Undo this conversation* (with a confirm).

**Privacy:** unchanged. Only project text goes to the Claude API, on an explicit send, as the panel says.

**Limits:**
- The model still sees the whole project.json each turn; no truncation beyond the history cap.
- Undo restores a version rather than reverting individual turns. Per-turn revert was left out: changes to the same item by later turns and by hand make inverse patches unreliable.

## D-056 — G5: variants from the evidence (2026-12-14)

M6's hook variants were fixed presets around a "payoff":
- the strongest highlight signal;
- else an emphasised caption word;
- else 70 % into the clip.

They didn't know what happened or why one opening might work better.

**What G5 suggests** (`variants.from_evidence`, pure). It works from the strongest moment candidate (F3) overlapping the clip, ranked as in G1 (half event confidence, half entertainment).

Each approach changes how the story is told: what opens, what is seen twice, what is slowed or skipped. None changes only text or a transition. An approach is offered only when its evidence is there:

| Variant | Hooks | Needs |
|---|---|---|
| Story · teaser / freeze / slow replay / slow-mo / as it happened | G1's plan on the current clip (the clip passed as an evidence edge; a cut-down plan's hooks are shifted back with `rebase._hooks`). Banner title only if a banner was observed. | a candidate |
| Reaction first | cold open of the reaction, no loop | reaction evidence (comms spike / transcript) |
| Other angle replay | 0.5× replay of the payoff from the teammate POV | G2's `alt_angle`: that POV has its own evidence there, synced for sure, full coverage |
| Slow replay | 0.5× replay of the payoff | a payoff, no replay in the story |
| Comedy | "wait for it…" teaser + freeze before the payoff | a funny / fail category held ≥ 40 % |
| Cinematic | 0.4× ramp over the payoff, no loop | a payoff |
| Teaser first | cold open of the payoff | payoff ≥ 2.5 s in, no teaser in the story |
| Fast-paced | the story's 2× fast-forwards over quiet stretches only | quiet stretches |
| Minimal | nothing but the loop decision | — |

**Rules:**
- At most four suggestions, "Minimal" included. The rest are listed as "also possible".
- A variant equal to the current hooks, to a saved variant or to another suggestion is dropped (ids and labels ignored), and the notes say so.
- With no candidate overlapping the clip, the old presets are returned and labelled `basis: "presets"`.
- `why` per variant gives the reasons, evidence ids, output length and the number of effects (`complexity`), so length and editing complexity can be compared.

**API:** `POST /projects/{id}/variants/suggest` adds `basis`, `why` (reasons, evidence ids and output length per variant) and `notes`. `variants` and `payoff` are kept.

**Editor:** the Variants section shows each suggestion's length, number of effects, title and first reason (all reasons on hover). The message says whether the suggestions came from the evidence or are presets.

**Not done:**
- A side-by-side preview: *edit* loads a variant into the one preview, and batch render (M6) renders the selected ones.
- Variants of captions, music, layout (a dual-POV comparison) or the clip itself. `HookVariant` swaps hooks and the title only, and widening it would change the render and batch paths for little gain before user testing.
- Performance feedback per variant (which one did better on the channel) is I-phase work.

## D-057 — H1: export management (2026-12-14)

A render is the **master**:
- 1080×1920 at the project's fps (30 or 60, the source's);
- loudness-normalised AAC, with the true peak checked after encoding (E1);
- validated.

An **export** is made from a finished master and never changes it (`studio/export.py`, job `export`, `api/exports.py`).

**Presets** (`GET /export/presets`):

| Preset | Size | fps | Quality | Audio |
|---|---|---|---|---|
| YouTube Shorts | 1080×1920 | master | stream copy (bit-exact) | copied |
| YouTube Shorts · 30 fps | 1080×1920 | 30 | high (CRF/CQ 17, ≤ 20 Mbit/s) | copied |
| Share · 720p | 720×1280 | 30 | standard (20, ≤ 12 Mbit/s) | copied |
| Preview · 540p | 540×960 | 30 | small (24, ≤ 5 Mbit/s) | AAC 160k, re-measured |

**Custom exports:** width 1080 / 720 / 540, fps 30 / 60 and quality are accepted as overrides; the preset is then recorded as "custom".
- An export never adds frames: 60 fps from a 30 fps master is refused.
- An export never upscales or upsamples the audio.
- "Master" quality with a scale or fps change becomes "high", since a stream copy can't scale.
- Scaling uses lanczos. The encoder is NVENC or x264 as for renders. Re-encoding a master costs one generation of quality, which is why the default YouTube preset copies.

**Loudness:**
- The audio is copied whenever the quality's bitrate allows, so the loudness is the master's to the bit.
- When it must be re-encoded, the true peak is measured again. If AAC pushed it over the ceiling, the audio is turned down by the excess and re-encoded once.

**Validation** (`validate_output` + `loudness_checks`):
- size, fps, codec, pix_fmt, duration (±1 frame of the master), A/V sync, full decode;
- the integrated loudness must equal the master's: ±0.1 LU when copied, ±0.5 LU when re-encoded;
- the true peak must be under the ceiling.
- A failed check marks the export failed. The file is kept and the failing checks are listed.

**Cover:** the frame at `publish.cover_ms` (picked from the render's cover ideas) is written full size as `<name>.cover.jpg`, when the creator ticks it.

**Organised folders:**
- `export_dir` (setting `STUDIO_EXPORT_DIR`, default `<storage>/exports`): `<project-slug>/<YYYY-MM-DD>_<title-slug>[_<variant-slug>]_<preset>[_n].mp4`, where the title is the title bar text if set, else the project's. A number is added rather than overwriting.
- A sidecar `<name>.json` holds the project, variant, render id, preset, settings, checks, loudness and credits.
- The file is written as `.part.mp4` and renamed when complete. Free disk space is checked first, for the master's size.

**History:** `exports` table; `GET /projects/{id}/exports`.
- *Forget* removes the row only.
- *Delete file* also removes the MP4, cover and sidecar, but only inside the export folder; anything else is refused ("delete it by hand").

**Render comparison:** `GET /projects/{id}/renders/compare?a=&b=` (`export.compare`, facts only). It shows:
- variant, time, length (with the difference), file size, average bitrate;
- loudness (flagged when ≥ 0.5 LU apart), true peak;
- warnings, failed checks, encoder, render time;
- same edit or not (composition hash).

The Render step plays both renders next to each other above the table.

**Editor:** an *Export* card in the Render step (preset, cover tick, export the shown render), the export history (status, audio copied / re-encoded, failing checks, file, folder, cover, forget / delete with confirm), and *Compare two renders*.

**Not done:** a 1440p "upscale" preset (it adds nothing), HEVC/AV1, and a per-export loudness target other than the master's (consistency was the requirement).

## D-058 — H2: YouTube uploads, private by default (2026-12-14)

This supersedes D-035 ("YouTube upload is deliberately not built"). The master roadmap asks for it with safeguards. The app now uploads, but only when the creator confirms each upload.

**Connection** (`studio/youtube.py`, `api/youtube.py`):
- The creator brings their own OAuth client: a Google Cloud "Desktop app" client JSON, picked in the Render step.
- Sign-in is the installed-app flow with PKCE (S256) and a `state` check. The loopback redirect goes to this API, `youtube_redirect_base` (default `http://127.0.0.1:8000`) + `/api/youtube/oauth/callback`, and the pending sign-in expires after 15 min.
- Scopes: `youtube.upload` (uploads, thumbnails) and `youtube.readonly` (the channel's name). Analytics scopes will be asked for in I2, when they are needed.
- The client, the refresh token and the access token live in `<storage>/secrets/` (directory 0700, files 0600, written atomically).
  - They are never returned by the API: `/youtube/status` gives only *client present / connected / channel name / quota*.
  - They are never logged or sent to the browser.
  - The callback page shows the channel name only.
- *Disconnect* revokes the token at Google (best effort) and deletes it locally.
- No Google client library: stdlib `urllib` behind a `Transport` that the tests replace with a fake Google.

**Safeguards on an upload** (`POST /renders/{id}/youtube`):
- `confirm: true` is required. The web asks with a final dialog listing the channel, title, visibility, file, tags, cover and the quota it uses.
- The visibility is **private** by default. *Unlisted* / *public* must also be typed (`confirm_visibility` must equal it), or the request is refused.
- Nothing else ever enqueues an upload: no automation, batch or AI path. Only this endpoint creates `youtube_uploads` rows.
- YouTube's limits are checked before sending (title ≤ 100, no `<` `>`, description ≤ 5000 bytes, tags ≤ 500 characters).
- **Quota** is estimated locally per Pacific day (YouTube's reset): 1600 units per upload, 50 per thumbnail. `youtube_daily_quota` defaults to 10000, and an upload that would exceed it gets a 429 before anything is sent. A 403 `quotaExceeded` from YouTube is explained the same way. Units are given back when nothing reached YouTube.
- The same file a second time (already uploading or uploaded) needs `again: true`. The web asks "upload a second copy anyway?".
- Category Gaming (20); `selfDeclaredMadeForKids: false`.
- If YouTube reports a different visibility than requested, that is a warning on the upload.

**Upload** (job `youtube_upload`):
- A resumable upload in 8 MiB chunks of the master render or a finished export of it. The session URI is stored as soon as it opens.
- 5xx and network errors are retried with backoff, asking YouTube how much it has each time.
- Any other failure leaves the upload *failed* with the session kept. *Resume* continues where YouTube stopped, without a new session or new quota. An expired session starts over.
- Progress is stored per chunk.
- The cover (if ticked) is the frame at `publish.cover_ms`, sent through `thumbnails.set`. An unverified channel can't set one: that's a warning, not a failure.
- *Cancel* works while the upload is still queued.

**Editor:**
- The Render step has a *YouTube* card: add the client JSON (with the steps to get one), *Connect*, the channel and quota left, and *Upload…* (prefilled from the upload package), with a choice of file, cover tick and visibility.
- The uploads list shows status / %, warnings, *open in YouTube Studio*, and *resume* / *retry* / *cancel*.

**Tested** against a fake Google: PKCE + state, token files' modes, nothing secret in responses, private by default, typed confirmation, metadata limits, a 503 retried mid-upload, a 403 failure resumed on the same session, the duplicate guard, quota refusal, disconnect + revoke, cover warning (ffmpeg). Not tested against the real API: that needs the creator's own client and channel.

## D-059 — H3: content packaging (2026-12-14)

M6's upload package was a template: the title-bar text + #Shorts, credits, fixed hashtags and agent tags. H3 (`studio/packaging.py`, `GET /projects/{id}/publish/suggestions`, read-only) adds suggestions that say what they rest on. The creator's saved details still win, and the manual title / description / tags fields are unchanged.

**Title ideas.** Each idea names its basis, and an idea never claims more than its basis. Bases:
- *seen on screen*: a banner that was observed (CLUTCH / ACE / TEAM ACE / FLAWLESS / THRIFTY) → "Jett Clutch #Shorts", with the evidence ids;
- *said*: a captioned line of 2–8 words, emphasised lines first, verbatim in quotes, masked when profanity masking is on;
- *your title*: the title bar;
- *roster*: "Jett moment | VALORANT";
- *neutral*: "<project> | VALORANT".

An inferred category (e.g. a lost round with laughter) produces no claim at all. Titles are cut to 100 characters, and `<` `>` are removed.

**Hashtags and tags:**
- *Hashtags:* #Shorts, #VALORANT, up to three agents, the observed banners (#clutch …), and a few tags for observed categories only (#funny for observed funny comms, …). At most 8.
- *Tags:* VALORANT, VALORANT Shorts, gaming, the agents and "<Agent> VALORANT", the banner words, within YouTube's 500 characters.

**Description:**
- the title text;
- "On screen: the CLUTCH banner." (only observed banners);
- the handle;
- credits with licence and source;
- the hashtags.

*Use the suggested description / tags* copies them into the saved details.

**Licence checks** on every credited library asset:
- unknown licence → error (replace it or set its licence);
- a CC BY family licence without an attribution → warning;
- NC → "not for a monetised channel";
- ND → "editing it into a Short may not be allowed";
- the saved description not crediting someone → warning. This is now a whole-word match: a name like "a" no longer counts as credited because "Thanks" contains it.

**Duplicate titles:** the saved title (or the first idea) is compared with:
- other projects' saved / title-bar titles;
- every successful YouTube upload, including earlier uploads from this project.

The comparison lowercases, drops hashtags and punctuation, and uses a difflib ratio ≥ 0.85.

**Claude title ideas** (`POST /projects/{id}/publish/ai-titles`, on click only):
- What is sent is text only, and is returned in `sent` so the creator can see it: project and title-bar text, agents, *observed* facts, captioned lines (masked). Never video or frames; inferred categories stay out.
- The system prompt forbids claiming kills, aces, clutches, wins or outcomes not in the observed facts, and asks for verbatim quotes.
- The replies are cut to fit, masked and checked for duplicates. "#Shorts" is added when missing.
- No credentials → 503 with the sign-in hint.

**Editor:** under *Upload details*:
- idea chips (basis, a ⚠ when similar to another title, reasons on hover);
- *ask Claude for more*;
- hashtags, *use the suggested description / tags*;
- the checks.

The agent-specific tags and cover suggestions already existed (M6, Phase C); they now feed these suggestions.

## D-060 — H4: brand profiles per channel (2026-12-14)

Most of H4 already existed:
- logo with watermark placement, opacity and size (`branding`);
- caption presets, which fix the font and its styling; overrides;
- intro templates: player introduction cards, title slam;
- the outro follow card (logo + handle, animated in);
- transitions; the brand kit (D-034) applied to new projects and on demand;
- presets (D-042).

What was missing was more than one identity and a palette.

**Brand profiles:**
- The `brand_kit` setting now holds `{active, profiles: {id: BrandKit}}`. A kit saved before H4 is read as the one profile "default", with no migration step.
- `BrandKit` gains:
  - `name` (unique, case-insensitive);
  - `palette` (≤ 6 `#RRGGBB[AA]` colours);
  - `intro` / `outro` / `transition`, where `None` = keep the project's own.
- `GET/PUT /brand-kit` keep working on the active profile, so older clients still work.
- `GET/POST /brand-profiles`: create, optionally copying one; `PUT /brand-profiles/{id}`; `POST …/activate`; `DELETE` (never the last one; deleting the active one activates another). At most 20.
- `apply-brand-kit?profile_id=` applies any profile (default: the active one) as one saved step ("before brand kit" version). It now also applies the profile's intro / outro / transition when set.
- New projects start from the active profile.
- Library references (E4) list every profile that uses an item ("Brand profile “X”"), including a transition whoosh. The kit validation checks that sfx exists.

**Editor:**
- The *Brand* page has:
  - profile tabs (★ = active), *new (copy of this)*, rename, *make active*, delete;
  - the palette, with one-click caption fill / emphasis from it;
  - intro (none / player cards / title slam / keep), outro (follow card + its line / none / keep), transition (keep / cut / flash / dip / zoom / whip).
- The Style step offers the profile to apply, and the palette next to the caption colour fields.

**Not done:**
- New fonts: captions use the bundled preset fonts, and adding font files changes the renderer's assets for both preview and render.
- An animated logo sting beyond the existing follow card.
- Tracking which profile a project uses: applying is a one-off copy, like the brand kit always was.

## D-061 — I1–I3: feedback, analytics, preference loop (2026-12-14)

**I1: creator feedback.** Feedback is kept in a local `feedback_events` table (`studio/preferences.py`, `api/preferences.py`). Nothing leaves the machine.

What is recorded:
- **What shipped:** every successful render records `final_choices`: caption preset, layout (+ POV cuts), transition, the music's mood, hook types, pacing (fast-forwards or real time) and output length. Its render id and variant come with it. This captures manual adjustments without tracking each edit. A failure to record never fails a render.
- **Variants:** a variant render counts as `variant used`. Removing a suggested variant counts as `rejected`.
- **Suggestions:** meme suggestions applied / dismissed (their category), a story applied (its emphasis), an assistant turn accepted / partly kept / rejected, a preset applied (its caption style).
- **Ratings:** 1–5 stars on a finished render (Render step); re-rating replaces. A rating weighs that Short's shipped choices from −1 (1★) to +1 (5★).
- `POST /feedback` takes only known kinds and actions, ≤ 4 KB of data.

**The profile** (`profile`, pure). One accepted edit is not a preference:
- Per dimension (hook style, variant approach, caption style, meme categories, layout, transitions, music mood, length bucket, pacing), each value's weight is the sum of its signed events. Rejections count against.
- Each event decays with a 45-day half-life, so old habits fade.
- A preference is *learned* only with ≥ 3 observations and ≥ 60 % of the positive weight. Otherwise it is *not enough yet* or *no clear favourite*.
- Every preference lists its options with weight / shipped / accepted / rejected, and a sentence saying why.

**Inspectable and editable** (*Learned* page, `GET /preferences`):
- pin any value or ignore a dimension (`PUT /preferences/overrides`);
- see the recent observations;
- *forget everything* (`DELETE /feedback`, keeps pins and ignores).

**I3: the loop.** Only *learned* or *pinned* values are used, and only as nudges, with the reason shown:
- the variant approach you usually pick is listed right after the story (never above it), with "you've usually picked this approach";
- memes of the category you usually keep get +0.1 on their fit (a stronger evidence match still wins).

The lengths, captions, layouts and moods appear on the Learned page for the creator to act on. They don't silently change defaults.

**I2: YouTube analytics.** For the creator's own uploads only, and only when they click *Refresh*:
- `videos.list` (statistics) uses the access H2 already has, at 1 unit per 50 videos.
- Retention (average view %, duration, the `audienceWatchRatio` curve over `elapsedVideoTimeRatio`) needs `yt-analytics.readonly`. It is asked for by a separate *Allow retention…* consent (`include_granted_scopes`).
- Snapshots are stored in `video_stats`.

`GET /analytics` lists each Short with its numbers and the edit it shipped with (from its render's final event). **Patterns** (`analytics.patterns`) give, per editing choice and metric, the groups with their sizes and medians:
- A difference is only worded when two groups each have ≥ 3 Shorts and the medians differ ≥ 1.5×. The wording is "in these Shorts … That's a pattern in your videos, not proof the edit caused it".
- Otherwise: "Not enough to say: …" with the group sizes.

**Tested:**
- the profile rules: one event, majority, rejections, decay, pin / ignore, ratings, final choices;
- the API: feedback validation, ratings replace, reset;
- the nudges;
- analytics patterns;
- refresh / report / consent URL against a fake Google.

**Not done:** comments' text and impressions / CTR (not in these scopes), and any automatic change of defaults from the profile.

## D-062 — J1: watched folders → draft projects (2026-12-15)

**What it does.** The creator can name folders (e.g. OBS's output folder) whose new recordings become *draft* projects (`studio/watch.py`, `api/watch.py`, *Watch* page, `studio watch`). Each draft has the file referenced in place and an ingest job queued, exactly as if it had been added by hand.

**Off by default, and bounded.** Watching does nothing until the creator turns it on (`app_settings["watch"].enabled`). A watched folder must resolve under `STUDIO_SOURCE_ROOTS` (the same rule as the file picker), and the home folder itself is refused. Sub-folders are scanned only when asked, at most 3 levels deep, without following symlinked folders.

**Read-only.** Files are only `stat`ed and partially hashed (the D-008 fingerprint, ≤ 3 MiB read). Nothing is written next to them, moved or renamed, so a read-only NTFS mount works.

**Not processing incomplete files.** OBS writes a recording for as long as the match lasts. A file is imported only when:
- its size and mtime were the same on two scans in a row, and
- its mtime is at least `settle_s` (30 s) old.

A file that keeps growing resets its count. Temp names (`.part`, `.tmp`) and hidden files are skipped. A file under `min_bytes` (1 MiB) is listed as ignored, because it's an aborted recording. A settling file that vanishes (an OBS remux renames it) is marked `gone`.

**Not surprising the creator.** Files already in a folder when it is added (mtime before the folder's `added_at`) are listed as `existing` and imported only on request. Turning watching on never floods the project list with a back catalogue.

**Duplicates.** A file is a `duplicate` when:
- media in the studio has the same path, or the same partial hash and size (a copy or a rename, even one added by hand), or
- another watched file with that fingerprint was imported.

It is listed with what it matches and not imported. *Import anyway* exists for the rare case the creator wants a second project.

**When it runs.** The worker scans between jobs, at most every `interval_s` (20 s), and only when enabled. A scan error is logged and never stops the worker. `POST /watch/scan` scans now; with watching off, nothing is imported and settled files show as `ready`.

**Projects.** `Project.origin` is new and nullable, so existing databases get it via ADD COLUMN: None = made by hand, `watch` = draft, `merged` = J2. Drafts carry a *draft* tag in the list. Whether two drafts are one match is J2's job and is never assumed here.

**Metadata.** The ingest job already probes duration, streams, fps and VFR, and the mtime is on the watched-file row. J2 groups on these.

**Tested** (fake byte files with set mtimes; no ingest):
- settling (too young, still growing, then imported);
- pre-existing files;
- copies and hand-added media as duplicates;
- small, temp, hidden and non-video files;
- recursion only when asked;
- vanished files;
- scan without auto-import;
- roots enforced;
- the API.

## D-063 — J2: match-level grouping and rounds (2026-12-15)

**Two questions, kept apart.** *Which recordings are the same match?* is answered across projects (`/match-groups`, *Matches* page). *What happened round by round in this match?* is answered within a project (`/projects/{id}/match`, the Match card on the recording view). Both live in `studio/match.py` (pure) and `api/match.py`.

**Grouping is a suggestion with its evidence.** Two recordings in different projects are suggested together when their time spans overlap by ≥ 50 % of the shorter one. Each span is end = the file's mtime, start = end − duration.

Recordings made back to back (one PC, two matches) overlap by seconds, not halves, so they stay apart. Groups are connected components, so three POVs make one group.

File times are weak evidence. Copying a file or re-saving it changes its mtime, and PC clocks differ. Every group shows this caveat, and its level is:
- **weak** — file times only, or the HUD is unclear.
- **supported** — both recordings were read by F1a, and their match-wide banners line up within 3 s after the time shift: round result, planted / defused / detonated, buy phase. That's ≥ 3 banners and ≥ 60 % of those in the overlapping stretch. A clock correction of up to ±20 s is searched, since teammates' PCs disagree.
- **contradicted** — the banners were compared and < 30 % line up. The UI says the recordings may be different matches and asks again before merging.

Audio similarity was not used. Teammates' game audio differs with position, and comms come through each player's own mix, so it would add cost for a signal F2's sync already provides once POVs share a project.

**Merging is explicit and non-destructive.** `POST /match-groups/merge` moves the recordings of *watched drafts that were never rendered* into the chosen project, where they become teammate POVs through the existing Layout / sync flow. Projects made by hand and projects with renders are never merged away; the creator adds their recordings by hand.

An emptied draft is marked `merged` and hidden from the list (`?include_merged=true` shows it); it is never deleted. If it had an edit, the edit is kept as a labelled version first. *Not the same match* dismisses a group by its set of recordings, and a new recording makes a new group.

**Rounds come only from what was on screen.** A BUY PHASE banner starts a round. A result banner ends it (+6 s for the banner itself, never past the next buy phase). Without a result banner, the round ends at the next buy phase and says "no result banner read". Two results in a row open a round at the previous end ("buy phase not read"). A recording that starts mid-round begins at "recording start".

Rejected readings are ignored and corrected ones use the creator's value. Round numbers count within the recording: the match's own numbers and score aren't read, so they aren't claimed. Incidents and moments are placed into rounds by start time (rejected ones left out), and the three best moments by F3's entertainment score are listed with their round.

**Tested:**
- rounds: normal, missed result, mid-round start, rejected / corrected readings, no HUD, no overlaps;
- placing items into rounds;
- grouping: back-to-back recordings kept apart, overlap alone = weak, banners lining up with a 4 s clock skew = supported, the same times with different banners = contradicted (the misleading case), same-project and dismissed groups, three POVs;
- the API: groups, merge refused for hand-made projects, media moved, draft hidden, dismiss, timeline without HUD.

## D-064 — J3: the production pipeline (2026-12-15)

**What it is.** A per-project run of the existing steps, in order (`studio/pipeline.py`, `api/pipeline.py`, *Pipeline* page, Pipeline card on the project page). Nothing is decided here that a builder doesn't already decide. The steps call the same jobs and the same route functions the editor uses, so the pipeline and the editor can't drift apart.

| step | what runs | default | notes |
|---|---|---|---|
| ingest | waits for ingest jobs | auto (fixed) | fails the run if a recording can't be ingested |
| draft_edit | `compose.default_composition` | auto | **only when the project has no edit** |
| analyse | `analyse` job per unread recording | auto | optional |
| highlights | `highlights` job on the main recording | auto | optional |
| moments | incidents + moment candidates (F2/F3) | auto | |
| clip | the best candidate's clip | review | **only on the pipeline's own untouched draft**; a version is kept first |
| transcribe | `transcribe` job on labelled comms / mic tracks | auto | optional; skipped with a reason when no track is labelled |
| proposals | F7 proposals (read-only) | auto | summary; accept items in the AI edit step |
| variants | G5 variants (read-only) | auto | summary; add them in the Hooks step |
| render | `services.queue_render` | review | the render's QA warnings are in the step summary |
| package | H3 suggestions (read-only) | auto | titles, hashtag count, checks |
| publish | — | always the creator's | the run ends with a *handoff*: upload from the Render step (H2, private by default, confirmed) |

**Modes.** `auto`, `review` ("wait for me": the run pauses until the creator runs or skips the step) or `off`. They are saved in `app_settings["pipeline"]` and can be overridden for a single run. `ingest` can only be auto, and `publish` can never be anything but the creator's: a config that tries is refused.

**Never replacing the creator's work.** The draft edit is created only when the project has none. The clip step rewrites the edit only if the project still holds the exact edit the pipeline made: it stores the edit's hash, and one change by the creator makes it decline with a reason. It snapshots a version first. Proposals, variants and the package are read-only summaries that point to where they're accepted.

**Failures.** Optional steps (HUD read, comms signals, captions) can fail without stopping the run. Later steps then say what's missing, as they already do. A required step failing stops the run. *Retry* re-runs that step and continues, and *skip* moves past it.

**Advancing.** The run is a state machine in `pipeline_runs.steps`, advanced:
- after every job of the project finishes or fails (`runner._after`),
- between jobs (`_idle_tasks` → `pipeline.tick`),
- when the creator acts.

Writes are compare-and-set on `rev`, so the API and the worker never both start the same step. A step claimed by an advance that then died is released after 10 minutes. One active run per project, and *Cancel* cancels its queued jobs.

**Resources.** Pipeline jobs are enqueued at priority −5 (`Job.priority`, J4). With one worker running one job at a time, automation never competes with a render or a chat turn the creator started; it simply waits behind them. A run starts on a watched import only when *Start a run for each recording imported from a watched folder* is on (off by default).

**Not automated:**
- choosing between proposals or variants (creative choices stay with the creator);
- adding teammate POVs to the edit after a J2 merge (the existing Layout / sync flow);
- uploading.

**Tested** (stub job handlers through the real worker loop, real builders):
- a full run that pauses at the clip and the render, renders only after approval, and ends with a handoff;
- fixed modes;
- an existing edit never replaced;
- the clip moved on the pipeline's own draft, with a version kept;
- an optional failure continuing, a required one stopping, then retry;
- captions skipped without labelled tracks;
- job priority order;
- one active run, and cancel;
- runs on watched imports only when enabled;
- the API.

## D-065 — J4 + J5: resources, cancellation, priorities, diagnostics (2026-12-15)

**Measure, don't guess** (`studio/resources.py`):
- **RAM** comes from `/proc/meminfo` (MemAvailable).
- **GPU** comes from `nvidia-smi` (name, VRAM used / total, utilisation, temperature; 3 s timeout).
- **CPU** is the core count and load average. **Disk** is the free space where storage and exports live, compared with `STUDIO_MIN_FREE_BYTES`.

What can't be measured here (no NVIDIA driver, not Linux) is reported as *unknown* with the reason, never as zero. `GET /system` measures on each request; there is no background sampler.

**GPU concurrency.** One worker runs one job at a time (M0). So renders (NVENC + Remotion), captions (Whisper) and OCR never share the 8 GB of VRAM; this is still the only measured setup. The worker writes a heartbeat (`app_settings["worker"]`, at most every 10 s, with recently seen worker ids). Diagnostics use it to say:
- "no worker is running" (jobs would wait);
- "two workers are running" (heavy GPU jobs could then overlap).

Nothing schedules around VRAM beyond that, because no measurement has shown a need.

**Priorities.** `Job.priority` is new and nullable (missing = 0). Higher runs first, then FIFO:
- assistant turns: +10 (the creator is waiting on the chat);
- everything else: 0;
- pipeline work: −5 (J3).

Queued jobs can be moved up or down (`POST /jobs/{id}/priority`, −20..20). The order changes only for mixed priorities, so existing FIFO behaviour holds.

**Cancelling running jobs.** `POST /jobs/{id}/cancel` cancels a queued job at once. For a running job it sets `cancel_requested`. The job's next progress report (`JobContext.progress`, which already writes the heartbeat) raises `JobCancelled`, a `BaseException`, so handlers' `except Exception` cleanup doesn't log it as a failure. The FFmpeg / Remotion runners already stop their child process on any exception.

What the job was making is set to a clear state:
- a render or export becomes *cancelled*;
- an ingest's asset gets "ingest cancelled: retry its job";
- a started YouTube upload becomes *failed: cancelled while uploading*, so H2's Retry resumes the same session. One that never started is cancelled and its quota returned.

A job that reports no progress finishes first; the UI says "stopping…". Retry clears the flag. Resume after interruption is unchanged: Ctrl-C / SIGTERM requeue, and the worker recovers orphans at start.

**Cleanup only of what rebuilds itself.** Four categories, each listed before anything is deleted:
- `work` — extracts and scratch, which renders and captions re-extract;
- `cache` — the Remotion bundle cache;
- `cli` — headless render scratch;
- `orphans` — project folders with no project row.

Safety rules:
- Projects with a queued or running job are skipped. The cache is skipped while any job is queued or running.
- Deleting needs the plan's token, a hash of paths + sizes, so what is deleted is what was shown.
- Paths are resolved and must stay inside the storage folder.

Proxies, renders, exports, copied sources, the library, models and referenced originals are never offered. Deleting those is a creative decision that belongs to their own pages. `GET /system/storage` shows bytes per kind and the largest projects.

**Diagnostics** (`studio/diagnostics.py`, *System* page). It reports:
- the worker and queue: running / queued, oldest waiting, running jobs without a heartbeat for 5 min;
- per job type over N days: counts by outcome, failure rate, median / p95 duration, the last failure's first line;
- engines: ffmpeg, encoder (NVENC or x264), node, faster-whisper (+ downloaded models), RapidOCR, Claude (SDK + whether a key is set), YouTube (connected?), TTS. "Visual gameplay model: none" is listed as such (D-044);
- caches: HUD analysis runs and observations, renderer cache size;
- render health over the last 20: failure rate, renders that finished without validating, QA warnings by check.

**Logs without private content.** `GET /system/report` is a downloadable JSON with the above plus non-secret settings and versions. It holds no transcript, chat or titles, and secrets only as *set / not set*. Free text (job errors, paths) goes through `redact`:
- bearer / Google / Anthropic tokens and `key=` / `token=` values are masked;
- e-mails become `<email>`;
- the storage path becomes `<storage>` and the home folder `~`;
- other absolute paths (the creator's recordings) are cut to their file name. URLs are left alone.

**Offline renders.** `scripts/render.mjs` honours `REMOTION_BROWSER_EXECUTABLE` (a pre-installed Chrome / headless shell), so a machine or image without internet can render.

**Tested:**
- `nvidia-smi` and meminfo parsing, unknowns not invented;
- cleanup: only rebuildable files, busy projects skipped, folder kept, stale token refused, orphans, unknown categories;
- storage usage;
- a running job cancelled at its next progress report, with its render marked cancelled;
- queued cancel, priorities and their bounds, retry clearing the flag;
- redaction of tokens, e-mails, recordings' paths, home and storage (URLs kept);
- job stats;
- worker heartbeat notes;
- render health;
- the overview / report / cleanup API without leaking a set API key or a token in an error.

## D-066 — F7 finished: variants with their own POV, music and memes; promote (2026-12-15)

Until now a variant (M6, G5) changed only the hooks and the title. F7 asked for variants that differ in POV, music and memes too, and for a way to make one of them the main edit.

**Schema.** `HookVariant` gets four optional fields. Unset means "the Short's own", so existing project.json files are unchanged.
- `layout`: a whole `Layout` (POV cuts, dual POV, crops). `None` = the Short's layout.
- `music_mode`: `keep` | `set` | `off`, with `music` set only for `set`. Three states because "no music" and "the Short's music" are both real choices.
- `memes`: `None` = the Short's memes; a list (`[]` included) replaces the Short's meme overlays only. Every other overlay (chat cards, zooms, callouts, blur, SFX) stays. The new memes go where the first old one was, so a round trip keeps the order.
- `Composition.with_variant` applies them. That is the render path, so render = what the variant says.
- A variant that changes any of these is validated as rendered: the applied composition goes through the full `Composition` validation (sources, POV cut rules, dual second POV, unique overlay ids). `validate_for_project` also checks that its music / meme assets exist.

**Rebase.** A variant's own POV cuts, memes and music (start + drops) move with the clip exactly like the Short's. This is `rebase.py` ↔ `rebase.ts`, both refactored to shared `_overlays` / `_music` helpers. Notes carry `variant`, and `rebase.cases.json` has a variant with all three.

**Suggestions** (`variants.dress`, called from `from_evidence`). Only from what exists:
- *POV*: the F4 recommendation for this clip. The story's hooks are told from the recommended layout: "Both POVs" for dual, "<name> POV" for a teammate throughout, "POV switches" for F4b's suggested cuts on a single-POV layout. There is a variant only when the recommendation differs from the current layout. It is validated first (a suggestion that would break the 2.5 s piece rule is left out with a note). Its reasons are the recommendation's, and its evidence ids are the personal / unique evidence it rests on. It goes right after the story.
- *Music*:
  - cinematic gets a track for the mood the evidence supports (`audio_suggest.short_mood`);
  - comedy gets a comedic one;
  - the ranking is F6's (`rank_music`, factored out): licensed tracks only, repeats across Shorts ranked lower, never the track already on the Short;
  - an analysed track starts so a beat lands on the payoff, measured through the variant's own edit list;
  - minimal turns the music off when the Short has some.
- *Memes*: comedy gets the best F5 meme for the moment (licence gate, repeats, spacing, never over an existing meme), added to the Short's own memes. Cinematic and minimal have none when the Short has some.
- No library or no evidence → hooks-only variants, as before.
- Duplicates are now judged on hooks + POV + music + memes, so a POV variant with the story's hooks is not "the same as the story".
- `why[id].changes` lists what each variant changes. The pipeline's variants step shows it.

**Promote** (`Composition.promote`, `POST /projects/{id}/variants/{vid}/promote`).
- The variant's hooks, title, POV, music and memes become the main edit. The other variants stay.
- The edit before is saved as a version labelled "before promoting variant “X”". By default (`keep_previous`) it is also kept as the variant "Previous main", with its layout, music (or off) and memes spelled out, so promoting that one restores the edit exactly. Tested as a round trip.
- With 6 variants, "Previous main" takes the promoted one's slot.
- `base_hash` guards against promoting over an edit that changed since.
- The result is validated for the project before saving.
- Web: *promote* asks first and says what will change and how to go back. Variants show what they change ("POV: both (picture-in-picture …)", "own music", "no memes"); `variantChoice.ts` is pure and tested.

**Not done here** (done in D-067 for POV and music): the Variants list edited only a variant's hooks in place.

## D-067 — Variants: POV and music edited directly (2026-12-15)

D-066 left a variant's POV and music editable only by promoting it. Each variant row now has **POV & music**, which opens two selects. A change is one `update()` (one undo step) on that variant only; the Short is untouched.
- **POV**: same as the Short · copy the layout above (whatever the Layout step has: switches, dual, crops) · your POV only · a teammate throughout · both POVs stacked / picture-in-picture with a teammate. A variant with its own switches shows them as "its own N switches".
  - Only the POV part changes: crops, labels and HUD panels come from the variant's layout, or the Short's.
  - "A teammate throughout" is disabled with the reason when the clip is too short for a POV piece (`povCutProblems`, the schema's own rule).
- **Music**: same as the Short · copy the music above (track, timing, drops) · no music · any library track (licence shown, carried into `licence_note`).
  - A library track starts at the file's beginning with its analysed beat grid.
  - Picking the Short's own track keeps its timing and drops. Beat-aligning a different track stays in the Audio step (promote, align, promote back).
- Pure and tested: `variantChoice.ts` (`povOptions / povValue / setVariantPov`, `musicOptions / musicValue / setVariantMusic`). The server validates the result as rendered (D-066).
- Tags and the promote dialog use the editor's POV names (`povName`).

Still promote-only: a variant's memes.

## D-068 — Variants edited on their own: memes, music, levels, and a music end time (2026-12-15)

D-067 let a variant pick a POV and a track from its row. D-068 makes a variant a complete version: everything it owns can be edited, previewed and rendered without promoting it, and the Short never changes.

**What a variant owns.**
- Hooks, title text, `layout` (POV), `music_mode` / `music`, `memes`.
- New: `ducking`, the music level / ducking settings. `None` inherits the Short's settings; set, it replaces them as a whole.
- Everything else (captions, roster, chat cards, zooms, callouts, blur, SFX, source tracks, loudness, branding, intro / outro, transition) is the Short's.

**One definition in two languages.**
- `packages/composition/src/variant.ts::withVariant` = `Composition.with_variant`.
- `variant.cases.json`, written by `tests/test_variant_parity.py`, pins both on variants with nothing / a title / everything / music off / levels only, and on a Short without memes.

**Edit this variant** (web).
- *edit variant* in the Variants list, or the *Editing* selector under the preview, puts the editor on a variant:
  - the preview shows the variant as it renders (`withVariant`); the preview payload is fetched with `?variant_id=`, so music, levels and assets only that variant uses are loaded;
  - Hooks, Layout, Memes and Audio are the existing panels, unchanged;
  - their `update` goes through `writeVariantEdit(short, id, edited)`, which writes what changed into that variant only (memes as a list, music as `set` / `off`, levels, POV, hooks, title).
- It refuses, with a message, any change to something the variant doesn't own (a source track's gain, a chat card, loudness…). The Short and the other variants stay as they are.
- Each edit is one `update()`, so undo / redo work as everywhere else.
- Steps that only edit the Short are disabled while a variant is being edited.
- Server-side helpers answer for the variant with `?variant_id=`: meme suggestions (spacing against the variant's memes), audio suggestions (the beat on the payoff through the variant's own edit list, F6's ranking and `align_offset`, no second beat detector), and music analysis (the variant's track).
- *Use the Short's: memes / music / music levels / POV / title* sets that part back to inherited.
- Licence notes are kept on copy, and the Music step now fills `licence_note` from the library item (licence · attribution) when a track is picked.

**Promote** carries `ducking` both ways. "Previous main" now holds the Short's levels too, so promoting it back restores hooks, POV, music (licence included), levels and title exactly. The renderer draws one layer per overlay type, so the overlay order that matters (within each type) is kept exactly. Memes that were interleaved with other overlays in the list come back grouped where the first one was, which renders the same (tested).

**Verified on renders.** `test_variant_music_renders_as_set_and_never_leaks` renders the Short and three variants through the worker and measures them with ffmpeg band-pass RMS:
- the variant's track starts at its source offset: the file's first 2 s, a 3000 Hz tone, isn't heard; 1500 Hz is;
- its drop is silent, at least 25 dB under the music, the AAC floor;
- the music returns after the drop;
- 0.9 vs 0.3 music level differ by 9.5 ± 2 dB, measured against the game tone in the same file;
- the Short and a hooks-only variant have no trace of the track.

It also checks that the variant's preview payload has its music, level and meme asset and the Short's doesn't.

**Music end time** (`audio.music.end_ms`, separate commit; for the Short and for a variant's own track). The Music step names every clock it shows:

| Field | Clock | Meaning |
|---|---|---|
| `start_ms` — *Starts in the Short at* | clip time | where the music comes in |
| `source_offset_ms` — *Start into the music file* | file time | how far into the file it starts playing |
| `end_ms` — *Stops* | clip time | where it stops; `null` = *end of the Short* |
| `fade_in_ms` / `fade_out_ms` | lengths | the fade-in starts at `start_ms`; the fade-out **ends** at `end_ms` (or at the Short's end) |
| `drops[]` | clip time | silences inside the music |

- `end_ms` must be after `start_ms` (schema). Like an sfx's end it goes through the edit list with `mapTime(end, "end")` (`timeline.music_span` ↔ `musicSpan`, pinned in `timeline.cases.json`): a freeze or replay before it pushes it later.
- Absent = exactly the old behaviour: the mix graph is byte-identical (`test_without_an_end_the_mix_is_exactly_as_before`), and the fade-out still ends with the Short.
- Render: the music `MixTrack` gets `length_ms = end − start` (output time) and `fade_out_end_ms`, so `afade=out` sits on its last `fade_out_ms` and then it is padded silent. Preview: the payload's `endMs` bounds the music `<Audio>` the same way as an sfx's end.
- Rebase moves `end_ms` with the clip; an end at or before the new start becomes `null` with a "dropped" note (`rebase.cases.json`, both languages).
- Measured with ffmpeg on the rendered mix: silent before the start, playing, fading in the last second, silent (< −80 dB) from the end to the Short's end.

**Known limitations.**
- Variant Audio mode still shows the source-track controls (game / voice / mic gains). A variant can't own them, so changing one is refused with the message above. They aren't hidden or disabled.
- The preview does not play music fades (fade-in, fade-out, the fade to an end time; as before D-068). The render does, so a fade is heard only in a rendered file.
- Promotion can group interleaved memes. If the Short's overlay list mixes memes with other overlay types, the memes come back together where the first one was, after a promote and its "Previous main" restore. The rendered output is unchanged, because the renderer draws one layer per overlay type and the order within each type is kept (`test_variant_parity.py` promote round trip).

**Test fixture (found while monitoring the PR).** `test_encode_peak_safe_single_pass_when_fine` failed intermittently in CI. `speech_720p30_3a.mkv`'s game track came from an unseeded `anoisesrc`, so every fixture generation made different noise. With the mix limited to exactly −1 dBTP, 6 of 16 realisations measured −0.9 / −0.8 dBTP after AAC. That's over the 0.05 dB tolerance, so `encode_peak_safe` correctly took a second pass (ending at −1.3 dBTP) and the single-pass assertion failed. The noise is now seeded (`speech_fixture.NOISE_SEED`, audio bit-identical across generations). The test asserts the premise (one encode lands within the target) separately from the code under test. The tolerance, ceiling and pass assertions are unchanged.

## D-069 — Real-world validation and stabilisation; D-069A: development side (2026-12-15)

D-069 is split. **D-069A** (this entry) is the audit and fixes that can be checked in the sandbox:
no GPU, no OBS, synthetic recordings. **D-069B** is the creator's manual run on real footage and
hardware (`docs/D-069B-manual-checklist.md`). D-069B is **pending**. No new features: only
problems found by reading the code or reproducing them, each fixed with a test.

**Checked and already fine (no change):**
- Cancelling a render during the overlay stage stops Remotion and its Chrome / compositor
  children: none left after 0.5 s, verified with a real render.
- Outputs are atomic: extracts and the final MP4 are written to `.part` files and renamed.
- Job retry / cancel, priorities, worker heartbeat (flags a second worker).
- Free-disk check before every job (and an estimate before extracts), resource snapshot (RAM,
  GPU via nvidia-smi, CPU, disk), token-checked cleanup of rebuildable files.
- Editing a variant never changes the Short (D-068 tests). Composition validation rejects a bad
  save before writing. Versions are taken before bulk changes.

**Found and fixed:**
1. **Render / export rows out of step with their job.** A render job gets one attempt, so after a
   worker crash `recover_orphans` failed the job but its render stayed "running" forever. A
   failure before the handler ran (e.g. the free-disk check) left it "queued". Retry and Ctrl-C
   requeue didn't put it back to "queued". `queue._outputs_follow` now moves Render / Export rows
   with the job on fail, requeue, orphan recovery and retry. Succeeded / cancelled rows and a
   handler's own failure report are never overwritten.
2. **Scratch left behind.** A failed or cancelled render left `base.mp4`, `mix.wav` and
   `premix.wav` (11 MB on the tiny fixture; hundreds of MB expected on real 1080×1920 footage,
   not measured) in `work/render-<id>`. A successful one leaked `replay_*.mp4` and `logo.*`.
   `pipeline.clean_scratch` removes exactly the render's own files (`SCRATCH_FILES` /
   `SCRATCH_GLOBS`; a `--work` folder the creator chose is never emptied of anything else;
   `--keep-work` keeps them), plus the partial `.part.mp4`, on success, failure and cancel. The
   worker removes the empty folder. A cancelled export no longer leaves `.part.mp4` / `.fix.mp4`
   in the export folder, and a failed export records its error.
3. **Failure reports.** A failed render recorded only `{"error"}`. The report now has `stage`
   (setup / extract / base / mix / overlay / mux / validate), `encoder`, `timings_s` of the
   stages that finished, `kind`, and a one-line `hint` for a full disk, an NVENC failure or the
   system running out of memory (`pipeline.failure_hint`, read from ffmpeg's stderr, never its
   command line). The Render step shows them above the error.
4. **NVENC failing at encode time.** `detect_h264_encoder` is cached per worker process. NVENC
   taken by OBS / Discord / a game after the worker started (or VRAM running out, or a driver
   reset) therefore failed every later encode until a restart. `encoder.run_encode` runs the
   encode and, only when ffmpeg's stderr says NVENC itself failed (`NVENC_FAILURE`), runs that
   step again on libx264. A broken input is not retried, and a cancel never is. Used by the
   render's extract / base / replay bases, ingest's proxy and extract, and exports. The render
   report records `encoder_fallback`. Tested with real ffmpeg messages, and with a real failed
   NVENC encode in the GPU-less sandbox (a real render falls back and passes validation). **Not
   tested on a physical GPU** (D-069B §4–5).
5. **Tests could reach the real storage.** Only tests that asked for the `storage` fixture were
   isolated. Any other test read the developer's shell and `.env`, which on the dev laptop point
   at the real projects and may hold `ANTHROPIC_API_KEY`. No current test escaped (checked: no
   `storage/` appeared after full runs), but nothing prevented it. An autouse fixture gives every
   test a throwaway storage / database / export folder and no API key, masking `.env`.

**New integration coverage.** `test_e2e_two_pov.py` runs the whole chain with real processes
(ffmpeg, RapidOCR, Remotion; no stubs) through the API and the worker, on two recordings of one
generated match. The teammate's OBS started 1.5 s later. The chain is import → audio sync → HUD
evidence → incidents → moments → POV recommendation → a variant from both angles → render of the
Short and the variant → validation → publish package. It checks:
- the offset's sign and size (−1500 ms = other's time − main time);
- each HUD fact merged across POVs on the main clock although 1.5 s apart in the files, with no
  contradictions;
- the teammate's recording boundary reported as a coverage gap;
- the variant's preview carrying the other POV while the Short's doesn't;
- every validation check on both renders;
- the recordings byte-identical with the same mtime, nothing written next to them;
- no render scratch left.

Existing tests already cover the rest: M3 (speaker files, transcription), J3 (pipeline
orchestration with stubbed steps), D-066..D-068 (variants, music, parity) and the
POV / cuts / replay frame-parity tests.

**Not done, on purpose:**
- **VRAM-aware render concurrency.** The worker runs one job at a time and a render's stages run
  one after another, so there's no concurrency to budget. Remotion's own tab count is already a
  setting (`STUDIO_RENDER_CONCURRENCY`).
- **JSON logs.** Every ffmpeg / renderer command is logged in full with the job id. The render
  report now carries the stage, encoder, timings and hint. The System page's diagnostic report
  is redacted. A log format change wouldn't add information.
- **Drift-aware sync.** It would be a new feature. Whether long recordings drift is measured in
  D-069B §3 first.

**Known limitations (sandbox-only evidence):**
- GPU behaviour (NVENC sessions, VRAM use, cancelling an NVENC encode) is only reasoned about
  and simulated here. D-069B §4–5 measures it.
- Sync uses one constant offset per recording. Drift over long recordings is unmeasured
  (D-069B §3).
- Real OBS files (VFR, remux, track titles from a real OBS) were only exercised through earlier
  phases' fixtures (D-069B §1).
- In this sandbox, three transcription tests can't download their model (network) and four
  tests depend on the container's ffmpeg 6.1 (one loudness floor, three POV-cut frame tests).
  They pass in CI.

### D-069B Run 1 — on the creator's machine (2026-12-19)

The full results, commands and the Run 2 (OBS) plan are in `docs/D-069B-manual-checklist.md`, *Run 1*.

**Setup.** HP OMEN Transcend 14, RTX 4060 Laptop (8188 MiB), driver 595.112.07, FFmpeg 8.0.1, Linux. Three MP4s already on the machine; two of them turned out to be two POVs of one VALORANT round, both screen captures of replays. No OBS MKVs. Every scenario ran on its own throwaway storage + database.
- The first NVENC / libx264 renders and the three cancels came from an earlier, uncommitted scratch script.
- Tests A / B, recovery, the contention proxy and the profiling came from the committed `scripts/d069b_run.py`.
- The real `studio.db` was opened read-only twice, never written.
- Test B's scratch storage was kept, to watch its render.

**Isolation, fixed after review.** During Run 1 the script refused only an unset or exactly-the-repo storage; it didn't check where the database was. It now resolves the storage and database through the app's own settings (environment, then `.env`) before anything can open a database. It requires a new or empty storage away from the real one, and a SQLite file inside it; everything else fails closed (`tests/test_d069b_script.py`). A failed `recover` run stops only the workers it started. Run 1 wasn't affected: the real database's modification time never changed.

**Passed:**
- `make test` on the GPU machine: 587 + 1 skipped / 106 / 42.

**Partial:** a 13.5 s Short instead of 30 s; the round banner merged across POVs, the killfeed rows didn't; the recordings were read in place but weren't OBS recordings.
- NVENC render: 41.2 s on a 13.5 s dual Short, 290 MB VRAM peak.
- libx264 forced: 54.2 s.
- An OBS-like second NVENC session alongside: still NVENC, no fallback, 46.3 s.
- Cancel at extract / base / overlay: 1.2 / 1.5 / 0.9 s, nothing left, VRAM back to idle.
- Ctrl-C and SIGKILL of a real worker at extract / base / overlay: queued → succeeded, and failed / interrupted → retry → succeeded, with no orphaned ffmpeg / renderer.
- Genuine dual POV: audio sync +320 ms vs replay clock +317 ms. The round banner became one fact seen by both POVs. In the render it resolves on the same frame in both halves.
- Integrity, checked three times. Recordings: size, mtime and full SHA-256 unchanged. Real `studio.db`: modification time unchanged (checked by mtime only).

**Warnings.** The four "warnings" first reported for the dual render were never raised. The run's summary script listed every warning-*level* check (`Check.warning` = a failure that doesn't fail the render) instead of the failed ones. Single-POV renders of each clip, and the dual render at offset 0 and at +320 ms, pass audible / av_sync / black_frames / frozen_gameplay. An independent ffmpeg measurement at stricter settings agrees. No app change; no threshold changed.

**Profiled, not changed.** The overlay stage is ~75 % of a render. It plateaus at ~8 Remotion tabs (29 s for 405 frames), with the CPU 67 % busy, so a serial step is the likely limit. Optimising it is a later task, because it must keep preview / render parity.

**Not tested (needs OBS / Windows / a person):** OBS MKV import and Watch while recording, two-PC clock skew and drift, contention with real OBS and with VALORANT, phone viewing, captions / music / memes, the full production and J3 runs, diagnostics. D-069B stays **open** until Run 2.
