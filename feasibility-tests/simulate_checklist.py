"""Block 6+7 test: simulate fake sessions and check the checklist behaves.
Uses an in-memory database, so nothing is saved.   Run: uv run simulate_checklist.py
"""
import db

conn = db.connect(":memory:")


def show(title: str) -> None:
    print(f"\n--- {title}")
    rows = conn.execute("SELECT category, status, streak, total_mistakes FROM checklist").fetchall()
    for r in rows:
        print(f"  {r['category']:<16} {r['status']:<9} streak={r['streak']} mistakes={r['total_mistakes']}")


def status(cat: str) -> str:
    return conn.execute("SELECT status FROM checklist WHERE category=?", (cat,)).fetchone()[0]


# Session 1: two kinds of mistakes
s1 = db.start_session(conn)
db.log_mistake(conn, s1, "dativ_akkusativ", "mit der Auto", "mit dem Auto", "mit takes dative")
db.log_mistake(conn, s1, "präposition", "zu Arbeit", "zur Arbeit")
show("After session 1")
assert status("dativ_akkusativ") == "active" and status("präposition") == "active"

# Session 2: dativ again (mistake count grows), präposition absent
s2 = db.start_session(conn)
db.log_mistake(conn, s2, "dativ_akkusativ", "mit die Freundin", "mit der Freundin")
show("After session 2 (präposition did not appear: nothing should change for it)")
assert status("präposition") == "active"
assert db.active_checklist(conn)[0]["category"] == "dativ_akkusativ"  # most frequent first

# Exercises: präposition answered right 3 times in a row -> resolved
for i in range(3):
    result = db.record_exercise_result(conn, "präposition", True)
    print(f"  präposition exercise {i+1} correct -> {result}")
assert status("präposition") == "resolved"
show("After 3 correct präposition exercises")

# Dativ: 2 right, 1 wrong -> streak resets, stays active
db.record_exercise_result(conn, "dativ_akkusativ", True)
db.record_exercise_result(conn, "dativ_akkusativ", True)
db.record_exercise_result(conn, "dativ_akkusativ", False)
assert status("dativ_akkusativ") == "active"
assert conn.execute("SELECT streak FROM checklist WHERE category='dativ_akkusativ'").fetchone()[0] == 0
show("After dativ: right, right, wrong (streak must reset)")

# Session 3: präposition mistake returns -> back on the checklist
s3 = db.start_session(conn)
db.log_mistake(conn, s3, "präposition", "warte für den Bus", "warte auf den Bus")
assert status("präposition") == "active"
show("After session 3 (präposition relapse -> active again)")

print("\nActive checklist (most frequent first):")
for r in db.active_checklist(conn):
    print(f"  {r['category']}: {r['total_mistakes']} mistakes")
print("\nExamples for exercise generation (dativ_akkusativ):")
for e in db.examples_for(conn, "dativ_akkusativ"):
    print(f"  {e['wrong']} -> {e['correct']}")

assert db.record_exercise_result(conn, "wortwahl", True) == "untracked"
print("\nALL CHECKS PASSED")