"""Which model is used for what:
chat     ZAI_CHAT_MODEL, then ZAI_MODEL, then glm-5.2
tagger A ZAI_TAGGER_MODEL, then glm-5.3-flash (ZAI_MODEL does not count)
tagger B ZAI_TAGGER_MODEL_2, then glm-5.2     (ZAI_MODEL does not count)"""
from german_tutor import glm, tagger


def test_defaults():
    assert glm.pick_models({}) == ("glm-5.2", "glm-5.3-flash", "glm-5.2")


def test_zai_model_changes_only_the_chat_model():
    assert glm.pick_models({"ZAI_MODEL": "x"}) == ("x", "glm-5.3-flash", "glm-5.2")


def test_specific_settings_win():
    env = {"ZAI_MODEL": "x", "ZAI_CHAT_MODEL": "chat", "ZAI_TAGGER_MODEL": "a", "ZAI_TAGGER_MODEL_2": "b"}
    assert glm.pick_models(env) == ("chat", "a", "b")


def test_empty_setting_counts_as_not_set():
    env = {"ZAI_MODEL": "x", "ZAI_CHAT_MODEL": "", "ZAI_TAGGER_MODEL": "", "ZAI_TAGGER_MODEL_2": ""}
    assert glm.pick_models(env) == ("x", "glm-5.3-flash", "glm-5.2")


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


def test_effort_per_call():
    assert glm.thinking_settings("glm-5.3-flash", "high") == {
        "thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    assert glm.thinking_settings("glm-5.3-flash") == {
        "thinking": {"type": "enabled"}, "reasoning_effort": glm.EFFORT}   # chat keeps ZAI_EFFORT
    assert glm.thinking_settings("glm-5.2", "high") == {"thinking": {"type": "disabled"}}
