"""Block 4 test: does the tagger find and label German mistakes correctly?

Calls german_tutor.tagger.tag(), so what you test here is exactly what cli.py uses:
two models tag every sentence at effort "high", and only mistakes both found are kept.
    Model A: ZAI_TAGGER_MODEL (falls back to ZAI_MODEL, then glm-5.3-flash)
    Model B: ZAI_TAGGER_MODEL_2 (default glm-5.2)

Text only. No audio, no database. Costs money: two real API calls per sentence.
Set your key:    PowerShell:  $env:ZAI_API_KEY = "your-key"
Optional:        $env:ZAI_TAGGER_MODEL = "glm-5.3-flash"    $env:ZAI_TAGGER_MODEL_2 = "glm-5.2"
Run:             uv run tagger_test.py
"""
import os
import threading
import time

from openai import OpenAI

from german_tutor import glm, tagger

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

usage = {}  # model -> {"calls", "in", "out", "seconds"}
usage_lock = threading.Lock()  # models A and B run in parallel
totals = {"sentences": 0, "kept": 0, "disputed": 0, "style_notes": 0, "unverified": 0,
          "single_model": 0, "errors": 0}


class CountingClient:
    """Wraps the OpenAI client so every GLM call is counted (tokens, seconds) per model."""

    def __init__(self, client):
        self.client = client
        self.chat = self          # so glm can call client.chat.completions.create(...)
        self.completions = self

    def create(self, **kwargs):
        start = time.time()
        resp = self.client.chat.completions.create(**kwargs)
        with usage_lock:
            u = usage.setdefault(kwargs["model"], {"calls": 0, "in": 0, "out": 0, "seconds": 0.0})
            u["calls"] += 1
            u["seconds"] += time.time() - start
            if resp.usage:
                u["in"] += resp.usage.prompt_tokens
                u["out"] += resp.usage.completion_tokens
        return resp


# glm uses this client for every call, so tagger.tag() is counted without changing the package.
glm._client = CountingClient(OpenAI(api_key=os.environ["ZAI_API_KEY"], base_url=glm.BASE_URL))


def entry(m: dict) -> str:
    return f"{m['wrong'] or '(missing word)'} -> {m['correct'] or '(delete)'}  [{m['category']}]"


def show(sentence: str, expected: str | None = None) -> None:
    print(f"\nSatz:      {sentence}")
    if expected:
        print(f"Expected:  {expected}")
    try:
        r = tagger.tag(sentence)
    except Exception as e:  # model A failed: network error, bad JSON, wrong model name, etc.
        print(f"  ERROR (model A failed, sentence not analysed): {e}")
        totals["errors"] += 1
        return

    print(f"  Fixed:     {r['fixed']}")
    print(f"  Single-model: {'YES (model B failed, model A used alone)' if r['single_model'] else 'no'}")
    if not r["kept"]:
        print("  KEPT:      none")
    for m in r["kept"]:
        print(f"  KEPT:      {entry(m)}  {m.get('explanation', '')}")
    for d in r["disputed"]:
        print(f"  DISPUTED:  {entry(d)}  found only by {d['model']}")
    for note in r["style_notes"]:
        print(f"  STYLE:     {note}")
    for m in r["unverified"]:
        print(f"  UNVERIFIED (model A, not logged): {entry(m)}")

    totals["sentences"] += 1
    totals["kept"] += len(r["kept"])
    totals["disputed"] += len(r["disputed"])
    totals["style_notes"] += len(r["style_notes"])
    totals["unverified"] += len(r["unverified"])
    totals["single_model"] += r["single_model"]


def summary() -> None:
    print("\n=== Summary (paste this back) ===")
    print(f"Model A: {glm.TAGGER_MODEL}    Model B: {glm.TAGGER_MODEL_2}    "
          f"effort: {tagger.TAGGER_EFFORT} (GLM-5.3 models only)")
    print(f"Sentences: {totals['sentences']}, kept (would be logged): {totals['kept']}, "
          f"disputed: {totals['disputed']}, style notes: {totals['style_notes']}, "
          f"unverified: {totals['unverified']}")
    print(f"Single-model sentences: {totals['single_model']}, not analysed (errors): {totals['errors']}")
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
        for sentence in tagger.split_sentences(line):  # like a real session: one sentence at a time
            show(sentence)
    summary()
