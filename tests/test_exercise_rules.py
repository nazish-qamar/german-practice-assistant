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
                return {"answer": answers[user.split("Exercise: ", 1)[1]], "other_valid_answer": None}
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


# ---- Ambiguous exercises: the solver names a second valid answer ----

BOSS = correct("Während der Chef im Urlaub ist, erledigen seine Assistentin alle dringenden Termine.",
               "Während der Chef im Urlaub ist, erledigt seine Assistentin alle dringenden Termine.")
BUS = fill_in("Ich fahre heute mit ___ Bus.", "dem")


@pytest.fixture
def kept_if_solver_adds(fake_glm):
    """kept_if_solver_adds(ex, extra): is ex kept if the solver finds the reference answer
    and its reply also has these extra fields?"""
    def run(ex, extra):
        fake_glm.json = lambda system, user, model=None, effort=None: (
            {"exercises": [dict(ex)]} if system.startswith("You write") else {"answer": ex["answer"], **extra})
        conn = db.connect(":memory:")
        db.log_mistake(conn, db.start_session(conn), "wortwahl", "a", "b")
        made = exercises.generate(conn, "wortwahl")
        assert len(fake_glm.json_calls) == 2            # one to generate, one self-check, no extra call
        return len(made) == 1
    return run


@pytest.mark.parametrize("ex, other", [
    (BOSS, "Während der Chef im Urlaub ist, erledigen seine Assistentinnen alle dringenden Termine."),
    (BUS, "einem"),
    (BUS, "den"),       # one letter apart is a different answer, not a typo
])
def test_exercise_with_a_second_valid_answer_is_dropped(kept_if_solver_adds, ex, other):
    assert not kept_if_solver_adds(ex, {"other_valid_answer": other})


@pytest.mark.parametrize("extra", [
    {"other_valid_answer": None}, {}, {"other_valid_answer": ""},
    {"other_valid_answer": "null"}, {"other_valid_answer": "None"},
])
def test_exercise_without_a_second_answer_is_kept(kept_if_solver_adds, extra):
    assert kept_if_solver_adds(BOSS, extra)


@pytest.mark.parametrize("ex, other", [
    (BUS, "Dem."),
    (BOSS, BOSS["answer"].lower().replace(".", "!")),
    (BOSS, BOSS["answer"].replace(",", "")),
])
def test_same_answer_in_other_case_or_punctuation_is_kept(kept_if_solver_adds, ex, other):
    assert kept_if_solver_adds(ex, {"other_valid_answer": other})


# ---- Ungrammatical exercises: the solver checks the complete sentence ----

@pytest.mark.parametrize("ex", [BUS, BOSS])
@pytest.mark.parametrize("value", [False, "false"])
def test_exercise_with_a_wrong_sentence_is_dropped(kept_if_solver_adds, ex, value):
    assert not kept_if_solver_adds(ex, {"filled_sentence_correct": value})


@pytest.mark.parametrize("extra", [{"filled_sentence_correct": True}, {"filled_sentence_correct": None}, {}])
def test_exercise_with_a_correct_sentence_or_no_verdict_is_kept(kept_if_solver_adds, extra):
    assert kept_if_solver_adds(BUS, extra)


# ---- Grading: a correct_the_sentence answer must be the whole sentence ----

RAIN = correct("Wann es regnet, bleibe ich lieber zu Hause und lese ein Buch.",
               "Wenn es regnet, bleibe ich lieber zu Hause und lese ein Buch.")


@pytest.fixture
def judge(fake_glm):
    """A judge that accepts everything, so only the code check can say no."""
    fake_glm.json = lambda system, user, model=None, effort=None: {"correct": True, "feedback": "ok"}
    return fake_glm


def test_incomplete_sentence_is_wrong_without_the_judge(judge):
    ok, feedback = exercises.grade(RAIN, "Wenn es regnet, bleice ich lieber zu...", "wortwahl")
    assert not ok
    assert "incomplete" in feedback
    assert judge.json_calls == []


@pytest.mark.parametrize("answer", [
    "Wenn es regnet, bleibe ich zu Hause und lese ein Buch.",          # one word missing
    "Wenn es regnet, bleice ich lieber zu Hause und lese ein Buch.",   # only a typo
])
def test_one_missing_word_or_a_typo_goes_to_the_judge(judge, answer):
    assert exercises.grade(RAIN, answer, "wortwahl") == (True, "ok")
    assert len(judge.json_calls) == 1


def test_fill_in_answer_may_be_shorter_than_the_reference(judge):
    ex = fill_in("Er interessiert sich ___ Musik.", "sehr für die")
    assert exercises.grade(ex, "für", "präposition") == (True, "ok")


def test_full_sentence_for_a_fill_in_still_goes_to_the_judge(judge):
    ex = fill_in("Ich fahre mit ___ Bus.", "dem")
    assert exercises.grade(ex, "Ich fahre mit dem Bus.", "dativ_akkusativ") == (True, "ok")
    assert len(judge.json_calls) == 1


# ---- Verb blanks: the hint names the infinitive ----

SPEAK = "Meine Kollegin ___ fließend Spanisch."


@pytest.mark.parametrize("hint", ["Verb: sprechen", "Verb: sprechen, Präteritum", "Verb: sich unterhalten", "Verb: tun"])
def test_verb_blank_with_an_infinitive_is_kept(make, hint):
    assert kept(make, fill_in(SPEAK, "spricht", hint=hint), "verbkonjugation")


@pytest.mark.parametrize("hint", ["", "Achte auf die Endung.", "Verb: sprach", "sprechen"])
def test_verb_blank_without_an_infinitive_is_dropped(make, hint):
    assert not kept(make, fill_in(SPEAK, "spricht", hint=hint), "verbkonjugation")


def test_other_categories_and_types_need_no_infinitive(make):
    assert kept(make, fill_in(SPEAK, "spricht", hint="Achte auf das Verb."), "wortwahl")
    assert kept(make, correct("Meine Kollegin sprechen Spanisch.", "Meine Kollegin spricht Spanisch."), "verbkonjugation")


def test_verb_blank_with_the_infinitive_as_answer_is_dropped(make):
    assert not kept(make, fill_in("Wir ___ fließend Spanisch.", "sprechen", hint="Verb: sprechen"), "verbkonjugation")


def test_solver_sees_only_verb_hints(make, fake_glm):
    make([fill_in(SPEAK, "spricht", hint="Verb: sprechen"), fill_in("Ich fahre mit ___ Bus.", "dem", hint="Achte auf den Fall.")], "wortwahl")
    first, second = sorted((user for system, user, *_ in fake_glm.json_calls if system.startswith("You solve")),
                           key=lambda user: "Bus" in user)
    assert "Hint: Verb: sprechen" in first
    assert "Hint" not in second


# ---- verbkonjugation: one word is replaced by one other word ----

STUMBLED = correct("Ich habe gesehen, dass er auf der Treppe gestoltert hat.",
                   "Ich habe gesehen, dass er auf der Treppe gestolpert ist.")


@pytest.mark.parametrize("ex, reason", [
    (STUMBLED, "mehr als ein Wort"),                                                          # the real case
    (correct("Das Auto heute repariert.", "Das Auto wird heute repariert."), "mehr als ein Wort"),   # insertion
    (correct("Er würde wird morgen kommen.", "Er wird morgen kommen."), "mehr als ein Wort"),        # deletion
    (correct("Morgen ich würde gern kommen.", "Morgen würde ich gern kommen."), "mehr als eine Änderung"),  # reorder
])
def test_verb_exercise_with_more_than_one_word_is_dropped(ex, reason):
    assert exercises._fault(ex, "verbkonjugation", mistakes=1) == ("ungültig", reason)


@pytest.mark.parametrize("wrong, answer", [
    ("Mein Bruder arbeiten in Köln.", "Mein Bruder arbeitet in Köln."),
    ("Wenn er kommen, freue ich mich.", "Wenn er kommt, freue ich mich."),
])
def test_verb_exercise_with_one_replaced_word_is_kept(make, wrong, answer):
    assert kept(make, correct(wrong, answer), "verbkonjugation")


def test_two_words_may_change_in_other_categories(make):
    assert kept(make, STUMBLED, "perfekt_partizip")


def test_verb_blank_may_have_two_words(make):
    assert kept(make, fill_in("Er ___ über das Geschenk.", "freut sich", hint="Verb: sich freuen"), "verbkonjugation")


# ---- Word order: a comma belongs to its place, not to the word before it ----

@pytest.mark.parametrize("wrong, answer", [
    ("Obwohl er war sehr müde, ging er noch ins Fitnessstudio.", "Obwohl er sehr müde war, ging er noch ins Fitnessstudio."),
    ("Weil ich habe keine Zeit, bleibe ich heute zu Hause.", "Weil ich keine Zeit habe, bleibe ich heute zu Hause."),
])
def test_verb_may_move_to_the_comma(make, wrong, answer):
    assert kept(make, correct(wrong, answer), "wortstellung")


def test_word_order_with_a_missing_comma_is_dropped(make):
    assert not kept(make, correct("Obwohl er war sehr müde ging er noch ins Fitnessstudio.",
                                  "Obwohl er sehr müde war, ging er noch ins Fitnessstudio."), "wortstellung")


def test_comma_still_counts_in_other_categories(make):
    assert not kept(make, correct("Er sind sehr müde aber er geht ins Kino.", "Er ist sehr müde, aber er geht ins Kino."), "verbkonjugation")


# ---- Display ----

def test_every_exercise_says_what_to_write(make, fake_glm):
    sentence, blank = correct("Ich helfe die Frau.", "Ich helfe der Frau."), fill_in("Ich fahre mit ___ Bus.", "dem")
    make([sentence, blank])                    # sets up the fake GLM with these two exercises
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "dativ_akkusativ", "a", "b")
    out = []
    exercises.run_exercises(conn, input_fn=lambda prompt: "", print_fn=out.append)
    for ex, note in [(sentence, "Schreibe den ganzen Satz neu."), (blank, "Schreibe nur das fehlende Wort.")]:
        place = next(i for i, line in enumerate(out) if ex["prompt"] in line)
        assert out[place + 1].strip() == note
        assert sum(note in line for line in out) == 1


@pytest.mark.parametrize("category", exercises.CATEGORY_HELP)
def test_heading_is_only_the_category_name(make, category):
    make([fill_in("Ich fahre mit ___ Bus.", "dem", hint="Verb: sein")], category)   # sets up the fake GLM
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), category, "a", "b")
    out = []
    exercises.run_exercises(conn, input_fn=lambda prompt: "", print_fn=out.append)
    assert [line.strip() for line in out if "===" in line] == [f"=== {category} ==="]
    assert exercises.CATEGORY_HELP[category] not in "\n".join(out)


# ---- Variety: the next category sees the sentences already used in this round ----

def test_next_category_gets_the_sentences_already_used(fake_glm):
    def json(system, user, model=None, effort=None):
        if system.startswith("You write"):
            category = "plural" if "Category: plural" in user else "wortwahl"
            return {"exercises": [fill_in(f"Der ___ Satz für {category}.", "neue")]}
        return {"answer": "neue", "other_valid_answer": None}

    fake_glm.json = json
    conn = db.connect(":memory:")
    for category in ("plural", "wortwahl"):
        db.log_mistake(conn, db.start_session(conn), category, "a", "b")
    exercises.run_exercises(conn, input_fn=lambda prompt: "", print_fn=lambda *a: None)

    first, second = [user for system, user, *_ in fake_glm.json_calls if system.startswith("You write")]
    first_category = "plural" if "Category: plural" in first else "wortwahl"
    assert "already used" not in first
    assert f"already used in this round:\n- Der ___ Satz für {first_category}." in second


# ---- Rules that only the prompts can enforce ----

def one_line(text):
    return " ".join(text.split())              # line breaks do not matter


@pytest.mark.parametrize("rule", [
    # category
    "must belong to the practised category, not to another one",
    "verbkonjugation is only the wrong ending or form of a finite verb",
    'Participles belong to perfekt_partizip ("arbeiten hat" instead of "gearbeitet hat")',
    "the category wins",
    "For correct_the_sentence in verbkonjugation, replace exactly one word by one other word: no added, missing or moved words",
    'Never write an exercise with two plausible correct answers, such as "hat" and "hatte"',
    # variety
    "must differ in sentence structure, in topic and, where possible, in the correct answer",
    "Never write two exercises with the same pattern",
    "sentences already used in this round, differ from those too",
    # hints
    "The hint is one short line in German, in the du-form",
    "must not list the possible answers",
    'Bad: "als/wenn/wann"',
    'the hint must name the infinitive of the missing verb, because otherwise many verbs fit the blank. Example: "Verb: sprechen"',
    'Add the tense if the sentence does not settle it: "Verb: sprechen, Präteritum"',
    "The answer must differ from the infinitive",
    "Never write such an exercise without the infinitive in the hint",
    "If the blank is haben or sein in perfekt_partizip, do not name the infinitive",
])
def test_generation_prompt_contains_the_rule(rule):
    assert rule in one_line(exercises.GENERATE_SYSTEM)


@pytest.mark.parametrize("rule", [
    "another word that fits the blank just as well, and also the hint if there is one",
    "If there is a hint, your answer must fit it",
    "another way to fix the same mistake, with every other word unchanged",
    '"erledigt seine Assistentin" or "erledigen seine Assistentinnen"',
    "another order counts only if the sentence keeps its beginning",
    "Never name a rewording, a synonym in another place, a typo or a spelling variant",
    'Reply with JSON only: {"answer": "...", "filled_sentence": "...", "filled_sentence_correct": true or false, "other_valid_answer": "..." or null}',
    '"filled_sentence_correct" is false if that sentence is not correct German',
    "muss er alle Reifen noch einmal gründlich zu kontrollieren",
])
def test_solver_prompt_contains_the_rule(rule):
    assert rule in one_line(exercises.SOLVE_SYSTEM)


def test_solver_prompt_asks_for_the_smallest_change():
    prompt = one_line(exercises.SOLVE_SYSTEM)
    assert ("Fix it with the smallest possible change and keep the first element of the "
            "sentence where it is.") in prompt
    assert 'put it in "other_valid_answer"' in prompt          # a different valid fix is still reported


def generation_message(make, fake_glm, category):
    """The user message of the generation call for this category."""
    make([], category)
    return one_line(next(user for system, user, *_ in fake_glm.json_calls if system.startswith("You write")))


@pytest.mark.parametrize("rule", [
    "Use only the type correct_the_sentence, never fill_in.",
    "Exactly ONE word order may be valid",
    "the verb at the end of a subordinate clause (weil, dass, obwohl, wenn, relative clauses)",
    "the verb in second position after a fronted element in a main clause",
    "the verb brace: the participle (Perfekt) or the infinitive (modal verb) at the end",
    "may jump only over an object, never over a prepositional phrase",
    "the verb directly after deshalb or trotzdem",
    "Forbidden: exercises about the free position of adverbs, time words and objects in the middle",
    "at most 4 words away from its correct position",
    "they win over the learner's own mistakes",
    'The "prompt" field must contain the word order mistake',
    '"prompt" and "answer" must differ',
])
def test_word_order_prompt_contains_the_rule(make, fake_glm, rule):
    assert rule in generation_message(make, fake_glm, "wortstellung")


def test_word_order_prompt_has_a_wrong_and_a_right_sentence_per_pattern(make, fake_glm):
    message = generation_message(make, fake_glm, "wortstellung")
    assert len(exercises.WORD_ORDER_EXAMPLES) == 4
    for wrong, right in exercises.WORD_ORDER_EXAMPLES:
        assert f'"prompt": "{wrong}" "answer": "{right}"' in message


@pytest.mark.parametrize("wrong, right", exercises.WORD_ORDER_EXAMPLES)
def test_word_order_examples_pass_our_own_check_at_b2(monkeypatch, wrong, right):
    monkeypatch.setattr(exercises, "LEVEL", "B2")
    assert exercises._fault(correct(wrong, right), "wortstellung", mistakes=1) is None


def test_other_categories_do_not_get_the_word_order_rules(make, fake_glm):
    assert "Rules for wortstellung" not in generation_message(make, fake_glm, "wortwahl")


def test_word_order_focus_has_no_infinitivgruppen():
    assert "Infinitivgruppen" not in exercises.CATEGORY_FOCUS["wortstellung"]


def test_verb_may_be_four_words_away_but_not_five(make):
    # the number in the prompt must match what the code check accepts
    assert kept(make, correct("Ich bleibe hier, weil ich habe heute wirklich keine Zeit.",
                              "Ich bleibe hier, weil ich heute wirklich keine Zeit habe."), "wortstellung")
    assert not kept(make, correct("Ich bleibe hier, weil ich habe heute Abend wirklich keine Zeit.",
                                  "Ich bleibe hier, weil ich heute Abend wirklich keine Zeit habe."), "wortstellung")


def test_verbkonjugation_does_not_ask_for_participles():
    assert "Partizip" not in exercises.CATEGORY_FOCUS["verbkonjugation"]
    assert "finite verb" in exercises.CATEGORY_HELP["verbkonjugation"]


def test_judge_prompt_contains_the_rules():
    prompt = one_line(exercises.JUDGE_SYSTEM)
    assert "If a part of the sentence is missing, the answer is wrong" in prompt
    assert "must NOT make the answer wrong: mark it correct and mention the typo" in prompt
