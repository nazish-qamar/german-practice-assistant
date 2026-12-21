"""End-of-session report.

The report itself is built by plain code from the database, so it cannot invent
anything. GLM is used only for the short 'patterns' paragraph at the end, and
the report still works if that call fails.
"""
from german_tutor import db, glm

SUMMARY_SYSTEM = """You are a friendly German teacher. Below is a list of the learner's
mistakes from one practice session. In at most 3 short sentences of simple English,
name the main pattern and the one thing to focus on next. Do not repeat the list."""


def build_report(conn, session_id: int, use_model: bool = True) -> str:
    rows = db.session_mistakes(conn, session_id)
    if not rows:
        return "SESSION REPORT\nNo mistakes were logged in this session."

    by_category: dict[str, list] = {}
    for r in rows:
        by_category.setdefault(r["category"], []).append(r)
    totals = {r["category"]: r["total_mistakes"]
              for r in conn.execute("SELECT category, total_mistakes FROM checklist")}

    lines = [f"SESSION REPORT: {len(rows)} mistakes in {len(by_category)} categories", ""]
    for category, items in sorted(by_category.items(), key=lambda kv: -len(kv[1])):
        earlier = totals.get(category, 0) - len(items)
        status = f"recurring, {earlier} earlier" if earlier > 0 else "new problem"
        lines.append(f"{category.upper()} ({len(items)}x, {status})")
        for r in items:
            if r["sentence"]:
                lines.append(f"  You said: {r['sentence']}")
            lines.append(f"  Fix:      {r['wrong']}  ->  {r['correct']}")
            if r["explanation"]:
                lines.append(f"  Why:      {r['explanation']}")
            lines.append("")

    lines.append("CHECKLIST (open problems, most frequent first)")
    for c in db.active_checklist(conn):
        lines.append(f"  {c['category']}: {c['total_mistakes']} mistakes so far, "
                     f"streak {c['streak']}/{db.STREAK_TO_RESOLVE}")

    if use_model:
        try:
            patterns = glm.ask_text(SUMMARY_SYSTEM, "\n".join(lines))
            lines += ["", "PATTERNS", f"  {patterns}"]
        except Exception as e:  # the report is still useful without this paragraph
            lines += ["", f"(pattern summary unavailable: {e})"]
    return "\n".join(lines)