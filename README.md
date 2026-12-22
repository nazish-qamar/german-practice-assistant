# German practice assistant

A personal tool for practising German. You have a conversation with a tutor, by typing
or by speaking (`--audio`). While you talk, every sentence you say or write is checked for grammar mistakes in
the background, and the mistakes are stored in a local SQLite database (`fehlerlog.db`).

At the end of a session you get a report of your mistakes, and you can do written
exercises built from them. A checklist tracks open problem categories (for example
`dativ_akkusativ` or `präposition`). A category leaves the checklist after 3 exercise
rounds in a row with only correct answers, and comes back if you make that mistake again.

The language model is Z.AI GLM, used through its OpenAI-compatible API.

## Setup

You need [uv](https://docs.astral.sh/uv/). In the project folder:

```powershell
uv sync
```

This is enough for text mode. Speaking and listening need the optional `audio` packages. uv
installs them the first time you use `--extra audio`, as in the command under
[Audio mode](#audio-mode). A plain `uv sync` removes them again, and the next
`--extra audio` brings them back.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `ZAI_API_KEY` | (required) | Your Z.AI API key |
| `ZAI_CHAT_MODEL` | `ZAI_MODEL`, then `glm-5.2` | Model for the conversation, the report and the exercises |
| `ZAI_MODEL` | (not set) | Used for the chat model if `ZAI_CHAT_MODEL` is not set. It does not change the tagger |
| `ZAI_TAGGER_MODEL` | `glm-5.3-flash` | Optional. Model A for finding mistakes in your sentences |
| `ZAI_TAGGER_MODEL_2` | `glm-5.2` | Optional. Model B, the second opinion on every sentence |
| `ZAI_EFFORT` | `low` | `low`, `high` or `max`. Only used by GLM-5.3 models, so not by the default chat model. The tagger always uses `high` |
| `GERMAN_LEVEL` | `B2` | CEFR level (A1 to C1) for the conversation and the exercises |
| `GERMAN_DEBUG` | (not set) | `1` shows why exercise candidates were dropped, `2` also lists them, see [below](#how-exercises-are-checked) |
| `GERMAN_VOICE` | `de-DE-KatjaNeural` | The tutor's voice in audio mode (an edge-tts voice name, e.g. `de-DE-ConradNeural`) |

In PowerShell, for the current window only:

```powershell
$env:ZAI_API_KEY = "your-key"
$env:GERMAN_LEVEL = "B2"
```

Never put your key in a file that is committed. `.env` and `*.db` are in `.gitignore`.

## How mistakes are found

Each of your turns is split into sentences (after `.`, `!` or `?` followed by a space), and
every sentence with at least two words is checked on its own. A period after a number
("am 3. Mai") or in an abbreviation (`z. B.`, `d. h.`, `u. a.`, `bzw.`, `ca.`, `usw.`,
`Nr.`, `Dr.`) does not end a sentence. The report shows only the sentence with the mistake.

Two models (A and B) check every sentence in the background, both at effort `high`.
A mistake is saved only if both models found it. They count as the same mistake when they
cover overlapping words of your sentence ("zu Arbeit -> zur Arbeit" and "zu -> zur"), or,
for a missing word, when they insert the same word. The category comes from model A.
If two saved entries of one sentence cover the same words, only the longer one is kept, so
one mistake is never saved twice under two categories.

The report also shows, without saving them:

- **Disputed** entries: found by only one model. They are numbered, and after the report
  you are asked `Welche speichern? (Nummern wie 1,3 / alle / Enter für keine)`. The ones
  you choose are saved with the category of the model that found them.
- **Style notes**: your sentence was correct but could sound more natural or formal.
- **Besser formuliert (B2)**: up to 3 of your sentences in a more advanced version at your
  `GERMAN_LEVEL` (for example with a connector, a subordinate clause or a fixed expression), and
  the structure it uses. One extra model call gets your 10 longest sentences
  (at least 5 words each). A sentence is left out if it has a disputed mistake, if model B
  failed for it, or if a correction by model A failed the code check (an "unsicherer
  Eintrag"). A sentence with a saved mistake is sent in its corrected version, so the line
  `Sentence:` can differ from what you said. This is advice: code checks that the suggestion
  belongs to one of your sentences, changes something and has no colloquial short forms (hab,
  ruf, zuhause, nen, ne, ned), but nobody checks its grammar or meaning. If there is nothing to
  suggest or the call fails, the section is missing.

If model B fails, model A is used alone and the report says so. If model A fails, the
sentence is not analysed. Punctuation and capitalisation are never counted as mistakes.

## How exercises are checked

Every exercise tests the same rule as one of your own logged mistakes, in a new sentence.
From level B1 up (`GERMAN_LEVEL`), the model is also told to avoid beginner drills, to write
longer sentences on adult topics, and to use a focus for each category (for example
als/wenn/wann for `wortwahl`) where it fits your mistake. The exercises of one round should
differ in structure and topic, and hints are in German. These are instructions to the model,
not checked by code.

German word order is often free, so `wortstellung` has its own instructions: only "correct the
sentence", and only patterns with one valid order (verb at the end of a subordinate clause, verb
second, participle or infinitive at the end, verb after deshalb/trotzdem).

Before you see an exercise, plain code drops a candidate that:

- does not name one of your mistakes as its source (`based_on`). This shows only which mistake
  the model had in mind, not that the exercise really tests it.
- is too short for your level: fewer than 3 (A1), 5 (A2), 6 (B1), 9 (B2) or 10 (C1) words.
- **fill_in:** has no blank or more than one blank (`___`), has brackets in the sentence
  (where answers used to leak, e.g. `(zu + dem)`), has an answer longer than 3 words, or
  gives the answer away in the hint. For `verbkonjugation` the hint must name the infinitive
  (`Verb: sprechen`), because otherwise many verbs fit the blank.
- **correct the sentence:** differs from its answer in more than one place, or in more than
  3 words (5 for word order). So a sentence with an extra spelling, capitalisation or comma
  mistake is dropped. A missing full stop at the end does not count. For word order, a verb may
  move next to a comma, but the punctuation inside the sentence must stay the same. For
  `verbkonjugation`, exactly one word must be replaced by one other word.

Then a model solves the remaining exercises, two at a time, without seeing the answers, until
3 have passed. If it disagrees with an answer, that exercise is dropped too. The same
call also asks for a second valid answer. If there is one, the exercise is ambiguous and is
dropped: "erledigen seine Assistentin" can become "erledigt seine Assistentin" or "erledigen
seine Assistentinnen". The call also checks the complete sentence: if it is not correct German,
the exercise is dropped. This finds only what the model notices. If fewer than 3 exercises
survive, you get only those.

To see why you got fewer than 3, set `$env:GERMAN_DEBUG = "1"`. Each category then shows one line,
for example:

```
(7 Kandidaten, 1 behalten: 2 zu kurz, 1 ungültig [1 ohne based_on], 2 Selbsttest abweichend, 1 mehrdeutig)
```

With `$env:GERMAN_DEBUG = "2"`, every dropped candidate is listed too: type, sentence, reference
answer and the exact reason, including what the model answered in the self-check. This shows
solutions, so use it only to look for problems.

Every candidate is counted once, for the first problem found:

| Group | Meaning |
|---|---|
| zu kurz | too few words for your level |
| ungültig | breaks another rule from the list above. The brackets say which one |
| Selbsttest abweichend | the model solved it with a different answer |
| Satz fehlerhaft | the complete sentence with the answer is not correct German |
| mehrdeutig | the model found a second valid answer |
| Selbsttest fehlgeschlagen | the check itself failed, for example a network error |
| nicht geprüft | not needed, because 3 exercises had already passed |

When grading, capitalisation and the full stop at the end never decide whether you were
right. Small typos unrelated to the practised rule also count as correct. For "correct the
sentence" you must write the whole sentence: an answer that is more than one word shorter than
the solution is wrong, without asking a model.

After each category, the streak changes at most once per round: plus 1 if all your answers in it
were correct. A wrong answer sets it back to 0. Skipped answers do not count, and with `/ende` the
answers given so far count. At 3 the category leaves the checklist, so this takes at least three
sessions.

If your answer is accepted but differs from the solution, the solution is shown too
(`Referenz: ...`). If it looks wrong or does not fit the hint, the exercise itself was bad.

## Run

```powershell
uv run german-tutor
uv run german-tutor --topic "Führerschein"
uv run german-tutor --db anderer.db      # use a different database file
```

Type `/ende` to finish the conversation. You then get the report and can choose to do
exercises. In the exercises, `/ende` stops the round and an empty answer skips one exercise.

### Audio mode

```powershell
uv run --extra audio german-tutor --audio
```

1. Press Enter, speak, and press Enter again to stop. Or type text or `/ende` instead.
2. You see `Verstanden: ...`. Press Enter to send it, `r` to record again, or type the
   text you want to send instead.
3. The tutor's reply is printed and spoken. Ctrl+C skips the voice.

Check the `Verstanden` line before you send it: speech recognition sometimes mishears a word or
smooths over a grammar mistake, and only the text you send is checked for mistakes.

The first recording takes longer because the speech model (Whisper `small`) is loaded, and
downloaded once if you do not have it yet. If the audio packages are missing, the session
runs in text mode. If the microphone fails, you type from then on. If the voice fails, you
only read the replies. The report and the exercises are always text.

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
    audio.py       microphone, local speech-to-text, the tutor's voice (optional)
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
The audio ones need the audio packages: `uv run --extra audio mic_test.py`.

## Privacy

- Only text is sent to Z.AI: your sentences (typed or transcribed) and the conversation.
- The mistake database stays on your computer and is never committed.
- Audio mode: your voice is transcribed on your computer (faster-whisper). The recording
  exists only in memory. It is never written to disk and never sent anywhere.
- Only the tutor's reply text goes to the text-to-speech service (edge-tts, Microsoft).
  A reply can repeat things you said. Error messages are not sent.
- The Whisper model comes from Hugging Face. Loading it may contact that site to check the
  model files. No audio or text of yours is sent there.
