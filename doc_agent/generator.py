from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .openrouter_client import OpenRouterConfig, chat_completions


@dataclass(frozen=True)
class GenerationInput:
    project_title: str
    user_summary: str
    user_notes: str
    code_context: str
    headings: List[str]


DOC_SCHEMA_HINT = {
    "type": "json_schema",
    "json_schema": {
        "name": "documentation_sections",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "sections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "heading": {
                                "type": "string",
                                "description": "Must match a template heading exactly (same text as provided).",
                            },
                            "content": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Lines of content. Use '-' for bullet lines. Use empty string for blank line.",
                            },
                        },
                        "required": ["heading", "content"],
                    },
                }
            },
            "required": ["sections"],
        },
    },
}


def _norm_heading(s: str) -> str:
    return " ".join((s or "").casefold().split())


def align_sections_to_headings(headings: List[str], sections: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """
    Map model JSON sections to exact template heading strings (exact match, then normalized, then index order).
    """
    by_heading: Dict[str, List[str]] = {}
    consumed_rows: set[int] = set()

    for sec in sections:
        h = (sec.get("heading") or "").strip()
        lines = list(sec.get("content") or [])
        if h in headings:
            by_heading[h] = lines

    norm_map = {_norm_heading(h): h for h in headings}
    for sec in sections:
        h = (sec.get("heading") or "").strip()
        lines = list(sec.get("content") or [])
        if not h:
            continue
        if h in by_heading:
            continue
        real = norm_map.get(_norm_heading(h))
        if real and real not in by_heading:
            by_heading[real] = lines

    if len(sections) == len(headings):
        for i, th in enumerate(headings):
            if th not in by_heading and i < len(sections):
                by_heading[th] = list(sections[i].get("content") or [])

    for h in headings:
        by_heading.setdefault(h, ["Assumptions", "- No additional details were provided by the user."])

    return by_heading


USER_SOURCE_RULES_TEXT = (
    "SOURCE OF TRUTH:\n"
    "- Use ONLY the project title, User summary, User notes, and Code context / uploads below.\n"
    "- Do NOT copy, echo, or lightly rephrase placeholder text from a sample document (e.g. unrelated "
    "company names, industries, or timelines) unless the user explicitly provided them.\n"
    "- Do NOT invent a fixed multi-month program, week ranges, or generic 'Phase 1/2/3' timelines unless the user provided a timeline. "
    "If timing is unknown, write 'TBD' or add an 'Assumptions' bullet.\n"
    "- Every section's bullets must be traceable to what the user pasted or uploaded; if something is "
    "not stated, add an 'Assumptions' line and say what is missing.\n"
    "- The template only supplies SECTION TITLES (headings). All body text must be new and specific to this input.\n"
)


def _system_prompt() -> str:
    return (
        "You generate professional project documentation that fits a provided template.\n"
        + USER_SOURCE_RULES_TEXT
        + "Rules:\n"
        "- Output MUST be valid JSON matching the provided schema.\n"
        "- For each item in 'sections', the 'heading' string MUST match one of the template headings EXACTLY "
        "(same spelling and capitalization as in the list).\n"
        "- Only use those headings; do not invent new headings.\n"
        "- Write a very detailed, business-ready report that reflects the user's pasted summary/notes/files.\n"
        "- Aim for 10–18 content lines per heading (mix of bullets and short paragraphs is OK).\n"
        "- Prefer bullet points for lists (start bullet lines with '- ').\n"
        "- Do NOT include markdown code fences; if code is needed, describe at a high level.\n"
    )


def generate_sections(cfg: OpenRouterConfig, gi: GenerationInput) -> Dict[str, List[str]]:
    headings_block = "\n".join([f"- {h}" for h in gi.headings])
    user_payload = (
        f"Project title: {gi.project_title}\n\n"
        "Template headings (reuse each string EXACTLY as the 'heading' value; generate content for each, in this order):\n"
        f"{headings_block}\n\n"
        "User summary:\n"
        f"{gi.user_summary.strip()}\n\n"
        "User notes (as written by user):\n"
        f"{gi.user_notes.strip()}\n\n"
        "Code context (snippets or descriptions):\n"
        f"{gi.code_context.strip()}\n"
    )

    content = chat_completions(
        cfg,
        messages=[
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": user_payload},
        ],
        temperature=0.35,
        max_tokens=5200,
        response_format=DOC_SCHEMA_HINT,
        timeout_s=180,
    )

    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        from .agents.json_utils import extract_json

        data = extract_json(content)
        if not isinstance(data, dict) or "sections" not in data:
            raise e

    sections = data.get("sections", [])
    if not isinstance(sections, list):
        sections = []
    return align_sections_to_headings(gi.headings, sections)

