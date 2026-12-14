# VALORANT Shorts Studio — working notes

A local web app that turns recorded VALORANT gameplay into edited, captioned 1080×1920 Shorts.
The master spec is the "MASTER PROMPT"; decisions made since are logged in `docs/decisions.md`
(that log wins over the prompt where they differ). M1–M6 are implemented; D-027..D-029 cover M3, D-030..D-031 M4, D-032..D-033 M5, D-034..D-035 M6, D-036 first-Short fixes, D-037 recording cleanup (roadmap A1), D-038 replay-clock sync (A2), D-039 QA warnings (A3), D-040 undo/redo + picking AI changes + layout polish (B), D-041 content quality (C), D-042 scale (D: versions, presets, transitions, intro/outro), D-043 reliability (E: true peak after AAC, clip rebase, POV timing, library references, shared geometry, Auto Fix), D-044 Phase F plan + F1a HUD text events, D-045 F2 incidents, D-046 F3 moment candidates, D-047 F4a POV recommendation, D-048 F4b POV cuts, D-049 F5 memes, D-050 F6 audio, D-051 G1 story, D-052 F7 proposals, D-053 G2 alternate-angle replays, D-054 G3 callouts, D-055 G4 conversation, D-056 G5 evidence variants; see `docs/ROADMAP.md`. YouTube upload is deliberately not built (D-035).

## Commands
| Command | What it does |
|---|---|
| `make setup` | `uv sync` (backend) + `pnpm install` |
| `make test` | generate fixtures (if ffmpeg present) + pytest + TS timeline tests (`node --test`) |
| `make lint` | ruff + `pnpm -r typecheck` |
| `make fixtures` | tiny ffmpeg-generated clips into `backend/tests/fixtures/` |
| `make gen-types` / `make check-types` | Pydantic → JSON Schema → TS types / staleness check |
| `make e2e` | whole M1 pipeline on a generated speech clip → `storage/e2e/short.mp4` (in-process API, no server) |
| `docker compose up --build` | api + worker + web (:5173); needs `CLIPS_DIR` in `.env`; GPU: add `-f compose.gpu.yaml` |
| `make dev` | API :8000 + worker + Vite web :5173 (proxies /api), Ctrl-C stops all (`scripts/dev.sh`) |
| `studio probe FILE` | stream/fps/VFR/audio metadata as JSON (no DB) |
| `studio ingest FILE [--copy]` | reference (default) or copy + proxy + contact sheet (no DB) |
| `studio extract FILE --in-ms --out-ms` | CFR window extract (no DB) |
| `studio add FILE [--title T \| --project ID] [--copy]` | register in DB + queue ingest job |
| `studio worker [--once \| --until-idle]` | job worker (one job at a time) |
| `studio jobs` | recent jobs with status/progress/first error line |
| `studio render PROJECT.json -o OUT.mp4 [--variant ID]` | headless render of a project.json (paths relative to the JSON) |

Run the CLI as `uv --directory backend run studio …`. Every command honours `STUDIO_STORAGE_DIR`.

## Architecture (one paragraph)
`project.json` (Pydantic schema in `backend/studio/schema/`, the source of truth) drives everything.
FFmpeg builds the base layer (layout + audio mix) → Remotion (`packages/composition`) adds captions/overlays
and renders the final MP4 → `render/validate.py` checks it with ffprobe. The web app (`web/`) edits
project.json and previews with the same Remotion components. Jobs run through a SQLite `jobs` table
polled by one `studio worker` process (no Redis/Celery).

## Code map
- `studio/services.py`: use-cases shared by API + CLI (create project, add media, apply ingest result, path conversion). FastAPI stays out of it.
- `studio/worker/queue.py`: enqueue / claim / progress / finish / fail / requeue / recover_orphans.
- `studio/worker/runner.py`: `@handler(JobType.x)` functions + the poll loop.
- `studio/compose.py`: project.json ↔ DB (default composition from an ingested clip, project-aware validation, preview payload). `studio/render/pipeline.py`: extract → base → mix → Remotion overlay → mux → validate → report.
- `studio/timeline.py` ↔ `packages/composition/src/timeline.ts`: hooks → edit list (clip time → output time). Keep both in sync; `timeline.cases.json` pins them (`STUDIO_UPDATE_GOLDENS=1` regenerates). Base video + source audio stay on clip time; Remotion and the mix apply the edit list.
- `studio/library.py`: library items (licence required, GIF→MP4), brand kit (`app_settings`), asset-id resolution (project media or library), credits.
- `web/src/editor/`: the per-project editor (Remotion `<Player>` preview + step panels); `useComposition` does debounced PUTs. The editor's clip = the composition's `my_pov` source (later videos are teammate POVs). `OffsetControl` is shared by dual POV + voice files.
- `studio/media/cleanup.py` ↔ `layout.ts::cleanupGeom`: per-source `cleanup` (edge trims + a cut-out band, applied before any layout; layouts see the cleaned size) and still-band detection (`cleanup_scan` job, `POST /media/{id}/cleanup-scan`). `cleanup.cases.json` pins the geometry for both.
- QA (A3): `packages/composition/src/qa.ts::compositionQa` = pre-render warnings on the edit (boxes mirror the overlay components; shown in the Render step); `studio/render/qa.py` = render-time warning checks (black frames in the full-decode pass, freezedetect per POV source window, A/V start/end). Warnings never fail a render (`Check.warning`).
- `studio/sync.py`: onset cross-correlation → offset suggestion (`sync` job, `POST /projects/{id}/sync-suggest`). `method: replay_clock` → `studio/replay_sync.py` (VALORANT replay clock: tick frames from pixel change in the clock crop, the second from a majority of OCR readings). `sync_offset_ms` = other recording's time − main time; `pipeline.sync_source()` turns it into seek + black lead-in.
- `studio/ocr.py`: OCR engine protocol (RapidOCR optional, `set_engine` for tests) + pure chat parsing / merging / name matching; jobs `chat_ocr`, `scoreboard_ocr` (`POST /projects/{id}/ocr/{chat,scoreboard}`) return drafts only.
- `packages/composition/src/identity.ts::resolveSpeaker`: the one place that turns a player id / chat sender into name + portrait and applies `privacy.hide_non_friends`.
- `studio/highlights.py`: streamed signals (comms spikes, killfeed change, transcript laughter) → ranked moments (`highlights` job, `POST /media/{id}/highlights`). `media/ffmpeg.py::stream_ffmpeg` yields raw pipe output in chunks.
- `studio/assistant.py`: RFC 6902 `apply_patch`, `protected_changes` (checked on the result), prompt + `AnthropicProvider` (optional SDK, `set_provider` for tests), `propose` with one retry. Accept = `POST /projects/{id}/composition/patch`; `keep` + `select_ops` accept a subset (kept ops re-addressed by item id).
- Undo/redo: `web/src/editor/history.ts` (pure, tested) used by `useComposition` (`undo`/`redo`/`canUndo`); browser-only, not saved.
- Dual-POV polish: separator + POV tags are a Remotion overlay (`overlays/DualDecor.tsx`, slots in `povLabels.ts`), same in preview and render; rounded PiP = `layout_ffmpeg.round_mask` in the render, CSS in the preview. Render props carry `povDims` (cleaned sizes).
- Phase C: `hud.ts` (VALORANT HUD zones mapped through cleanup + layout → `hud` QA warning, `freeSpot`); `profanity.ts` ↔ `studio/profanity.py` (`profanity.cases.json`; mask on screen in `maskComposition`, mute/tone in the mix via `MixTrack.mute_ranges`); `studio/beats.py` (tempo + first beat + energy; stored on library items and in `audio.music.bpm/beat_offset_ms`) ↔ `beats.ts` (grid on the output timeline, `beatGrid` prop for meme pulse); `render/cover.py` (cover ideas in the report); `composition.publish` (saved upload details, `publish.package` prefers them).
- Phase D: `studio/versions.py` (snapshots in `compose.save_composition`: autosave ≥5 min, labelled before bulk changes; `api/versions.py`); `studio/presets.py` (`PARTS`, `capture` strips project-specific ids, `apply`; `api/presets.py`); `composition.transition` (not in hooks, so variants keep it) → `transitions.ts` + `overlays/TransitionLayer.tsx`, whoosh in `pipeline._mix_tracks` at `timeline.switch_times` ↔ `switchTimes`; `intro`/`outro` → `introOutro.ts` (boxes, `slamY` keeps off crosshairs) + `overlays/IntroOutro.tsx`, QA'd as text.
- Phase E: `audio_mix.encode_peak_safe` (measure the muxed AAC, lower the loudnorm ceiling / attenuate); `rebase.ts` ↔ `studio/rebase.py` (`rebase.cases.json`; ClipPanel moves the clip through it); `timeline.pov_window` ↔ `pov.ts::povSegments` (`pov.cases.json`; black lead-in / held last frame, preview = render); `studio/references.py` (who uses a library item; DELETE → 409 + dependents); `geometry.ts` = the overlay boxes the components *and* qa.ts use (`test_geometry` renders them); `autofix.ts` (`suggestFixes` / `applyFixes`, Render step).
- Phase F (D-044): `studio/analysis/` = gameplay evidence. `hud_text.py` (pure parsers + `REGIONS`), `events.py` (readings → observations, health drops, scene cuts), `scan.py` (streamed decode, OCR only on changed crops, `ocr.get_engine("crops")`), `store.py` (`analysis_runs` cache + `observations` with verdicts); job `analyse`; `api/analysis.py`; web `EvidencePanel` in the Clip step. Observations say what was on screen, never why. F2 (D-045): `incidents.py` (pure: evidence → cross-POV facts → incidents, correlated confidence, contradictions, summaries, clip) + `store.gather/save_incidents` (`incidents` table, verdicts carry over on rebuild) + `/projects/{id}/incidents[/build]`, `PATCH /incidents/{id}`; web `IncidentsPanel` + `incidents.ts`. No VisionProvider interface until a second provider exists. F3 (D-046): `moments.py` (pure: incidents + comms spikes + transcript reactions + hooks → candidates; `event_confidence` = F2's, `entertainment` = capped factor points in `FACTORS`, missing families count neither way; boundaries with evidence/heuristic edges) + `store.save_moments/review_moment` (`moment_candidates`) + `/projects/{id}/moments[/build]`, `PATCH /moments/{id}`; web `CandidatesPanel` + `moments.ts`. F4a (D-047): `pov.py` (pure: coverage on the main clock, `sync_status` from sync jobs, evidence categories personal / unique / shared / uncompared / conflicting, usefulness, `recommend` with thresholds in `T`) + `store.pov_sources` + `POST /projects/{id}/pov/recommend` (read-only); web `PovRecommendation.tsx` + `povChoice.ts` (Layout step). F4b (D-048): `layout.pov_cuts` (schema `_check_pov_cuts` ↔ `pov.ts::povCutProblems`); `timeline.pov_cut_segments` ↔ `povCutSegments` (`povcuts.cases.json`); render = `layout_ffmpeg.pov_cuts_graph` (per-source layout, frame trims, concat), preview = `splitPieceByPov` in `PreviewBase` (`media.others`); `qa.ts::povCutQa` + HUD per piece; rebase `_pov_cuts` ↔ `rebasePovCuts`; `pov.suggest_cuts`; web `PovCutsSection.tsx` + `povCuts.ts` (pure edits; imports `@studio/composition/pov`, which node tests can load). F5 (D-049): `analysis/context.py` (pure: candidate + incidents → categories observed/inferred with evidence, `NOT_DETECTABLE`) + `memes.py` (library emotions/tags → fit, licence gate, repeats across Shorts, spacing, timing) + `POST /projects/{id}/memes/recommend` (read-only); library `description`/`emotions`/`transparent`; web `MemeSuggestions.tsx` + `memeChoice.ts`. F6 (D-050): `audio_suggest.py` (pure: mood, music by energy/emotions with licence, beat on the payoff via `align_offset`, drops, SFX, level/ducking for speech) + `POST /projects/{id}/audio/recommend`; `audio.music.drops` (clip time) → `timeline.music_drop_ranges` ↔ `musicDropRanges` → music `mute_ranges` in the mix / `Mute.byId` in the preview; web `AudioSuggestions.tsx` + `audioChoice.ts`. G1 (D-051): `story.py` (pure: candidate + context → clip, sections, hooks with one emphasis at most, fast-forward of quiet stretches, loop, decisions, missing) + `POST /projects/{id}/story/suggest`; `api/analysis.moment_candidates` feeds memes / audio / story; `timeline.build_edit_list_from_hooks`; web `StorySuggestions.tsx` (Hooks step) + `storyChoice.ts` (uses `@studio/composition/rebase`). F7 (D-052): `proposal.py` (assembles story + `pov.recommend` + `memes.suggest` + `audio_suggest.suggest` + transition + banner title + captions state on the proposal's clip) + `POST /projects/{id}/proposals`; web `ProposalsPanel.tsx` (AI edit step) + `proposalChoice.ts`; `MemesPanel.memePlacer` shared. G2 (D-053): `Replay.source_id` → pieces carry `source_id`; render `pipeline._replay_bases` (F4b graph, all pieces from the other POV, main → `nullsink`) + `RenderBase replayBases[replayKey]`; preview `altReplay` in `PreviewBase`; `qa.ts::altReplayQa`; `proposal.alt_angle`. G3 (D-054): `Callout` overlay (`introOutro.calloutBox`, `IntroOutro.Callouts`, QA text box), proposal `callout` / `zoom` items (`default_on`), transition presets. G4 (D-055): `conversation.py` (`assist_sessions` / `assist_turns`; pure `history_for_prompt`, `items_index`, `added_by_turn`) → `assistant.propose(history=, items=)`; `/assist` adds a turn, `/composition/patch` takes `turn_id`, `PATCH /assist/turns/{id}`, `/assist/sessions/{id}/undo` (restores the "before AI session" version); web `AssistantPanel` is the conversation. G5 (D-056): `variants.from_evidence` (story plan on the current clip + reaction / other-angle replay / comedy / cinematic / teaser / fast / minimal when the evidence supports each; deduped, reasons, `complexity`) behind `/variants/suggest` (`basis` evidence | presets).
- M6: `Composition.variants` + `with_variant()`; `studio/variants.py` (suggestions), `services.queue_render` (variant + batch), `/renders/batch`, `/batches/{id}`, `studio/publish.py` (upload package).
- Identity (D-028): `players` table (person) ≠ `roster.players[].agent_id` (per Short) ≠ `Source` (recording). Portraits come only from the library (`agent_portrait`), never bundled.
- `docker/`, `compose.yaml`, `compose.gpu.yaml`: CPU images build and render (checked once, D-023/D-043); the GPU image and the full compose stack are untested.
- `studio/db/models.py`: Project, MediaAsset, AudioStream, Job, Render. Audio labels: `game|my_mic|voice_chat|music|ignore|player:<id>`. OBS track titles pre-fill labels via `guess_audio_label`.

## Media flow
- **Ingest** (default `reference`) = fingerprint the original in place (path, size, mtime_ns, partial hash) + probe + 540p proxy + contact sheet. `--copy` copies into `storage/projects/<pid>/source/<asset_uuid>.<ext>` instead. No re-encode of the full file. Never write next to a referenced source.
- Before any job reads a referenced source: `require_source(ref)` (stat + partial hash) → `missing`/`changed` errors with a clear message.
- **Extract** (when clip in/out is set) = `[in − 2 s, out + 2 s]` re-encoded to CFR (NVENC, libx264 fallback), all audio streams kept → `work/`. Render reads from this extract.
- Every job checks free disk first and refuses below 2 GB (`STUDIO_MIN_FREE_BYTES`). Count only bytes the job writes (never a referenced source's size).

## Conventions
- Time is integer milliseconds on the project timeline. Never floats-in-seconds in the schema.
- Assets keyed by UUID; original filenames are metadata only.
- FFmpeg: build args as lists with small pure functions (unit-testable); never `shell=True`; log the full command; surface stderr on failure.
- Stream files; never read a video into Python memory.
- Python 3.12 via uv (system python is 3.14 — don't use it). JS via pnpm workspaces.
- Tests: `@pytest.mark.ffmpeg` for anything needing ffmpeg; they skip if it's absent.

## Gotchas
- Composition `duration_ms` is the **output** length (after hooks); `clip.duration_ms` is the clip. The base video and extract use the clip length.
- Stopping a background `scripts/dev.sh`: SIGINT is ignored for background jobs of non-interactive shells. Send TERM to the `^bash scripts/dev.sh` pid; `pkill -f "bash scripts/dev.sh"` also matches (and kills) the calling shell.
- Disk on the dev laptop is tight (~3.6 GB free at project start). Keep fixtures tiny; clean `storage/` freely.
- MKV headers lie about VFR: `avg_frame_rate` equals `r_frame_rate` even when frame gaps vary. `probe.py` samples packet pts from the first 10 s instead. MKV pts are ms-rounded (60 fps → 16/17 ms gaps), hence the tolerance in `detect_vfr`.
- NVENC verified working on the RTX 4060 with Ubuntu ffmpeg 8.0.1; `STUDIO_FORCE_ENCODER=libx264` forces the fallback.
- Never use `-avoid_negative_ts make_zero` on re-encodes to MKV: it zeroes the first DTS, so B-frame delay makes every stream start at ~50 ms and breaks "extract t=0 == window.start_ms". Tests assert `start_time == 0`.
- Contact sheet = 16 sequential single-frame seeks + one tile pass. A single process with 16 seeked inputs used ~750 MB at 1080p; keyframe-only decode repeated frames.
- Components must set `boxSizing: "border-box"` themselves: the web stylesheet sets it globally, the headless render has no stylesheet (D-043).
- `pnpm --silent typecheck` hides tsc's error output: check the exit status (or drop `--silent`).
- `get_settings()` is cached: tests must use the `storage` fixture (sets env + clears cache).
- Windows NTFS partition mounts read-only if Windows hibernated / Fast Startup is on. Reference mode copes; nothing should ever try to write there.
- Web dev talks to the API only through Vite's `/api` proxy (`STUDIO_API_URL`), so there's no CORS setup. Keep it that way.
