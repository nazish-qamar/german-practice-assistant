"""Written exercises built from your own mistakes, with grading that updates the checklist.

Flow: for the top open problems on the checklist, GLM writes new exercises. Each one tests the
same rule as one of your logged mistakes ("based_on"), at your level. Every exercise is
double-checked: GLM solves it WITHOUT seeing the reference answer, and the exercise is
dropped if the two answers disagree or if GLM names a second valid answer. You type answers.
An exact match with the reference is correct without asking a model; otherwise GLM judges,
because the learner may still find another valid answer. A round with only correct
answers in a category adds 1 to its streak, a wrong answer resets it to 0 (see db.py).

Before the self-check, plain code drops candidates that break the exercise rules (see _fault):
a fill_in needs exactly one blank, no brackets in the prompt, a short answer that is not in
the hint; a correct_the_sentence must differ from its answer in one single place. Sentences too
short for the level and exercises without a valid "based_on" are dropped too.

With GERMAN_DEBUG=1, one line per category shows why candidates were dropped (see _diagnosis).
With GERMAN_DEBUG=2, every dropped candidate is listed too.
"""
import difflib
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from german_tutor import db, glm

LEVEL = os.environ.get("GERMAN_LEVEL", "B2")   # CEFR level: A1, A2, B1, B2, C1
EXERCISES_PER_CATEGORY = 3
EXTRA_CANDIDATES = 4                            # spare exercises, in case some are dropped
SELF_CHECK_THREADS = 2                          # self-checks running at the same time
MAX_CATEGORIES = 3                              # how many open problems per practice round
QUIT_COMMANDS = {"/ende", "/end", "q"}
MAX_ANSWER_WORDS = 3                            # fill_in: one word or a short fixed phrase
MAX_CHANGED_WORDS = 3                           # correct_the_sentence: size of the one change
MAX_CHANGED_WORDS_WORD_ORDER = 5                # ... for wortstellung, where words move
MIN_WORDS = {"A1": 3, "A2": 5, "B1": 6, "B2": 9, "C1": 10}  # shortest sentence per level (a blank is one word)
BLANK = re.compile(r"_{3,}")                    # a blank is three or more underscores
VERB_HINT = re.compile(r"Verb: (sich )?[a-zäöüß]+n\b", re.IGNORECASE)  # "Verb: sprechen": infinitives end in -n

# Why a candidate was not used. Each one is counted once, in the group of its first fault.
DROP_REASONS = ["zu kurz", "ungültig", "Selbsttest abweichend", "Satz fehlerhaft", "mehrdeutig",
                "Selbsttest fehlgeschlagen", "nicht geprüft"]

WHOLE_SENTENCE_NOTE = "Schreibe den ganzen Satz neu."
MISSING_WORD_NOTE = "Schreibe nur das fehlende Wort."

# For the prompts and the judge. Never shown to the learner: it can give answers away (zum, zur).
CATEGORY_HELP = {
    "dativ_akkusativ": "the gender is right but the case is wrong (dative vs accusative)",
    "artikel_genus": "the article belongs to the wrong gender (der/die/das), or an article is missing or must be contracted (zum, zur, vom, im)",
    "verbkonjugation": "wrong ending or form of a finite verb",
    "wortstellung": "word order, e.g. verb in second position",
    "präposition": "wrong preposition for the verb or meaning",
    "adjektivendung": "wrong adjective ending",
    "plural": "wrong plural form",
    "perfekt_partizip": "wrong auxiliary (haben/sein) or wrong past participle",
    "wortwahl": "wrong word or false friend",
    "rechtschreibung": "spelling",
    "sonstiges": "other grammar",
}

# What to practise from B1 upwards, where it fits the learner's own mistake.
CATEGORY_FOCUS = {
    "dativ_akkusativ": "Wechselpräpositionen, Verben mit Dativ",
    "artikel_genus": "Genitiv, n-Deklination",
    "verbkonjugation": "Konjunktiv II, Passiv (the form of werden), Präteritum of irregular verbs",
    "wortstellung": "Nebensätze, Relativsätze, Satzklammer, deshalb/trotzdem",
    "präposition": "verbs, adjectives and nouns with a fixed preposition (abhängig von, Interesse an), "
                   "Genitiv prepositions (wegen, trotz, während), da-/wo- words (darauf, worüber)",
    "adjektivendung": "endings after Possessivartikel, endings in the Genitiv, Partizipialattribute",
    "plural": "Dativ plural with -n, plurals with umlaut, foreign words (Themen, Praktika)",
    "perfekt_partizip": "separable and inseparable verbs, verbs in -ieren, sein with movement or change "
                        "of state, Plusquamperfekt, Perfekt with modal verbs",
    "wortwahl": "als/wenn/wann, Präpositionalverben, Nomen-Verb-Verbindungen",
    "rechtschreibung": "das/dass, seit/seid, ss/ß, compound nouns (never capitalisation)",
    "sonstiges": "um ... zu / zu / damit, reflexive verbs, nicht/kein, je ... desto, sowohl ... als auch",
}

# German word order is often free, so these exercises need patterns with only one valid order.
# One example (wrong sentence, right sentence) per allowed pattern. They must pass _fault at B2.
WORD_ORDER_EXAMPLES = [
    ("Ich komme heute später, weil ich muss noch schnell einkaufen.",
     "Ich komme heute später, weil ich noch schnell einkaufen muss."),
    ("Nach der Arbeit ich gehe oft noch kurz ins Fitnessstudio.",
     "Nach der Arbeit gehe ich oft noch kurz ins Fitnessstudio."),
    ("Meine Schwester hat letzte Woche in Köln gekauft ein neues Fahrrad.",
     "Meine Schwester hat letzte Woche in Köln ein neues Fahrrad gekauft."),
    ("Es regnet seit heute Morgen, deshalb wir bleiben lieber zu Hause.",
     "Es regnet seit heute Morgen, deshalb bleiben wir lieber zu Hause."),
]
_EXAMPLE_LINES = "\n".join(f'  {n}. "prompt": "{wrong}"\n     "answer": "{right}"'
                           for n, (wrong, right) in enumerate(WORD_ORDER_EXAMPLES, 1))

# The verb may jump over 4 words, because _change_fault allows a changed stretch of 5 words.
WORD_ORDER_RULES = f"""
Rules for wortstellung (they win over the learner's own mistakes and over "mix them"):
- Use only the type correct_the_sentence, never fill_in.
- Exactly ONE word order may be valid once the first element of the sentence stays where it is.
  Use only these patterns, and vary them:
  1. the verb at the end of a subordinate clause (weil, dass, obwohl, wenn, relative clauses)
  2. the verb in second position after a fronted element in a main clause
  3. the verb brace: the participle (Perfekt) or the infinitive (modal verb) at the end.
     The misplaced participle or infinitive may jump only over an object, never over a
     prepositional phrase ("Ich habe gewartet auf den Bus" is common in spoken German).
  4. the verb directly after deshalb or trotzdem
- Forbidden: exercises about the free position of adverbs, time words and objects in the middle
  of the sentence. Several orders are correct there.
- Misplace only the verb, participle or infinitive, at most {MAX_CHANGED_WORDS_WORD_ORDER - 1} words away from its correct position.
- The "prompt" field must contain the word order mistake, and the "answer" field the corrected
  sentence. "prompt" and "answer" must differ: an exercise with the same sentence in both is useless.
- One example per pattern. Do not copy them, write new sentences:
{_EXAMPLE_LINES}
"""

GENERATE_SYSTEM = f"""You write German exercises for one learner at level {LEVEL}.
All exercises must practise exactly ONE grammar category, given by the user. Test only that
rule and do not mix in other grammar points. Use everyday vocabulary (daily life, work,
driving). Do not copy the learner's own sentences: write new ones that test the same rule.

The user message has a numbered list of the learner's own mistakes. Each exercise must test the
SAME specific rule as one of them, in a new sentence. Example: for "wann -> wenn", practise
wenn/wann/als, not another pair of words such as wissen/kennen.
"based_on" is the number of that mistake.

Category rules:
- The planted mistake or the blank must belong to the practised category, not to another one.
- verbkonjugation is only the wrong ending or form of a finite verb. Participles belong to
  perfekt_partizip ("arbeiten hat" instead of "gearbeitet hat").
- For correct_the_sentence in verbkonjugation, replace exactly one word by one other word: no
  added, missing or moved words.
- If one of the learner's mistakes does not fit the practised category, the category wins: base
  the exercise on another mistake from the list, or else stay as close to that mistake as you can.

Variety:
- The exercises must differ in sentence structure, in topic and, where possible, in the correct
  answer. Never write two exercises with the same pattern.
- If the user message lists sentences already used in this round, differ from those too.

Exercise types (mix them):
- fill_in: a German sentence with exactly one blank written as _____ . The answer is only the
  missing word(s): one word or a short fixed phrase of at most 3 words.
- correct_the_sentence: a German sentence with exactly one mistake of this category, and no
  other mistake of any kind (no spelling, capitalisation, punctuation or grammar mistakes).
  The mistake covers at most 3 words (at most 5 for wortstellung: keep the misplaced word
  close to its correct position).
  The answer is the same sentence with only that one mistake fixed. Every other word stays exactly the same.

Strict rules:
- The prompt contains only the sentence. NEVER put the answer or a hint in brackets, such as (zu + dem).
  Never use brackets or parentheses in the prompt at all.
- The hint is one short line in German, in the du-form. It points to the rule in general terms.
  It must not contain the answer or any form of it, and must not list the possible answers.
  Good: "Überlege, ob das einmal oder immer wieder passiert." Bad: "als/wenn/wann".
- Exception: in a fill_in where the blank is a conjugated verb, the hint must name the infinitive
  of the missing verb, because otherwise many verbs fit the blank. Example: "Verb: sprechen".
  Add the tense if the sentence does not settle it: "Verb: sprechen, Präteritum".
  The answer must differ from the infinitive (not "wir sprechen"). Never write such an exercise
  without the infinitive in the hint.
- If the blank is haben or sein in perfekt_partizip, do not name the infinitive: it would give
  the answer away.
- There must be exactly one correct answer. Never write an exercise with two plausible correct
  answers, such as "hat" and "hatte". Rewrite the sentence until only one fits.
- Apart from the blank or the one planted mistake, the sentence must be natural, correct German.

Reply with JSON only:
{{"exercises": [{{"type": "fill_in", "prompt": "...", "answer": "...", "hint": "...", "based_on": 1}}]}}"""

SOLVE_SYSTEM = """You solve one German exercise.
For fill_in, answer with only the missing word(s). If there is a hint, your answer must fit it.
For correct_the_sentence, answer with only the full corrected sentence. Fix it with the
smallest possible change and keep the first element of the sentence where it is.

Then write the complete sentence with your answer in "filled_sentence", and check every word of it.
"filled_sentence_correct" is false if that sentence is not correct German, even if your answer is
the best one for the blank. Example: "Bevor der Mechaniker das Auto zurückgibt, muss er alle Reifen
noch einmal gründlich zu kontrollieren." is false, because a modal verb takes no "zu".

Then check whether the exercise has a second valid answer, and put it in "other_valid_answer":
- For fill_in: another word that fits the blank just as well, and also the hint if there is one.
- For correct_the_sentence: another way to fix the same mistake, with every other word unchanged.
  Example: "Während der Chef im Urlaub ist, erledigen seine Assistentin alle dringenden Termine."
  can become "erledigt seine Assistentin" or "erledigen seine Assistentinnen".
- If the mistake is the word order, another order counts only if the sentence keeps its beginning.
- Never name a rewording, a synonym in another place, a typo or a spelling variant.
- If there is only one valid answer, use null.

Reply with JSON only: {"answer": "...", "filled_sentence": "...", "filled_sentence_correct": true or false,
"other_valid_answer": "..." or null}"""

JUDGE_SYSTEM = """You grade one answer to a German exercise that practises one grammar category.
Mark the answer correct if the learner applied that rule correctly. The reference answer is one
correct solution: also accept any other fully correct German answer. A small typo, or a
capitalisation or punctuation slip that has nothing to do with the practised rule, must NOT make
the answer wrong: mark it correct and mention the typo in the feedback.
For correct_the_sentence the answer must be the whole sentence. If a part of the sentence is
missing, the answer is wrong, even if the practised rule is applied correctly.

Reply with JSON only:
{"correct": true or false, "feedback": "one short sentence in English. If wrong, say why and give the correct answer. If correct with a typo, name the typo. Otherwise leave it empty."}"""


def norm(text: str) -> str:
    return " ".join(text.strip(" .,!?;:").lower().split())


def _words(text: str) -> list[str]:
    """Lowercase words without punctuation, for comparing whole words."""
    return re.sub(r"[^\w\s]", " ", text.lower()).split()


def _contains(text_words: list[str], phrase: list[str]) -> bool:
    """True if phrase occurs in text_words as whole words, in order."""
    n = len(phrase)
    return any(text_words[i:i + n] == phrase for i in range(len(text_words) - n + 1))


def _tokens(sentence: str) -> list[str]:
    """Words as written: case and inner punctuation count, only end punctuation is ignored."""
    return sentence.strip(" .,!?;:").split()


def _punctuation(sentence: str) -> list[str]:
    """The punctuation inside the sentence, in order. End punctuation is ignored."""
    return re.findall(r"[.,!?;:]", sentence.strip(" .,!?;:"))


def _change_fault(wrong: str, answer: str, category: str) -> str:
    """The wrong sentence and the answer must differ in one single, small place.
    Returns what is wrong with the change ("" = it is fine)."""
    a, b = _tokens(wrong), _tokens(answer)
    if category == "wortstellung":
        # a comma belongs to its place, not to the word before it: without this, moving a verb
        # to the comma ("war sehr müde," -> "sehr müde war,") would look like two changed words
        if _punctuation(wrong) != _punctuation(answer):
            return "mehr als eine Änderung"
        a, b = [w.strip(".,!?;:") for w in a], [w.strip(".,!?;:") for w in b]
    changes = [op for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
               if op[0] != "equal"]
    if not changes:
        return "nichts zu korrigieren"
    if category == "wortstellung":
        # a moved word is a deletion plus an insertion, so look at the whole changed stretch:
        # it must hold the same words in a new order
        moved_a = a[changes[0][1]:changes[-1][2]]
        moved_b = b[changes[0][3]:changes[-1][4]]
        if sorted(w.lower() for w in moved_a) != sorted(w.lower() for w in moved_b):
            return "andere Wörter"
        return "Änderung zu groß" if len(moved_a) > MAX_CHANGED_WORDS_WORD_ORDER else ""
    if len(changes) != 1:
        return "mehr als eine Änderung"
    _, i1, i2, j1, j2 = changes[0]
    if category == "verbkonjugation" and (i2 - i1, j2 - j1) != (1, 1):
        return "mehr als ein Wort"    # one word for one word: "gestoltert hat" is perfekt_partizip
    return "Änderung zu groß" if max(i2 - i1, j2 - j1) > MAX_CHANGED_WORDS else ""


def _fault(ex: dict, category: str, mistakes: int) -> tuple[str, str] | None:
    """Why plain code drops this candidate: (group, detail), or None if it is fine. The first
    fault found counts. mistakes: how many of the learner's mistakes were in the prompt."""
    if not (isinstance(ex.get("prompt"), str) and isinstance(ex.get("answer"), str)):
        return "ungültig", "unvollständig"
    if not ex["prompt"].strip() or not ex["answer"].strip():
        return "ungültig", "unvollständig"
    if str(ex.get("based_on")) not in [str(n) for n in range(1, mistakes + 1)]:
        return "ungültig", "ohne based_on"            # not linked to one of your mistakes
    length, minimum = len(_words(ex["prompt"])), MIN_WORDS.get(LEVEL, MIN_WORDS["B2"])
    if length < minimum:
        return "zu kurz", f"{length} Wörter, Minimum {minimum}"
    ex.setdefault("hint", "")
    ex["type"] = ex.get("type") if ex.get("type") in ("fill_in", "correct_the_sentence") else "fill_in"
    if ex["type"] == "fill_in":
        if len(BLANK.findall(ex["prompt"])) != 1:
            return "ungültig", "nicht genau eine Lücke"
        if re.search(r"[()\[\]{}]", ex["prompt"]):
            return "ungültig", "Klammern im Satz"     # where answers leak, e.g. (zu + dem)
        if len(_words(ex["answer"])) > MAX_ANSWER_WORDS:
            return "ungültig", "Antwort zu lang"
        if _contains(_words(ex["hint"]), _words(ex["answer"])):
            return "ungültig", "Antwort im Hinweis"
        if category == "verbkonjugation" and not VERB_HINT.match(ex["hint"].strip()):
            return "ungültig", "kein Infinitiv im Hinweis"   # many verbs would fit the blank
    if ex["type"] == "correct_the_sentence":
        if norm(ex["prompt"]) == norm(ex["answer"]):
            return "ungültig", "nichts zu korrigieren"
        fault = _change_fault(ex["prompt"], ex["answer"], category)
        if fault:
            return "ungültig", fault
    return None


def _other_answer(result: dict, answer: str) -> bool:
    """True if the solver named a second valid answer. Only case and punctuation are ignored:
    similar words must count as different, because "erledigt" and "erledigen" are two answers."""
    other = _words(str(result.get("other_valid_answer") or ""))
    return other not in ([], ["null"], ["none"], _words(answer))


def _self_check(ex: dict) -> tuple[str, str] | None:
    """GLM solves the exercise without seeing the reference. Returns why the exercise is
    unreliable, as (group, detail): the solver disagrees, finds the sentence wrong, names a
    second valid answer, or the check itself failed. Returns None if the exercise is fine."""
    # The infinitive is part of the exercise, so the solver gets it. Other hints stay hidden.
    hint = f"Hint: {ex['hint']}\n" if ex["type"] == "fill_in" and VERB_HINT.match(ex["hint"].strip()) else ""
    try:
        result = glm.ask_json(SOLVE_SYSTEM, f"Exercise type: {ex['type']}\n{hint}Exercise: {ex['prompt']}")
    except Exception as e:
        return "Selbsttest fehlgeschlagen", str(e)
    if norm(str(result.get("answer", ""))) != norm(ex["answer"]):
        return "Selbsttest abweichend", f"Solver: {result.get('answer', '')}"
    # The solver judges the sentence with its own answer. That is the reference sentence, because
    # the two answers are the same here. A missing field counts as correct.
    if result.get("filled_sentence_correct") in (False, "false"):
        return "Satz fehlerhaft", str(result.get("filled_sentence", ""))
    if _other_answer(result, ex["answer"]):
        return "mehrdeutig", f"auch: {result['other_valid_answer']}"
    return None


def _reliable(candidates: list[dict], dropped: list[tuple]) -> list[dict]:
    """Self-check the candidates in order, two at a time, until EXERCISES_PER_CATEGORY passed.
    Never starts more checks than exercises still needed, so no paid call is wasted.
    Adds the other candidates to dropped, as (exercise, group, detail)."""
    passed = []
    with ThreadPoolExecutor(max_workers=SELF_CHECK_THREADS) as pool:
        while candidates and len(passed) < EXERCISES_PER_CATEGORY:
            size = min(SELF_CHECK_THREADS, EXERCISES_PER_CATEGORY - len(passed))
            batch, candidates = candidates[:size], candidates[size:]
            faults = list(pool.map(_self_check, batch))   # same order as batch
            passed += [ex for ex, fault in zip(batch, faults) if not fault]
            dropped += [(ex, *fault) for ex, fault in zip(batch, faults) if fault]
    dropped += [(ex, "nicht geprüft", "") for ex in candidates]   # not needed any more
    return passed


def _diagnosis(total: int, kept: int, dropped: list[tuple]) -> str:
    """For example "(7 Kandidaten, 3 behalten: 1 zu kurz, 2 ungültig [2 Antwort zu lang], 1 nicht geprüft)"."""
    groups = Counter(group for _, group, _ in dropped)
    details = Counter(detail for _, group, detail in dropped if group == "ungültig")
    parts = []
    for group in DROP_REASONS:
        if groups[group]:
            part = f"{groups[group]} {group}"
            if group == "ungültig":
                part += " [" + ", ".join(f"{n} {detail}" for detail, n in details.most_common()) + "]"
            parts.append(part)
    return f"({total} Kandidaten, {kept} behalten{': ' + ', '.join(parts) if parts else ''})"


def _dropped_list(dropped: list[tuple]) -> str:
    """One line per dropped candidate: type, sentence, reference answer and exact reason.
    Candidates that were never checked are left out: nothing was wrong with them."""
    return "\n".join(f"  - [{ex.get('type')}] {ex.get('prompt')} | Referenz: {ex.get('answer')} | "
                     f"{group}{': ' + detail if detail else ''}"
                     for ex, group, detail in dropped if group != "nicht geprüft")


def _level_rules(category: str) -> str:
    """Extra prompt rules from B1 upwards. A1 and A2 may get simple drills."""
    if LEVEL in ("A1", "A2"):
        return ""
    return f"""
Rules for level {LEVEL}:
- Focus for this category: {CATEGORY_FOCUS.get(category, '')}.
  The learner's mistake decides the rule. Use the focus only where it fits that rule.
- If a mistake is a basic slip (an A1/A2 rule), use a {LEVEL} application of the same rule: a longer
  sentence with a subordinate clause or the perfect tense, not a bare drill.
- Sentences typically have 10 to 20 words, and never fewer than {MIN_WORDS.get(LEVEL, MIN_WORDS["B2"])}.
  Topics are everyday life of an adult, not childish.
- Never write A1-style drills. Two bad examples:
  "Mein Bruder arbeiten in einer Werkstatt."
  "Ich ___ jeden Morgen um sechs Uhr auf."
"""


def generate(conn, category: str, used: list[str] | None = None, print_fn=print) -> list[dict]:
    """used: exercise sentences from earlier in this round, so the new ones can differ.
    GERMAN_DEBUG=1 prints one line that says why candidates were dropped, 2 also lists them."""
    own = db.examples_for(conn, category, limit=5)
    own_text = "\n".join(f"{n}. {r['wrong'] or '(missing word)'} -> {r['correct'] or '(delete)'}"
                         + (f" ({r['explanation']})" if r["explanation"] else "")
                         for n, r in enumerate(own, 1))
    user = (f"Category: {category} ({CATEGORY_HELP.get(category, '')})\n"
            f"Number of exercises: {EXERCISES_PER_CATEGORY + EXTRA_CANDIDATES}\n"
            f"The learner's own recent mistakes in this category:\n{own_text}\n"
            f"{_level_rules(category)}")
    if category == "wortstellung":
        user += WORD_ORDER_RULES
    if used:
        user += "\nSentences already used in this round:\n" + "\n".join(f"- {s}" for s in used)
    data = glm.ask_json(GENERATE_SYSTEM, user, temperature=0.7)
    candidates = data.get("exercises", [])
    faults = [_fault(ex, category, len(own)) for ex in candidates]
    dropped = [(ex, *fault) for ex, fault in zip(candidates, faults) if fault]
    exercises = _reliable([ex for ex, fault in zip(candidates, faults) if not fault], dropped)
    debug = os.environ.get("GERMAN_DEBUG")
    if debug in ("1", "2"):
        print_fn("\n" + _diagnosis(len(candidates), len(exercises), dropped))
    if debug == "2" and _dropped_list(dropped):
        print_fn(_dropped_list(dropped))
    return exercises


def grade(exercise: dict, answer: str, category: str) -> tuple[bool, str]:
    if norm(answer) == norm(exercise["answer"]):
        return True, ""
    if (exercise["type"] == "correct_the_sentence"
            and len(_words(answer)) < len(_words(exercise["answer"])) - 1):
        return False, "Your answer is incomplete. Write the whole sentence."
    user = (f"Practised category: {category} ({CATEGORY_HELP.get(category, '')})\n"
            f"Exercise type: {exercise['type']}\nExercise: {exercise['prompt']}\n"
            f"Reference answer: {exercise['answer']}\nLearner's answer: {answer}")
    result = glm.ask_json(JUDGE_SYSTEM, user)
    correct, feedback = bool(result.get("correct")), str(result.get("feedback", "")).strip()
    if correct:  # run_exercises prints "Correct." itself
        feedback = re.sub(r"^(correct[.!]\s*)+", "", feedback, flags=re.IGNORECASE)
    return correct, feedback


def run_exercises(conn, input_fn=input, print_fn=print) -> None:
    """One practice round over your open problems. input_fn/print_fn are replaceable for tests.
    Type /ende to stop. An empty answer skips the exercise without counting."""
    open_problems = db.active_checklist(conn)[:MAX_CATEGORIES]
    if not open_problems:
        print_fn("Your checklist is empty. Nothing to practise right now.")
        return

    right = asked = 0
    stop = False
    used = []                                         # sentences of this round, for more variety
    for problem in open_problems:
        if stop:
            break
        category = problem["category"]
        try:
            exercises = generate(conn, category, used, print_fn)
        except Exception as e:
            print_fn(f"\nCould not create exercises for {category}: {e}")
            continue
        if not exercises:
            print_fn(f"\nNo reliable exercises for {category} this time. Try again later.")
            continue
        used += [ex["prompt"] for ex in exercises]
        print_fn(f"\n=== {category} ===")
        graded = wrong = 0
        for i, ex in enumerate(exercises, 1):
            print_fn(f"\n{i}. [{ex['type']}] {ex['prompt']}")
            print_fn(f"   {WHOLE_SENTENCE_NOTE if ex['type'] == 'correct_the_sentence' else MISSING_WORD_NOTE}")
            if ex["hint"]:
                print_fn(f"   Hint: {ex['hint']}")
            answer = input_fn("   Your answer: ").strip()
            if answer.lower() in QUIT_COMMANDS:
                stop = True
                break
            if not answer:
                print_fn("   (skipped)")
                continue
            try:
                ok, feedback = grade(ex, answer, category)
            except Exception as e:  # do not count an answer we could not grade
                print_fn(f"   Could not grade this one: {e}")
                continue
            graded += 1
            asked += 1
            right += ok
            if ok:
                print_fn(f"   Correct. {feedback}".rstrip())
                if norm(answer) != norm(ex["answer"]):    # accepted, but not the reference
                    print_fn(f"   Referenz: {ex['answer']}")
            else:
                wrong += 1
                db.record_exercise_result(conn, category, False)   # streak back to 0 at once
                print_fn(f"   Not quite. {feedback}".rstrip())
                print_fn(f"   Answer: {ex['answer']}")
        # At most one streak point per category and round, so resolving takes several sessions.
        if graded and not wrong and db.record_exercise_result(conn, category, True) == "resolved":
            print_fn(f"\n*** {category} is resolved and leaves your checklist. ***")

    print_fn(f"\nResult: {right} of {asked} correct.")
    print_fn("Open problems now:")
    for c in db.active_checklist(conn):
        print_fn(f"  {c['category']}: streak {c['streak']}/{db.STREAK_TO_RESOLVE}")