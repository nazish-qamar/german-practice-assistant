"""Tagger reliability: the entry checks, two-model agreement, disputed entries, style notes
and the fallback when the second model fails. All with the fake GLM from conftest.py."""
import pytest

from german_tutor import cli, db, glm, report, tagger


@pytest.fixture
def two_models(fake_glm, monkeypatch):
    """Model A and model B each get a scripted reply: replies[model] = dict, or an Exception to raise."""
    monkeypatch.setattr(glm, "TAGGER_MODEL", "model-a")
    monkeypatch.setattr(glm, "TAGGER_MODEL_2", "model-b")
    replies = {}

    def json(system, user, model=None, effort=None):
        reply = replies[model]
        if isinstance(reply, Exception):
            raise reply
        return reply

    fake_glm.json = json
    fake_glm.chat = lambda messages: "Gut. Erzähl mehr."
    fake_glm.text = lambda system, user: "Focus on prepositions."
    return replies


def mistake(wrong, correct, category="sonstiges"):
    return {"wrong": wrong, "correct": correct, "category": category, "explanation": "why"}


def reply(fixed, *mistakes, style_notes=()):
    return {"corrected_sentence": fixed, "mistakes": list(mistakes), "style_notes": list(style_notes)}


def run_one_sentence(sentence):
    """A whole session with one sentence. Returns the logged mistakes and the report text."""
    conn = db.connect(":memory:")
    inputs = iter([sentence, "/ende"])
    session_id, notes = cli.run_session(conn, listen=lambda: next(inputs), speak=lambda t: None, topic="Alltag")
    text = report.build_report(conn, session_id, use_model=False, notes=notes)
    return db.session_mistakes(conn, session_id), text


# ---- Agreement ----

def test_same_error_split_differently_agrees(two_models, fake_glm):
    sentence = "Ich fahre mit dem Bus zu Arbeit."
    two_models["model-a"] = reply("Ich fahre mit dem Bus zur Arbeit.",
                                  mistake("zu Arbeit", "zur Arbeit", "präposition"))
    two_models["model-b"] = reply("Ich fahre mit dem Bus zur Arbeit.",
                                  mistake("zu", "zur", "artikel_genus"))
    result = tagger.tag(sentence)
    assert [(m["wrong"], m["correct"], m["category"]) for m in result["kept"]] == [
        ("zu Arbeit", "zur Arbeit", "präposition")]          # A's entry and A's category
    assert result["disputed"] == [] and result["single_model"] is False
    # both models ran at effort high
    assert {(model, effort) for _, _, model, effort in fake_glm.json_calls} == {
        ("model-a", "high"), ("model-b", "high")}


def test_repeated_word_in_sentence(two_models):
    sentence = "Die Frau sieht die Hund."
    two_models["model-a"] = reply("Die Frau sieht den Hund.", mistake("die Hund", "den Hund", "dativ_akkusativ"))
    two_models["model-b"] = reply("Die Frau sieht den Hund.", mistake("die", "den", "artikel_genus"))
    result = tagger.tag(sentence)
    assert [(m["wrong"], m["category"]) for m in result["kept"]] == [("die Hund", "dativ_akkusativ")]
    assert result["disputed"] == []     # B's "die" overlaps A's "die Hund", so it is not disputed too


def test_insertions_agree_when_they_insert_the_same_words(two_models):
    sentence = "Ich gehe heute Kino."
    two_models["model-a"] = reply("Ich gehe heute ins Kino.", mistake("", "ins", "präposition"))
    two_models["model-b"] = reply("Ich gehe heute ins Kino.", mistake("", "Ins.", "artikel_genus"))
    result = tagger.tag(sentence)
    assert [(m["correct"], m["category"]) for m in result["kept"]] == [("ins", "präposition")]
    assert result["disputed"] == []


def test_different_insertions_are_disputed(two_models):
    sentence = "Ich gehe heute Kino."
    two_models["model-a"] = reply("Ich gehe heute ins Kino.", mistake("", "ins", "präposition"))
    two_models["model-b"] = reply("Ich gehe heute zum Kino.", mistake("", "zum", "präposition"))
    result = tagger.tag(sentence)
    assert result["kept"] == []
    assert [(d["correct"], d["model"]) for d in result["disputed"]] == [("ins", "model-a"), ("zum", "model-b")]


# ---- Disputed entries and style notes are reported, never logged ----

def test_disputed_entry_is_reported_not_logged(two_models):
    sentence = "Ich warte für den Bus seit zwei Stunde."
    fixed = "Ich warte auf den Bus seit zwei Stunden."
    two_models["model-a"] = reply(fixed, mistake("für", "auf", "präposition"), mistake("Stunde", "Stunden", "plural"))
    two_models["model-b"] = reply(fixed, mistake("für", "auf", "präposition"))
    logged, text = run_one_sentence(sentence)
    assert [(m["wrong"], m["category"]) for m in logged] == [("für", "präposition")]
    assert "DISPUTED" in text
    assert "Stunde  ->  Stunden   [model-a]" in text
    assert "PLURAL" not in text                     # not in the logged part of the report


def test_style_notes_are_reported_not_logged(two_models):
    sentence = "Ich wohne in der Nähe von der Brücke."
    note = "'in der Nähe der Brücke' sounds more formal."
    two_models["model-a"] = reply(sentence, style_notes=[note])
    two_models["model-b"] = reply(sentence)
    logged, text = run_one_sentence(sentence)
    assert logged == []
    assert "No mistakes were logged in this session." in text
    assert "STYLE NOTES" in text and note in text


# ---- Second model fails ----

def test_model_b_fails_uses_model_a_alone(two_models):
    sentence = "Ich warte für den Bus."
    two_models["model-a"] = reply("Ich warte auf den Bus.", mistake("für", "auf", "präposition"))
    two_models["model-b"] = ValueError("GLM returned invalid JSON twice.")
    result = tagger.tag(sentence)
    assert result["single_model"] is True
    assert [m["wrong"] for m in result["kept"]] == ["für"]
    logged, text = run_one_sentence(sentence)
    assert [m["wrong"] for m in logged] == ["für"]
    assert "1 sentence(s) checked by one model only" in text


def test_model_a_fails_means_not_analysed(two_models):
    two_models["model-a"] = RuntimeError("network down")
    two_models["model-b"] = reply("Ich warte auf den Bus.", mistake("für", "auf", "präposition"))
    with pytest.raises(RuntimeError):
        tagger.tag("Ich warte für den Bus.")
    logged, _ = run_one_sentence("Ich warte für den Bus.")
    assert logged == []                         # B alone is never used


# ---- check_entries: deletion rule and the punctuation/capitalisation guard ----

def check(sentence, fixed, *mistakes):
    result = tagger.check_entries(sentence, reply(fixed, *mistakes))
    return [m["wrong"] for m in result["kept"]], [m["wrong"] for m in result["unverified"]]


def test_deletion_accepted_when_word_is_gone():
    assert check("Ich kann gut schwimmen zu.", "Ich kann gut schwimmen.", mistake("zu", "")) == (["zu"], [])


def test_deletion_compares_whole_words():
    # "zu" is inside "zur", but as a whole word it is gone, so the deletion is valid
    assert check("Ich gehe zu zur Arbeit.", "Ich gehe zur Arbeit.", mistake("zu", "")) == (["zu"], [])


def test_deletion_rejected_when_word_is_still_there():
    assert check("Ich gehe zu Arbeit.", "Ich gehe zu Arbeit.", mistake("zu", "")) == ([], ["zu"])


def test_deletion_rejected_when_word_not_in_sentence():
    assert check("Ich gehe zur Arbeit.", "Ich gehe zur Arbeit.", mistake("nach", "")) == ([], ["nach"])


def test_deletion_of_phrase_needs_words_in_order():
    sentence = "Ich habe das Buch gelesen das."
    assert check(sentence, "Ich habe das Buch.", mistake("gelesen das", "")) == (["gelesen das"], [])
    assert check(sentence, "Ich habe das Buch.", mistake("das gelesen", "")) == ([], ["das gelesen"])


def test_punctuation_or_capitalisation_only_is_dropped():
    sentence = "ich glaube dass er kommt"
    fixed = "Ich glaube, dass er kommt."
    kept, unverified = check(sentence, fixed, mistake("glaube dass", "glaube, dass"), mistake("ich", "Ich"))
    assert kept == [] and unverified == []


# ---- Splitting a turn into sentences ----

def test_split_after_end_marks_followed_by_a_space():
    assert tagger.split_sentences("Ich bin müde. Gehst du heute aus? Ja! Gut") == [
        "Ich bin müde.", "Gehst du heute aus?", "Ja!", "Gut"]
    assert tagger.split_sentences("ohne Punkt und Komma") == ["ohne Punkt und Komma"]
    assert tagger.split_sentences("Ich weiß nicht... Vielleicht.") == ["Ich weiß nicht...", "Vielleicht."]
    assert tagger.split_sentences("Das kostet 3.50 Euro. Gut") == ["Das kostet 3.50 Euro.", "Gut"]


def test_no_split_after_a_date():
    assert tagger.split_sentences("Am 3. Mai fahre ich nach Köln. Kommst du mit?") == [
        "Am 3. Mai fahre ich nach Köln.", "Kommst du mit?"]
    assert tagger.split_sentences("Heute ist der 22. Dezember. Bald ist Weihnachten.") == [
        "Heute ist der 22. Dezember.", "Bald ist Weihnachten."]


def test_no_split_after_abbreviations():
    assert tagger.split_sentences("Ich esse gern Obst, z. B. Äpfel. Du auch?") == [
        "Ich esse gern Obst, z. B. Äpfel.", "Du auch?"]
    assert tagger.split_sentences("Ich esse gern Obst, z.B. Äpfel. Du auch?") == [
        "Ich esse gern Obst, z.B. Äpfel.", "Du auch?"]
    assert tagger.split_sentences("Das dauert ca. zwei Stunden, d. h. bis drei. Dann gehe ich.") == [
        "Das dauert ca. zwei Stunden, d. h. bis drei.", "Dann gehe ich."]
    assert tagger.split_sentences("Dr. Weber wohnt in Nr. 5 im zweiten Stock. Er ist nett.") == [
        "Dr. Weber wohnt in Nr. 5 im zweiten Stock.", "Er ist nett."]


def test_known_limit_a_sentence_ending_in_a_number_is_not_split():
    # the price of the date rule: "Ich bin 30. Und du?" stays one sentence (tagged together)
    assert tagger.split_sentences("Ich bin 30. Und du?") == ["Ich bin 30. Und du?"]


def test_a_turn_with_three_sentences_is_tagged_sentence_by_sentence(two_models, fake_glm):
    turn = "Ich war nach Amsterdam gefahren. Ja. Es war sehr schön dort. Am 3. Mai fahre ich wieder."
    tagged = ["Ich war nach Amsterdam gefahren.", "Es war sehr schön dort.", "Am 3. Mai fahre ich wieder."]

    def json(system, user, model=None, effort=None):
        if user == tagged[0]:
            return reply("Ich bin nach Amsterdam gefahren.", mistake("war", "bin", "perfekt_partizip"))
        return reply(user)
    fake_glm.json = json

    logged, text = run_one_sentence(turn)
    users = sorted(user for _, user, _, _ in fake_glm.json_calls)
    assert users == sorted(tagged * 2)        # 3 tagger runs, models A and B each; "Ja." too short
    assert [(m["wrong"], m["sentence"]) for m in logged] == [("war", tagged[0])]
    assert turn not in text                   # the report shows only the sentence with the mistake


# ---- Overlapping kept entries: one mistake is logged once ----

def test_overlapping_entries_keep_the_longer_one(two_models):
    sentence = "Ich wohne in der Nederlande."
    both = reply("Ich wohne in den Niederlanden.",
                 mistake("der", "den", "artikel_genus"),
                 mistake("der Nederlande", "den Niederlanden", "rechtschreibung"))
    two_models["model-a"] = both
    two_models["model-b"] = both
    logged, _ = run_one_sentence(sentence)
    assert [(m["wrong"], m["category"]) for m in logged] == [("der Nederlande", "rechtschreibung")]
