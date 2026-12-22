"""The report section BESSER FORMULIERT: more advanced versions of the learner's sentences."""
import pytest

from german_tutor import cli, db, report

TIRED = "Ich war müde, aber ich bin zur Arbeit gegangen."
TIRED_BETTER = "Obwohl ich müde war, bin ich zur Arbeit gegangen."
RAIN = "Es hat geregnet und wir sind zu Hause geblieben."
RAIN_BETTER = "Wegen des Regens sind wir zu Hause geblieben."
HEADING = f"BESSER FORMULIERT ({report.LEVEL})"


def item(original, better, why="more natural"):
    return {"original": original, "better": better, "why": why}


def suggest(fake_glm, sentences, *items):
    """Run suggest_phrases with a GLM that answers with these items."""
    fake_glm.json = lambda system, user, model=None, effort=None: {"suggestions": list(items)}
    return report.suggest_phrases(sentences)


def build(fake_glm, sentences, reply, **other_notes):
    """The report text of a session without mistakes. reply() is the GLM answer."""
    fake_glm.json = lambda system, user, model=None, effort=None: reply()
    conn = db.connect(":memory:")
    session_id = db.start_session(conn)
    return report.build_report(conn, session_id, notes={"sentences": sentences, **other_notes})


# --- the section in the report ---

def test_section_appears_between_style_notes_and_disputed(fake_glm):
    disputed = {"sentence": "Ich mag das viel.", "wrong": "viel", "correct": "sehr", "model": "b"}
    text = build(fake_glm, [TIRED], lambda: {"suggestions": [item(TIRED, TIRED_BETTER, "obwohl links both ideas")]},
                 style_notes=[{"sentence": RAIN, "note": "fine"}], single_model=1, disputed=[disputed])
    assert (f"  Sentence: {TIRED}\n  Better:   {TIRED_BETTER}\n"
            "  Why:      obwohl links both ideas\n") in text
    places = [text.index(part) for part in ("STYLE NOTES", HEADING, "one model only", "DISPUTED")]
    assert places == sorted(places)


def test_empty_result_omits_the_section(fake_glm):
    text = build(fake_glm, [TIRED], lambda: {"suggestions": []})
    assert len(fake_glm.json_calls) == 1
    assert "BESSER FORMULIERT" not in text


def test_failed_call_omits_the_section(fake_glm):
    def broken():
        raise RuntimeError("network down")

    text = build(fake_glm, [TIRED], broken)
    assert len(fake_glm.json_calls) == 1
    assert "SESSION REPORT" in text
    assert "BESSER FORMULIERT" not in text
    assert "network down" not in text


@pytest.mark.parametrize("reply", [{}, [], {"suggestions": None}, {"suggestions": ["text"]},
                                   {"suggestions": [{"original": TIRED}]}])
def test_malformed_reply_omits_the_section(fake_glm, reply):
    assert "BESSER FORMULIERT" not in build(fake_glm, [TIRED], lambda: reply)


def test_nothing_is_written_to_the_database(fake_glm, capsys):
    fake_glm.json = lambda system, user, model=None, effort=None: {"suggestions": [item(TIRED, TIRED_BETTER)]}
    conn = db.connect(":memory:")
    session_id = db.start_session(conn)
    before = list(conn.iterdump())
    cli.after_session(conn, session_id, {"sentences": [TIRED]}, ask=lambda prompt: "n")
    assert TIRED_BETTER in capsys.readouterr().out
    assert list(conn.iterdump()) == before


# --- checking the suggestions ---

def test_identical_suggestion_is_dropped(fake_glm):
    same = "ich war müde aber ich bin zur arbeit gegangen!"  # only case and punctuation differ
    result = suggest(fake_glm, [TIRED, RAIN], item(TIRED, same), item(RAIN, RAIN_BETTER))
    assert [s["original"] for s in result] == [RAIN]


def test_unknown_original_is_dropped(fake_glm):
    result = suggest(fake_glm, [TIRED], item("Das habe ich nie so gesagt.", "Erfunden."), item(TIRED, TIRED_BETTER))
    assert [s["original"] for s in result] == [TIRED]


def test_only_one_suggestion_per_sentence(fake_glm):
    result = suggest(fake_glm, [TIRED], item(TIRED, TIRED_BETTER), item(TIRED, "Trotz Müdigkeit ging ich zur Arbeit."))
    assert [s["better"] for s in result] == [TIRED_BETTER]


def test_at_most_three_after_dropping_bad_ones(fake_glm):
    sentences = [f"Das ist mein langer Satz {i}" for i in range(8)]
    items = [item(s, f"Besser {s}") for s in sentences]
    result = suggest(fake_glm, sentences, item("Unbekannt", "Besser"), *items)
    assert [s["original"] for s in result] == sentences[:3]


CALL = "Ich rufe dich an, wenn ich zu Hause bin."


@pytest.mark.parametrize("better", [
    "Ich ruf dich an, sobald ich da bin.",
    "Sobald ich zuhause bin, melde ich mich bei dir.",
    "Ich hab' vor, mich später bei dir zu melden.",
    "Hab ich Zeit, melde ich mich bei dir.",
    "Ich melde mich für 'ne Minute bei dir.",
    "Ich melde mich für nen Moment bei dir.",
    "Ich melde mich ned später bei dir.",
])
def test_colloquial_suggestion_is_dropped(fake_glm, better):
    assert suggest(fake_glm, [CALL], item(CALL, better)) == []


@pytest.mark.parametrize("better", [
    "Sobald ich zu Hause bin, melde ich mich bei dir.",
    "Sobald ich nach Hause gekommen bin, rufe ich dich an.",
    "Sobald ich Zeit habe, melde ich mich bei dir.",
])
def test_standard_german_suggestion_is_kept(fake_glm, better):
    assert [s["better"] for s in suggest(fake_glm, [CALL], item(CALL, better))] == [better]


def test_colloquial_suggestion_does_not_take_a_place(fake_glm):
    sentences = [f"Das ist mein langer Satz {i}" for i in range(4)]
    items = [item(sentences[0], "Ich hab einen Satz")] + [item(s, f"Besser {s}") for s in sentences]
    result = suggest(fake_glm, sentences, *items)
    assert [s["better"] for s in result] == [f"Besser {s}" for s in sentences[:3]]


# --- which sentences are sent ---

def test_short_sentences_are_not_sent(fake_glm):
    suggest(fake_glm, ["Das ist sehr gut.", "Das ist wirklich sehr gut."])  # 4 and 5 words
    assert fake_glm.json_calls[0][1] == "Das ist wirklich sehr gut."


def test_no_call_without_a_long_sentence(fake_glm):
    assert suggest(fake_glm, ["Ja, gern."]) == []
    assert fake_glm.json_calls == []


def test_only_the_ten_longest_are_sent_once_each(fake_glm):
    sentences = [" ".join(["wort"] * n) for n in range(5, 17)]  # 5 to 16 words
    suggest(fake_glm, sentences + sentences)
    sent = fake_glm.json_calls[0][1].split("\n")
    assert [len(s.split()) for s in sent] == list(range(16, 6, -1))


def test_default_model_and_level_are_used(fake_glm):
    suggest(fake_glm, [TIRED])
    system, _user, model, effort = fake_glm.json_calls[0]
    assert (model, effort) == (None, None)  # None means: default chat model, ZAI_EFFORT
    assert f"level {report.LEVEL}" in system


@pytest.mark.parametrize("rule", [
    "They are already correct.",
    "For at most 3 of them",
    f"a more advanced but still natural version at level {report.LEVEL} with the SAME meaning",
    # allowed
    "a connector (sobald, nachdem, obwohl, während), but only for a relation the original already expresses",
    'sobald only for a "wenn" that means "as soon as", never for "if" or "whenever"',
    "obwohl only if there is already a contrast",
    "nachdem or während only if the order in time is already clear",
    "a subordinate clause or an infinitive group",
    "nominal style or a participle phrase, where it sounds natural",
    "a fixed expression or collocation (sich melden)",
    'Use "in der Regel" only to replace "meistens" or "normalerweise"',
    '"Ich rufe dich an, wenn ich zu Hause bin." -> "Sobald ich zu Hause bin, melde ich mich bei dir."',
    # forbidden
    'Contractions and colloquial forms: ruf, hab, zuhause, "was" for "etwas", "noch was"',
    "New facts, and new time or quantity words (such as manchmal, täglich)",
    "Turning two statements into cause and effect, or into a contrast, unless the original says so",
    "Grammar corrections. If a sentence seems to contain a mistake, skip it",
    # the rest
    "natural standard German that also works in a conversation with a colleague",
    "If there is no better version without changing the meaning, return nothing for that sentence",
    '"why" is one short sentence in English that names the structure you used',
    "no grammar rules and no claims about the meaning",
])
def test_prompt_contains_the_rule(rule):
    assert rule in " ".join(report.PHRASES_SYSTEM.split())  # line breaks do not matter


def collected(fake_glm, monkeypatch, **tag_result):
    """notes["sentences"] after a session with one sentence and this tagger result."""
    result = {"fixed": "FIXED", "kept": [], "unverified": [], "disputed": [], "style_notes": [],
              "single_model": False, **tag_result}
    monkeypatch.setattr(cli.tagger, "tag", lambda sentence: result)
    fake_glm.chat = lambda messages: "Hallo!"
    inputs = iter([TIRED, "/ende"])
    _, notes = cli.run_session(db.connect(":memory:"), lambda: next(inputs), lambda text: None, "Alltag")
    return notes["sentences"]


def test_sentence_is_not_sent_if_model_b_failed(fake_glm, monkeypatch):
    assert collected(fake_glm, monkeypatch, single_model=False) == [TIRED]
    assert collected(fake_glm, monkeypatch, single_model=True) == []


def test_sentence_is_not_sent_if_a_correction_is_unverified(fake_glm, monkeypatch):
    unverified = {"wrong": "der", "correct": "dem", "category": "artikel_genus"}
    assert collected(fake_glm, monkeypatch, unverified=[]) == [TIRED]
    assert collected(fake_glm, monkeypatch, unverified=[unverified]) == []


def test_session_collects_only_reliable_sentences(fake_glm, monkeypatch):
    mistake = {"wrong": "der", "correct": "dem", "category": "artikel_genus"}

    def tag(sentence):
        if sentence == "Satz kaputt.":
            raise RuntimeError("model A failed")
        return {"fixed": f"FIXED {sentence}", "unverified": [], "style_notes": [], "single_model": False,
                "kept": [mistake] if "logged" in sentence or "both" in sentence else [],
                "disputed": [{**mistake, "model": "b"}] if "disputed" in sentence or "both" in sentence else []}

    monkeypatch.setattr(cli.tagger, "tag", tag)
    fake_glm.chat = lambda messages: "Hallo!"
    inputs = iter(["Satz logged. Satz disputed. Satz both. Satz richtig. Satz kaputt.", "/ende"])
    _, notes = cli.run_session(db.connect(":memory:"), lambda: next(inputs), lambda text: None, "Alltag")
    assert notes["sentences"] == ["FIXED Satz logged.", "Satz richtig."]
