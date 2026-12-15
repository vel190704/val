"""F6: music and sound suggestions from what the moments are (analysis/context.py). Pure.

Every suggestion is a separate, explained, optional change; nothing is applied here.
- mood of the Short = the categories the evidence supports, weighted by confidence
  (no category -> no mood -> no music suggestion: a guess could fight the moment);
- music: library tracks with a known licence whose analysed mood (beats.py `mood_auto`) or
  emotions / tags fit; never replaces the creator's music unless they confirm (`replaces`);
- beat alignment: shift the music file so a beat lands on the payoff (beat grid of C), and
  say which switches (teaser / freeze / replay boundaries) land on a beat;
- drops: the music cuts out for a comedic beat (at the payoff of a fail / unexpected outcome)
  or just before a punchline (a reaction that lands); stored as `audio.music.drops`;
- SFX: library sound effects whose emotions fit, at the payoff;
- level: music level by mood, lower and ducked when people talk (speech clarity).
Times: clip time unless named `_out`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from studio.analysis.context import CATEGORIES, MomentContext
from studio.memes import UNKNOWN_LICENCES, AssetInfo, emotions_from_tags, split
from studio.schema import Composition
from studio.timeline import build_edit_list, switch_times

MOOD_OF = {
    "clutch": "hype", "impressive_gameplay": "hype", "celebration": "hype",
    "unexpected_success": "hype", "panic": "tense", "surprise": "tense",
    "funny_communication": "comedic", "embarrassing_failure": "comedic",
    "awkward_silence": "comedic", "unexpected_outcome": "comedic", "frustration": "comedic",
}
# what each Short mood wants from beats.py's mood_auto (calm | medium | hype)
MUSIC_FOR = {"hype": {"hype": 1.0, "medium": 0.5}, "tense": {"medium": 1.0, "hype": 0.6},
             "comedic": {"medium": 1.0, "calm": 0.6}, "calm": {"calm": 1.0, "medium": 0.5}}
LEVEL = {"hype": 0.5, "tense": 0.4, "comedic": 0.35, "calm": 0.3}
SPEECH_LEVEL, SPEECH_DUCKED = 0.35, 0.15
DROP_AT_PAYOFF = {"embarrassing_failure", "unexpected_outcome", "frustration"}
PUNCHLINE = {"funny_communication", "awkward_silence", "embarrassing_failure"}
BEAT_TOL_MS = 60  # a switch this close to a beat counts as on it
MIN_CONF = 0.3  # categories below this don't set the mood or trigger effects
MAX_DROPS, MAX_SFX = 2, 3
SFX_GAP_MS = 1500


@dataclass
class MusicInfo:
    id: str
    name: str
    licence: str
    attribution: str | None
    source_url: str | None
    tags: list[str]
    emotions: list[str]
    bpm: float | None
    beat_offset_ms: int | None
    mood: str | None  # calm | medium | hype (beats.py) or None = not analysed
    duration_ms: int | None = None

    @property
    def usable(self) -> bool:
        return self.licence.strip().lower() not in UNKNOWN_LICENCES

    def licence_line(self) -> str:
        return " · ".join(x for x in (self.licence, self.attribution, self.source_url) if x)


def music_infos(s) -> list[MusicInfo]:  # noqa: ANN001
    from sqlmodel import select

    from studio.db.models import LibraryItem

    rows = s.exec(select(LibraryItem).where(LibraryItem.kind == "music")).all()
    return [MusicInfo(r.id, r.name, r.licence or "", r.attribution, r.source_url, split(r.tags),
                      split(r.emotions), r.bpm, r.beat_offset_ms, r.mood_auto, r.duration_ms)
            for r in rows]


@dataclass
class AudioSuggestion:
    kind: str  # music | align | drop | sfx | level | beat_note
    title: str
    reasons: list[str]
    evidence_ids: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)  # what Apply needs (see audioChoice.ts)
    licence: str | None = None
    requires_confirm: bool = False  # replaces something the creator chose
    needs_music: bool = False  # only makes sense once there is music
    moment_key: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def short_mood(contexts: list[MomentContext]) -> tuple[str | None, dict[str, float], list[str]]:
    """(mood, score per mood, why). Each moment counts its best category per mood."""
    score: dict[str, float] = {}
    why: dict[str, list[str]] = {}
    for ctx in contexts:
        best: dict[str, tuple[float, str]] = {}
        for c in ctx.categories:
            m = MOOD_OF.get(c.category)
            if m and c.confidence >= MIN_CONF and c.confidence > best.get(m, (0, ""))[0]:
                best[m] = (c.confidence, f"{c.label} ({round(c.confidence * 100)}%, "
                                         f"{c.basis}): {c.reason}")
        for m, (v, r) in best.items():
            score[m] = round(score.get(m, 0) + v, 3)
            why.setdefault(m, []).append(r)
    if not score:
        return None, {}, []
    mood = max(score, key=lambda k: (score[k], k == "hype"))
    return mood, score, why[mood]


def voice_tracks(c: Composition) -> list:
    return [t for t in c.audio.tracks if not t.mute and (
        t.kind in ("narration", "speaker")
        or (t.label or "") in ("my_mic", "voice_chat") or (t.label or "").startswith("player:"))]


def speech_present(c: Composition) -> tuple[bool, str]:
    voice = voice_tracks(c)
    if voice:
        return True, f"{len(voice)} voice track(s) play ({', '.join(t.id for t in voice[:3])})"
    if c.captions.enabled and c.captions.source == "transcript" and c.captions.segments:
        return True, "the captions are a transcript of speech"
    return False, ""


def beat_phase_out(m, el) -> float | None:  # noqa: ANN001
    """Output time of the first beat (mod period), as timeline.beat_grid."""
    if not m or not m.bpm:
        return None
    period = 60000 / m.bpm
    return (el.map(m.start_ms) + (m.beat_offset_ms or 0) - m.source_offset_ms) % period


def rank_music(music_lib: list[MusicInfo], mood: str, why0: str,
               used_recently: dict[str, int]) -> list[tuple[float, MusicInfo, list[str]]]:
    """Licensed tracks that fit a mood, best first: (score, track, why)."""
    pick = []
    for x in music_lib:
        if not x.usable:
            continue
        fit_mood = MUSIC_FOR[mood].get(x.mood or "", 0.0)
        feels = set(x.emotions or emotions_from_tags(x.tags))
        fit_em = 1.0 if feels & {k for k, v in MOOD_OF.items() if v == mood} else 0.0
        sc = max(fit_mood, fit_em)
        if sc <= 0:
            continue
        why = [why0]
        why.append(f"its energy is {x.mood}" if fit_mood else
                   "its emotions / tags fit" if x.emotions else "its tags fit")
        rep = used_recently.get(x.id, 0)
        if rep:
            sc *= 1 - min(0.3, 0.1 * rep)
            why.append(f"used in {rep} recent Short(s): ranked lower")
        pick.append((round(sc, 3), x, why))
    pick.sort(key=lambda p: (-p[0], p[1].name))
    return pick


def align_offset(source_offset_ms: int, phase: float, period: float, target_out: int
                 ) -> tuple[int, int]:
    """(new source_offset_ms, beat error before) so that a beat lands on `target_out`.
    Beats play at start + beat - offset: a lower offset moves them later."""
    r = (target_out - phase) % period  # the beat before the target is r ms early
    err = round(min(r, period - r))
    options = [round(source_offset_ms - r), round(source_offset_ms + period - r)]
    options = [o for o in options if o >= 0] or [round(source_offset_ms + period - r)]
    return min(options, key=lambda o: abs(o - source_offset_ms)), err


def _on_beat(times: list[int], phase: float, period: float) -> int:
    return sum(1 for t in times if min((t - phase) % period, period - (t - phase) % period)
               <= BEAT_TOL_MS)


def _clip(ms: int | None, clip_in: int) -> int | None:
    return None if ms is None else ms - clip_in


def _sfx_fit(a: AssetInfo, ctx: MomentContext) -> tuple[float, str, str]:
    best = (0.0, "", "")
    for c in ctx.categories:
        w = a.feels.get(c.category)
        if w and c.confidence >= MIN_CONF and w[0] * c.confidence > best[0]:
            best = (round(w[0] * c.confidence, 3), c.category, w[1])
    return best


def suggest(contexts: list[MomentContext], c: Composition, music_lib: list[MusicInfo],
            sfx_lib: list[AssetInfo], *, used_recently: dict[str, int] | None = None
            ) -> tuple[list[AudioSuggestion], dict, list[str]]:
    """(suggestions, summary, notes)."""
    used_recently = used_recently or {}
    notes: list[str] = []
    out: list[AudioSuggestion] = []
    clip_in, clip_ms = c.clip.in_ms, c.clip.duration_ms
    el = build_edit_list(c)
    m = c.audio.music
    mood, scores, mood_why = short_mood(contexts)
    talk, talk_why = speech_present(c)
    current = next((x for x in music_lib if m and x.id == m.asset_id), None)
    summary = {"mood": mood, "mood_scores": scores, "mood_reasons": mood_why,
               "speech": talk, "speech_reason": talk_why,
               "music": None if not m else {
                   "asset_id": m.asset_id, "name": current.name if current else "music file",
                   "licence": (current.licence_line() if current else (m.licence_note or "")),
                   "bpm": m.bpm, "analysed": bool(m.bpm)}}
    if m and current and not current.usable:
        notes.append(f"your music \"{current.name}\" has no known licence: check you may use it")
    if mood is None:
        notes.append("no moment has a category the evidence supports, so there is no mood to "
                     "pick music for (scan the HUD / transcribe in the Clip step)")

    # moments' key times (clip time), the strongest first
    moments = []
    for ctx in contexts:
        pay = _clip(ctx.payoff_ms, clip_in)
        if pay is None or not 0 <= pay < clip_ms:
            continue
        cats = {x.category: x for x in ctx.categories if x.confidence >= MIN_CONF}
        moments.append((ctx, pay, cats))
    moments.sort(key=lambda x: -max((k.confidence for k in x[2].values()), default=0))
    payoff_out = el.map(moments[0][1]) if moments else None

    # music
    if mood:
        pick = rank_music(music_lib, mood, f"the Short reads as {mood}: {mood_why[0]}",
                          used_recently)
        skipped = [x.name for x in music_lib if not x.usable]
        if skipped:
            notes.append("music with an unknown licence is never suggested: " + ", ".join(skipped))
        for sc, x, why in pick[:3]:
            if m and m.asset_id == x.id:
                continue
            data = {"asset_id": x.id, "bpm": x.bpm or None, "beat_offset_ms": x.beat_offset_ms,
                    "source_offset_ms": 0, "fit": sc}
            if x.bpm and payoff_out is not None:  # start the file so a beat hits the payoff
                period = 60000 / x.bpm
                phase = (el.map(0) + (x.beat_offset_ms or 0)) % period
                data["source_offset_ms"], _ = align_offset(0, phase, period, payoff_out)
                why.append("starts so a beat lands on the payoff")
            elif not x.bpm:
                why.append("not analysed yet: analyse it to align the beat")
            out.append(AudioSuggestion(
                "music", x.name, why, data=data, licence=x.licence_line(),
                requires_confirm=bool(m),
                warnings=["replaces the music you chose"] if m else []))
        if not pick and music_lib:
            notes.append(f"no music in the library fits a {mood} Short (analyse tracks for "
                         "their energy or give them emotions)")
        elif not music_lib:
            notes.append("the library has no music")

    # beat alignment of the current music + switches on the beat
    if m and m.bpm and payoff_out is not None:
        period = 60000 / m.bpm
        phase = beat_phase_out(m, el)
        new_off, err = align_offset(m.source_offset_ms, phase, period, payoff_out)
        sw = switch_times(el)
        if err > BEAT_TOL_MS:
            ctx = moments[0][0]
            new_phase = beat_phase_out(m.model_copy(update={"source_offset_ms": new_off}), el)
            why = [f"the payoff ({ctx.payoff}) is {err} ms off the beat"]
            if sw:
                why.append(f"switches on the beat: {_on_beat(sw, phase, period)} of {len(sw)} "
                           f"now, {_on_beat(sw, new_phase, period)} after")
            out.append(AudioSuggestion("align", "Put a beat on the payoff", why,
                                       data={"source_offset_ms": new_off},
                                       moment_key=ctx.key))
        for t in sw:
            d = (t - phase) % period
            off = round(min(d, period - d))
            if off > BEAT_TOL_MS:
                shift = -round(d) if d <= period / 2 else round(period - d)
                out.append(AudioSuggestion(
                    "beat_note", f"Switch at {t / 1000:.2f} s is {off} ms off the beat",
                    [f"moving that hook boundary by {shift:+d} ms (or the music) puts it on "
                     "a beat"], data={"out_ms": t, "shift_ms": shift}))
    elif m and not m.bpm:
        notes.append("your music isn't analysed: analyse it (Audio step) for beat suggestions")

    # drops: comedic beat at the payoff, or silence just before a punchline
    taken = [(d.start_ms, d.end_ms) for d in (m.drops if m else [])]
    drops = 0
    for ctx, pay, cats in moments:
        if drops >= MAX_DROPS:
            break
        react = ctx.reaction
        span, why, cat = None, [], None
        if hit := next((cats[k] for k in DROP_AT_PAYOFF if k in cats), None):
            end = min(pay + 1200, clip_ms)
            if react:
                end = min(max(end, _clip(react["start_ms"], clip_in) + 300), pay + 2500,
                          clip_ms)
            span, cat = (pay, end), hit
            why = [f"{hit.label} ({round(hit.confidence * 100)}%, {hit.basis}): {hit.reason}",
                   "the music cuts out on the payoff so the moment lands"]
        elif react and (hit := next((cats[k] for k in PUNCHLINE if k in cats), None)):
            r0 = _clip(react["start_ms"], clip_in)
            span, cat = (max(0, r0 - 600), min(clip_ms, r0 + 200)), hit
            why = [f"{hit.label} ({round(hit.confidence * 100)}%, {hit.basis}): {hit.reason}",
                   f"a short silence before the reaction (\"{react.get('text', '')[:40]}\")"]
        if not span or span[1] - span[0] < 100:
            continue
        if any(a < span[1] and span[0] < b for a, b in taken):
            continue
        taken.append(span)
        drops += 1
        out.append(AudioSuggestion(
            "drop", f"Music drop {span[0] / 1000:.1f}–{span[1] / 1000:.1f} s", why,
            evidence_ids=cat.evidence_ids if cat else [],
            data={"start_ms": span[0], "end_ms": span[1]}, needs_music=not m,
            moment_key=ctx.key))

    # SFX at the payoff
    have = [o.start_ms for o in c.overlays if o.type == "sfx"]
    sfx_n = 0
    sfx_skipped = sorted({a.name for a in sfx_lib if a.kind == "sfx" and not a.usable})
    for ctx, pay, _cats in moments:
        if sfx_n >= MAX_SFX:
            break
        if any(abs(t - pay) < SFX_GAP_MS for t in have):
            continue
        ranked = sorted(((*_sfx_fit(a, ctx), a) for a in sfx_lib
                         if a.kind == "sfx" and a.usable), key=lambda x: (-x[0], x[3].name))
        ranked = [x for x in ranked if x[0] >= 0.25]
        if not ranked:
            continue
        fit, cat, src, a = ranked[0]
        cobj = next(x for x in ctx.categories if x.category == cat)
        length = min(a.duration_ms or 1500, 2500)
        out.append(AudioSuggestion(
            "sfx", a.name, [f"{cobj.label} ({round(cobj.confidence * 100)}%, {cobj.basis}): "
                            f"{cobj.reason}", f"the sound is for {CATEGORIES[cat]} ({src})",
                            f"on the payoff: {ctx.payoff}"],
            evidence_ids=cobj.evidence_ids, licence=a.licence,
            data={"asset_id": a.id, "start_ms": pay, "end_ms": min(clip_ms, pay + length),
                  "gain_db": -3.0, "fit": fit}, moment_key=ctx.key))
        have.append(pay)
        sfx_n += 1
    if sfx_skipped:
        notes.append("sound effects with an unknown licence are never suggested: "
                     + ", ".join(sfx_skipped))

    # level / speech clarity
    d = c.audio.ducking
    if m or any(s.kind == "music" for s in out):
        want = LEVEL.get(mood or "", d.music_gain_normal)
        why = [f"a {mood} Short" if mood else "keeps your level"]
        if talk:
            want = min(want, SPEECH_LEVEL)
            why.append(f"people talk ({talk_why}): music stays under the voices")
        change: dict = {}
        if abs(want - d.music_gain_normal) > 0.05:
            change["music_gain_normal"] = round(want, 2)
        if talk and not d.enabled:
            change["enabled"] = True
            why.append("ducking is off: speech would compete with the music")
        if talk and d.music_gain_ducked > SPEECH_DUCKED:
            change["music_gain_ducked"] = SPEECH_DUCKED
        keys = set(d.duck_under)
        missing = sorted({t.label or t.kind for t in voice_tracks(c)
                          if t.kind not in keys and (t.label or "") not in keys})
        if missing:
            change["duck_under"] = [*d.duck_under, *missing]
            why.append("the music doesn't duck under " + ", ".join(missing) + " yet")
        if change:
            out.append(AudioSuggestion("level", "Music level", why, data=change))
    return out, summary, notes
