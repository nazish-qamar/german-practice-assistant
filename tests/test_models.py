"""ZAI_CHAT_MODEL and ZAI_TAGGER_MODEL fall back to ZAI_MODEL, which falls back to the default."""
import os

import pytest

from german_tutor import glm, tagger


def test_nothing_set_gives_default():
    assert glm.pick_model("ZAI_CHAT_MODEL", env={}) == "glm-5.3-flash"
    assert glm.pick_model("ZAI_TAGGER_MODEL", env={}) == "glm-5.3-flash"


def test_only_zai_model_set_is_used_for_both():
    env = {"ZAI_MODEL": "glm-5.2"}
    assert glm.pick_model("ZAI_CHAT_MODEL", env=env) == "glm-5.2"
    assert glm.pick_model("ZAI_TAGGER_MODEL", env=env) == "glm-5.2"


def test_specific_setting_wins_over_zai_model():
    env = {"ZAI_MODEL": "glm-5.2", "ZAI_CHAT_MODEL": "chat-x", "ZAI_TAGGER_MODEL": "tagger-y"}
    assert glm.pick_model("ZAI_CHAT_MODEL", env=env) == "chat-x"
    assert glm.pick_model("ZAI_TAGGER_MODEL", env=env) == "tagger-y"


def test_one_specific_setting_leaves_the_other_on_zai_model():
    env = {"ZAI_MODEL": "glm-5.2", "ZAI_TAGGER_MODEL": "tagger-y"}
    assert glm.pick_model("ZAI_CHAT_MODEL", env=env) == "glm-5.2"
    assert glm.pick_model("ZAI_TAGGER_MODEL", env=env) == "tagger-y"


def test_empty_setting_counts_as_not_set():
    env = {"ZAI_MODEL": "glm-5.2", "ZAI_CHAT_MODEL": ""}
    assert glm.pick_model("ZAI_CHAT_MODEL", env=env) == "glm-5.2"


def test_ask_functions_default_to_chat_model(monkeypatch):
    used = []
    monkeypatch.setattr(glm, "CHAT_MODEL", "chat-x")
    monkeypatch.setattr(glm, "_chat", lambda system, user, model, temperature, json_mode, effort=None:
                        used.append(model) or "{}")

    class FakeClient:  # stands in for the OpenAI client used by ask_chat
        class chat:
            class completions:
                @staticmethod
                def create(model, **kwargs):
                    used.append(model)
                    message = type("M", (), {"content": "Hallo"})
                    return type("R", (), {"choices": [type("C", (), {"message": message})]})

    monkeypatch.setattr(glm, "_get_client", lambda: FakeClient)
    glm.ask_text("s", "u")
    glm.ask_json("s", "u")
    glm.ask_chat([{"role": "user", "content": "Hallo"}])
    assert used == ["chat-x", "chat-x", "chat-x"]


def test_tagger_uses_tagger_model(monkeypatch):
    used = []
    monkeypatch.setattr(glm, "TAGGER_MODEL", "tagger-y")
    monkeypatch.setattr(glm, "ask_json", lambda system, user, model=None, temperature=0.0, effort=None:
                        used.append(model) or {"corrected_sentence": user, "mistakes": []})
    tagger.tag("Ich gehe nach Hause.")
    assert sorted(used) == sorted(["tagger-y", glm.TAGGER_MODEL_2])   # model A and model B
    used.clear()
    tagger.tag("Ich gehe nach Hause.", model="explicit")   # an explicit model still wins for A
    assert sorted(used) == sorted(["explicit", glm.TAGGER_MODEL_2])


@pytest.mark.skipif(bool(os.environ.get("ZAI_TAGGER_MODEL_2")), reason="ZAI_TAGGER_MODEL_2 is set")
def test_tagger_model_2_defaults_to_glm_5_2():
    assert glm.TAGGER_MODEL_2 == "glm-5.2"


def test_effort_per_call():
    assert glm.thinking_settings("glm-5.3-flash", "high") == {
        "thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    assert glm.thinking_settings("glm-5.3-flash") == {
        "thinking": {"type": "enabled"}, "reasoning_effort": glm.EFFORT}   # chat keeps ZAI_EFFORT
    assert glm.thinking_settings("glm-5.2", "high") == {"thinking": {"type": "disabled"}}
