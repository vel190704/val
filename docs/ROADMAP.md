# Enhancement roadmap: status and plan

Status of the enhancement roadmap against the code as of 2026-12-15 (after M1–M6, D-036, phases A1–E, F1a–F7 + G1–G3, D-037..D-054; later phases through D-068; D-069A stabilisation done, D-069B manual validation pending).
**Done** = works today · **Partial** = the base exists, the item needs more · **New** = not started.
Items marked ⚠ have a concern noted under *Concerns*.

## What to build first

The first real Short (two VALORANT *replay* recordings, dual POV) showed what hurts most, so the order is:

| Phase | What | Why first |
|---|---|---|
| **A1** ✅ | Replay-UI cleanup (done, D-037): detect the replay control bar (OCR of its round counter / speed), remove it without losing the HUD (cut the band out and close the gap, or crop above it), per-POV edge trim, black-border detection, before/after preview | The bar was in both POVs of the first Short |
| **A2** ✅ | Replay-clock sync (done, D-038): read the replay timestamp (`00:14:29 / 00:29:07`) in both POVs and line them up to one frame. Round banners as sync markers: deferred (see D-038) | Exact, and both POVs of the first Short were replays of the same match |
| **A3** ✅ | QA warnings (done, D-039): black frames, frozen gameplay, A/V alignment (render); overlaps, YouTube UI areas, long captions, POV gaps (before rendering) | Cheap ffmpeg checks; same pattern as the new `audible` check |
| **B** ✅ | Layout polish (done, D-040): separator, rounded PiP corners, POV name + agent tags · accept/reject individual AI changes · undo/redo (layout presets moved to D) | Editing comfort |
| **C** ✅ | Done (D-041): music tempo/beat + energy mood, beat-aligned music start and zoom punches · meme bounce / bob / shake / pulse + HUD-cover warning and free-spot placement · profanity mask + mute/bleep · cover-frame ideas · saved upload details | Content quality |
| **D** ✅ | Done (D-042): presets of any project parts (layout, captions, memes, audio mix, music, branding, transitions, intro/outro…) · transitions at hook switches (flash, dip, zoom, whip + whoosh) · intro (player cards, title slam) and outro (follow card) over the gameplay · version history (autosaves, named versions, restore; a snapshot before every bulk change) | Scale |
| **E** ✅ | Done (D-043): true peak measured after AAC · moving the clip start moves every timed item · teammate POV preview = render (and a dual-POV render stutter fixed) · library delete protection, portable presets · one overlay geometry for components + QA · Auto Fix suggestions (meme spot, caption position, clip range) you review and apply · real-footage checks (chat OCR needs a non-replay recording; long-recording drift still unmeasured) | Reliability before more features |
| **F** ◐ | Creative intelligence (D-044). **F1a done**: HUD text events (round result, spike, defusing/planting, buy phase, killfeed rows, callouts, health drops) + scene cuts as evidence with confidence, cached per recording, confirm / reject / correct in the Clip step. **F2 done** (D-045): incidents across POVs on one clock (sync offsets), duplicates merged, correlated confidence, contradictions, evidence-backed summaries, suggested clips, confirm / reject / correct, *use* in the Clip step. **F3 done** (D-046): moment candidates with event confidence and an explained entertainment score kept apart, evidence-based or marked-heuristic boundaries, confirm / reject / edit, *use* in the Clip step. F1b (vision provider) deferred: no external sending, no local VLM. **F4a done** (D-047): POV recommendation for a window (coverage, sync certainty, usefulness by personal / unique / shared evidence; main / teammate / dual), Layout-step card with Apply (one undo step). **F4b done** (D-048): mid-clip POV cuts (schema, render ↔ preview on the exact frame, QA per piece, rebase, editor, conservative suggestions from personal HUD evidence only). **F5 done** (D-049): context per moment (observed / inferred categories with evidence, what can't be detected), library emotions / description / transparency, meme suggestions with reasons, licence gate, repeat avoidance across Shorts, Apply as one undo step. **F6 done** (D-050): mood from the moments, music (licence shown, never replacing yours without confirming), beat on the payoff, comedic drops / silence before a punchline (`audio.music.drops`, render = preview), SFX, level and ducking for speech. **F7 done** (D-052, D-066): per-moment proposals (story, POV, meme, audio, transition, banner-only title, captions as they stand, confidence + uncertainty), items accepted one by one as one undo step; variants with their own POV (dual / teammate / F4b switches), music (mood-fit, licensed, beat on the payoff, or off) and memes, validated as rendered and moved with the clip; promote a variant to the main edit (version first, the edit before kept as "Previous main"); a variant's POV and music set directly in its row (D-067); variants edited on their own with the existing Hooks / Layout / Memes / Audio steps (preview = render, own music levels, D-068); a music end time for the Short and variants (D-068). G1 story done (D-051). **G2 done** (D-053): replays from another POV's angle (render = preview frame-exact, QA, from-picker), proposed only when that POV adds its own evidence and is synced. **G3 done** (D-054): evidence-only callouts (overlay + QA), optional crosshair punch-in, transition presets. **G4 done** (D-055): the assistant as a conversation (history of turns with what was kept / rejected, items with the turn that added them, accept / reject per turn, undo a whole session). **G5 done** (D-056): hook variants from the evidence (story plan on the clip; reaction-first, other-angle replay, comedy, cinematic, teaser, fast-paced, minimal, each only when its evidence is there; reasons, length + effects to compare, duplicates dropped; presets only when nothing was detected). **H1 done** (D-057): export presets (copy / 30 fps / 720p / 540p, custom), loudness checked against the master, cover frame, organised folders with sidecars, export history, render comparison. **H2 done** (D-058): YouTube channel connection (own OAuth client, PKCE, tokens 0600 on this machine), confirmed resumable uploads, private by default with typed confirmation for unlisted / public, quota guard, cover. **H3 done** (D-059): title ideas that say what they rest on (banner seen / line said / neutral), Claude title ideas on request from the facts as text, description with what was on screen, hashtags and agent tags, licence checks, duplicate titles across projects and uploads. **H4 done** (D-060): brand profiles per channel (palette, intro / outro / transition defaults, active profile for new Shorts, apply any profile). **I1–I3 done** (D-061): local feedback (what shipped, accepted / rejected suggestions, ratings), an inspectable / editable preference profile that needs repeated evidence, YouTube stats + retention for own uploads on request with descriptive patterns only, small evidence-subordinate nudges. **J1 done** (D-062): watched folders (off by default, under the source roots, read-only), recordings imported as draft projects only after they settle, files already there listed not imported, duplicates by fingerprint. **J2 done** (D-063): recordings across projects suggested as one match by file-time overlap (≥ 50 %), supported or contradicted by HUD banners lining up, merge of watched drafts only (non-destructive), rounds of a recording from its banners with incidents / moments per round. **J3 done** (D-064): per-project pipeline over the existing steps (ingest → draft edit → HUD → signals → moments → clip → captions → proposals → variants → render → package → handoff), each auto / wait-for-me / off, never replacing the creator's edit, never uploading, pipeline jobs below manual ones. **J4 + J5 done** (D-065): measured resources (disk, RAM, GPU via nvidia-smi, CPU), worker heartbeat (none / two workers flagged), job priorities, cancel of running jobs at their next progress report, cleanup of rebuildable files only (listed first, token-checked), System page with job stats, engines, caches, render health and a redacted diagnostic report. **Phases F–J are done**; see Concerns for what is still open (F1b vision provider, real-footage validation on the creator's machine) | Everything creative needs to know what happened |
| **D-069** ◐ | Real-world validation and stabilisation. **D-069A done**: render / export rows follow their job (crash, early failure, retry, Ctrl-C); failed or cancelled renders and exports leave no scratch or partial files; failure reports give the stage, encoder, timings and a hint; NVENC failing at encode time falls back to libx264 per step (`encoder_fallback` in the report); tests can never reach the real storage or API key; a real-process two-POV end-to-end test (import → sync → evidence → incidents → moments → POV → variant → render → package). **D-069B pending**: the creator's manual run on real OBS footage and the RTX 4060 (`docs/D-069B-manual-checklist.md`) | Reliability with real footage before more features |

## Status by section

### P0
**1. Source footage cleanup**
| Item | Status | Notes |
|---|---|---|
| Detect embedded player controls | Done (A1) | *Scan for a bar / borders* finds still, dark bands; OCR of the band ("9 / 18", "1.0x") labels VALORANT's replay bar |
| Configurable crop boundaries per POV | Done (A1) | Per-recording edge trims + a cut-out band, before any layout |
| Manual crop adjustment + preview | Done | Sliders for trims and the band, centre/zoom, live preview |
| Safe-area detection for HUD | Partial | YouTube safe-zone guide exists; HUD rectangles are manual (HUD remix) |
| Black borders / padding | Done (A1) | Black still edges found by the same scan (not `cropdetect`: one pass finds bars and borders) |
| Preserve aspect ratio | Done | *blurred fill* layout |
| Per-POV crop, scale, position | Partial | crop + zoom per POV; position via split / PiP |
| Before/after preview | Done (A1) | *Show the recordings without cleanup* toggle |

**2. Dual-POV sync**
| Item | Status | Notes |
|---|---|---|
| Sync by shared gameplay events | Done for replays (A2) | *Sync by replay clock*: exact to one frame. Round banners deferred: a clip rarely contains one, and live POVs have audio sync |
| Manual offsets | Done | ±10/±100 ms buttons |
| Audio waveform comparison | Partial | Onset cross-correlation suggests an offset; no waveform display |
| Detect kills / plants / defuses / round ends | Partial ⚠ | Killfeed-change detector (no event type) |
| Sync markers on the timeline | New | |
| Independent start/end per POV | Done | Offset + black lead-in; no shared start assumed |
| One POV as master timeline | Done | Your POV is the clip timeline |
| Sync kept after trim / speed changes | Done | Both POVs go through the same edit list |

**3. Vertical layout engine**
| Item | Status | Notes |
|---|---|---|
| Stacked dual POV | Done | |
| Side-by-side | New ⚠ | |
| Single POV | Done | centre crop, blurred fill, HUD remix |
| Adjustable split | Done | |
| Borders / separators | Done (B) | PiP + HUD panel borders; line between stacked POVs (width + colour) |
| Rounded corners | Done (B) | PiP inset (ffmpeg mask in the render, CSS in the preview) |
| Independent zoom + crop | Done | |
| Player-name labels | Done (B) | Optional tag per POV: roster player (name + agent portrait, privacy applies) or your own text |
| Agent icons | Done (B) | In the POV tags |
| Animated POV switching | New | |
| Layout presets | Done (D) | Part of presets (Style → Presets); the teammate's recording isn't stored |

### P1
**4. Context-aware captions**: from voice chat **Done** · individual speakers **Partial ⚠** (per-friend voice files; no diarisation of one mixed track) · speakers ↔ players **Done** · custom fonts **Partial** (Montserrat, Anton; no upload) · white text + purple outline **Done** (`purple_outline_bold`) · word highlight **Done** · word timing **Done** · position **Done** · profanity filter **Done** (C: mask on screen, mute/bleep by word times) · animation presets **Done** (pop, bounce, fade) · manual correction **Done**.

**5. Player + agent recognition**: profiles + in-game IDs **Done** · agent portraits **Done** (your own images; Riot art isn't bundled) · voices ↔ players **Done** · portrait when a friend speaks **Done** · ID next to portrait **Done** · animated speaker tag **Partial** · unknown speakers **Done** ("?" badge) · manual correction **Done**.

**6. Meme placement**: funny-moment detection **Partial** (comms spikes, laughter, killfeed) · meme suggestions **Partial** (AI edit picks from the library) · library **Done** · PNG + GIF **Done** (GIF → MP4) · animations **Done** (pop, bounce, fade, slide-up; bob, shake, pulse on beat) · duration **Done** · manual placement **Done** · don't hide gameplay info **Done** (C: HUD-cover warning, free-spot placement; default VALORANT HUD positions) · several memes **Done** · AI suggestions for approval **Done**.

**7. SFX + audio**: moment detection **Partial** · SFX suggestions **Partial** (AI edit) · SFX kinds **Done** (any licensed file in the library) · ducking **Done** · separate tracks **Done** · volumes **Done** · fades **Done** · clipping + loudness checks **Done** (−14 LUFS, −1 dBTP) · silent / missing audio **Done** (D-036) · SFX timing **Done**.

**8. Music**: library **Done** · mood / energy **Done** (estimated energy + your tags) · recommendation **Partial** (mood filter; no automatic pick) · beat detection **Done** (one steady tempo) · effects on beats **Partial** (zoom punches snap, memes pulse) · ducking under speech **Done** · licence metadata **Done** (licence required, credits) · user-owned / royalty-free **Done**.

### P2
**9. Brand kit**: logo / watermark **Done** · typography presets **Partial** · purple/white identity **Partial** · transition presets **Done** (D, in presets) · subtitle presets **Done** · meme style presets **Done** (D: meme defaults in presets) · intro/outro templates **Done** (D: player cards, title slam, follow card) · per-project overrides **Done** · branding preview **Done** (live preview).

**10. Motion graphics**: animated player intro **Done** (D: player cards) · agent portrait pop-ups **Partial** (speaker tags) · kill / clutch callouts **New ⚠** · animated text emphasis **Done** · punch-in **Done** (zoom punch) · dynamic zoom around moments **Partial** (manual) · motion blur **New ⚠** · scene transitions **Done** (D: at hook switches).

### P3
**11. AI edit**: analyse the whole recording **Partial** (moment finder scans everything; the assistant sees the moments inside the clip) · strongest moments **Done** · proposed timeline **Partial** · hook text **Partial** · meme placement **Done** · subtitle emphasis **Done** · music + SFX **Partial** (SFX yes; music is protected from AI changes) · crop / layout **Done** · a reason per change **Partial** (one summary + "unsure" list) · accept / reject single changes **Done** (B) · keep manual edits on regenerate **Done** (patches apply to the current project, stale ones are refused) · undo / redo **Done** (B).

**12. Presets + profiles**: **Done** (D): named presets of any parts, applied all or in part; the brand kit stays the new-project default.

### P4
**13. Render quality**: 1080×1920 **Done** · 30/60 fps **Done** (follows the source) · H.264 **Done** · bitrate / quality **Partial** (in project.json, no UI) · A/V sync check **Done** (container-level start/end, A3) · GPU (NVENC) **Done** · CPU fallback **Done** · progress **Done**, time remaining **New** · cancel **Done**, resume **Partial** (interrupted jobs are re-queued) · temp cleanup **Done** · logs + error reports **Done** (report.json, job errors).

**14. Automated QA**: black frames **Done** (A3) · frozen frames **Done** (per POV, freeze hooks excluded; A3) · missing audio **Done** · clipped subtitles **Done** (captions wrapping onto 3+ lines; estimate; A3) · text outside safe zones **Done** (cards, title, logo, moved captions, memes; A3) · overlapping overlays **Done** (A3) · duration **Done** · A/V sync **Done** (A3) · resolution + fps **Done** · quality report **Done**.

**15. Batch**: import several recordings **Partial** (one at a time) · recordings ↔ players **Done** · independent processing **Done** · shared presets **Done** (brand kit) · several candidates **Done** (hook variants) · queue + monitor **Done** (Batch page) · retry **Done** · organised export folders **Done** (H1, D-057).

### P5
**16. Publishing prep**: title / description / hashtags **Done** (upload package) · cover frame **Done** (3 ideas per render) · vertical mobile preview **Partial** (preview + safe-zone guide) · manual approval **Done** (nothing is ever uploaded automatically) · saved publishing metadata **Done** (`composition.publish`).

**17. Project + assets**: saved state **Done** · source recordings preserved **Done** (read in place) · asset dependencies **Done** (credits list; E4: library items can't be deleted while a project, preset, version or the brand kit uses them) · player profiles **Done** · meme/SFX libraries **Done** · version history **Done** (D: autosaves, named versions, restore) · reopen + edit **Done**.

## Concerns
- **Side-by-side in 9:16.** Two POVs side by side are 540 px wide each: the HUD and crosshair become unreadable. Stacked or PiP fit vertical video; drop this item unless there's a specific use for it.
- **Detecting kills / plants / defuses from pixels** is unreliable across resolutions, settings and agents. The replay clock and round banners are text: OCR reads them reliably. Killfeed *changes* stay a "something happened" signal.
- **Kill / clutch callouts** must come from the creator or a confirmed signal, never from the AI's guess (master rule 6: AI must not invent match events). The AI can suggest a callout at a moment *you* marked.
- **Speaker identification from one mixed voice-chat track** (diarisation) needs a heavy model (GPU, an extra account token) and does poorly on game comms with overlapping voices. Per-friend voice files (e.g. a Discord recording bot) are already supported and exact.
- **Motion blur** in Remotion renders several sub-frames per frame (render time × 5–10) for little visible gain at Shorts sizes. Low priority.
- **Thumbnails:** a Short's cover is picked from a frame in the YouTube app; a *cover-frame suggestion* is useful, a designed thumbnail isn't used.
- **Visual gameplay understanding (F9 / F1b) is still not built.** Seeing a missed shot or a wrong-way look needs a vision model. Nothing local has been benchmarked on the RTX 4060 (8 GB), and no cloud provider has been approved for sending frames. Until one is measured or approved, the evidence stays HUD text + audio + transcript, and every suggestion says so (D-044). The System page lists it as "none".
- **D-069B (pending): real hardware and footage.** NVENC sessions / VRAM / cancelling an NVENC encode, sync drift over long recordings, real OBS files and the complete production run are checked by hand on the creator's machine: `docs/D-069B-manual-checklist.md`. D-069A only simulated the GPU cases.
- **Real-footage validation of J1–J5** was done with fake files and stub jobs in a sandbox (no GPU, no OBS folder, no NTFS mount). **D-069B Run 1 (2026-12-19, creator's machine)** passed:
- the GPU / NVENC / libx264 renders, with `nvidia-smi` VRAM numbers;
- cancellation, including during the NVENC encode;
- worker Ctrl-C / kill recovery;
- a genuine two-POV sync (audio and replay clock 3 ms apart);
- the integrity checks.

Still to check on the creator's machine (Run 2, `docs/D-069B-manual-checklist.md`):
- watching the OBS folder during a real recording (settle time vs OBS's write pattern and remux);
- grouping two teammates' real recordings (file-time skew across PCs) and drift over a long match;
- rendering while OBS records with NVENC and while VALORANT runs (Windows);
- a full pipeline run on a real match.

## Definition of done → checks
| Rule | Enforced by |
|---|---|
| 1. POVs synchronized | sync suggestion + markers (A2) |
| 2. HUD visible | HUD-preserving band removal (A1), overlay-over-HUD warning (done, C) |
| 3. Clean vertical composition | replay-bar / border detection (A1) |
| 4. Captions timed | word timings + manual review (done) |
| 5. Identities correct | roster + speaker review (done) |
| 6. Memes / effects timed | manual + AI suggestions (done) |
| 7. Audio balanced | loudness, true peak, audible (done) |
| 8. Branding consistent | brand kit (done) |
| 9. No black frames / stray overlays | render checks + *Before you render* list (done, A3) |
| 10. Validation + manual preview | render report + Render step (done) |
