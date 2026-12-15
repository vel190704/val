# D-069B: manual validation on real hardware and footage

D-069A stabilised what can be checked in a sandbox: no GPU, no OBS, synthetic recordings (see
`docs/decisions.md`, D-069). This checklist covers everything that needs **real VALORANT
recordings, a real NVIDIA GPU and real OBS files**. Run it on the creator's machine (HP OMEN
Transcend 14: RTX 4060 Laptop 8 GB, 16 GB RAM, FFmpeg 8.0.1). Tick each box, and write the
measured value where there's a blank. Anything that fails goes in *Findings* at the end, with
its steps.

Nothing here uploads anything. YouTube stays disconnected for the whole run.

---

## 0. Safety first (do this before anything else)

- [ ] `git pull` on `main`; `make setup`; `make test` passes (it can't reach your real storage:
      every test runs on a throwaway one, D-069A).
- [ ] Use a **separate storage folder** for the whole run, never the real one:
      `export STUDIO_STORAGE_DIR=~/val-d069b` (or put it in a separate `.env`), then `make dev`.
      Check the System page shows that folder.
- [ ] Recordings stay where OBS wrote them (reference mode, the default: read in place, never
      copied or written next to). Before starting, note for each recording you'll use:
      size ____ , modified time ____ , and `sha256sum` ____ (on Windows:
      `Get-FileHash`).
- [ ] At the very end (section 9), the same three values must be unchanged.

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

- [ ] Sync suggestion by audio: offset ____ ms, confidence ____. Check it by eye on a sharp event
      (a gunshot, an ability sound): the two POVs line up within one frame (17 ms at 60 fps).
- [ ] *Replay clock* sync (replay recordings only, A2): offset ____ ms. It agrees with the audio
      offset within ____ ms.
- [ ] The teammate's recording starts **after** the clip starts, or ends **before** it ends:
      the preview and the render show black where it's missing (or hold its last frame), the
      same in both, and the Layout step warns about the gap.
- [ ] HUD evidence on both POVs (Clip step, evidence panel: analyse each recording), then incidents: the same round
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
- [ ] Render a 30 s dual-POV Short. Peak VRAM ____ MB, peak RAM ____ GB, render time ____ s,
      stage timings in the report (`timings_s`) ____.
- [ ] Render the same Short with `STUDIO_FORCE_ENCODER=libx264`: time ____ s. The output is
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

- [ ] Start a render. Cancel it during **extract**, then during **base** (NVENC encoding), then
      during **overlay** (the renderer). Each time:
  - [ ] the render shows **cancelled** within a few seconds (it stops at its next progress
        report);
  - [ ] no `ffmpeg`, `node` or `chrome-headless-shell` process is left (Task Manager);
  - [ ] VRAM returns to its idle level ____ MB;
  - [ ] `work/render-<id>/` is gone, and there's no `<id>.part.mp4` in `renders/`.
- [ ] Cancel an export: no `.part.mp4` / `.fix.mp4` is left in the export folder.
- [ ] Stop the worker (Ctrl-C) during a render, start it again: the render goes back to
      **queued** and finishes.
- [ ] Kill the worker process (Task Manager → End task) during a render, start it again: the
      render shows **failed**, stage *interrupted*. **Retry** renders it.
- [ ] Retry after a failure: the render shows queued, then running, then succeeded.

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

- [ ] Each recording's size, modified time and sha256 equal the values from section 0.
- [ ] Nothing new next to the recordings (no `.part`, `.mkv` extracts, proxies or reports).
- [ ] The real storage folder (the one used before section 0) was not modified during the run
      (check its `studio.db` modified time).

---

## Findings

For each problem: **what** (one line) · **steps to reproduce** · **expected / actual** · the
recording's `studio probe` output (no video) · the render report JSON or the job error ·
GPU / VRAM / RAM at the time. Don't attach recordings or renders to public issues.

| # | Section | What | Reproducible? | Severity |
|---|---|---|---|---|
| | | | | |
