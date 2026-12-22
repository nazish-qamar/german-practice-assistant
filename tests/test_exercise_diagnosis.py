"""The diagnosis line (GERMAN_DEBUG=1), and "Correct." and "Referenz:" in the feedback, with the
fake GLM."""
import re

import pytest

from german_tutor import db, exercises

SENTENCE = "Ich rufe dich sofort an, ___ ich heute Abend endlich zu Hause bin."


def candidate(kind, **changes):
    """A good B2 exercise. The fake solver reacts to the kind at the start of the sentence."""
    return {"type": "fill_in", "prompt": f"{kind}: {SENTENCE}", "answer": "wenn", "hint": "",
            "based_on": 1, **changes}


GOOD = candidate("GUT")
SHORT = candidate("KURZ", prompt="Ich komme, ___ ich kann.")
INVALID = candidate("UNGÜLTIG", based_on=9)
DIFFERENT = candidate("ANDERS")
AMBIGUOUS = candidate("ZWEI")
BROKEN = candidate("KAPUTT")


def solve(prompt):
    kind = prompt.split(":")[0]
    if kind == "KAPUTT":
        raise RuntimeError("network down")
    return {"answer": "falsch" if kind in ("ANDERS", "BEIDES") else "wenn",
            "other_valid_answer": "sobald" if kind in ("ZWEI", "BEIDES") else None}


@pytest.fixture
def lines(fake_glm, monkeypatch):
    """lines(candidates) generates one category and returns everything that was printed."""
    def run(candidates, debug="1"):
        fake_glm.json = lambda system, user, model=None, effort=None: (
            {"exercises": [dict(c) for c in candidates]} if system.startswith("You write")
            else solve(user.split("Exercise: ", 1)[1]))
        monkeypatch.setattr(exercises, "LEVEL", "B2")
        if debug is None:
            monkeypatch.delenv("GERMAN_DEBUG", raising=False)
        else:
            monkeypatch.setenv("GERMAN_DEBUG", debug)
        conn = db.connect(":memory:")
        db.log_mistake(conn, db.start_session(conn), "wortwahl", "wann", "wenn")
        out = []
        exercises.generate(conn, "wortwahl", print_fn=out.append)
        return [line.strip() for line in out]
    return run


# ---- The counts ----

def test_the_example_line(lines):
    assert lines([SHORT, INVALID, DIFFERENT, GOOD, SHORT, AMBIGUOUS, DIFFERENT]) == [
        "(7 Kandidaten, 1 behalten: 2 zu kurz, 1 ungültig, 2 Selbsttest abweichend, 1 mehrdeutig)"]


def test_every_reason_is_counted_and_the_numbers_add_up(lines):
    [line] = lines([SHORT, INVALID, DIFFERENT, AMBIGUOUS, BROKEN, GOOD, GOOD, GOOD, GOOD, GOOD])
    assert line == ("(10 Kandidaten, 3 behalten: 1 zu kurz, 1 ungültig, 1 Selbsttest abweichend, "
                    "1 mehrdeutig, 1 Selbsttest fehlgeschlagen, 2 nicht geprüft)")
    total, *parts = [int(n) for n in re.findall(r"\d+", line)]
    assert total == sum(parts)


def test_a_candidate_with_two_faults_is_counted_once(lines):
    short_and_two_blanks = candidate("KURZ", prompt="Ich ___, ___ ich kann.")
    different_and_ambiguous = candidate("BEIDES")
    assert lines([short_and_two_blanks, different_and_ambiguous]) == [
        "(2 Kandidaten, 0 behalten: 1 zu kurz, 1 Selbsttest abweichend)"]


def test_no_reasons_if_everything_was_kept(lines):
    assert lines([GOOD, GOOD]) == ["(2 Kandidaten, 2 behalten)"]


# ---- Only with GERMAN_DEBUG=1, and free ----

@pytest.mark.parametrize("debug", [None, "", "0"])
def test_nothing_is_printed_without_german_debug(lines, debug):
    assert lines([SHORT, GOOD], debug=debug) == []


def test_diagnosis_makes_no_extra_calls(lines, fake_glm):
    lines([SHORT, GOOD, AMBIGUOUS], debug=None)
    without = len(fake_glm.json_calls)
    lines([SHORT, GOOD, AMBIGUOUS], debug="1")
    assert len(fake_glm.json_calls) == 2 * without


def test_line_is_shown_in_a_round_even_if_nothing_was_kept(lines, fake_glm):
    lines([SHORT])                               # sets up the fake GLM and GERMAN_DEBUG
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "wortwahl", "wann", "wenn")
    out = []
    exercises.run_exercises(conn, print_fn=out.append)
    text = "\n".join(out)
    assert "(1 Kandidaten, 0 behalten: 1 zu kurz)" in text
    assert "No reliable exercises for wortwahl" in text


# ---- "Correct." only once ----

def round_output(fake_glm, monkeypatch, note, correct=True, answer="wen"):
    """Everything the learner sees in a round with one exercise (reference answer: wenn)."""
    def json(system, user, model=None, effort=None):
        if system.startswith("You write"):
            return {"exercises": [GOOD]}
        if system.startswith("You solve"):
            return solve("GUT:")
        return {"correct": correct, "feedback": note}

    fake_glm.json = json
    monkeypatch.setattr(exercises, "LEVEL", "B2")
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "wortwahl", "wann", "wenn")
    out = []
    exercises.run_exercises(conn, input_fn=lambda prompt: answer, print_fn=out.append)
    return [line.strip() for line in out]


def feedback_line(fake_glm, monkeypatch, note, correct=True):
    lines = round_output(fake_glm, monkeypatch, note, correct)
    return next(line for line in lines if line.startswith(("Correct", "Not quite")))


@pytest.mark.parametrize("note, shown", [
    ("Correct. Just a small typo: wen.", "Correct. Just a small typo: wen."),
    ("correct! Just a small typo.", "Correct. Just a small typo."),
    ("Correct. Correct. Just a small typo.", "Correct. Just a small typo."),
    ("Correct.", "Correct."),
    ("Just a small typo.", "Correct. Just a small typo."),
    ("Correct answer: wenn.", "Correct. Correct answer: wenn."),   # not the word "Correct." alone
])
def test_correct_appears_only_once(fake_glm, monkeypatch, note, shown):
    assert feedback_line(fake_glm, monkeypatch, note) == shown


def test_feedback_for_a_wrong_answer_is_unchanged(fake_glm, monkeypatch):
    assert feedback_line(fake_glm, monkeypatch, "Correct. No, wrong.", correct=False) == "Not quite. Correct. No, wrong."


# ---- "Referenz:" after an accepted answer that differs from the reference ----

def test_reference_is_shown_after_an_accepted_different_answer(fake_glm, monkeypatch):
    lines = round_output(fake_glm, monkeypatch, "", answer="sobald")
    assert lines[lines.index("Correct.") + 1] == "Referenz: wenn"


@pytest.mark.parametrize("answer", ["wenn", "Wenn", "wenn."])
def test_reference_is_not_shown_for_the_same_answer(fake_glm, monkeypatch, answer):
    lines = round_output(fake_glm, monkeypatch, "", answer=answer)
    assert "Correct." in lines
    assert not any("Referenz" in line for line in lines)


def test_wrong_answer_shows_only_the_answer_line(fake_glm, monkeypatch):
    lines = round_output(fake_glm, monkeypatch, "", correct=False, answer="wann")
    assert "Answer: wenn" in lines
    assert not any("Referenz" in line for line in lines)
