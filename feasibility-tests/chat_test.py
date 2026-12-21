"""Block 3 test: can GLM hold a simple German conversation at your level?

Text only. No audio, no database.
Install first:   uv add openai
Set your key:    PowerShell:  $env:ZAI_API_KEY = "your-key"
Run:             uv run chat_test.py
Type q to quit.
"""
import os

from openai import OpenAI

MODEL = os.environ.get("ZAI_MODEL", "glm-5.2")  # change with: $env:ZAI_MODEL = "glm-5.3-flash"
BASE_URL = "https://api.z.ai/api/paas/v4/"
LEVEL = "B2"  # CEFR level: A1, A2, B1, B2. Change this and compare.
TOPIC = "Alltag in Deutschland"  # starting topic. Try "Führerschein" or "Arbeit".

SYSTEM_PROMPT = f"""Du bist ein freundlicher Gesprächspartner für Deutsch-Übung.
Der Lerner hat das Niveau {LEVEL}.

Regeln:
- Antworte nur auf Deutsch.
- Sprich natürliches, korrektes Deutsch auf dem Niveau {LEVEL}, mit passendem Wortschatz,
  gelegentlich Nebensätzen und Redewendungen.
- Schreibe 2-4 Sätze.
- Stelle am Ende jeder Antwort genau eine Frage, die zu einer längeren Antwort einlädt.
- Korrigiere den Lerner NICHT während des Gesprächs. Reagiere nur auf den Inhalt.
- Wenn der Lerner einen Fehler macht, verstehe ihn trotzdem und mach normal weiter.
- Thema für den Anfang: {TOPIC}."""

client = OpenAI(api_key=os.environ["ZAI_API_KEY"], base_url=BASE_URL)
history = [{"role": "system", "content": SYSTEM_PROMPT}]


def reply() -> str:
    resp = client.chat.completions.create(
        model=MODEL,
        temperature=0.7,
        messages=history,
        extra_body={"thinking": {"type": "disabled"}},
    )
    text = resp.choices[0].message.content.strip()
    history.append({"role": "assistant", "content": text})
    return text


# GLM opens the conversation
history.append({"role": "user", "content": "Hallo! Bitte fang das Gespräch an."})
print("GLM:", reply())

while (line := input("\nDu: ").strip()).lower() != "q":
    if not line:
        continue
    history.append({"role": "user", "content": line})
    print("GLM:", reply())