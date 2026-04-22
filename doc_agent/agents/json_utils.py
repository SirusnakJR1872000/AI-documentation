"""Shared JSON extraction for LLM output (used by agent modules and debate chair)."""

from __future__ import annotations

import json
import re
from typing import Any, Dict


def extract_json(text: str) -> Dict[str, Any]:
    """Strip fences, isolate `{...}`, repair minor JSON issues."""
    if not text:
        return {}

    clean_text = re.sub(r"```json|```", "", text, flags=re.IGNORECASE).strip()

    match = re.search(r"(\{.*\})", clean_text, re.DOTALL)
    if match:
        clean_text = match.group(1)

    try:
        import json_repair

        return json_repair.loads(clean_text)
    except Exception:  # noqa: BLE001
        pass

    try:
        return json.loads(clean_text)
    except json.JSONDecodeError:
        return {"error": "Invalid JSON structure", "raw": text}
