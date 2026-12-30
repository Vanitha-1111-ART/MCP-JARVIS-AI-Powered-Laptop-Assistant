"""
voice.py - ears and mouth of JARVIS for terminal --voice mode.

Speech-to-text : SpeechRecognition (microphone via optional PyAudio, Google recognizer)
Text-to-speech : pyttsx3 (offline, uses Windows built-in voices)

PyAudio is optional: importing this module never fails if PyAudio is absent,
so text mode and the web dashboard always work without it.
"""
import pyttsx3
import speech_recognition as sr


class Voice:
    def __init__(self, wake_word: str = "jarvis"):
        self.wake = wake_word.lower()
        self.rec = sr.Recognizer()
        self.rec.pause_threshold = 0.8

        # Verify PyAudio/microphone support upfront with a friendly message
        try:
            import pyaudio  # noqa: F401
        except ImportError as e:
            raise RuntimeError(
                "PyAudio is not installed, so microphone listening is unavailable. "
                "Use text mode ('python main.py') or the browser dashboard."
            ) from e

    def speak(self, text: str):
        """Speak text aloud using a fresh pyttsx3 engine per call."""
        if not text:
            return
        # Creating a fresh engine avoids pyttsx3's known "speaks only once" bug
        engine = pyttsx3.init()
        engine.setProperty("rate", 175)
        engine.say(text)
        engine.runAndWait()
        engine.stop()

    def listen_once(self, timeout: int = 6, phrase_limit: int = 8) -> str | None:
        """Listen to the microphone once. Returns recognized text or None on silence."""
        try:
            with sr.Microphone() as source:
                self.rec.adjust_for_ambient_noise(source, duration=0.4)
                try:
                    audio = self.rec.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
                except sr.WaitTimeoutError:
                    return None
        except (AttributeError, OSError) as e:
            raise RuntimeError(f"Microphone unavailable: {e}") from e

        try:
            return self.rec.recognize_google(audio)
        except sr.UnknownValueError:
            return None
        except sr.RequestError as e:
            raise RuntimeError(f"Speech service unavailable (check internet): {e}") from e

    def command_after_wake_word(self, heard: str) -> str | None:
        """Extract the command after the wake word, or None if wake word wasn't spoken."""
        h = heard.lower()
        if self.wake not in h:
            return None
        return h.split(self.wake, 1)[1].strip(" ,.!?")
