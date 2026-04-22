"""OpenRouter client for the Claude-side debater (Anthropic models)."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

import requests

from ..project_env import load_dotenv_once

load_dotenv_once()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/") + "/chat/completions"
DEFAULT_MODEL = (os.getenv("DEBATE_MODEL_CLAUDE") or "anthropic/claude-3.5-haiku").strip()


def run_claude(
    system: str,
    user: str,
    *,
    model: Optional[str] = None,
    temperature: float = 0,
    max_tokens: int = 4096,
    timeout_s: int = 180,
    response_format: Optional[Dict[str, Any]] = None,
    messages: Optional[List[Dict[str, str]]] = None,
) -> str:
    """
    Raw assistant text from OpenRouter (Claude route).
    If `messages` is set, system/user are ignored and that list is sent as-is.
    """
    if not OPENROUTER_API_KEY:
        return json.dumps({"error": "Missing OPENROUTER_API_KEY", "raw": ""})

    headers: Dict[str, str] = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }
    referer = os.getenv("OPENROUTER_SITE_URL", "http://localhost")
    if referer:
        headers["HTTP-Referer"] = referer
    base = os.getenv("OPENROUTER_APP_NAME", "ai-documentation-generator")
    headers["X-Title"] = f"{base}/debate-claude"

    use_model = (model or DEFAULT_MODEL).strip()
    if messages is not None:
        msg_list = messages
    else:
        msg_list = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    payload: Dict[str, Any] = {
        "model": use_model,
        "messages": msg_list,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format is not None:
        payload["response_format"] = response_format

    try:
        response = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=timeout_s)
        response.raise_for_status()
        data = response.json()

        if "choices" not in data or not data["choices"]:
            return json.dumps({"error": "No response from model", "raw": data})

        return data["choices"][0]["message"]["content"] or ""
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"Claude request failed: {e}", "raw": str(e)})
