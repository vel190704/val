# D-069B: manual validation on real hardware and footage

D-069A stabilised what can be checked in a sandbox: no GPU, no OBS, synthetic recordings (see
`docs/decisions.md`, D-069). This checklist covers everything that needs **real VALORANT
recordings, a real NVIDIA GPU and real OBS files**. Run it on the creator's machine (HP OMEN
Transcend 14: RTX 4060 Laptop 8 GB, 16 GB RAM, FFmpeg 8.0.1). Tick each box (`[~]` = partial), and write the
measured value where there's a blank. Anything that fails goes in *Findings* at the end, with
its steps.

Nothing here uploads anything. YouTube stays disconnected for the whole run.

---

## Run 1 — 2026-12-19, on the creator's machine (results)

**Setup.**
- Hardware and software: HP OMEN Transcend 14, NVIDIA RTX 4060 Laptop GPU (8188 MiB VRAM), driver 595.112.07, FFmpeg 8.0.1, Ubuntu (Linux). 9.7 GB free disk before the run.
- Code: branch `claude/festive-thompson-sukt3x` at D-069A (`91bdb55`), not yet merged to `main`.
- Storage: every scenario ran on its own throwaway storage + database (`STUDIO_STORAGE_DIR` in the session scratchpad). Each was deleted after its scenario, except **test B's, which was kept on purpose** so its dual render could be watched. The real `studio.db` was opened **read-only, twice**, to find the recordings (`file:…?mode=ro`), and never written.
- Isolation: during Run 1 the script only refused an unset `STUDIO_STORAGE_DIR` or exactly the repo's `storage/`; it didn't check the database location. That gap was found in review and closed afterwards (*Reproducing*). Run 1 wasn't affected: the real database's modification time never changed.
- Recordings: no OBS MKVs were available. The run used three MP4s already on the machine:

| | Size | Video | Audio | What it is |
|---|---|---|---|---|
| **A** | 5.1 MB | 1280×720, 30 fps CFR, 14.5 s | 1 stereo track, no title | screen capture of a VALORANT replay (a player's control bar is burned into the picture) |
| **B** | 3.3 MB | 848×478, 30 fps CFR, 14.5 s | 1 stereo track, no title | the **same round** from a teammate's POV, also a replay capture (see test B) |
| **C** | 7.3 MB | 1280×720, 30 fps CFR, 21.3 s | 1 stereo track, no title | another clip, messaging-app re-encode |

The first render pass assumed A and B were unrelated; test B showed they are two POVs of one round, 317–320 ms apart. Two drivers were used, both with the in-process API and real ffmpeg / Remotion / RapidOCR:
- an **earlier scratch script** (not committed): the first NVENC / libx264 renders (41.2 / 54.2 s) and the three cancellation tests. Same steps, but its summary had the warnings mistake described below;
- the **committed `scripts/d069b_run.py`** (a real `studio worker` subprocess for recovery): tests A and B, worker recovery, the second-NVENC-session proxy and the profiling. See *Reproducing*.

### Passed

**Automated tests (§0)** on this machine, real GPU. `make test` exit 0:
- backend: 587 passed, 1 skipped;
- composition: 106 passed;
- web: 42 passed.

**Renders (§4).** A as main POV + B as second POV, dual POV, offset 0, clip 0.5–14.0 s (13.5 s):

| | NVENC (auto-detected) | `STUDIO_FORCE_ENCODER=libx264` |
|---|---:|---:|
| Status | succeeded | succeeded |
| Encoder / fallback | h264_nvenc / none | libx264 / — |
| Wall time | 41.2 s | 54.2 s |
| extract · base · mix | 2.12 · 2.05 · 0.71 s | 6.81 · 11.68 · 1.06 s |
| overlay · mux · validate | 30.8 · 1.83 · 3.72 s | 30.1 · 1.48 · 3.02 s |
| Peak VRAM (whole GPU) | 290 MB | 41 MB (idle) |
| Peak RAM in use (whole system, editor and browser included) | 9.95 GB | 10.27 GB |
| Failed checks | none | none |
| Warnings raised | none (see *Warnings*) | none |
| `work/` afterwards | the two extracts only | the two extracts only |

**Warnings: none were raised.** The first summary of these renders listed audible, av_sync, black_frames and frozen_gameplay as warnings. That was a mistake in the run's summary script, not in the app. `Check.warning` marks a check as warning-*level* (a failure doesn't fail the render), and those four are exactly the warning-level checks. The script listed every check with `warning: true` instead of only the ones with `ok: false`. The app reads them correctly: the Render step shows ⚠ only for `!ok && warning`.

**Test A — single POV.** A, B and C each rendered as single-POV Shorts, and A+B again as dual POV, with every warning check's `ok` and `actual` recorded:

| Render | Wall | overlay | audible | av_sync | black_frames | frozen_gameplay |
|---|---:|---:|---|---|---|---|
| A alone | 32.3 s | 24.5 s | ✓ −14.7 LUFS | ✓ +0 / +0 ms | ✓ none | ✓ none |
| B alone | 33.8 s | 27.1 s | ✓ −14.8 LUFS | ✓ +0 / +0 ms | ✓ none | ✓ none |
| C alone | 35.7 s | 27.5 s | ✓ −14.8 LUFS | ✓ +0 / +0 ms | ✓ none | ✓ none |
| A + B dual, offset 0 | 36.9 s | 28.0 s | ✓ −14.7 LUFS | ✓ +0 / +0 ms | ✓ none | ✓ none |

What each check measures:
- **audible**: integrated loudness of the final file's audio. Warns at ≤ −60 LUFS.
- **av_sync**: container start / end of the final file's audio vs video. Tolerance ±45 ms at the start, ±100 ms at the end.
- **black_frames**: `blackdetect` in the final file's full-decode pass. ≥ 98 % of pixels near black for ≥ 0.25 s.
- **frozen_gameplay**: `freezedetect` (−50 dB noise floor, ≥ 1 s) on each POV's *extract* window, an intermediate file. It skips the black lead-in before a late recording, and freeze hooks don't count.

Two unrelated POVs, or a zero offset, change none of these: each looks at one picture, or at the mix, never at whether two POVs agree. A genuine false positive would be a static menu or a paused replay inside a POV window, which is a real still picture that is wanted.

The dual A+B output was also measured independently with ffmpeg, at stricter settings than the app's:
- no black ≥ 0.1 s;
- no freeze ≥ 0.5 s at −60 dB;
- −14.7 LUFS, true peak −1.1 dBFS;
- both streams starting at 0 and lasting 13.5 s.

**Test B — genuine dual POV (A + B, the same round).**

| | Result |
|---|---|
| Audio sync suggestion | **+320 ms**, confidence 1.47 |
| Replay-clock sync (A2) | **+317 ms**, *sure*: 11 of 12 clock ticks agree in A, 13 of 13 in B |
| Agreement | 3 ms, under one frame (33 ms at 30 fps) |
| HUD evidence on both | the "Defenders won" round banner read in each (at 7 s in A, 6 s in B: 1 s sampling) |
| Incidents on +320 ms | the round banner is **one fact seen by both POVs** at one main-clock time. One minor contradiction, which is true: "spike defused" was read only in B |
| Dual render on +320 ms | succeeded, no failed checks, no warnings raised |
| Checked by eye in the render | the "DEFENDERS WON" banner resolves on the **same output frame** (6.133 s) in both halves, and the frame before shows the same animation step in both |

**Cancellation (§5).** Cancelled once the job reported each stage:

| Stage | Stopped after | Job / render | Processes left | Scratch / `.part` left | VRAM after |
|---|---:|---|---|---|---:|
| extract | 1.2 s | cancelled / cancelled | none | none | 41 MB |
| base (NVENC) | 1.5 s | cancelled / cancelled | none | none | 41 MB |
| overlay (Remotion) | 0.9 s | cancelled / cancelled | none | none | 41 MB |

"Processes left" = the script's own descendant processes, then a system-wide `pgrep` for ffmpeg / node / chrome-headless-shell.

**Worker recovery (§5).** A real `studio worker` process in its own process group, signalled only by the script:

| | Result |
|---|---|
| Ctrl-C (SIGINT to the worker's group) during overlay | render → **queued**, no process left. Restarted worker → **succeeded** |
| SIGKILL of the worker during overlay | no orphaned child survived. Restarted worker → job **failed**, render **failed**, stage **interrupted**, error "worker … died while running this job". **Retry** → **succeeded** |
| The same two at **extract** and at **base** (NVENC) | Ctrl-C → queued → succeeded. SIGKILL → no orphaned ffmpeg (checked 2 s after the kill) → failed / interrupted → retry → succeeded |

**Second NVENC session (proxy for OBS, not OBS).** An OBS-like 1080p60 NVENC encode ran in real time (`ffmpeg -re`, 12 Mb/s, p5) during a dual render. Result: succeeded on **h264_nvenc**, no fallback, 46.3 s (41.2 s without it), peak VRAM 505 MB, no failed checks or warnings.

**Integrity (§9)**, checked **three times**: after the first renders and cancels, after tests A / B, recovery, the contention proxy and profiling, and at the end.
- **Recordings** (A, B, C): size, modification time and **full SHA-256** equal to the values taken before the run. Nothing new appeared in their folder.
- **Real database**: by **modification time only**, unchanged (2026-12-13 20:13:53). At the second check, no file in the real storage was newer than the run's start.

### Performance (§6, profiled, nothing changed)

The overlay stage is about 75 % of a render here.

**Breakdown on 13.5 s / 405 frames:**
- 0.1 s browser start;
- about 2 s bundle (Remotion's bundle cache is per storage folder; each scratch storage started empty, so normal use with a warm cache skips this);
- 25–33 s for the frames, about 12–16 frames/s.

**Concurrency sweep** (`STUDIO_RENDER_CONCURRENCY`, single POV A):

| Tabs | 2 | 4 | 8 | 16 |
|---|---:|---:|---:|---:|
| Frames part | 41.8 s | 33.0 s | 29.3 s | 29.6 s |
| Peak RAM in use | 10.5 GB | 10.9 GB | 11.1 GB | 12.2 GB |

At the default (auto), CPU use during the frames averaged **67 %** of the 22 threads (79 % at peak).

**Reading.** It is neither bound by tab count nor by raw CPU. The likely limit is a serial step: frame extraction from the base video for `OffthreadVideo`, and Remotion's single-stream encode of the JPEG frames. That's a hypothesis, not measured per step. Measuring it needs Remotion's verbose per-frame timings.

**Kept as is:** the default concurrency (more tabs only cost RAM). Any change to how the overlay is composited (e.g. a transparent overlay composited by FFmpeg + NVENC) would be a later task, because it touches preview / render parity.

### Not tested (needs OBS, Windows or a person)

- **§1 OBS files.** VFR / ms-rounded MKV timestamps, OBS track titles → labels, Watch while OBS writes, remux settling, moved / renamed after import. None of A–C is an OBS MKV. See *OBS session* below.
- **§2–3 two PCs.** Clock skew between two PCs' recordings, and drift over a ≥ 20 min match. A and B are 14 s replay captures from one PC.
- **§4 NVENC contention with real OBS and with a game running.** Neither is possible on this Linux install: OBS isn't installed, and VALORANT needs Windows. Only the proxy above was run. NVENC *failing* at encode time (the D-069A fallback) was not forced on the real GPU.
- **§4** 60 s Short with 3 memes and a variant (RAM / swap); disk before / after on a long render.
- **§5** cancelling an export.
- **§6** phone viewing, preview vs render in the browser at 3 timestamps, captions / music / memes / variant checks.
- **§7** the full production run and the J3 pipeline; **§8** diagnostics (forced failure message, redacted report, worker log).

### Partial

- Render of a 30 s dual-POV Short: done on a 13.5 s Short.
- HUD evidence merged across POVs: the round-end banner merged; the killfeed rows didn't.
- Recordings read in place: yes, but none of them was an OBS recording.

### Inconclusive

- **RAM figures** are whole-system (editor and browser open), not the render's own memory.
- **The 2-POV checks ran on 14 s replay captures from one PC.** They show the sync / incident / dual-render chain works on real footage. They say nothing about two PCs' clocks or drift.

### Failed

None.

### Still to do: the OBS session (Run 2)

On Windows (VALORANT + OBS), then the app on the same files. Nothing here has been run yet.

1. **Probe.**
   - [ ] `studio probe` on a fresh OBS MKV: `is_vfr`, the packet-gap sample, `fps`. MKV pts are ms-rounded: 60 fps shows as 16 / 17 ms gaps, which should read as CFR.
   - [ ] Audio track titles and the labels they get (game / my_mic / voice_chat).
2. **While OBS is writing.**
   - [ ] Watch on, folder = OBS's output, settle 60 s. Start a recording: during the match, the file shows as *waiting* and is **not** imported.
   - [ ] Stop: it imports once, after the settle time.
   - [ ] With *Automatically remux to MP4* on: the `.mkv` and the `.mp4` are two files. Note which got imported and whether the second is a *duplicate* (it shouldn't be: different bytes) ____.
3. **Moved / renamed after import.**
   - [ ] Rename the file: the project shows *missing* with the path.
   - [ ] Rename it back: *ok* again. No re-ingest.
4. **Two PCs.**
   - [ ] Your recording + a teammate's from their PC, started at different times. Audio offset ____ ms (confidence ____).
   - [ ] For replays: replay-clock offset ____ ms. Agreement ____ ms.
   - [ ] Checked by eye on a banner or kill in the dual render: the same frame?
5. **Drift.**
   - [ ] On a ≥ 20 min pair, sync a clip in the first minute (____ ms) and one in the last minute (____ ms). The difference over the length is the drift. More than one frame is a finding.
   - [ ] Note both PCs' OBS sample rate and FPS.
6. **Contention.**
   - [ ] Render while OBS records with NVENC: encoder ____, fallback ____, status ____.
   - [ ] Render while VALORANT runs: encoder ____, fallback ____, status ____.

### Reproducing

From the repo root. **Use absolute paths:** `uv --directory backend` runs the script from `backend/`, so a relative recording path would resolve there (the script now stops with "recording not found" and the path it tried).

**Isolation.** Before anything that can open a database, the script resolves the storage and database the app will use, through the app's own settings (process environment, then `.env`). It refuses unless:
- `STUDIO_STORAGE_DIR` is set and is a **new or empty** folder;
- that folder is not the repo's `storage/` or the storage the app would use without it, nor inside or around either;
- the database (`STUDIO_DATABASE_URL`, or `<storage>/studio.db` when it's empty) is a SQLite **file inside that folder**, and not the app's normal database.

Other database schemes, in-memory or `file:` URIs, query options and unparseable URLs are refused. Tested in `backend/tests/test_d069b_script.py`. So each scenario needs a fresh folder:

```bash
REC=/absolute/path/to/recordings          # the folder holding A.mp4 / B.mp4
export STUDIO_SOURCE_ROOTS="$REC" STUDIO_DATABASE_URL=   # empty = <storage>/studio.db
run() { STUDIO_STORAGE_DIR="$(mktemp -d)" uv --directory backend run python ../scripts/d069b_run.py "$@"; }
run render  "$REC/A.mp4"                              # single POV (test A)
run render  "$REC/A.mp4" "$REC/B.mp4"                 # dual POV, offset 0
STUDIO_FORCE_ENCODER=libx264 run render "$REC/A.mp4" "$REC/B.mp4"
run cancel  "$REC/A.mp4" "$REC/B.mp4" --stage extract # also: base, overlay
run sync    "$REC/A.mp4" "$REC/B.mp4"                 # test B: audio + replay-clock sync, HUD, incidents, render
run recover "$REC/A.mp4" "$REC/B.mp4" --kill-stage overlay   # also: extract, base
STUDIO_RENDER_CONCURRENCY=8 run render "$REC/A.mp4"   # concurrency sweep
```

**Output.**
- Each run prints JSON: status, encoder, timings, every warning check's `ok` / `actual`, leftovers. stderr is a timestamped log with every ffmpeg / renderer command.
- Both can contain absolute local paths, in-game names read off the screen (incident titles) and the machine's hostname. **Review and redact before pasting them anywhere public.**
- `recover` stops only the workers it started (and their children), even when it fails.
- `mktemp -d` folders are left for inspection; delete them when done.

**Integrity.** `stat -c '%s %y'` + `sha256sum` on each recording before and after; `stat -c '%y'` on the real `studio.db`.

---

## 0. Safety first (do this before anything else)

- [x] `git pull` on `main`; `make setup`; `make test` passes (it can't reach your real storage: *(Run 1, on the branch)*
      every test runs on a throwaway one, D-069A).
- [x] Use a **separate storage folder** for the whole run, never the real one: *(Run 1: throwaway storage per scenario; the database check was added after Run 1)*
      `export STUDIO_STORAGE_DIR=~/val-d069b` (or put it in a separate `.env`), then `make dev`.
      Check the System page shows that folder.
- [~] **PARTIAL** — Recordings stay where OBS wrote them (reference mode, the default: read in place, never *(Run 1: read in place and unchanged, but A–C are not OBS recordings)*
      copied or written next to). Before starting, note for each recording you'll use:
      size ____ , modified time ____ , and `sha256sum` ____ (on Windows:
      `Get-FileHash`).
- [x] At the very end (section 9), the same three values must be unchanged. *(Run 1)*

## 1. Real OBS recordings (import)

Use 2–3 recordings: one plain match recording, one **replay** recording, one teammate POV from
another PC. Setup per `docs/TESTING.md` §1 (MKV, tracks game / my_mic / voice_chat).

- [ ] `studio probe FILE` for each: fps ____ , VFR yes/no ____ , audio tracks + titles ____.
      VFR or ms-rounded MKV timestamps are expected (CLAUDE.md, *Gotchas*).
- [ ] Import each one (Add media). The ingest finishes, the proxy plays, and the contact sheet
      shows the match. Time ____ s per minute of recording.
- [ ] Audio tracks get the right labels from their OBS titles.
- [ ] A recording that's still being written (OBS running): with *Watch* on (J1), it is **not**
      imported until it settles. The `.part` / remux step is never picked up.
- [ ] Rename or move a recording after import: the project shows it as **missing**, with a
      clear message. Put it back: it works again.

## 2. Multi-PC clock skew (sync)

Two POVs of the same round, recorded on two PCs whose recordings started at different times.

- [x] Sync suggestion by audio: offset ____ ms, confidence ____. Check it by eye on a sharp event *(Run 1: +320 ms, conf 1.47; one-PC replay captures, banner on the same frame)*
      (a gunshot, an ability sound): the two POVs line up within one frame (17 ms at 60 fps).
- [x] *Replay clock* sync (replay recordings only, A2): offset ____ ms. It agrees with the audio *(Run 1: +317 ms, 3 ms apart)*
      offset within ____ ms.
- [ ] The teammate's recording starts **after** the clip starts, or ends **before** it ends:
      the preview and the render show black where it's missing (or hold its last frame), the
      same in both, and the Layout step warns about the gap.
- [~] **PARTIAL** — HUD evidence on both POVs (Clip step, evidence panel: analyse each recording), then incidents: the same round *(Run 1: the round-end banner merged into one fact seen by both POVs; the killfeed rows did not merge)*
      banner / killfeed row shows as **one** fact seen by both POVs, at one time.
- [ ] Contradictions: none on a correctly synced pair. Set a deliberately wrong offset
      (+3 s): incidents now disagree or split. Restore the offset afterwards.

## 3. Long-recording sync drift

The app keeps **one constant offset per recording**. If two PCs' clocks or sample rates run at
slightly different speeds, a long recording drifts. This was not measurable in the sandbox.

- [ ] Use two POVs of a long match (≥ 20 min). Sync on a clip in the **first** minute:
      offset ____ ms.
- [ ] Sync on a clip in the **last** minute of the same pair: offset ____ ms.
- [ ] Difference ____ ms over ____ min. Above one frame (17 ms at 60 fps) means drift is real.
      Note it as a finding: the workaround is a separate offset per clip; the fix would be a
      drift-aware sync, a new feature for a later milestone.
- [ ] Note each PC's OBS audio sample rate (48 kHz vs 44.1 kHz) and *Video → FPS* setting: a
      mismatch is the usual cause.

## 4. GPU, VRAM and resources

Watch `nvidia-smi -l 1` (or Task Manager → GPU) and the System page while rendering.

- [ ] System page: GPU detected as ____ , VRAM ____ GB, encoder **h264_nvenc**.
- [~] **PARTIAL** — Render a 30 s dual-POV Short. Peak VRAM ____ MB, peak RAM ____ GB, render time ____ s, *(Run 1: a 13.5 s Short, not 30 s — 290 MB, 9.95 GB whole system, 41.2 s)*
      stage timings in the report (`timings_s`) ____.
- [x] Render the same Short with `STUDIO_FORCE_ENCODER=libx264`: time ____ s. The output is *(Run 1: 54.2 s)*
      valid. CPU fallback works.
- [ ] With OBS **recording with NVENC at the same time**: render again. Either it succeeds on
      NVENC, or the report shows `encoder: libx264` and an `encoder_fallback` reason (D-069A).
      It must not fail. Result ____.
- [ ] With a game running: same check. Result ____.
- [ ] Disk: note free space before ____ and after ____ a render. After a **successful** render,
      `storage/projects/<id>/work/` holds only extracts (no `render-*` folders, no `base.mp4`).
- [ ] 16 GB RAM: a 60 s Short with 3 memes and a variant renders without the system swapping
      heavily. If it does, note it and retry with `STUDIO_RENDER_CONCURRENCY=2`.

## 5. Cancellation (NVENC and the renderer)

- [x] Start a render. Cancel it during **extract**, then during **base** (NVENC encoding), then *(Run 1: all three)*
      during **overlay** (the renderer). Each time:
  - [x] the render shows **cancelled** within a few seconds (it stops at its next progress *(0.9–1.5 s)*
        report);
  - [x] no `ffmpeg`, `node` or `chrome-headless-shell` process is left (Task Manager);
  - [x] VRAM returns to its idle level ____ MB; *(41 MB)*
  - [x] `work/render-<id>/` is gone, and there's no `<id>.part.mp4` in `renders/`.
- [ ] Cancel an export: no `.part.mp4` / `.fix.mp4` is left in the export folder.
- [x] Stop the worker (Ctrl-C) during a render, start it again: the render goes back to *(Run 1)*
      **queued** and finishes.
- [x] Kill the worker process (Task Manager → End task) during a render, start it again: the *(Run 1: SIGKILL)*
      render shows **failed**, stage *interrupted*. **Retry** renders it.
- [x] Retry after a failure: the render shows queued, then running, then succeeded. *(Run 1)*

## 6. Render quality

On the real 30 s dual-POV Short:

- [ ] Report checks all ✓: duration, dimensions 1080×1920, fps, codec, audible, loudness
      (−14 LUFS ±1), true peak ≤ −1 dBTP after AAC, full decode. Warnings listed: ____.
- [ ] Watch it on a phone: HUD readable, crosshair not covered by overlays, captions inside the
      safe zone, no black flashes at POV switches, no frozen gameplay.
- [ ] Preview vs render, at 3 timestamps: same frame, same caption, same meme position.
- [ ] Captions (local Whisper): words match the comms. Time to transcribe ____ s for ____ s of
      audio. Profanity masked / bleeped where set.
- [ ] Music: starts where set, the beat lands on the payoff, it ducks under comms, the fade-out
      ends at the music end time (D-068). Silences (drops) are silent.
- [ ] Memes: appear and leave at their times, with the right scale and motion. Licence and
      attribution are listed in the publish package.
- [ ] Variant: edit a variant on its own (memes, music, levels). The Short is unchanged.
      Render both: each sounds and looks like its own preview.

## 7. Complete production, end to end

From fresh recordings to a publish package, as a creator would:

- [ ] Import → sync → find events → moments → pick a moment → POV recommendation applied →
      captions → memes → music → a variant → render both → QA clean → publish package (title,
      description with credits, tags). Total wall time ____ min, number of manual corrections
      ____.
- [ ] The J3 pipeline on the same recordings (Pipeline page, review mode): it stops for review
      and never uploads.
- [ ] Exports (H1): a 30 fps and a 720p export of the finished render. Both are valid, with the
      cover next to them.

## 8. Diagnostics

- [ ] Force a failure (e.g. move a recording away, then render): the Render step says which
      **stage** it stopped in and what to do. `studio jobs` shows the first error line.
- [ ] System → diagnostic report: no tokens, no API key; paths to recordings are reduced to
      file names.
- [ ] Worker log: every ffmpeg command is logged in full; no secrets in it.

## 9. Integrity at the end

- [x] Each recording's size, modified time and sha256 equal the values from section 0. *(Run 1: size, mtime and full SHA-256, three checks)*
- [x] Nothing new next to the recordings (no `.part`, `.mkv` extracts, proxies or reports). *(Run 1)*
- [x] The real storage folder (the one used before section 0) was not modified during the run *(Run 1: real `studio.db` by mtime only)*
      (check its `studio.db` modified time).

---

## Findings

For each problem: **what** (one line) · **steps to reproduce** · **expected / actual** · the
recording's `studio probe` output (no video) · the render report JSON or the job error ·
GPU / VRAM / RAM at the time. Don't attach recordings or renders to public issues.

| # | Section | What | Reproducible? | Severity |
|---|---|---|---|---|
| 1 | §4 / §6 (Run 1) | The run's own summary listed the four warning-level checks as raised warnings. It was the summary script's reading of `Check.warning` (it means warning-level), not the app. The app was always correct (`!ok && warning`); the script is fixed. | yes (old script) | none in the app |
| 2 | §6 (Run 1) | The overlay stage is ~75 % of a render and plateaus at ~8 tabs, CPU at 67 %: likely a serial step in the renderer (frame extraction / single-stream encode). Not a defect; optimisation is a later task. | yes | performance, low |
| 3 | §1–3 | No OBS MKVs and no two-PC recordings available; OBS / game contention not possible on the Linux install | — | not tested |
