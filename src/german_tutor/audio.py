"""Microphone, local speech-to-text and the tutor's voice.

Privacy: the learner's voice exists only in memory, as a numpy array. It is never written to
disk and never sent anywhere: faster-whisper transcribes it on this computer. Only the tutor's
reply TEXT goes to the text-to-speech service (edge-tts).

The audio packages are optional, so they are imported inside the functions that need them.
Text mode works without them.
"""
import asyncio
import importlib.util
import io
import os
import time

SAMPLE_RATE = 16000  # Whisper expects 16 kHz mono
VOICE = os.environ.get("GERMAN_VOICE", "de-DE-KatjaNeural")
SPEECH_RATE = "-10%"  # slightly slower than normal
PACKAGES = ["faster_whisper", "sounddevice", "edge_tts", "pygame", "numpy"]

_model = None  # the Whisper model, loaded on first use


def missing_packages() -> list[str]:
    return [name for name in PACKAGES if importlib.util.find_spec(name) is None]


def record():
    """Record from the microphone until Enter is pressed. Returns a 1-D float32 numpy array.
    The Enter that starts the recording is pressed at the prompt before this call."""
    import numpy as np
    import sounddevice as sd

    blocks = []

    def keep_block(indata, frames, time_info, status):
        blocks.append(indata.copy())

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=keep_block):
        input("Aufnahme läuft ... Enter zum Stoppen. ")
    if not blocks:
        return np.zeros(0, dtype="float32")
    return np.concatenate(blocks)[:, 0]


def transcribe(audio) -> str:
    """Turn the recording into text, on this computer. Returns "" if nothing was said.
    No initial_prompt: nothing should push Whisper towards correcting the learner's grammar."""
    global _model
    if len(audio) == 0:
        return ""
    if _model is None:
        from faster_whisper import WhisperModel
        print("Lade die Spracherkennung ...")
        _model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _info = _model.transcribe(
        audio,
        language="de",
        condition_on_previous_text=False,
        vad_filter=True,  # drop silence, otherwise Whisper invents text for it
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


async def _fetch_mp3(text: str) -> bytes:
    import edge_tts

    mp3 = bytearray()
    async for chunk in edge_tts.Communicate(text, VOICE, rate=SPEECH_RATE).stream():
        if chunk["type"] == "audio":
            mp3.extend(chunk["data"])
    return bytes(mp3)


def speak_text(text: str) -> None:
    """Fetch the tutor's voice into memory and play it. Ctrl+C skips it."""
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # no pygame greeting in the chat
    try:
        import pygame

        pygame.mixer.init()  # does nothing if it is already running
        mp3 = asyncio.run(_fetch_mp3(text))
        pygame.mixer.music.load(io.BytesIO(mp3), "mp3")
        pygame.mixer.music.play()
        try:
            while pygame.mixer.music.get_busy():
                time.sleep(0.1)
        finally:
            pygame.mixer.music.stop()
    except KeyboardInterrupt:
        print("(Wiedergabe übersprungen.)")
