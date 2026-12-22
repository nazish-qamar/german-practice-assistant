"""One exercise round gives a category at most one streak point. With the fake GLM."""
import pytest

from german_tutor import db, exercises


@pytest.fixture
def play(fake_glm, monkeypatch):
    """play(answers) runs one round with three exercises (right answer: dem) for one category.
    The judge calls every other answer wrong. Returns (status, streak) and the output."""
    monkeypatch.setattr(exercises, "LEVEL", "A1")
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "dativ_akkusativ", "a", "b")

    def json(system, user, model=None, effort=None):
        if system.startswith("You write"):
            return {"exercises": [{"type": "fill_in", "prompt": f"Ich fahre mit ___ Bus {n}.", "answer": "dem",
                                   "hint": "", "based_on": 1} for n in range(3)]}
        if system.startswith("You solve"):
            return {"answer": "dem"}
        if "Learner's answer: kaputt" in user:
            raise RuntimeError("network down")
        return {"correct": False, "feedback": ""}

    fake_glm.json = json

    def run(*answers):
        answers, out = iter(answers), []
        exercises.run_exercises(conn, input_fn=lambda prompt: next(answers), print_fn=out.append)
        row = conn.execute("SELECT status, streak FROM checklist").fetchone()
        return (row["status"], row["streak"]), "\n".join(out)
    return run


def test_three_correct_answers_give_one_point(play):
    state, text = play("dem", "dem", "dem")
    assert state == ("active", 1)
    assert "is resolved" not in text


def test_three_perfect_rounds_resolve_the_category(play):
    assert play("dem", "dem", "dem")[0] == ("active", 1)
    assert play("dem", "dem", "dem")[0] == ("active", 2)
    state, text = play("dem", "dem", "dem")
    assert state == ("resolved", 3)
    assert text.count("dativ_akkusativ is resolved") == 1


@pytest.mark.parametrize("answers", [("den", "dem", "dem"), ("dem", "den", "dem"), ("dem", "dem", "den")])
def test_one_wrong_answer_resets_the_streak(play, answers):
    play("dem", "dem", "dem")
    assert play(*answers)[0] == ("active", 0)      # correct answers after it give no point


def test_wrong_answer_counts_at_once(play):
    """Even if the program is stopped in the middle of the category."""
    play("dem", "dem", "dem")
    with pytest.raises(StopIteration):             # no more input, like a program that is killed
        play("den")
    assert play("", "", "")[0] == ("active", 0)


def test_skipped_and_ungraded_answers_do_not_count(play):
    assert play("", "", "")[0] == ("active", 0)            # nothing graded: no point
    assert play("dem", "", "kaputt")[0] == ("active", 1)   # skipped, and the judge failed


def test_ende_counts_the_answers_so_far(play):
    assert play("/ende")[0] == ("active", 0)
    assert play("dem", "/ende")[0] == ("active", 1)
    assert play("den", "/ende")[0] == ("active", 0)
