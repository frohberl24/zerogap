"""One minimal test call per provider: does the key work, and is the host reachable from here?
Prints status per provider; never prints keys. Usage: uv run python scripts/check_keys.py
"""
import os

import httpx
from dotenv import load_dotenv

PROMPT = "Reply with the single word OK."


def check(name: str, fn) -> None:
    try:
        print(f"{name:11s} {fn()}")
    except httpx.ProxyError as e:
        print(f"{name:11s} NETWORK BLOCKED (proxy refused the host): {str(e)[:120]}")
    except httpx.HTTPError as e:
        print(f"{name:11s} NETWORK ERROR {type(e).__name__}: {str(e)[:120]}")


def _status(r: httpx.Response, ok: str) -> str:
    if r.status_code == 200:
        return f"OK ({ok})"
    if r.status_code == 403 and "proxy" in r.text.lower():
        return "NETWORK BLOCKED (proxy 403)"
    return f"HTTP {r.status_code}: {r.text[:160]}"


def anthropic() -> str:
    r = httpx.post("https://api.anthropic.com/v1/messages", timeout=60, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
        json={"model": "claude-haiku-5-5", "max_tokens": 16, "thinking": {"type": "disabled"},
              "messages": [{"role": "user", "content": PROMPT}]})
    return _status(r, "claude-haiku-5-5 answered")


def openai() -> str:
    r = httpx.get("https://api.openai.com/v1/models", timeout=60,
                  headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"})
    return _status(r, "model list readable")


def gemini() -> str:
    r = httpx.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent",
                   timeout=60, headers={"x-goog-api-key": os.environ.get("GOOGLE_API_KEY") or os.environ["GEMINI_API_KEY"]},
                   json={"contents": [{"role": "user", "parts": [{"text": PROMPT}]}],
                         "generationConfig": {"maxOutputTokens": 16,
                                              "thinkingConfig": {"thinkingLevel": "minimal"}}})
    return _status(r, "gemini-3.1-flash-lite answered")


def openrouter() -> str:
    r = httpx.get("https://openrouter.ai/api/v1/key", timeout=60,
                  headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"})
    if r.status_code == 200:
        d = r.json().get("data", {})
        return f"OK (key valid; limit {d.get('limit')}, used {d.get('usage')})"
    return _status(r, "")


if __name__ == "__main__":
    load_dotenv()
    for n, f in [("anthropic", anthropic), ("openai", openai), ("gemini", gemini), ("openrouter", openrouter)]:
        check(n, f)
