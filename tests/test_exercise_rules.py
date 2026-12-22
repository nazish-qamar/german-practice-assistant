"""Exercise rules: one error per correct_the_sentence, one blank and no leaks per fill_in,
fair grading, and no padding with bad exercises. All with the fake GLM from conftest.py."""
import pytest

from german_tutor import db, exercises


@pytest.fixture(autouse=True)
def level_a1(monkeypatch):
    """The sentences in this file are short on purpose. test_exercise_level.py tests B2."""
    monkeypatch.setattr(exercises, "LEVEL", "A1")


def fill_in(prompt, answer, hint="the rule in general terms"):
    return {"type": "fill_in", "prompt": prompt, "answer": answer, "hint": hint, "based_on": 1}


def correct(prompt, answer):
    return {"type": "correct_the_sentence", "prompt": prompt, "answer": answer, "hint": "", "based_on": 1}


@pytest.fixture
def make(fake_glm):
    """make(candidates, category) runs exercises.generate on these candidates.
    The fake solver always agrees with the reference, so only the code rules can drop one."""
    def run(candidates, category="dativ_akkusativ"):
        answers = {c["prompt"]: c["answer"] for c in candidates}

        def json(system, user, model=None, effort=None):
            if system.startswith("You write"):
                return {"exercises": [dict(c) for c in candidates]}
            if system.startswith("You solve"):
                return {"answer": answers[user.split("Exercise: ", 1)[1]]}
            raise AssertionError("the judge must not be called here")

        fake_glm.json = json
        conn = db.connect(":memory:")
        db.log_mistake(conn, db.start_session(conn), category, "a", "b")
        return exercises.generate(conn, category)
    return run


def kept(make, candidate, category="dativ_akkusativ"):
    return len(make([candidate], category)) == 1


# ---- correct_the_sentence: exactly one small change ----

def test_valid_correct_the_sentence_passes(make):
    assert kept(make, correct("Ich warte für den Bus.", "Ich warte auf den Bus."), "präposition")


def test_missing_final_full_stop_is_not_a_second_error(make):
    assert kept(make, correct("Ich warte für den Bus", "Ich warte auf den Bus."), "präposition")


def test_capitalisation_plus_grammar_is_dropped(make):
    # the real case: a capitalisation mistake on top of the practised one
    assert not kept(make, correct("ich fahre mit die Bus.", "Ich fahre mit dem Bus."))


def test_spelling_plus_grammar_is_dropped(make):
    assert not kept(make, correct("Ich fahre mit die Bus zur Arbiet.", "Ich fahre mit dem Bus zur Arbeit."))


def test_change_over_three_words_is_dropped(make):
    assert not kept(make, correct("Er wartet seit einer langen Zeit auf den Bus.",
                                  "Er wartet schon sehr lange auf den Bus."), "wortwahl")


def test_word_order_change_passes(make):
    assert kept(make, correct("Morgen ich gehe ins Kino.", "Morgen gehe ich ins Kino."), "wortstellung")
    assert kept(make, correct("Ich morgen gehe ins Kino.", "Morgen gehe ich ins Kino."), "wortstellung")


def test_word_order_change_over_five_words_is_dropped(make):
    assert not kept(make, correct("Ich habe gespielt gestern mit meinem Bruder Fußball.",
                                  "Ich habe gestern mit meinem Bruder Fußball gespielt."), "wortstellung")


def test_word_order_exercise_with_a_changed_word_is_dropped(make):
    assert not kept(make, correct("Morgen ich gehe ins Kino.", "Morgen gehe ich in das Kino."), "wortstellung")


# ---- fill_in: one blank, no brackets, short answer, answer not in the hint ----

def test_valid_fill_in_passes_even_if_the_answer_word_is_in_the_sentence(make):
    assert kept(make, fill_in("Der Mann gibt ___ Frau das Buch.", "der", hint="dative after geben"))


def test_fill_in_with_two_blanks_is_dropped(make):
    assert not kept(make, fill_in("Ich gebe ___ Mann ___ Buch.", "dem"))


def test_fill_in_with_brackets_is_dropped(make):
    assert not kept(make, fill_in("Ich gehe ___ Arbeit. (zu + der)", "zur"), "artikel_genus")
    assert not kept(make, fill_in("Ich gehe ___ [zu] Arbeit.", "zur"), "artikel_genus")


def test_fill_in_with_answer_in_hint_is_dropped(make):
    assert not kept(make, fill_in("Ich gehe ___ Arbeit.", "zur", hint="Use zur with Arbeit."), "artikel_genus")


def test_fill_in_with_long_answer_is_dropped(make):
    assert not kept(make, fill_in("Ich ___ jeden Tag.", "gehe mit dem Bus"), "verbkonjugation")


# ---- Fewer than 3 good exercises: use them, never pad ----

def test_fewer_good_exercises_are_used_without_padding(make, fake_glm):
    good = [fill_in("Ich fahre mit ___ Bus.", "dem"), correct("Ich helfe die Frau.", "Ich helfe der Frau.")]
    bad = [fill_in("Ich gebe ___ Mann ___ Buch.", "dem"),
           correct("ich fahre mit die Bus.", "Ich fahre mit dem Bus."),
           fill_in("Ich sehe ___ Mann. (den)", "den")]
    made = make(good[:1] + bad + good[1:])
    assert [e["prompt"] for e in made] == [g["prompt"] for g in good]

    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "dativ_akkusativ", "a", "b")
    asked = []
    exercises.run_exercises(conn, input_fn=lambda prompt: asked.append(prompt) or "",
                            print_fn=lambda *a: None)
    assert len(asked) == 2                     # the learner gets exactly the 2 good ones


# ---- Grading: capitalisation and end punctuation never decide ----

def test_capitalisation_and_end_punctuation_are_graded_correct_without_the_judge(fake_glm):
    def judge(system, user, model=None, effort=None):
        raise AssertionError("the judge must not be called")
    fake_glm.json = judge
    sentence = correct("Ich warte für den Bus.", "Ich warte auf den Bus.")
    assert exercises.grade(sentence, "ich warte auf den bus", "präposition") == (True, "")
    assert exercises.grade(sentence, "Ich warte auf den Bus!", "präposition") == (True, "")
    assert exercises.grade(fill_in("___ Mann gibt der Frau das Buch.", "Der"), "der", "artikel_genus") == (True, "")
