"""Exercises fit the learner's level and mistakes, and self-checks run two at a time."""
import threading

import pytest

from german_tutor import db, exercises

SHORT = "Ich fahre heute mit ___ Bus."                       # 6 words
LONG = "Ich rufe dich sofort an, ___ ich heute Abend endlich zu Hause bin."
BAD_EXAMPLES = ["Mein Bruder arbeiten in einer Werkstatt.", "Ich ___ jeden Morgen um sechs Uhr auf."]


def exercise(prompt, answer="wenn", based_on=1, type="fill_in"):
    return {"type": type, "prompt": prompt, "answer": answer, "hint": "", "based_on": based_on}


def numbered(n):
    return exercise(f"Satz {n}: {LONG}")


@pytest.fixture
def setup(fake_glm, monkeypatch):
    """setup(candidates, level) returns a database with two wortwahl mistakes.
    solve(prompt) can be replaced; by default the solver agrees with the reference."""
    def run(candidates, level="B2", solve=None):
        answers = {c["prompt"]: c["answer"] for c in candidates}
        solve = solve or answers.get

        def json(system, user, model=None, effort=None):
            if system.startswith("You write"):
                return {"exercises": [dict(c) for c in candidates]}
            assert system.startswith("You solve"), "the judge must not be called here"
            return {"answer": solve(user.split("Exercise: ", 1)[1]), "other_valid_answer": None}

        fake_glm.json = json
        monkeypatch.setattr(exercises, "LEVEL", level)
        conn = db.connect(":memory:")
        session_id = db.start_session(conn)
        db.log_mistake(conn, session_id, "wortwahl", "wissen", "kennen", "a person: kennen")
        db.log_mistake(conn, session_id, "wortwahl", "wann", "wenn", "condition: wenn")
        return conn
    return run


def solver_calls(fake_glm):
    return [user for system, user, *_ in fake_glm.json_calls if system.startswith("You solve")]


def generation_prompt(fake_glm):
    return next(user for system, user, *_ in fake_glm.json_calls if system.startswith("You write"))


# ---- Sentence length ----

def test_short_sentence_is_dropped_at_b2_before_the_paid_check(setup, fake_glm):
    assert exercises.generate(setup([exercise(SHORT, "dem")], "B2"), "wortwahl") == []
    assert solver_calls(fake_glm) == []


def test_short_sentence_is_accepted_at_a2(setup):
    assert len(exercises.generate(setup([exercise(SHORT, "dem")], "A2"), "wortwahl")) == 1


def test_the_two_real_bad_examples_are_dropped_at_b2(setup):
    candidates = [exercise(BAD_EXAMPLES[0], "Mein Bruder arbeitet in einer Werkstatt.", type="correct_the_sentence"),
                  exercise(BAD_EXAMPLES[1], "stehe")]
    assert len(exercises.generate(setup(candidates, "A2"), "wortwahl")) == 2   # only the length is wrong
    assert exercises.generate(setup(candidates, "B2"), "wortwahl") == []


# ---- The generation prompt ----

def test_prompt_contains_the_numbered_mistakes(setup, fake_glm):
    exercises.generate(setup([]), "wortwahl")
    assert "1. wann -> wenn (condition: wenn)\n2. wissen -> kennen (a person: kennen)" in generation_prompt(fake_glm)


def test_prompt_contains_the_b2_focus_and_the_bad_examples(setup, fake_glm):
    exercises.generate(setup([], "B2"), "wortwahl")
    prompt = generation_prompt(fake_glm)
    assert exercises.CATEGORY_FOCUS["wortwahl"] in prompt
    assert all(bad in prompt for bad in BAD_EXAMPLES)
    assert "10 to 20 words" in prompt


def test_a2_prompt_has_no_b2_rules(setup, fake_glm):
    exercises.generate(setup([], "A2"), "wortwahl")
    prompt = generation_prompt(fake_glm)
    assert exercises.CATEGORY_FOCUS["wortwahl"] not in prompt
    assert "Never write A1-style drills" not in prompt


def test_every_category_has_a_focus():
    assert exercises.CATEGORY_FOCUS.keys() == exercises.CATEGORY_HELP.keys()


# ---- based_on ----

@pytest.mark.parametrize("based_on, kept", [(1, 1), (2, 1), ("2", 1), (0, 0), (3, 0), (None, 0), ("wann", 0)])
def test_based_on_must_be_one_of_the_mistakes(setup, based_on, kept):
    assert len(exercises.generate(setup([exercise(LONG, based_on=based_on)]), "wortwahl")) == kept


# ---- Self-checks: two at a time, in order, stop once 3 pass ----

def test_self_checks_run_in_parallel_and_keep_the_order(setup):
    second_done = threading.Event()

    def solve(prompt):
        if prompt.startswith("Satz 0"):          # finishes only after the second check
            assert second_done.wait(timeout=2)
        if prompt.startswith("Satz 1"):
            second_done.set()
        return "wenn"

    made = exercises.generate(setup([numbered(n) for n in range(3)], solve=solve), "wortwahl")
    assert [e["prompt"][:6] for e in made] == ["Satz 0", "Satz 1", "Satz 2"]


def test_self_checks_stop_once_three_pass(setup, fake_glm):
    exercises.generate(setup([numbered(n) for n in range(7)]), "wortwahl")
    assert len(solver_calls(fake_glm)) == 3


def test_failed_self_checks_are_replaced_by_the_next_candidates(setup, fake_glm):
    def solve(prompt):
        if prompt.startswith("Satz 0"):
            raise RuntimeError("network down")
        return "falsch" if prompt.startswith("Satz 2") else "wenn"

    made = exercises.generate(setup([numbered(n) for n in range(7)], solve=solve), "wortwahl")
    assert [e["prompt"][:6] for e in made] == ["Satz 1", "Satz 3", "Satz 4"]
    assert len(solver_calls(fake_glm)) == 5


# ---- A full round at the default level ----

def test_full_round_at_b2(setup, fake_glm):
    fixed = "Wir gehen am Wochenende wandern, wenn das Wetter endlich wieder besser wird."
    good = [exercise(LONG),
            exercise(fixed.replace("wenn", "wann"), fixed, type="correct_the_sentence"),
            exercise("___ es morgen wieder so stark regnet, fahre ich lieber mit dem Bus zur Arbeit.", "Wenn")]
    bad = [exercise(BAD_EXAMPLES[1], "stehe"),                                # too short
           exercise("Ich weiß noch nicht, ___ der nächste Zug nach Köln fährt.", "wann", based_on=9)]
    conn = setup(bad[:1] + good[:2] + bad[1:] + good[2:])
    out = []
    answers = iter(["wenn", fixed, "wenn"])
    exercises.run_exercises(conn, input_fn=lambda prompt: next(answers), print_fn=out.append)

    text = "\n".join(out)
    assert all(e["prompt"] in text for e in good)
    assert not any(e["prompt"] in text for e in bad)
    assert "Result: 3 of 3 correct." in text
    row = conn.execute("SELECT status, streak FROM checklist WHERE category = 'wortwahl'").fetchone()
    assert tuple(row) == ("active", 1)                                        # one point per round
    assert "Number of exercises: 7" in generation_prompt(fake_glm)
