"""Block 5 test: can edge-tts speak German, and can we play it?

Only the TEXT you type is sent to Microsoft's voice service. No microphone is used.
Install first:   uv add edge-tts pygame
Run:             uv run tts_test.py
Type q to quit.
"""
import asyncio
import io

import edge_tts
import pygame

VOICE = "de-DE-FlorianMultilingualNeural" # "de-DE-KatjaNeural"  # try also: de-DE-ConradNeural, de-DE-AmalaNeural
RATE = "-0%"                # slower speech helps learners. "+0%" = normal speed.

pygame.mixer.init()


async def speak(text: str) -> None:
    """Fetch the audio into memory (nothing saved to disk) and play it."""
    communicate = edge_tts.Communicate(text, VOICE, rate=RATE, pitch="+5Hz")
    audio = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
    pygame.mixer.music.load(io.BytesIO(bytes(audio)), "mp3")
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        await asyncio.sleep(0.1)


print(f"Voice: {VOICE}, rate: {RATE}")
asyncio.run(speak("Hallo! Ich bin dein Deutsch-Tutor. Wie geht es dir heute?"))

while (line := input("\nText to speak (q to quit): ").strip()).lower() != "q":
    if line:
        asyncio.run(speak(line))