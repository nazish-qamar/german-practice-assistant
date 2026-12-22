"""Audio mode, offline: no real microphone, speaker, Whisper model or voice service."""
import sys
import tempfile
from types import SimpleNamespace

import pytest

from german_tutor import audio, cli, db


def answers(*lines):
    """A fake ask(): returns the given lines one after the other."""
    lines = iter(lines)
    return lambda prompt="": next(lines)


def fake_microphone(*transcripts):
    """Fake record and transcribe. Each recording gives the next transcript."""
    recordings = []

    def record():
        recordings.append(len(recordings))
        return recordings[-1]

    return record, lambda recording: transcripts[recording], recordings


# --- listen() ---

def test_enter_accepts_the_transcript(capsys):
    record, transcribe, recordings = fake_microphone("Ich gehe mit der Auto.")
    listen = cli.make_audio_listen(record, transcribe, ask=answers("", ""))
    assert listen() == "Ich gehe mit der Auto."
    assert len(recordings) == 1
    assert "Verstanden: Ich gehe mit der Auto." in capsys.readouterr().out


def test_r_records_again():
    record, transcribe, recordings = fake_microphone("falsch", "richtig")
    listen = cli.make_audio_listen(record, transcribe, ask=answers("", "r", ""))
    assert listen() == "richtig"
    assert len(recordings) == 2


def test_typed_text_replaces_the_transcript():
    record, transcribe, _ = fake_microphone("Ich habe Hunde.")
    listen = cli.make_audio_listen(record, transcribe, ask=answers("", "Ich habe Hunger."))
    assert listen() == "Ich habe Hunger."


def test_typed_text_at_the_first_prompt_needs_no_recording():
    record, transcribe, recordings = fake_microphone()
    listen = cli.make_audio_listen(record, transcribe, ask=answers("Hallo du"))
    assert listen() == "Hallo du"
    assert recordings == []


def test_empty_transcript_asks_again(capsys):
    record, transcribe, recordings = fake_microphone("  ", "Guten Tag")
    listen = cli.make_audio_listen(record, transcribe, ask=answers("", "", ""))
    assert listen() == "Guten Tag"
    assert len(recordings) == 2
    assert "nichts verstanden" in capsys.readouterr().out


def test_microphone_error_switches_to_typing(capsys):
    prompts = []
    typed = answers("", "getippt", "noch einmal")

    def ask(prompt):
        prompts.append(prompt)
        return typed()

    def record():
        raise OSError("no device")

    listen = cli.make_audio_listen(record, transcribe=None, ask=ask)
    assert listen() == "getippt"
    assert listen() == "noch einmal"
    assert prompts == [cli.SPEAK_PROMPT, "\nDu: ", "\nDu: "]  # recording is not offered again
    assert "Bitte tippe ab jetzt" in capsys.readouterr().out


# --- speak() ---

def test_speak_prints_and_plays(capsys):
    played = []
    cli.make_audio_speak(played.append)("Hallo!")
    assert played == ["Hallo!"]
    assert "Tutor: Hallo!" in capsys.readouterr().out


def test_sound_error_switches_to_text(capsys):
    attempts = []

    def broken(text):
        attempts.append(text)
        raise RuntimeError("no speaker")

    speak = cli.make_audio_speak(broken)
    speak("eins")
    speak("zwei")
    out = capsys.readouterr().out
    assert attempts == ["eins"]  # not tried a second time
    assert "Ab jetzt nur noch Text" in out
    assert "Tutor: zwei" in out


# --- missing packages ---

def test_missing_packages_fall_back_to_text_mode(monkeypatch, capsys):
    monkeypatch.setattr(audio, "PACKAGES", ["paket_das_es_nicht_gibt"])
    assert cli.choose_io(use_audio=True) == (cli.text_listen, cli.text_speak)
    assert "Audio-Pakete fehlen: paket_das_es_nicht_gibt" in capsys.readouterr().out


def test_without_audio_flag_text_mode_is_used(monkeypatch):
    monkeypatch.setattr(audio, "missing_packages", lambda: [])
    assert cli.choose_io(use_audio=False) == (cli.text_listen, cli.text_speak)


# --- whole sessions ---

def test_typed_ende_ends_the_session(fake_glm):
    fake_glm.chat = lambda messages: "Hallo!"
    record, transcribe, recordings = fake_microphone("Ja")
    # /ende at the first prompt, and /ende instead of confirming a transcript
    for typed in (["/ende"], ["", "/ende"]):
        fake_glm.chat_calls.clear()
        recordings.clear()
        listen = cli.make_audio_listen(record, transcribe, ask=answers(*typed))
        cli.run_session(db.connect(":memory:"), listen, lambda text: None, "Alltag")
        assert len(fake_glm.chat_calls) == 1  # only the opening


def test_error_text_is_never_sent_to_the_voice_service(fake_glm, monkeypatch, capsys):
    def chat(messages):
        if len(fake_glm.chat_calls) > 1:
            raise RuntimeError("geheim")
        return "Hallo!"

    fake_glm.chat = chat
    played = []
    monkeypatch.setattr(cli, "choose_io", lambda use_audio: (
        cli.make_audio_listen(None, None, ask=answers("Ja", "/ende")), cli.make_audio_speak(played.append)))
    monkeypatch.setattr(cli, "after_session", lambda *args: None)
    monkeypatch.setattr(sys, "argv", ["german-tutor", "--audio", "--db", ":memory:"])
    cli.main()
    assert played == ["Hallo!"]
    assert "geheim" in capsys.readouterr().out


# --- the real audio.py on top of fake audio packages ---

class FakeSound:
    """One block of recorded sound: just enough of a numpy array for audio.py."""
    def copy(self):
        return self

    def __getitem__(self, key):
        return self

    def __len__(self):
        return 1


@pytest.fixture
def fake_packages(monkeypatch):
    """Replace every audio package. Records what audio.py passes to them."""
    calls = SimpleNamespace(stream=None, model=None, models_loaded=0, transcribe=None, tts=[],
                            loaded=[], stopped=0, transcript="Ja", busy=lambda: False)

    class InputStream:
        def __init__(self, **settings):
            calls.stream = settings

        def __enter__(self):
            calls.stream["callback"](FakeSound(), 1, None, None)

        def __exit__(self, *error):
            return False

    class WhisperModel:
        def __init__(self, size, **settings):
            calls.model = (size, settings)
            calls.models_loaded += 1

        def transcribe(self, sound, **settings):
            calls.transcribe = settings
            return iter([SimpleNamespace(text=f" {calls.transcript}")]), None

    class Communicate:
        def __init__(self, text, voice, rate):
            calls.tts.append((text, voice, rate))

        async def stream(self):
            yield {"type": "audio", "data": b"mp3-"}
            yield {"type": "WordBoundary"}
            yield {"type": "audio", "data": b"data"}

    def stop():
        calls.stopped += 1

    music = SimpleNamespace(load=lambda source, kind: calls.loaded.append(source.read()),
                            play=lambda: None, get_busy=lambda: calls.busy(), stop=stop)
    modules = {
        "numpy": SimpleNamespace(concatenate=lambda blocks: blocks[0]),
        "sounddevice": SimpleNamespace(InputStream=InputStream),
        "faster_whisper": SimpleNamespace(WhisperModel=WhisperModel),
        "edge_tts": SimpleNamespace(Communicate=Communicate),
        "pygame": SimpleNamespace(mixer=SimpleNamespace(init=lambda: None, music=music)),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(audio, "_model", None)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    return calls


def test_audio_settings(fake_packages):
    audio.transcribe(audio.record())
    audio.transcribe(audio.record())
    audio.speak_text("Hallo!")

    stream = fake_packages.stream
    assert (stream["samplerate"], stream["channels"], stream["dtype"]) == (16000, 1, "float32")
    assert fake_packages.model == ("small", {"device": "cpu", "compute_type": "int8"})
    assert fake_packages.models_loaded == 1  # loaded once, then reused
    # exact comparison: an initial_prompt would show up here
    assert fake_packages.transcribe == {
        "language": "de", "condition_on_previous_text": False, "vad_filter": True}
    assert fake_packages.tts == [("Hallo!", audio.VOICE, "-10%")]
    assert fake_packages.loaded == [b"mp3-data"]


def test_ctrl_c_skips_playback(fake_packages, capsys):
    def ctrl_c():
        raise KeyboardInterrupt

    fake_packages.busy = ctrl_c
    try:
        audio.speak_text("Hallo!")
    except KeyboardInterrupt:  # would abort pytest instead of failing this test
        pytest.fail("Ctrl+C during playback must not end the session")
    assert fake_packages.stopped == 1
    assert "übersprungen" in capsys.readouterr().out


def test_audio_session_writes_no_file(fake_glm, fake_packages, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    (tmp_path / "vorher.txt").write_text("schon da")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*")}

    fake_glm.chat = lambda messages: "Hallo!"
    listen = cli.make_audio_listen(audio.record, audio.transcribe, ask=answers("", "", "/ende"))
    speak = cli.make_audio_speak(audio.speak_text)
    cli.run_session(db.connect(":memory:"), listen, speak, "Alltag")

    assert fake_glm.chat_calls[1:] == ["Ja"]      # the recording really was used
    assert len(fake_packages.loaded) == 2         # and both replies were played
    assert {p: p.read_bytes() for p in tmp_path.rglob("*")} == before
