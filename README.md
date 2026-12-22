# German practice assistant

A personal tool for practising German. You have a conversation with a tutor (text now,
audio later). While you talk, every sentence you write is checked for grammar mistakes in
the background, and the mistakes are stored in a local SQLite database (`fehlerlog.db`).

At the end of a session you get a report of your mistakes, and you can do written
exercises built from them. A checklist tracks open problem categories (for example
`dativ_akkusativ` or `präposition`). A category leaves the checklist after 3 correct
exercise answers in a row, and comes back if you make that mistake again.

The language model is Z.AI GLM, used through its OpenAI-compatible API.

## Setup

You need [uv](https://docs.astral.sh/uv/). In the project folder:

```powershell
uv sync
```

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `ZAI_API_KEY` | (required) | Your Z.AI API key |
| `ZAI_MODEL` | `glm-5.3-flash` | Model for chat, tagging, report and exercises |
| `ZAI_CHAT_MODEL` | `ZAI_MODEL` | Optional. Model for the conversation, the report and the exercises |
| `ZAI_TAGGER_MODEL` | `ZAI_MODEL` | Optional. Model A for finding mistakes in your sentences |
| `ZAI_TAGGER_MODEL_2` | `glm-5.2` | Optional. Model B, the second opinion on every sentence |
| `ZAI_EFFORT` | `low` | `low`, `high` or `max`. Only used by GLM-5.3 models |
| `GERMAN_LEVEL` | `B2` | CEFR level (A1 to C1) for the conversation and the exercises |

In PowerShell, for the current window only:

```powershell
$env:ZAI_API_KEY = "your-key"
$env:GERMAN_LEVEL = "B2"
```

Never put your key in a file that is committed. `.env` and `*.db` are in `.gitignore`.

## How mistakes are found

Two models (A and B) check every sentence in the background, both at effort `high`.
A mistake is saved only if both models found it. They count as the same mistake when they
cover overlapping words of your sentence ("zu Arbeit -> zur Arbeit" and "zu -> zur"), or,
for a missing word, when they insert the same word. The category comes from model A.

The report also shows, without saving them:

- **Disputed** entries: found by only one model.
- **Style notes**: your sentence was correct but could sound more natural or formal.

If model B fails, model A is used alone and the report says so. If model A fails, the
sentence is not analysed. Punctuation and capitalisation are never counted as mistakes.

## Run

```powershell
uv run german-tutor
uv run german-tutor --topic "Führerschein"
uv run german-tutor --db anderer.db      # use a different database file
```

Type `/ende` to finish the conversation. You then get the report and can choose to do
exercises. In the exercises, `/ende` stops the round and an empty answer skips one exercise.

## Tests

```powershell
uv run pytest
```

The tests run offline and cost nothing. They use a fake GLM (`tests/conftest.py`), so no
API key and no internet connection are needed.

## Project layout

```
src/german_tutor/
    cli.py         the session: chat loop, background tagging, report, exercises
    glm.py         the only module that calls Z.AI
    tagger.py      the tagger prompt, the fixed category list and the entry checks
    db.py          SQLite storage and all checklist rules
    report.py      the end-of-session report
    exercises.py   exercise generation, self-check and grading
tests/             pytest tests with a shared fake GLM
feasibility-tests/ manual experiments against real services and hardware
```

The scripts in `feasibility-tests/` (`chat_test.py`, `tagger_test.py`, `tts_test.py`,
`mic_test.py`, `whisper_test.py`) call real services or use the microphone, and some of
them cost money. Run them by hand from that folder, for example `uv run tagger_test.py`.

## Privacy

- Only text is sent to Z.AI: your typed sentences and the conversation.
- The mistake database stays on your computer and is never committed.
- Planned audio mode: your voice will be transcribed locally (faster-whisper). It will
  never leave the computer and never be written to disk. Only the tutor's reply text will
  go to the text-to-speech service.
