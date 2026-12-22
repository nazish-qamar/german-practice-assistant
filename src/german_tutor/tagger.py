"""The error tagger: finds the mistakes in one learner sentence.

This is the single copy of the tagger prompt. cli.py uses it for real sessions and
tagger_test.py uses it for experiments, so the two can never drift apart.
"""
import re
from concurrent.futures import ThreadPoolExecutor

from german_tutor import glm

TAGGER_EFFORT = "high"  # both tagger models think harder than the chat (GLM-5.3 models only)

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
- Only report a mistake if a German teacher would mark it wrong in an exam. If the sentence
  is correct but could be more elegant, formal or idiomatic, do NOT list it in mistakes.
  Put such a remark in "style_notes" as a short string in English instead.
  Example: "in der Nähe von der Brücke" is correct, do not flag it.
- Never report punctuation (commas, full stops) or capitalisation.
- corrected_sentence must keep the learner's meaning and wording and change as little as
  possible. Never add modal verbs or other words that change the meaning.
- Never write comments, doubts or alternatives inside any field.

Category guide:
- artikel_genus: the article or ending belongs to the wrong gender, or an article is
  missing or needs contraction (die Tisch -> der Tisch, mit der Auto -> mit dem Auto,
  zu Arbeit -> zur Arbeit).
- dativ_akkusativ: the gender is right but the case is wrong (ich sehe dem Mann -> den Mann).
- präposition: the wrong preposition for the verb or meaning (warten für -> warten auf).
- perfekt_partizip: wrong auxiliary haben/sein or wrong participle (ich habe gegangen -> bin).

Allowed categories: {", ".join(CATEGORIES)}

Reply with JSON only, in this exact shape. Write corrected_sentence FIRST, then list
each change you made as one entry. style_notes is optional and may be an empty list:
{{"corrected_sentence": "...",
  "mistakes": [{{"wrong": "...", "correct": "...", "category": "...", "explanation": "one short sentence in English"}}],
  "style_notes": ["..."]}}"""


# A period after these does not end a sentence. Spaces inside may be missing ("z.B." too).
ABBREVIATIONS = ["z. B.", "d. h.", "u. a.", "bzw.", "ca.", "usw.", "Nr.", "Dr."]


def split_sentences(text: str) -> list[str]:
    """Split a turn into sentences after . ! ? followed by a space. A period does not split
    after a digit ("am 3. Mai") or inside one of the ABBREVIATIONS."""
    protected = set()  # positions of periods that do not end a sentence
    for abbr in ABBREVIATIONS:
        pattern = r"(?<!\w)" + re.escape(abbr).replace(r"\ ", r"\s*")
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            protected.update(i for i in range(m.start(), m.end()) if text[i] == ".")
    sentences, start = [], 0
    for m in re.finditer(r"[.!?]\s+", text):
        i = m.start()
        if text[i] == "." and (i in protected or (i > 0 and text[i - 1].isdigit())):
            continue
        sentences.append(text[start:i + 1])
        start = m.end()
    sentences.append(text[start:])
    return [s.strip() for s in sentences if s.strip()]


def norm(text: str) -> str:
    return text.strip(" .,!?;:").lower()


def words(text: str) -> list[str]:
    """Lowercase words without any punctuation: "Zur Arbeit," -> ["zur", "arbeit"]."""
    return re.sub(r"[^\w\s]", " ", text.lower()).split()


def positions(sentence_words: list[str], phrase: list[str]) -> set[int]:
    """Word positions in the sentence covered by every occurrence of phrase (whole words, in order)."""
    n = len(phrase)
    covered = set()
    for i in range(len(sentence_words) - n + 1):
        if n and sentence_words[i:i + n] == phrase:
            covered.update(range(i, i + n))
    return covered


def check_entries(sentence: str, result: dict) -> dict:
    """Keep an entry only if 'wrong' is in your sentence and 'correct' is in the fixed one.
    A deletion (empty 'correct') is kept only if 'wrong' is in your sentence and no longer
    in the fixed one, compared as whole words."""
    original = norm(sentence)
    fixed = norm(result.get("corrected_sentence", ""))
    kept, unverified = [], []
    for m in result.get("mistakes", []):
        wrong, correct = norm(m["wrong"]), norm(m["correct"])
        if words(wrong) == words(correct):
            continue  # nothing changed, or only punctuation or capitalisation
        m["category"] = ASCII_ALIASES.get(m.get("category"), m.get("category"))
        if m["category"] not in CATEGORIES:
            m["category"] = "sonstiges"
        if not words(correct):  # deletion
            ok = (bool(positions(words(sentence), words(wrong)))
                  and not positions(words(fixed), words(wrong)))
        else:
            ok = wrong in original and correct in fixed
        (kept if ok else unverified).append(m)
    notes = [s.strip() for s in result.get("style_notes") or [] if isinstance(s, str) and s.strip()]
    return {"fixed": result.get("corrected_sentence", ""), "kept": kept, "unverified": unverified,
            "style_notes": notes}


def same_mistake(a: dict, b: dict, sentence: str) -> bool:
    """Two entries are the same mistake if they cover overlapping words of your sentence.
    Two insertions (empty 'wrong') are the same if they insert the same words."""
    a_wrong, b_wrong = words(a["wrong"]), words(b["wrong"])
    if not a_wrong and not b_wrong:
        return words(a["correct"]) == words(b["correct"])
    sentence_words = words(sentence)
    return bool(positions(sentence_words, a_wrong) & positions(sentence_words, b_wrong))


def drop_overlaps(entries: list[dict], sentence: str) -> list[dict]:
    """If two entries cover overlapping words, keep only the one with the longer 'wrong'
    (more words, then more characters; on a tie the first). The order is kept."""
    sentence_words = words(sentence)
    longest_first = sorted(entries, key=lambda e: (-len(words(e["wrong"])), -len(e["wrong"])))
    chosen, covered = [], set()
    for e in longest_first:
        covers = positions(sentence_words, words(e["wrong"]))
        if covers & covered:
            continue
        chosen.append(e)
        covered |= covers
    return [e for e in entries if any(e is c for c in chosen)]


def _ask(sentence: str, model: str) -> dict:
    reply = glm.ask_json(SYSTEM_PROMPT, sentence, model=model, effort=TAGGER_EFFORT)
    return check_entries(sentence, reply)


def tag(sentence: str, model: str | None = None) -> dict:
    """Two models tag the sentence. Only mistakes both found go into "kept" (to be logged).
    Returns {"fixed", "kept", "unverified", "disputed", "style_notes", "single_model"}.
    If model A fails, this raises (the sentence is not analysed). If model B fails,
    model A's entries are used alone and single_model is True."""
    model_a = model or glm.TAGGER_MODEL
    model_b = glm.TAGGER_MODEL_2
    with ThreadPoolExecutor(max_workers=2) as pool:
        future_a = pool.submit(_ask, sentence, model_a)
        future_b = pool.submit(_ask, sentence, model_b)
        a = future_a.result()
        try:
            b = future_b.result()
        except Exception:
            b = None

    if b is None:
        kept, disputed = a["kept"], []
    else:
        kept = [x for x in a["kept"] if any(same_mistake(x, y, sentence) for y in b["kept"])]
        disputed = (
            [{**x, "model": model_a} for x in a["kept"]
             if not any(same_mistake(x, y, sentence) for y in b["kept"])]
            + [{**y, "model": model_b} for y in b["kept"]
               if not any(same_mistake(x, y, sentence) for x in a["kept"])])
    kept = drop_overlaps(kept, sentence)  # one mistake is logged once, not under two categories
    return {"fixed": a["fixed"], "kept": kept, "unverified": a["unverified"], "disputed": disputed,
            "style_notes": a["style_notes"], "single_model": b is None}
