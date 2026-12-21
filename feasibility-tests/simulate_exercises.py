"""Test for the report and the exercise loop. Uses a fake GLM, so it costs nothing,
needs no API key and no internet.   Run: uv run simulate_exercises.py
"""
import db
import exercises
import glm
import report

judge_calls = []


def answer_for(prompt: str) -> str:
    return "dem" if "[dativ_akkusativ]" in prompt else "auf"


def fake_ask_json(system, user, model=None, temperature=0.0):
    if system.startswith("You write"):
        cat = "dativ_akkusativ" if "Category: dativ_akkusativ" in user else "präposition"
        good = lambda n: {"type": "fill_in", "prompt": f"[{cat}] Ich fahre mit ___ Bus. ({n})",
                          "answer": answer_for(f"[{cat}]"), "hint": "rule"}
        return {"exercises": [
            good(0), good(1),
            {**good(2), "prompt": f"[{cat}] BAD ___ ({2})"},                      # solver will disagree
            {"type": "fill_in", "prompt": "", "answer": "x"},                      # invalid: empty prompt
            {"type": "fill_in", "prompt": "No blank here", "answer": "x"},         # invalid: no blank
            good(3), good(4),
        ]}
    if system.startswith("You solve"):
        return {"answer": "WRONG" if "BAD" in user else answer_for(user)}
    judge_calls.append(user)
    if "Learner's answer: demm" in user:                      # a typo unrelated to the rule
        return {"correct": True, "feedback": "Typo: 'demm' should be 'dem'."}
    return {"correct": False, "feedback": "Wrong preposition, it is 'auf'."}


glm.ask_json = fake_ask_json
glm.ask_text = lambda system, user, **k: "You mix up case and prepositions. Focus on dative after mit."

conn = db.connect(":memory:")
s1 = db.start_session(conn)
db.log_mistake(conn, s1, "dativ_akkusativ", "mit der Auto", "mit dem Auto", "mit takes dative",
               sentence="Ich gehe mit der Auto zu Arbeit.")
db.log_mistake(conn, s1, "präposition", "warte für den Bus", "warte auf den Bus", sentence="Ich warte für den Bus.")
db.log_mistake(conn, s1, "dativ_akkusativ", "mit die Freundin", "mit der Freundin")

# ---- Report ----
text = report.build_report(conn, s1, use_model=False)
print(text)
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
assert [e["prompt"][-3:] for e in made] == ["(0)", "(1)", "(3)"], made     # BAD, empty, no-blank dropped

# ---- Exercise round ----
cats = [c["category"] for c in db.active_checklist(conn)]
print("\nOpen problems:", cats)
dativ_first = cats[0] == "dativ_akkusativ"
answers = iter(["dem", "Dem.", "dem", "auf", "für", "auf"] if dativ_first
               else ["auf", "für", "auf", "dem", "Dem.", "dem"])
exercises.run_exercises(conn, input_fn=lambda prompt: next(answers))

status = {r["category"]: (r["status"], r["streak"])
          for r in conn.execute("SELECT category, status, streak FROM checklist")}
print("\nFinal:", status)
assert status["dativ_akkusativ"][0] == "resolved"        # 3 correct in a row
assert status["präposition"] == ("active", 1)            # right, wrong (reset), right
assert len(judge_calls) == 1                             # only the wrong answer needed the model

# ---- Typos: a correct answer with an unrelated typo must not reset the streak ----
conn2 = db.connect(":memory:")
db.log_mistake(conn2, db.start_session(conn2), "dativ_akkusativ", "a", "b")
typo_answers = iter(["dem", "dem", "demm"])
exercises.run_exercises(conn2, input_fn=lambda prompt: next(typo_answers))
assert conn2.execute("SELECT status FROM checklist").fetchone()[0] == "resolved"

# ---- /ende and empty answers: nothing is graded, streaks are untouched ----
conn3 = db.connect(":memory:")
db.log_mistake(conn3, db.start_session(conn3), "dativ_akkusativ", "a", "b")
out = []
quit_answers = iter(["", "/ende"])
exercises.run_exercises(conn3, input_fn=lambda prompt: next(quit_answers), print_fn=out.append)
row = conn3.execute("SELECT status, streak FROM checklist").fetchone()
assert (row["status"], row["streak"]) == ("active", 0)
assert any("skipped" in line for line in out)
assert any("Result: 0 of 0 correct." in line for line in out)
print("\nALL CHECKS PASSED")