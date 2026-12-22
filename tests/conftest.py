"""Shared fake GLM for all tests: no API key, no internet, no cost.

The fixture replaces glm.ask_json, glm.ask_text and glm.ask_chat and records every call.
Each test sets the scripted replies it needs:

    fake_glm.json = lambda system, user, model=None, effort=None: {...}
    fake_glm.text = lambda system, user: "..."
    fake_glm.chat = lambda messages: "..."

The real client is blocked, so a test can never reach Z.AI by accident.
"""
import pytest

from german_tutor import glm


class FakeGLM:
    def __init__(self):
        self.json = None
        self.text = None
        self.chat = None
        self.json_calls = []   # (system, user, model, effort) for every ask_json call
        self.chat_calls = []   # the last message content of every ask_chat call

    def ask_json(self, system, user, model=None, temperature=0.0, effort=None):
        self.json_calls.append((system, user, model, effort))
        return self.json(system, user, model=model, effort=effort)

    def ask_text(self, system, user, model=None, temperature=0.3, effort=None):
        return self.text(system, user)

    def ask_chat(self, messages, model=None, temperature=0.7, effort=None):
        self.chat_calls.append(messages[-1]["content"])
        return self.chat(messages)


def _no_real_client():
    raise RuntimeError("A test tried to call the real GLM API.")


@pytest.fixture(autouse=True)
def no_debug_output(monkeypatch):
    """GERMAN_DEBUG may still be set in your terminal. Tests that need it set it themselves."""
    monkeypatch.delenv("GERMAN_DEBUG", raising=False)


@pytest.fixture
def fake_glm(monkeypatch):
    fake = FakeGLM()
    monkeypatch.setattr(glm, "ask_json", fake.ask_json)
    monkeypatch.setattr(glm, "ask_text", fake.ask_text)
    monkeypatch.setattr(glm, "ask_chat", fake.ask_chat)
    monkeypatch.setattr(glm, "_get_client", _no_real_client)
    return fake
