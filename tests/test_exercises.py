"""Tests for the report and the exercise loop, with the fake GLM from conftest.py."""
import pytest

from german_tutor import db, exercises, report


@pytest.fixture(autouse=True)
def level_a1(monkeypatch):
    """The sentences in this file are short on purpose. test_exercise_level.py tests B2."""
    monkeypatch.setattr(exercises, "LEVEL", "A1")


def answer_for(prompt: str) -> str:
    return "dem" if "dativ_akkusativ:" in prompt else "auf"


def scripted_json(system, user, model=None, effort=None):
    if system.startswith("You write"):
        cat = "dativ_akkusativ" if "Category: dativ_akkusativ" in user else "präposition"
        good = lambda n: {"type": "fill_in", "prompt": f"{cat}: Ich fahre mit ___ Bus. #{n}",
                          "answer": answer_for(f"{cat}:"), "hint": "rule", "based_on": 1}
        return {"exercises": [
            good(0), good(1),
            {**good(2), "prompt": f"{cat}: BAD ___ #{2}"},                      # solver will disagree
            {"type": "fill_in", "prompt": "", "answer": "x", "based_on": 1},                      # invalid: empty prompt
            {"type": "fill_in", "prompt": "No blank here", "answer": "x", "based_on": 1},         # invalid: no blank
            good(3), good(4),
        ]}
    if system.startswith("You solve"):
        return {"answer": "WRONG" if "BAD" in user else answer_for(user), "other_valid_answer": None}
    if "Learner's answer: demm" in user:                      # a typo unrelated to the rule
        return {"correct": True, "feedback": "Typo: 'demm' should be 'dem'."}
    return {"correct": False, "feedback": "Wrong preposition, it is 'auf'."}


@pytest.fixture
def glm_for_exercises(fake_glm):
    fake_glm.json = scripted_json
    fake_glm.text = lambda system, user: "You mix up case and prepositions. Focus on dative after mit."
    return fake_glm


def judge_calls(fake_glm) -> list:
    return [user for system, user, *_ in fake_glm.json_calls if system.startswith("You grade")]


def test_report_generation_and_round(glm_for_exercises):
    conn = db.connect(":memory:")
    s1 = db.start_session(conn)
    db.log_mistake(conn, s1, "dativ_akkusativ", "mit der Auto", "mit dem Auto", "mit takes dative",
                   sentence="Ich gehe mit der Auto zu Arbeit.")
    db.log_mistake(conn, s1, "präposition", "warte für den Bus", "warte auf den Bus",
                   sentence="Ich warte für den Bus.")
    db.log_mistake(conn, s1, "dativ_akkusativ", "mit die Freundin", "mit der Freundin")

    # ---- Report ----
    text = report.build_report(conn, s1, use_model=False)
    assert "SESSION REPORT: 3 mistakes in 2 categories" in text
    assert text.index("DATIV_AKKUSATIV") < text.index("PRÄPOSITION")      # most frequent first
    assert "Ich gehe mit der Auto zu Arbeit." in text
    assert "new problem" in text
    assert "PATTERNS" in report.build_report(conn, s1, use_model=True)

    s2 = db.start_session(conn)
    db.log_mistake(conn, s2, "präposition", "für", "auf")
    assert "recurring, 1 earlier" in report.build_report(conn, s2, use_model=False)

    # ---- Generation: invalid and self-check failures are dropped ----
    made = exercises.generate(conn, "dativ_akkusativ")
    assert [e["prompt"][-2:] for e in made] == ["#0", "#1", "#3"], made     # BAD, empty, no-blank dropped

    # ---- Exercise round ----
    cats = [c["category"] for c in db.active_checklist(conn)]
    dativ_first = cats[0] == "dativ_akkusativ"
    answers = iter(["dem", "Dem.", "dem", "auf", "für", "auf"] if dativ_first
                   else ["auf", "für", "auf", "dem", "Dem.", "dem"])
    exercises.run_exercises(conn, input_fn=lambda prompt: next(answers))

    status = {r["category"]: (r["status"], r["streak"])
              for r in conn.execute("SELECT category, status, streak FROM checklist")}
    assert status["dativ_akkusativ"] == ("active", 1)        # 3 correct: one point per round
    assert status["präposition"] == ("active", 0)            # right, wrong (reset), right: no point
    assert len(judge_calls(glm_for_exercises)) == 1          # only the wrong answer needed the model


def test_patterns_paragraph_has_no_markdown(fake_glm):
    fake_glm.text = lambda system, user: "You mix up **case** and *gender*. Focus on **mit**."
    conn = db.connect(":memory:")
    session_id = db.start_session(conn)
    db.log_mistake(conn, session_id, "dativ_akkusativ", "mit der Auto", "mit dem Auto")
    text = report.build_report(conn, session_id)
    assert "PATTERNS\n  You mix up case and gender. Focus on mit." in text


def test_patterns_prompt_forbids_markdown():
    prompt = " ".join(report.SUMMARY_SYSTEM.split())
    assert "plain sentences only: no markdown, no asterisks, no bold text, no lists" in prompt


def test_typo_does_not_reset_streak(glm_for_exercises):
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "dativ_akkusativ", "a", "b")
    typo_answers = iter(["dem", "dem", "demm"])
    exercises.run_exercises(conn, input_fn=lambda prompt: next(typo_answers))
    assert tuple(conn.execute("SELECT status, streak FROM checklist").fetchone()) == ("active", 1)


def test_quit_and_empty_answers(glm_for_exercises):
    """/ende and empty answers: nothing is graded, streaks are untouched."""
    conn = db.connect(":memory:")
    db.log_mistake(conn, db.start_session(conn), "dativ_akkusativ", "a", "b")
    out = []
    quit_answers = iter(["", "/ende"])
    exercises.run_exercises(conn, input_fn=lambda prompt: next(quit_answers), print_fn=out.append)
    row = conn.execute("SELECT status, streak FROM checklist").fetchone()
    assert (row["status"], row["streak"]) == ("active", 0)
    assert any("skipped" in line for line in out)
    assert any("Result: 0 of 0 correct." in line for line in out)
