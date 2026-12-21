"""Chat client for any OpenAI-compatible API: Google Gemini (default, free tier), OpenAI, Groq, OpenRouter,
local Ollama, or a custom endpoint.

The API key lives in the DPAPI vault (see vault.py). Every caller must cope with NotConfigured / LLMError and fall
back to rule-based behaviour: the dashboard works without an AI provider, just less cleverly.
"""
import json
import re
import threading
import time
from collections import deque
from datetime import date

import requests

from . import vault
from .config import load_settings

SECRET = "llm_api_key"
PRESETS = {
    "gemini": {"label": "Google Gemini (free tier)", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_url": "https://aistudio.google.com/apikey", "prefer": ["flash-lite", "flash", "gemini"]},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "key_url": "https://platform.openai.com/api-keys",
               "prefer": ["mini", "gpt"]},
    "groq": {"label": "Groq (free tier)", "base_url": "https://api.groq.com/openai/v1", "key_url": "https://console.groq.com/keys",
             "prefer": ["llama-3.3-70b", "llama", "qwen", "gpt-oss"]},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "key_url": "https://openrouter.ai/keys",
                   "prefer": [":free", "mini"]},
    "ollama": {"label": "Ollama (local, no key)", "base_url": "http://127.0.0.1:11434/v1", "key_url": "https://ollama.com/download",
               "no_key": True, "prefer": ["llama3", "qwen", "mistral", "gemma"]},
    "custom": {"label": "Custom OpenAI-compatible endpoint", "base_url": "", "key_url": "", "prefer": []},
}
_SKIP_MODELS = re.compile(r"embed|tts|audio|image|imagen|veo|vision-only|whisper|moderation|transcribe|aqa|learnlm|live", re.I)


class LLMError(Exception):
    pass


class NotConfigured(LLMError):
    pass


_session = requests.Session()
_lock = threading.Lock()
_recent = deque()
_model_cache = {}
_usage = {"day": date.today().isoformat(), "requests": 0, "errors": 0, "tokens_in": 0, "tokens_out": 0,
          "last_error": None, "last_ok": None}


def config():
    stored = load_settings()["llm"]
    preset = PRESETS.get(stored.get("provider"), PRESETS["custom"])
    return {
        "provider": stored.get("provider", "custom"),
        "label": preset["label"],
        "base_url": (stored.get("base_url") or preset["base_url"]).rstrip("/"),
        "model": stored.get("model") or "",
        "rpm": int(stored.get("rpm") or 10),
        "no_key": bool(preset.get("no_key")),
        "prefer": preset["prefer"],
        "key_url": preset["key_url"],
    }


def configured():
    cfg = config()
    return bool(cfg["base_url"]) and (cfg["no_key"] or vault.has_secret(SECRET))


def status():
    cfg = config()
    _roll_day()
    return {"configured": configured(), "provider": cfg["provider"], "label": cfg["label"], "model": cfg["model"],
            "base_url": cfg["base_url"], "has_key": vault.has_secret(SECRET), "key_url": cfg["key_url"],
            "usage": dict(_usage), "presets": {k: {"label": v["label"], "key_url": v["key_url"],
                                                   "no_key": bool(v.get("no_key"))} for k, v in PRESETS.items()}}


def _roll_day():
    today = date.today().isoformat()
    if _usage["day"] != today:
        _usage.update(day=today, requests=0, errors=0, tokens_in=0, tokens_out=0)


def _headers(cfg):
    headers = {"Content-Type": "application/json"}
    if not cfg["no_key"]:
        key = vault.get_secret(SECRET)
        if not key:
            raise NotConfigured("No AI API key saved. Add one in Settings.")
        headers["Authorization"] = f"Bearer {key}"
    if cfg["provider"] == "openrouter":
        headers.update({"HTTP-Referer": "http://127.0.0.1:8765", "X-Title": "Lazy Apply"})
    return headers


def list_models(cfg=None):
    cfg = cfg or config()
    if not cfg["base_url"]:
        raise NotConfigured("No AI endpoint configured")
    response = _session.get(f"{cfg['base_url']}/models", headers=_headers(cfg), timeout=20)
    if response.status_code != 200:
        raise LLMError(f"Listing models failed: HTTP {response.status_code} {response.text[:200]}")
    ids = [str(m.get("id", "")).removeprefix("models/") for m in response.json().get("data", [])]
    return sorted({i for i in ids if i and not _SKIP_MODELS.search(i)})


def _pick(ids, prefer):
    newest = lambda names: sorted(names, key=lambda m: [int(n) for n in re.findall(r"\d+", m)] or [0], reverse=True)  # noqa: E731
    for token in list(prefer) + [""]:
        matches = [i for i in ids if token in i.lower()]
        if matches:
            # Prefer a stable name (no preview/exp/latest), then the highest version number.
            stable = [m for m in matches if not re.search(r"preview|exp|latest", m)] or matches
            return newest(stable)[0]
    return ""


def resolve_model(cfg=None):
    cfg = cfg or config()
    if cfg["model"]:
        return cfg["model"]
    cache_key = (cfg["provider"], cfg["base_url"])
    if cache_key not in _model_cache:
        _model_cache[cache_key] = _pick(list_models(cfg), cfg["prefer"])
    if not _model_cache[cache_key]:
        raise LLMError("The provider returned no chat models; pick one in Settings")
    return _model_cache[cache_key]


def _throttle(rpm):
    with _lock:
        now = time.time()
        while _recent and now - _recent[0] > 60:
            _recent.popleft()
        if len(_recent) >= rpm:
            time.sleep(max(0.0, 60 - (now - _recent[0])) + 0.2)
        _recent.append(time.time())


def chat(messages, tools=None, temperature=0.2, max_tokens=1500, json_mode=False, timeout=60):
    """One chat completion. Returns the assistant message dict ({"content", "tool_calls"?})."""
    if not configured():
        raise NotConfigured("No AI provider configured. Add one in Settings.")
    cfg = config()
    body = {"model": resolve_model(cfg), "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if cfg["provider"] == "gemini":
        body["reasoning_effort"] = "low"
    _roll_day()
    last = None
    for attempt in range(4):
        _throttle(cfg["rpm"])
        try:
            response = _session.post(f"{cfg['base_url']}/chat/completions", headers=_headers(cfg), json=body, timeout=timeout)
        except requests.RequestException as exc:
            last = f"{type(exc).__name__}: {exc}"
            time.sleep(2 * (attempt + 1))
            continue
        if response.status_code == 200:
            data = response.json()
            usage = data.get("usage") or {}
            _usage["requests"] += 1
            _usage["tokens_in"] += int(usage.get("prompt_tokens") or 0)
            _usage["tokens_out"] += int(usage.get("completion_tokens") or 0)
            _usage["last_ok"] = time.strftime("%Y-%m-%d %H:%M:%S")
            choices = data.get("choices") or []
            if not choices:
                raise LLMError("The model returned no answer")
            return choices[0].get("message") or {}
        last = f"HTTP {response.status_code}: {response.text[:300]}"
        if response.status_code == 400 and ("reasoning" in response.text or "response_format" in response.text):
            body.pop("reasoning_effort", None)
            body.pop("response_format", None)  # some providers/models reject these; retry without
            continue
        if response.status_code in (429, 500, 502, 503, 504):
            wait = response.headers.get("Retry-After")
            time.sleep(min(30, float(wait)) if wait and wait.replace(".", "").isdigit() else 3 * (attempt + 1))
            continue
        break
    _usage["errors"] += 1
    _usage["last_error"] = last
    raise LLMError(last or "AI request failed")


def text(system, user, **kwargs):
    message = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], **kwargs)
    return (message.get("content") or "").strip()


def ask_json(system, user, max_tokens=1200):
    """Chat expecting a JSON object back; tolerant of code fences and chatter around the JSON."""
    raw = text(system, user, json_mode=True, max_tokens=max_tokens, temperature=0.1)
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        raise LLMError(f"Expected JSON, got: {raw[:200]}")
    try:
        return json.loads(match.group())
    except json.JSONDecodeError as exc:
        raise LLMError(f"Invalid JSON from model: {exc}") from exc


def test_connection():
    """Settings > Test: lists models (if supported) and makes one tiny request."""
    cfg = config()
    models = []
    try:
        models = list_models(cfg)
    except LLMError:
        pass
    model = cfg["model"] or _pick(models, cfg["prefer"])
    if not model:
        raise LLMError("Could not determine a model; enter one manually")
    reply = chat([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=300)
    return {"model": model, "models": models[:80], "reply": (reply.get("content") or "").strip()[:80]}
