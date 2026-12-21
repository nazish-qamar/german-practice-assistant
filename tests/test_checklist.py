"""Simulate fake sessions and check the checklist behaves. Uses an in-memory database."""
from german_tutor import db


def test_checklist_lifecycle():
    conn = db.connect(":memory:")

    def status(cat: str) -> str:
        return conn.execute("SELECT status FROM checklist WHERE category=?", (cat,)).fetchone()[0]

    # Session 1: two kinds of mistakes
    s1 = db.start_session(conn)
    db.log_mistake(conn, s1, "dativ_akkusativ", "mit der Auto", "mit dem Auto", "mit takes dative")
    db.log_mistake(conn, s1, "präposition", "zu Arbeit", "zur Arbeit")
    assert status("dativ_akkusativ") == "active" and status("präposition") == "active"

    # Session 2: dativ again (mistake count grows), präposition absent: nothing changes for it
    s2 = db.start_session(conn)
    db.log_mistake(conn, s2, "dativ_akkusativ", "mit die Freundin", "mit der Freundin")
    assert status("präposition") == "active"
    assert db.active_checklist(conn)[0]["category"] == "dativ_akkusativ"  # most frequent first

    # Exercises: präposition answered right 3 times in a row -> resolved
    for _ in range(3):
        db.record_exercise_result(conn, "präposition", True)
    assert status("präposition") == "resolved"

    # Dativ: 2 right, 1 wrong -> streak resets, stays active
    db.record_exercise_result(conn, "dativ_akkusativ", True)
    db.record_exercise_result(conn, "dativ_akkusativ", True)
    db.record_exercise_result(conn, "dativ_akkusativ", False)
    assert status("dativ_akkusativ") == "active"
    assert conn.execute("SELECT streak FROM checklist WHERE category='dativ_akkusativ'").fetchone()[0] == 0

    # Session 3: präposition mistake returns -> back on the checklist
    s3 = db.start_session(conn)
    db.log_mistake(conn, s3, "präposition", "warte für den Bus", "warte auf den Bus")
    assert status("präposition") == "active"

    # A category that never had a mistake is not tracked
    assert db.record_exercise_result(conn, "wortwahl", True) == "untracked"
