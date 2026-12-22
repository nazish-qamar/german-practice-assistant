"""Mistake database and checklist logic. Plain sqlite3, no extra packages.

Rules (all in this file, easy to change):
- A logged mistake puts its category on the checklist as 'active' and resets its streak.
- An exercise round adds 1 to the streak if all answers in the category were correct
  (exercises.run_exercises reports that once per round). A wrong answer resets it to 0.
- When the streak reaches STREAK_TO_RESOLVE, the category becomes 'resolved'
  (it leaves the checklist, but the history stays).
- A new mistake in a resolved category makes it 'active' again.
- Not appearing in a session proves nothing, so it changes nothing.
"""
import sqlite3
from datetime import datetime

STREAK_TO_RESOLVE = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    category TEXT NOT NULL,
    wrong TEXT NOT NULL,
    correct TEXT NOT NULL,
    explanation TEXT,
    sentence TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checklist (
    category TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('active', 'resolved')),
    streak INTEGER NOT NULL DEFAULT 0,
    total_mistakes INTEGER NOT NULL DEFAULT 0,
    last_mistake_at TEXT,
    resolved_at TEXT
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(path: str = "fehlerlog.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def start_session(conn: sqlite3.Connection) -> int:
    cur = conn.execute("INSERT INTO sessions (started_at) VALUES (?)", (_now(),))
    conn.commit()
    return cur.lastrowid


def log_mistake(conn, session_id: int, category: str, wrong: str,
                correct: str, explanation: str = "", sentence: str = "") -> None:
    now = _now()
    conn.execute(
        "INSERT INTO mistakes (session_id, category, wrong, correct, explanation, sentence, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (session_id, category, wrong, correct, explanation, sentence, now),
    )
    conn.execute(
        """INSERT INTO checklist (category, status, streak, total_mistakes, last_mistake_at)
           VALUES (?, 'active', 0, 1, ?)
           ON CONFLICT(category) DO UPDATE SET
               status = 'active', streak = 0, resolved_at = NULL,
               total_mistakes = total_mistakes + 1, last_mistake_at = excluded.last_mistake_at""",
        (category, now),
    )
    conn.commit()


def record_exercise_result(conn, category: str, was_correct: bool) -> str:
    """Update the streak after one graded exercise. Returns the category's status."""
    row = conn.execute("SELECT * FROM checklist WHERE category = ?", (category,)).fetchone()
    if row is None:
        return "untracked"  # no mistakes ever logged here, nothing to update
    if was_correct:
        streak = row["streak"] + 1
        if streak >= STREAK_TO_RESOLVE and row["status"] == "active":
            conn.execute(
                "UPDATE checklist SET streak = ?, status = 'resolved', resolved_at = ? "
                "WHERE category = ?", (streak, _now(), category))
        else:
            conn.execute("UPDATE checklist SET streak = ? WHERE category = ?", (streak, category))
    else:
        conn.execute(
            "UPDATE checklist SET streak = 0, status = 'active', resolved_at = NULL "
            "WHERE category = ?", (category,))
    conn.commit()
    return conn.execute("SELECT status FROM checklist WHERE category = ?", (category,)).fetchone()[0]


def active_checklist(conn) -> list[sqlite3.Row]:
    """Open problems, most frequent first. This feeds exercise generation."""
    return conn.execute(
        "SELECT category, streak, total_mistakes, last_mistake_at FROM checklist "
        "WHERE status = 'active' ORDER BY total_mistakes DESC, last_mistake_at DESC"
    ).fetchall()


def examples_for(conn, category: str, limit: int = 5) -> list[sqlite3.Row]:
    """Your own recent mistakes in a category, to build personal exercises from."""
    return conn.execute(
        "SELECT wrong, correct, explanation FROM mistakes WHERE category = ? "
        "ORDER BY id DESC LIMIT ?", (category, limit)
    ).fetchall()


def session_mistakes(conn, session_id: int) -> list[sqlite3.Row]:
    """Every mistake logged in one session, in the order they happened."""
    return conn.execute(
        "SELECT category, wrong, correct, explanation, sentence FROM mistakes "
        "WHERE session_id = ? ORDER BY id", (session_id,)
    ).fetchall()