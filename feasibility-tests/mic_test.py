"""Block 1 test: record 5 seconds from the mic, then play it back.

Nothing is saved to disk. The recording only lives in memory.
Install first:  pip install sounddevice numpy
"""
import sounddevice as sd

SECONDS = 5
RATE = 16000  # 16 kHz is what Whisper expects later

print("Audio devices found:")
print(sd.query_devices())
print(f"\nDefault input device: {sd.default.device[0]}")

input("\nPress Enter, then speak for 5 seconds...")
audio = sd.rec(int(SECONDS * RATE), samplerate=RATE, channels=1, dtype="float32")
sd.wait()

peak = float(abs(audio).max())
print(f"Recorded. Peak volume: {peak:.3f}")
if peak < 0.01:
    print("WARNING: almost silent. Check the mic is the default input device")
    print("and that Windows allows microphone access for your terminal.")

print("Playing back...")
sd.play(audio, RATE)
sd.wait()
print("Done.")
