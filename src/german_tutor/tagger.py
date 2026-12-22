"""The error tagger: finds the mistakes in one learner sentence.

This is the single copy of the tagger prompt. cli.py uses it for real sessions and
tagger_test.py uses it for experiments, so the two can never drift apart.
"""
from german_tutor import glm

# Fixed category list. The model must pick from these, so labels stay consistent.
CATEGORIES = [
    "dativ_akkusativ",      # right gender, wrong case
    "artikel_genus",        # wrong article/gender, or missing article/contraction
    "verbkonjugation",      # wrong verb ending or form
    "wortstellung",         # word order (verb position, etc.)
    "präposition",          # wrong preposition
    "adjektivendung",       # wrong adjective ending
    "plural",               # wrong plural form
    "perfekt_partizip",     # wrong auxiliary (haben/sein) or participle
    "wortwahl",             # wrong word or false friend
    "rechtschreibung",      # spelling
    "sonstiges",            # anything else
]

ASCII_ALIASES = {"praeposition": "präposition"}  # if the model answers in ASCII anyway

SYSTEM_PROMPT = f"""You are a strict German teacher. The learner's sentence comes from
speech transcription, so IGNORE punctuation and capitalisation.
Find real grammar or word-choice mistakes only. Do not invent mistakes.
If the sentence is correct, return an empty list.

Rules:
- One entry per error. If a sentence has two errors, list two entries. Never merge them.
  An entry covers one changed word, or one inseparable phrase (zu Arbeit -> zur Arbeit).
  A wrong article AND a wrong adjective ending are two entries.
- "wrong" and "correct" must be different. Never list something that is already correct.
- Check every word of the sentence, including small words and missing articles.
- "wrong" must be copied exactly from the learner's sentence. "correct" must appear
  exactly in your corrected_sentence. Every change you make must have its own entry.

Category guide:
- artikel_genus: the article or ending belongs to the wrong gender, or an article is
  missing or needs contraction (die Tisch -> der Tisch, mit der Auto -> mit dem Auto,
  zu Arbeit -> zur Arbeit).
- dativ_akkusativ: the gender is right but the case is wrong (ich sehe dem Mann -> den Mann).
- präposition: the wrong preposition for the verb or meaning (warten für -> warten auf).
- perfekt_partizip: wrong auxiliary haben/sein or wrong participle (ich habe gegangen -> bin).

Allowed categories: {", ".join(CATEGORIES)}

Reply with JSON only, in this exact shape. Write corrected_sentence FIRST, then list
each change you made as one entry:
{{"corrected_sentence": "...",
  "mistakes": [{{"wrong": "...", "correct": "...", "category": "...", "explanation": "one short sentence in English"}}]}}"""


def norm(text: str) -> str:
    return text.strip(" .,!?;:").lower()


def check_entries(sentence: str, result: dict) -> dict:
    """Keep an entry only if 'wrong' is in your sentence and 'correct' is in the fixed one."""
    original = norm(sentence)
    fixed = norm(result.get("corrected_sentence", ""))
    kept, unverified = [], []
    for m in result.get("mistakes", []):
        wrong, correct = norm(m["wrong"]), norm(m["correct"])
        if wrong == correct:
            continue  # fake mistake, nothing changed
        m["category"] = ASCII_ALIASES.get(m.get("category"), m.get("category"))
        if m["category"] not in CATEGORIES:
            m["category"] = "sonstiges"
        (kept if wrong in original and correct in fixed else unverified).append(m)
    return {"fixed": result.get("corrected_sentence", ""), "kept": kept, "unverified": unverified}


def tag(sentence: str, model: str | None = None) -> dict:
    """Returns {"fixed": str, "kept": [entries to log], "unverified": [entries NOT to log]}."""
    return check_entries(sentence, glm.ask_json(SYSTEM_PROMPT, sentence, model=model or glm.TAGGER_MODEL))