"""Deutsch-Übung: ein Gespräch, danach Fehlerbericht und Übungen.

Run:  uv run german-tutor            (type /ende to finish the conversation)
      uv run german-tutor --topic "Führerschein"

Flow: GLM talks with you in German -> every sentence you write is tagged in the background
-> mistakes go into the database -> at the end you get the report, then optional exercises.

Input and output are two small functions (listen, speak). Text mode uses input() and print().
Audio mode will replace just those two.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

from german_tutor import db, exercises, glm, report, tagger

MIN_WORDS_TO_TAG = 2          # one-word answers like "Ja" are not worth analysing
END_COMMANDS = {"/ende", "/end", "q"}


def chat_system(topic: str) -> str:
    level = exercises.LEVEL
    if level in ("A1", "A2"):
        style = """- Benutze einfache Wörter und kurze Sätze.
- Schreibe höchstens 2-3 Sätze.
- Stelle am Ende jeder Antwort genau eine einfache Frage."""
    else:
        style = f"""- Sprich natürliches, korrektes Deutsch auf dem Niveau {level}, mit passendem Wortschatz,
  gelegentlich Nebensätzen und Redewendungen.
- Schreibe 2-4 Sätze.
- Stelle am Ende jeder Antwort genau eine Frage, die zu einer längeren Antwort einlädt."""
    return f"""Du bist ein freundlicher Gesprächspartner für Deutsch-Übung.
Der Lerner hat das Niveau {level}.

Regeln:
- Antworte nur auf Deutsch und achte selbst auf korrekte Grammatik (Artikel, Fälle, Genus).
{style}
- Korrigiere den Lerner NICHT während des Gesprächs. Reagiere nur auf den Inhalt.
- Wenn der Lerner einen Fehler macht, verstehe ihn trotzdem und mach normal weiter.
- Thema für den Anfang: {topic}."""


def run_session(conn, listen, speak, topic: str) -> tuple[int, dict]:
    """Run one conversation. Returns the session id and the notes for the report
    (disputed entries, style notes, sentences checked by one model only). Notes are not saved."""
    session_id = db.start_session(conn)
    history = [
        {"role": "system", "content": chat_system(topic)},
        {"role": "user", "content": "Hallo! Bitte fang das Gespräch an."},
    ]
    opening = glm.ask_chat(history)
    history.append({"role": "assistant", "content": opening})
    speak(opening)

    pending = []  # (sentence, future): tagging runs in the background while we talk
    with ThreadPoolExecutor(max_workers=2) as pool:
        while True:
            try:
                line = listen().strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                continue
            if line.lower() in END_COMMANDS:
                break
            for sentence in tagger.split_sentences(line):  # each sentence is tagged on its own
                if len(sentence.split()) >= MIN_WORDS_TO_TAG:
                    pending.append((sentence, pool.submit(tagger.tag, sentence)))
            history.append({"role": "user", "content": line})
            try:
                reply = glm.ask_chat(history)
            except Exception as e:
                history.pop()  # forget this turn so you can simply try again
                speak(f"(Fehler bei der Antwort: {e}. Versuch es bitte nochmal.)")
                continue
            history.append({"role": "assistant", "content": reply})
            speak(reply)

        print("\nAnalysiere deine Sätze ...")
        unverified = 0
        notes = {"disputed": [], "style_notes": [], "single_model": 0}
        for sentence, future in pending:
            try:
                result = future.result()
            except Exception as e:
                print(f"(Nicht analysiert: {sentence!r}: {e})")
                continue
            unverified += len(result["unverified"])
            notes["disputed"] += [{**d, "sentence": sentence} for d in result["disputed"]]
            notes["style_notes"] += [{"note": n, "sentence": sentence} for n in result["style_notes"]]
            notes["single_model"] += result["single_model"]
            for m in result["kept"]:
                db.log_mistake(conn, session_id, m["category"], m["wrong"], m["correct"],
                               m.get("explanation", ""), sentence)
    if unverified:
        print(f"({unverified} unsichere Einträge wurden nicht gespeichert.)")
    return session_id, notes


def parse_choice(answer: str, n: int) -> list[int] | None:
    """Which of n disputed entries to save. "1,3" or "1 3" -> [1, 3], "alle" -> all,
    "" (Enter) -> none. Returns None for invalid input."""
    answer = answer.strip().lower()
    if answer in ("alle", "all"):
        return list(range(1, n + 1))
    parts = answer.replace(",", " ").split()
    if not all(p.isdecimal() and 1 <= int(p) <= n for p in parts):
        return None
    return sorted({int(p) for p in parts})


def save_disputed(conn, session_id: int, disputed: list[dict], ask=input) -> None:
    """Ask which disputed entries to log. Invalid input asks again; Enter saves none."""
    while True:
        try:
            answer = ask("\nWelche speichern? (Nummern wie 1,3 / alle / Enter für keine): ")
        except EOFError:
            answer = ""
        chosen = parse_choice(answer, len(disputed))
        if chosen is not None:
            break
        print("Ungültig, bitte nochmal.")
    for i in chosen:
        d = disputed[i - 1]
        db.log_mistake(conn, session_id, d["category"], d["wrong"], d["correct"],
                       d.get("explanation", ""), d["sentence"])
    if chosen:
        print(f"{len(chosen)} Einträge gespeichert.")


def after_session(conn, session_id: int, notes: dict | None = None, ask=input) -> None:
    print("\n" + report.build_report(conn, session_id, notes=notes))
    disputed = (notes or {}).get("disputed", [])
    if disputed:
        save_disputed(conn, session_id, disputed, ask)
    if ask("\nJetzt Übungen machen? (j/n): ").strip().lower() in ("j", "ja", "y", "yes"):
        exercises.run_exercises(conn, input_fn=ask)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deutsch-Übung")
    parser.add_argument("--db", default="fehlerlog.db", help="database file")
    parser.add_argument("--topic", default="Alltag in Deutschland", help="starting topic")
    args = parser.parse_args()

    conn = db.connect(args.db)
    if glm.CHAT_MODEL == glm.TAGGER_MODEL:
        models = f"Modell {glm.CHAT_MODEL}"
    else:
        models = f"Chat-Modell {glm.CHAT_MODEL}, Tagger-Modell {glm.TAGGER_MODEL}"
    print(f"Niveau {exercises.LEVEL}, {models}. Schreibe /ende, um das Gespräch zu beenden.")
    session_id, notes = run_session(
        conn,
        listen=lambda: input("\nDu: "),
        speak=lambda text: print(f"\nTutor: {text}"),
        topic=args.topic,
    )
    after_session(conn, session_id, notes)


if __name__ == "__main__":
    main()