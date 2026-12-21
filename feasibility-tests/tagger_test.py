"""Block 4 test: does GLM find and label German mistakes correctly?

Uses the real tagger prompt from german_tutor/tagger.py, so what you test here is what cli.py uses.
One model tags each sentence (default: glm-5.3-flash).
Optional: set ZAI_MODEL_B to get a second opinion from a stronger model, shown side by side.

Text only. No audio, no database.
Install first:   uv add openai
Set your key:    PowerShell:  $env:ZAI_API_KEY = "your-key"
Optional:        $env:ZAI_MODEL = "glm-5.3-flash"    $env:ZAI_MODEL_B = "glm-5.2"
                 $env:ZAI_EFFORT = "low"            (GLM-5.3 models only: low, high, max)
Run:             uv run tagger_test.py
"""
import json
import os
import time

from openai import OpenAI

from german_tutor import glm
from german_tutor.tagger import SYSTEM_PROMPT, check_entries

MODEL = os.environ.get("ZAI_MODEL", "glm-5.3-flash")
MODEL_B = os.environ.get("ZAI_MODEL_B", "")  # empty = no second opinion

# (sentence, what you expect). Edit and add your own.
TESTS = [
    ("Ich gehe mit der Auto zu Arbeit, jeden Tag.", "mit dem Auto (artikel_genus), zur Arbeit (artikel_genus)"),
    ("Ich morgen gehe ins Kino.", "wortstellung: morgen gehe ich / ich gehe morgen (both fine)"),
    ("Die Tisch ist groß.", "artikel_genus: der Tisch"),
    ("Er gehen nach Hause.", "verbkonjugation: er geht"),
    ("Ich warte für den Bus.", "präposition: auf den Bus"),
    ("Ich habe gestern ins Kino gegangen.", "perfekt_partizip: habe -> bin"),
    ("Ich habe einen neuen Auto gekauft.", "2 entries: einen->ein (artikel_genus), neuen->neues (adjektivendung)"),
    ("Am Wochenende gehe ich mit meinen Freunden ins Kino.", "NO mistakes (false-positive check)"),
]

client = OpenAI(api_key=os.environ["ZAI_API_KEY"], base_url=glm.BASE_URL)
usage = {}  # model -> {"calls", "in", "out", "seconds"}
totals = {"sentences": 0, "entries": 0, "unverified": 0, "category_match": 0, "compared": 0}


def ask_glm(model: str, sentence: str) -> str:
    """Same request as glm.ask_json, but we keep token counts and timing for the summary."""
    start = time.time()
    resp = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": sentence},
        ],
        response_format={"type": "json_object"},
        extra_body=glm.thinking_settings(model),
    )
    u = usage.setdefault(model, {"calls": 0, "in": 0, "out": 0, "seconds": 0.0})
    u["calls"] += 1
    u["seconds"] += time.time() - start
    if resp.usage:
        u["in"] += resp.usage.prompt_tokens
        u["out"] += resp.usage.completion_tokens
    text = resp.choices[0].message.content.strip()
    return text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()


def tag(model: str, sentence: str) -> dict:
    for attempt in range(2):  # one retry if the JSON is broken
        text = ask_glm(model, sentence)
        try:
            return check_entries(sentence, json.loads(text))
        except json.JSONDecodeError:
            if attempt == 1:
                raise ValueError(f"{model} returned invalid JSON twice. Raw reply:\n{text}")


def show(sentence: str, expected: str | None = None) -> None:
    print(f"\nSatz:      {sentence}")
    if expected:
        print(f"Expected:  {expected}")
    try:
        a = tag(MODEL, sentence)
        b = tag(MODEL_B, sentence) if MODEL_B else None
    except Exception as e:  # network error, bad JSON, wrong model name, etc.
        print(f"  ERROR: {e}")
        return

    print(f"  Fixed:   {a['fixed']}")
    if not a["kept"] and not a["unverified"]:
        print("  GLM:     no mistakes found")
    for m in a["kept"]:
        print(f"  GLM:     {m['wrong']} -> {m['correct']}  [{m['category']}]  {m['explanation']}")
    for m in a["unverified"]:
        print(f"  UNVERIFIED (not logged): {m['wrong']} -> {m['correct']}  [{m['category']}]")

    totals["sentences"] += 1
    totals["entries"] += len(a["kept"])
    totals["unverified"] += len(a["unverified"])

    if b is not None:  # second opinion: compare categories, not exact wording
        cats_a = sorted({m["category"] for m in a["kept"]})
        cats_b = sorted({m["category"] for m in b["kept"]})
        match = cats_a == cats_b
        totals["compared"] += 1
        totals["category_match"] += match
        print(f"  B ({MODEL_B}) fixed: {b['fixed']}")
        print(f"  B categories: {cats_b or 'none'}  vs A: {cats_a or 'none'}  "
              f"-> {'SAME' if match else 'DIFFERENT, check this one'}")


def summary() -> None:
    print("\n=== Summary (paste this back) ===")
    print(f"Model: {MODEL}" + (f"    second opinion: {MODEL_B}" if MODEL_B else "") +
          (f"    effort: {glm.EFFORT}" if MODEL.startswith("glm-5.3") else ""))
    print(f"Sentences: {totals['sentences']}, entries logged: {totals['entries']}, "
          f"unverified: {totals['unverified']}")
    if totals["compared"]:
        print(f"Second opinion: categories matched on {totals['category_match']} of {totals['compared']}")
    for model, u in usage.items():
        per = u["seconds"] / max(u["calls"], 1)
        print(f"{model}: {u['calls']} calls, {u['in']} tokens in, {u['out']} tokens out, {per:.1f}s per call")


if __name__ == "__main__":
    print("=== Built-in tests ===")
    for s, exp in TESTS:
        show(s, exp)
    summary()

    print("\n=== Your own sentences (empty line to quit) ===")
    while line := input("\nSentence: ").strip():
        show(line)
    summary()