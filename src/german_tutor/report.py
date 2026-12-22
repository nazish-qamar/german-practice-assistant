"""End-of-session report.

The report itself is built by plain code from the database, so it cannot invent
anything. GLM is used only for the short 'patterns' paragraph and the phrase suggestions,
and the report still works if those calls fail. Disputed entries, style notes and the
sentences for the suggestions come from the session (see cli.run_session). The notes and
suggestions are shown at the end. They are never saved by the report.
"""
from german_tutor import db, glm
from german_tutor.exercises import LEVEL
from german_tutor.tagger import words

MIN_WORDS_TO_IMPROVE = 5
MAX_SENTENCES_TO_IMPROVE = 10  # sent to GLM, the longest ones
MAX_SUGGESTIONS = 3            # shown in the report
COLLOQUIAL = {"hab", "ruf", "zuhause", "nen", "ne", "ned"}  # a suggestion with one of these is dropped

SUMMARY_SYSTEM = """You are a friendly German teacher. Below is a list of the learner's
mistakes from one practice session. In at most 3 short sentences of simple English,
name the main pattern and the one thing to focus on next. Do not repeat the list.
Write plain sentences only: no markdown, no asterisks, no bold text, no lists."""

PHRASES_SYSTEM = f"""You are a German teacher. The learner wants to speak German at level {LEVEL}.
Below are sentences from a conversation, one per line. They are already correct. For at most
{MAX_SUGGESTIONS} of them, write a more advanced but still natural version at level {LEVEL} with the SAME meaning.

What you may use:
- a connector (sobald, nachdem, obwohl, während), but only for a relation the original already
  expresses: sobald only for a "wenn" that means "as soon as", never for "if" or "whenever";
  obwohl only if there is already a contrast; nachdem or während only if the order in time is
  already clear
- a subordinate clause or an infinitive group
- nominal style or a participle phrase, where it sounds natural
- a fixed expression or collocation (sich melden). Use "in der Regel" only to replace
  "meistens" or "normalerweise".

Example of the quality you should reach (do not copy it):
  "Ich rufe dich an, wenn ich zu Hause bin." -> "Sobald ich zu Hause bin, melde ich mich bei dir."

Forbidden:
- Contractions and colloquial forms: ruf, hab, zuhause, "was" for "etwas", "noch was". A more
  casual version is not a better version.
- New facts, and new time or quantity words (such as manchmal, täglich).
- Turning two statements into cause and effect, or into a contrast, unless the original says so.
- Grammar corrections. If a sentence seems to contain a mistake, skip it.

Rules:
- Write natural standard German that also works in a conversation with a colleague.
- If there is no better version without changing the meaning, return nothing for that sentence.
  Fewer suggestions, or none, is a good answer.
- Your version must be correct German. Check articles, cases, endings and verb position.
- "original" must be copied exactly from the list. At most one suggestion per sentence.
- "better" is in German. "why" is one short sentence in English that names the structure you used
  (for example "Uses a subordinate clause with sobald."): no grammar rules and no claims about the
  meaning.

Reply with JSON only, in this exact shape. The list may be empty:
{{"suggestions": [{{"original": "...", "better": "...", "why": "..."}}]}}"""


def build_report(conn, session_id: int, use_model: bool = True, notes: dict | None = None) -> str:
    notes = notes or {}
    lines = _mistake_lines(conn, session_id, use_model)
    suggestions = suggest_phrases(notes.get("sentences", [])) if use_model else []
    return "\n".join(lines + _note_lines(notes, suggestions))


def suggest_phrases(sentences: list[str]) -> list[dict]:
    """Ask GLM for more advanced versions of the longest sentences. Returns at most
    MAX_SUGGESTIONS items {"original", "better", "why"}, or [] if anything goes wrong."""
    long_enough = [s for s in dict.fromkeys(sentences) if len(words(s)) >= MIN_WORDS_TO_IMPROVE]
    longest = sorted(long_enough, key=lambda s: -len(words(s)))[:MAX_SENTENCES_TO_IMPROVE]
    if not longest:
        return []
    try:
        reply = glm.ask_json(PHRASES_SYSTEM, "\n".join(longest))
        return _check_suggestions(reply["suggestions"], longest)
    except Exception:  # advice only: the report is complete without it
        return []


def _check_suggestions(items: list[dict], sentences: list[str]) -> list[dict]:
    """Drop suggestions for unknown sentences, suggestions that change nothing, colloquial ones,
    and a second suggestion for the same sentence. Case and punctuation are ignored."""
    not_used = {tuple(words(s)): s for s in sentences}
    good = []
    for item in items:
        original, better = tuple(words(item["original"])), tuple(words(item["better"]))
        if original not in not_used or not better or better == original:
            continue
        if COLLOQUIAL & set(better):
            continue
        good.append({"original": not_used.pop(original), "better": item["better"].strip(),
                     "why": item.get("why") or ""})
    return good[:MAX_SUGGESTIONS]


def _mistake_lines(conn, session_id: int, use_model: bool) -> list[str]:
    rows = db.session_mistakes(conn, session_id)
    if not rows:
        return ["SESSION REPORT", "No mistakes were logged in this session."]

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
            patterns = glm.ask_text(SUMMARY_SYSTEM, "\n".join(lines)).replace("*", "")  # no markdown
            lines += ["", "PATTERNS", f"  {patterns}"]
        except Exception as e:  # the report is still useful without this paragraph
            lines += ["", f"(pattern summary unavailable: {e})"]
    return lines


def _note_lines(notes: dict, suggestions: list[dict]) -> list[str]:
    lines = []
    if notes.get("style_notes"):
        lines += ["", "STYLE NOTES (your German was correct, not saved)"]
        for s in notes["style_notes"]:
            lines.append(f"  You said: {s['sentence']}")
            lines.append(f"  Note:     {s['note']}")
            lines.append("")
    if suggestions:
        lines += ["", f"BESSER FORMULIERT ({LEVEL}) (advice, not saved)"]
        for s in suggestions:
            lines.append(f"  Sentence: {s['original']}")
            lines.append(f"  Better:   {s['better']}")
            if s["why"]:
                lines.append(f"  Why:      {s['why']}")
            lines.append("")
    if notes.get("single_model"):
        lines += ["", f"({notes['single_model']} sentence(s) checked by one model only: "
                      f"the second model failed.)"]
    if notes.get("disputed"):  # last, so the question about saving them comes right after
        lines += ["", "DISPUTED (only one model found these, not saved yet)"]
        for i, d in enumerate(notes["disputed"], 1):
            lines.append(f"  {i}. You said: {d['sentence']}")
            lines.append(f"     Maybe:    {d['wrong'] or '(missing word)'}  ->  {d['correct'] or '(delete)'}"
                         f"   [{d['model']}]")
            if d.get("explanation"):
                lines.append(f"     Why:      {d['explanation']}")
            lines.append("")
    return lines