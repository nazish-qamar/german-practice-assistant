"""Written exercises built from your own mistakes, with grading that updates the checklist.

Flow: for the top open problems on the checklist, GLM writes new exercises that test the
same rule. Every exercise is double-checked: GLM solves it WITHOUT seeing the reference
answer, and the exercise is dropped if the two answers disagree. You type answers. An exact
match with the reference is correct without asking a model; otherwise GLM judges, because
German often has several valid answers. Each graded answer updates the streak (see db.py).

Before the self-check, plain code drops candidates that break the exercise rules (see _valid):
a fill_in needs exactly one blank, no brackets in the prompt, a short answer that is not in
the hint; a correct_the_sentence must differ from its answer in one single place.
"""
import difflib
import os
import re

from german_tutor import db, glm

LEVEL = os.environ.get("GERMAN_LEVEL", "B2")   # CEFR level: A1, A2, B1, B2, C1
EXERCISES_PER_CATEGORY = 3
EXTRA_CANDIDATES = 2                            # spare exercises, in case some fail the self-check
MAX_CATEGORIES = 3                              # how many open problems per practice round
QUIT_COMMANDS = {"/ende", "/end", "q"}
MAX_ANSWER_WORDS = 3                            # fill_in: one word or a short fixed phrase
MAX_CHANGED_WORDS = 3                           # correct_the_sentence: size of the one change
MAX_CHANGED_WORDS_WORD_ORDER = 5                # ... for wortstellung, where words move
BLANK = re.compile(r"_{3,}")                    # a blank is three or more underscores

CATEGORY_HELP = {
    "dativ_akkusativ": "the gender is right but the case is wrong (dative vs accusative)",
    "artikel_genus": "the article belongs to the wrong gender (der/die/das), or an article is missing or must be contracted (zum, zur, vom, im)",
    "verbkonjugation": "wrong verb ending or form",
    "wortstellung": "word order, e.g. verb in second position",
    "präposition": "wrong preposition for the verb or meaning",
    "adjektivendung": "wrong adjective ending",
    "plural": "wrong plural form",
    "perfekt_partizip": "wrong auxiliary (haben/sein) or wrong past participle",
    "wortwahl": "wrong word or false friend",
    "rechtschreibung": "spelling",
    "sonstiges": "other grammar",
}

GENERATE_SYSTEM = f"""You write short written German exercises for one learner at level {LEVEL}.
All exercises must practise exactly ONE grammar category, given by the user. Test only that
rule and do not mix in other grammar points. Use everyday vocabulary (daily life, work,
driving). Do not copy the learner's own sentences: write new ones that test the same rule.

Exercise types (mix them):
- fill_in: a German sentence with exactly one blank written as _____ . The answer is only the
  missing word(s): one word or a short fixed phrase of at most 3 words.
- correct_the_sentence: a German sentence with exactly one mistake of this category, and no
  other mistake of any kind (no spelling, capitalisation, punctuation or grammar mistakes).
  The mistake covers at most 3 words (at most 5 for wortstellung).
  The answer is the same sentence with only that one mistake fixed. Every other word stays exactly the same.

Strict rules:
- The prompt contains only the sentence. NEVER put the answer or a hint in brackets, such as (zu + dem).
  Never use brackets or parentheses in the prompt at all.
- The hint names the rule in general terms. It must not contain the answer or any form of it.
- There must be exactly one correct answer. If several words could fit the blank, rewrite the sentence.
- Apart from the blank or the one planted mistake, the sentence must be natural, correct German.

Reply with JSON only:
{{"exercises": [{{"type": "fill_in", "prompt": "...", "answer": "...", "hint": "..."}}]}}"""

SOLVE_SYSTEM = """You solve one German exercise.
For fill_in, answer with only the missing word(s).
For correct_the_sentence, answer with only the full corrected sentence.
Reply with JSON only: {"answer": "..."}"""

JUDGE_SYSTEM = """You grade one answer to a German exercise that practises one grammar category.
Mark the answer correct if the learner applied that rule correctly. The reference answer is one
correct solution: also accept any other fully correct German answer. A small typo, or a
capitalisation or punctuation slip that has nothing to do with the practised rule, must NOT make
the answer wrong: mark it correct and mention the typo in the feedback.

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


def _one_change(wrong: str, answer: str, category: str) -> bool:
    """The wrong sentence and the answer must differ in one single, small place."""
    a, b = _tokens(wrong), _tokens(answer)
    changes = [op for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
               if op[0] != "equal"]
    if not changes:
        return False
    if category == "wortstellung":
        # a moved word is a deletion plus an insertion, so look at the whole changed stretch:
        # it must hold the same words in a new order
        moved_a = a[changes[0][1]:changes[-1][2]]
        moved_b = b[changes[0][3]:changes[-1][4]]
        return (sorted(w.lower() for w in moved_a) == sorted(w.lower() for w in moved_b)
                and len(moved_a) <= MAX_CHANGED_WORDS_WORD_ORDER)
    if len(changes) != 1:
        return False                                  # two or more separate mistakes
    _, i1, i2, j1, j2 = changes[0]
    return max(i2 - i1, j2 - j1) <= MAX_CHANGED_WORDS


def _valid(ex: dict, category: str) -> bool:
    if not (isinstance(ex.get("prompt"), str) and isinstance(ex.get("answer"), str)):
        return False
    if not ex["prompt"].strip() or not ex["answer"].strip():
        return False
    ex.setdefault("hint", "")
    ex["type"] = ex.get("type") if ex.get("type") in ("fill_in", "correct_the_sentence") else "fill_in"
    if ex["type"] == "fill_in":
        if len(BLANK.findall(ex["prompt"])) != 1:
            return False                              # no blank, or more than one
        if re.search(r"[()\[\]{}]", ex["prompt"]):
            return False                              # brackets are where answers leak, e.g. (zu + dem)
        if len(_words(ex["answer"])) > MAX_ANSWER_WORDS:
            return False
        if _contains(_words(ex["hint"]), _words(ex["answer"])):
            return False                              # the hint gives the answer away
    if ex["type"] == "correct_the_sentence":
        if norm(ex["prompt"]) == norm(ex["answer"]):
            return False                              # nothing to correct
        if not _one_change(ex["prompt"], ex["answer"], category):
            return False                              # more than one mistake, or too big a change
    return True


def _self_check(ex: dict) -> bool:
    """GLM solves the exercise without seeing the reference. Disagreement = unreliable exercise."""
    result = glm.ask_json(SOLVE_SYSTEM, f"Exercise type: {ex['type']}\nExercise: {ex['prompt']}")
    return norm(str(result.get("answer", ""))) == norm(ex["answer"])


def generate(conn, category: str) -> list[dict]:
    own = db.examples_for(conn, category, limit=5)
    own_text = "\n".join(f"- {r['wrong']} -> {r['correct']}" for r in own) or "- (none)"
    user = (f"Category: {category} ({CATEGORY_HELP.get(category, '')})\n"
            f"Number of exercises: {EXERCISES_PER_CATEGORY + EXTRA_CANDIDATES}\n"
            f"The learner's own recent mistakes in this category:\n{own_text}")
    data = glm.ask_json(GENERATE_SYSTEM, user, temperature=0.7)
    reliable = []
    for ex in data.get("exercises", []):
        if not _valid(ex, category):
            continue
        try:
            if _self_check(ex):
                reliable.append(ex)
        except Exception:
            continue                                  # could not verify it, so do not use it
        if len(reliable) == EXERCISES_PER_CATEGORY:
            break
    return reliable


def grade(exercise: dict, answer: str, category: str) -> tuple[bool, str]:
    if norm(answer) == norm(exercise["answer"]):
        return True, ""
    user = (f"Practised category: {category} ({CATEGORY_HELP.get(category, '')})\n"
            f"Exercise type: {exercise['type']}\nExercise: {exercise['prompt']}\n"
            f"Reference answer: {exercise['answer']}\nLearner's answer: {answer}")
    result = glm.ask_json(JUDGE_SYSTEM, user)
    return bool(result.get("correct")), str(result.get("feedback", "")).strip()


def run_exercises(conn, input_fn=input, print_fn=print) -> None:
    """One practice round over your open problems. input_fn/print_fn are replaceable for tests.
    Type /ende to stop. An empty answer skips the exercise without counting."""
    open_problems = db.active_checklist(conn)[:MAX_CATEGORIES]
    if not open_problems:
        print_fn("Your checklist is empty. Nothing to practise right now.")
        return

    right = asked = 0
    stop = False
    for problem in open_problems:
        if stop:
            break
        category = problem["category"]
        try:
            exercises = generate(conn, category)
        except Exception as e:
            print_fn(f"\nCould not create exercises for {category}: {e}")
            continue
        if not exercises:
            print_fn(f"\nNo reliable exercises for {category} this time. Try again later.")
            continue
        print_fn(f"\n=== {category} ({CATEGORY_HELP.get(category, '')}) ===")
        for i, ex in enumerate(exercises, 1):
            print_fn(f"\n{i}. [{ex['type']}] {ex['prompt']}")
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
            status = db.record_exercise_result(conn, category, ok)
            asked += 1
            right += ok
            if ok:
                print_fn(f"   Correct. {feedback}".rstrip())
            else:
                print_fn(f"   Not quite. {feedback}".rstrip())
                print_fn(f"   Answer: {ex['answer']}")
            if status == "resolved" and ok:
                print_fn(f"   *** {category} is resolved and leaves your checklist. ***")

    print_fn(f"\nResult: {right} of {asked} correct.")
    print_fn("Open problems now:")
    for c in db.active_checklist(conn):
        print_fn(f"  {c['category']}: streak {c['streak']}/{db.STREAK_TO_RESOLVE}")