from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

from .project_env import load_dotenv_once


@dataclass(frozen=True)
class OpenRouterConfig:
    api_key: str
    model: str
    site_url: Optional[str] = None
    app_name: Optional[str] = None
    base_url: str = "https://openrouter.ai/api/v1"


class OpenRouterError(RuntimeError):
    pass


def load_config_from_env() -> OpenRouterConfig:
    load_dotenv_once()

    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise OpenRouterError(
            "Missing OPENROUTER_API_KEY. Put it in the project root .env file (next to server.py) "
            "or set it in the environment."
        )

    model = os.environ.get("OPENROUTER_MODEL", "openai/gpt-4.1-mini").strip()
    site_url = os.environ.get("OPENROUTER_SITE_URL")
    app_name = os.environ.get("OPENROUTER_APP_NAME")
    base_url = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip()
    return OpenRouterConfig(
        api_key=api_key, model=model, site_url=site_url, app_name=app_name, base_url=base_url
    )


def chat_completions(
    cfg: OpenRouterConfig,
    messages: List[Dict[str, str]],
    *,
    model: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: int = 2200,
    response_format: Optional[Dict[str, Any]] = None,
    timeout_s: int = 120,
    x_title_suffix: str = "",
) -> str:
    url = f"{cfg.base_url}/chat/completions"
    headers: Dict[str, str] = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }
    if cfg.site_url:
        headers["HTTP-Referer"] = cfg.site_url
    if cfg.app_name:
        headers["X-Title"] = f"{cfg.app_name}{x_title_suffix}" if x_title_suffix else cfg.app_name

    payload: Dict[str, Any] = {
        "model": (model or cfg.model).strip(),
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format:
        payload["response_format"] = response_format

    resp = requests.post(url, headers=headers, data=json.dumps(payload), timeout=timeout_s)
    if resp.status_code >= 400:
        raise OpenRouterError(f"OpenRouter error {resp.status_code}: {resp.text}")

    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except Exception as e:  # noqa: BLE001
        raise OpenRouterError(f"Unexpected OpenRouter response shape: {data}") from e

