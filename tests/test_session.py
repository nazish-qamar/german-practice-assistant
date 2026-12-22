"""Test of a whole session (chat -> tagging -> database -> report -> exercises), with the fake GLM."""
from german_tutor import cli, db, exercises


def scripted_chat(fake_glm):
    def chat(messages):
        if messages[-1]["content"] == "BOOM":
            raise RuntimeError("network down")
        return "Hallo! Wie war dein Tag?" if len(fake_glm.chat_calls) == 1 else "Das klingt gut. Was machst du morgen?"
    return chat


def scripted_json(system, user, model=None, effort=None):
    if system.startswith("You are a strict German teacher"):
        if user == "Ich gehe mit der Auto zu Arbeit.":
            return {"corrected_sentence": "Ich gehe mit dem Auto zur Arbeit.", "mistakes": [
                {"wrong": "der Auto", "correct": "dem Auto", "category": "artikel_genus", "explanation": "neuter"},
                {"wrong": "zu Arbeit", "correct": "zur Arbeit", "category": "praeposition", "explanation": "zur"},
                {"wrong": "Arbeit", "correct": "Büro", "category": "wortwahl", "explanation": "invented"}]}
        return {"corrected_sentence": user, "mistakes": []}
    if system.startswith("You write"):
        return {"exercises": [{"type": "fill_in", "prompt": "mit ___ Auto", "answer": "dem", "hint": "", "based_on": 1}] * 5}
    if system.startswith("You solve"):
        return {"answer": "dem", "other_valid_answer": None}
    return {"correct": True, "feedback": ""}


def test_full_session(fake_glm, monkeypatch):
    monkeypatch.setattr(exercises, "LEVEL", "A1")   # the exercise sentence above is short
    fake_glm.chat = scripted_chat(fake_glm)
    fake_glm.json = scripted_json
    fake_glm.text = lambda system, user: "Focus on articles."

    conn = db.connect(":memory:")
    inputs = iter(["Ich gehe mit der Auto zu Arbeit.", "Ja", "BOOM", "Es geht mir gut.", "", "/ende"])
    output = []
    session_id, notes = cli.run_session(conn, listen=lambda: next(inputs), speak=output.append, topic="Alltag")
    mistakes = db.session_mistakes(conn, session_id)

    assert len(output) == 5                  # opening, 2 replies, 1 error notice, 1 reply (empty line skipped)
    assert "Fehler bei der Antwort" in output[3]
    assert [m["category"] for m in mistakes] == ["artikel_genus", "präposition"]   # invented one dropped
    assert mistakes[0]["sentence"] == "Ich gehe mit der Auto zu Arbeit."
    assert conn.execute("SELECT COUNT(*) FROM checklist").fetchone()[0] == 2
    assert len([t for t in fake_glm.chat_calls if t == "Ja"]) == 1    # one-word answer still gets a chat reply

    answers = iter(["j"] + ["dem"] * 6)          # yes to exercises, then 3 answers for each of 2 categories
    cli.after_session(conn, session_id, ask=lambda prompt: next(answers))
    streak = {r["category"]: (r["status"], r["streak"]) for r in conn.execute("SELECT * FROM checklist")}
    assert streak == {"artikel_genus": ("active", 1), "präposition": ("active", 1)}   # one point per round
