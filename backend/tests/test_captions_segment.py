from studio.captions.segment import SegmentRules, script_words, segment_words


def W(text, s, e, p=0.9):
    return {"w": text, "s": s, "e": e, "p": p}


def words_from(text, start=0, step=250, dur=200):
    return [W(t, start + i * step, start + i * step + dur) for i, t in enumerate(text.split())]


def test_basic_line_limits():
    segs = segment_words(words_from("one two three four five six seven eight nine ten"))
    assert all(2 <= len(s.words) <= 5 for s in segs)
    assert all(s.end_ms - s.start_ms <= 1800 + 150 for s in segs)
    assert [s.id for s in segs] == [f"c{i + 1}" for i in range(len(segs))]


def test_breaks_on_pause_and_punctuation():
    ws = words_from("bro what are you doing") + words_from("push him now", start=3000)
    segs = segment_words(ws)
    assert [s.text for s in segs] == ["bro what are you doing", "push him now"]
    ws = [W("nice.", 0, 200), W("he's", 250, 400), W("one", 450, 600), W("shot", 650, 800)]
    assert [s.text for s in segment_words(ws)] == ["nice", "he's one shot"]


def test_keeps_question_and_exclamation():
    segs = segment_words([W("what", 0, 200), W("was", 250, 400), W("that?!", 450, 700)])
    assert segs[0].text == "what was that?!" and segs[0].words[-1].emph is True


def test_char_limit():
    long = "absolutely unbelievable incredible outrageous"
    segs = segment_words(words_from(long), rules=SegmentRules(max_chars=24))
    assert all(len(s.text) <= 24 + 4 for s in segs)


def test_orphan_merge():
    # 6 evenly spaced words: max_words=5 would leave "six" alone -> merged into the line
    segs = segment_words(words_from("one two three four five six"))
    assert [len(s.words) for s in segs] == [6]
    # but not across a long pause
    ws = words_from("one two three four five") + [W("six", 3000, 3200)]
    assert [len(s.words) for s in segment_words(ws)] == [5, 1]


def test_min_duration_does_not_overlap_next():
    ws = [W("go", 0, 100), W("now", 120, 200), W("wait", 400, 500), W("what", 520, 600)]
    segs = segment_words(ws, rules=SegmentRules(pause_ms=150))
    assert len(segs) == 2
    assert segs[0].end_ms <= segs[1].start_ms
    assert segs[1].end_ms - segs[1].start_ms >= 500


def test_clip_bounds_and_uncertainty():
    ws = [W("a", 0, 100, 0.2), W("b", 150, 300, 0.3), W("late", 5000, 5200)]
    segs = segment_words(ws, clip_duration_ms=1000)
    assert len(segs) == 1 and segs[0].uncertain and segs[0].end_ms <= 1000


def test_script_words_spread():
    ws = script_words("this is a test", 1000, start_ms=500)
    assert ws[0]["s"] == 500 and ws[-1]["e"] <= 1500
    assert all(a["e"] <= b["s"] for a, b in zip(ws, ws[1:], strict=False))
    assert script_words("", 1000) == []


def test_single_very_unsure_word_flags_line():
    ws = [W("blow", 0, 300, 0.07), W("what", 320, 500, 0.9), W("are", 520, 700, 0.95)]
    assert segment_words(ws)[0].uncertain is True
