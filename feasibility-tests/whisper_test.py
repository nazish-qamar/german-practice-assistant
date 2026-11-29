"""Block 2 test: record German speech, transcribe locally with Whisper.

Optionally shifts the pitch of your voice before a second transcription,
so you can compare the two transcripts.

Everything runs on your computer. No audio is saved or sent anywhere.
Install first:
    uv add faster-whisper sounddevice numpy librosa
The first run downloads the Whisper model once (needs internet, then it is cached).
"""
import librosa
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

RATE = 16000          # Whisper expects 16 kHz mono
SECONDS = 8           # length of each recording
MODEL_SIZE = "small"  # tiny / base / small / medium
PITCH_STEPS = 3       # semitones to shift your voice. 0 = no voice alteration.
                      # Positive = higher, negative = lower. Try 3 or -3.

print(f"Loading Whisper model '{MODEL_SIZE}' (first run downloads it)...")
model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")


def record() -> np.ndarray:
    """Record from the mic and return a 1-D float32 array (kept in memory only)."""
    audio = sd.rec(int(SECONDS * RATE), samplerate=RATE, channels=1, dtype="float32")
    sd.wait()
    return audio[:, 0]


def alter_voice(audio: np.ndarray) -> np.ndarray:
    """Shift pitch by PITCH_STEPS semitones. Speed stays the same."""
    return librosa.effects.pitch_shift(audio, sr=RATE, n_steps=PITCH_STEPS)


def transcribe(audio: np.ndarray) -> str:
    segments, _info = model.transcribe(
        audio,
        language="de",
        beam_size=5,
        condition_on_previous_text=False,
    )
    return " ".join(s.text.strip() for s in segments)


print("\nSpeak a German sentence each round. Try some with deliberate mistakes,")
print("for example: 'Ich gehe mit der Auto zur Arbeit.'")
print("Type q and press Enter to quit.\n")

while True:
    if input(f"Press Enter, then speak for {SECONDS} seconds (q to quit): ").strip().lower() == "q":
        break
    audio = record()
    print("  Original voice  ->", transcribe(audio))
    if PITCH_STEPS != 0:
        print(f"  Altered ({PITCH_STEPS:+d} st)   ->", transcribe(alter_voice(audio)))
    print()