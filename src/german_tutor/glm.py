"""Thin wrapper around the Z.AI chat API. Everything that calls GLM goes through here.

Settings (environment variables, all optional except the key):
    ZAI_API_KEY   your key
    ZAI_CHAT_MODEL    model for chat, report and exercises (falls back to ZAI_MODEL, then glm-5.2)
    ZAI_MODEL         second choice for the chat model, never used by the tagger
    ZAI_TAGGER_MODEL  model A of the mistake tagger, default glm-5.3-flash
    ZAI_TAGGER_MODEL_2  model B of the mistake tagger, default glm-5.2
    ZAI_EFFORT        low / high / max, used by GLM-5.3 models only
"""
import json
import os


def pick_model(variables: list[str], default: str, env=os.environ) -> str:
    """The first of these environment variables that is set and not empty, otherwise the default."""
    for name in variables:
        if env.get(name):
            return env[name]
    return default


def pick_models(env=os.environ) -> tuple[str, str, str]:
    """Chat model, tagger model A, tagger model B. ZAI_MODEL does not change the tagger:
    A and B must stay two different models, otherwise their agreement means little."""
    return (pick_model(["ZAI_CHAT_MODEL", "ZAI_MODEL"], "glm-5.2", env),
            pick_model(["ZAI_TAGGER_MODEL"], "glm-5.3-flash", env),
            pick_model(["ZAI_TAGGER_MODEL_2"], "glm-5.2", env))


CHAT_MODEL, TAGGER_MODEL, TAGGER_MODEL_2 = pick_models()
EFFORT = os.environ.get("ZAI_EFFORT", "low")
BASE_URL = "https://api.z.ai/api/paas/v4/"

_client = None


def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI  # imported here so tests can run without it
        _client = OpenAI(api_key=os.environ["ZAI_API_KEY"], base_url=BASE_URL)
    return _client


def thinking_settings(model: str, effort: str | None = None) -> dict:
    """GLM-5.3 models cannot switch thinking off, so they get an effort level instead.
    effort overrides ZAI_EFFORT for one call. Older models ignore it."""
    if model.startswith("glm-5.3") or model.startswith("glm-5.4"):
        return {"thinking": {"type": "enabled"}, "reasoning_effort": effort or EFFORT}
    return {"thinking": {"type": "disabled"}}  # older models, e.g. glm-5.2


def _chat(system: str, user: str, model: str, temperature: float, json_mode: bool,
          effort: str | None = None) -> str:
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    resp = _get_client().chat.completions.create(
        model=model,
        temperature=temperature,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        extra_body=thinking_settings(model, effort),
        **kwargs,
    )
    text = resp.choices[0].message.content.strip()
    return text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()


def ask_text(system: str, user: str, model: str | None = None, temperature: float = 0.3,
             effort: str | None = None) -> str:
    return _chat(system, user, model or CHAT_MODEL, temperature, json_mode=False, effort=effort)


def ask_json(system: str, user: str, model: str | None = None, temperature: float = 0.0,
             effort: str | None = None) -> dict:
    """Ask for JSON. Retries once if the reply is not valid JSON."""
    for attempt in range(2):
        text = _chat(system, user, model or CHAT_MODEL, temperature, json_mode=True, effort=effort)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            if attempt == 1:
                raise ValueError(f"GLM returned invalid JSON twice. Raw reply:\n{text}")


def ask_chat(messages: list[dict], model: str | None = None, temperature: float = 0.7,
             effort: str | None = None) -> str:
    """Continue a conversation. messages = [{"role": "system"|"user"|"assistant", "content": ...}]."""
    model = model or CHAT_MODEL
    resp = _get_client().chat.completions.create(
        model=model, temperature=temperature, messages=messages,
        extra_body=thinking_settings(model, effort),
    )
    return resp.choices[0].message.content.strip()