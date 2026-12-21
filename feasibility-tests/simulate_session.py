"""Test of a whole session (chat -> tagging -> database -> report -> exercises).
Uses a fake GLM: no API key, no internet, no cost.   Run: uv run simulate_session.py
"""
import db
import glm
import main

chat_turns = []


def fake_ask_chat(messages, model=None, temperature=0.7):
    chat_turns.append(messages[-1]["content"])
    if messages[-1]["content"] == "BOOM":
        raise RuntimeError("network down")
    return "Hallo! Wie war dein Tag?" if len(chat_turns) == 1 else "Das klingt gut. Was machst du morgen?"


def fake_ask_json(system, user, model=None, temperature=0.0):
    if system.startswith("You are a strict German teacher"):
        if user == "Ich gehe mit der Auto zu Arbeit.":
            return {"corrected_sentence": "Ich gehe mit dem Auto zur Arbeit.", "mistakes": [
                {"wrong": "der Auto", "correct": "dem Auto", "category": "artikel_genus", "explanation": "neuter"},
                {"wrong": "zu Arbeit", "correct": "zur Arbeit", "category": "praeposition", "explanation": "zur"},
                {"wrong": "Arbeit", "correct": "Büro", "category": "wortwahl", "explanation": "invented"}]}
        return {"corrected_sentence": user, "mistakes": []}
    if system.startswith("You write"):
        return {"exercises": [{"type": "fill_in", "prompt": "mit ___ Auto", "answer": "dem", "hint": ""}] * 5}
    if system.startswith("You solve"):
        return {"answer": "dem"}
    return {"correct": True, "feedback": ""}


glm.ask_chat = fake_ask_chat
glm.ask_json = fake_ask_json
glm.ask_text = lambda system, user, **k: "Focus on articles."

conn = db.connect(":memory:")
inputs = iter(["Ich gehe mit der Auto zu Arbeit.", "Ja", "BOOM", "Es geht mir gut.", "", "/ende"])
output = []
session_id = main.run_session(conn, listen=lambda: next(inputs), speak=output.append, topic="Alltag")

print("\n".join(output))
mistakes = db.session_mistakes(conn, session_id)
print("\nLogged:", [(m["category"], m["wrong"], m["correct"]) for m in mistakes])

assert len(output) == 5                  # opening, 2 replies, 1 error notice, 1 reply (empty line skipped)
assert "Fehler bei der Antwort" in output[3]
assert [m["category"] for m in mistakes] == ["artikel_genus", "präposition"]   # invented one dropped
assert mistakes[0]["sentence"] == "Ich gehe mit der Auto zu Arbeit."
assert conn.execute("SELECT COUNT(*) FROM checklist").fetchone()[0] == 2
assert len([t for t in chat_turns if t == "Ja"]) == 1    # one-word answer still gets a chat reply

answers = iter(["j"] + ["dem"] * 6)          # yes to exercises, then 3 answers for each of 2 categories
main.after_session(conn, session_id, ask=lambda prompt: next(answers))
status = {r["category"]: r["status"] for r in conn.execute("SELECT category, status FROM checklist")}
print("\nStatus:", status)
assert status == {"artikel_genus": "resolved", "präposition": "resolved"}
print("\nALL CHECKS PASSED")