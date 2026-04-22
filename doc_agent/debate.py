from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Tuple

from .agents import extract_json, run_chatgpt, run_claude, run_gemini
from .generator import (
    DOC_SCHEMA_HINT,
    GenerationInput,
    USER_SOURCE_RULES_TEXT,
    align_sections_to_headings,
)
from .openrouter_client import OpenRouterConfig, OpenRouterError, chat_completions
from .project_env import load_dotenv_once


@dataclass(frozen=True)
class DebateAgent:
    key: str
    display_name: str
    model: str


def _load_debate_agents() -> Tuple[DebateAgent, DebateAgent, DebateAgent, str]:
    load_dotenv_once()

    # One OPENROUTER_API_KEY; three different model IDs on OpenRouter (override in .env if needed).
    g = DebateAgent(
        key="gemini",
        display_name="Gemini",
        model=os.environ.get("DEBATE_MODEL_GEMINI", "google/gemini-2.0-flash-001").strip(),
    )
    o = DebateAgent(
        key="chatgpt",
        display_name="ChatGPT",
        model=os.environ.get("DEBATE_MODEL_OPENAI", "openai/gpt-4.1-mini").strip(),
    )
    c = DebateAgent(
        key="claude",
        display_name="Claude",
        model=os.environ.get("DEBATE_MODEL_CLAUDE", "anthropic/claude-3.5-haiku").strip(),
    )
    chair = os.environ.get("DEBATE_CHAIR_MODEL", "openai/gpt-4.1-mini").strip()
    return g, o, c, chair


def describe_configured_debate_models() -> str:
    """Human-readable list of model IDs (for logs / response headers)."""
    g, o, c, chair = _load_debate_agents()
    return f"gemini={g.model}; chatgpt={o.model}; claude={c.model}; chair={chair}"


def _agent_runner(key: str) -> Callable[..., str]:
    return {"gemini": run_gemini, "chatgpt": run_chatgpt, "claude": run_claude}[key]


def _unwrap_agent_response(raw: str, agent_key: str) -> str:
    s = (raw or "").strip()
    if s.startswith("{") and '"error"' in s:
        try:
            err = json.loads(s)
            if isinstance(err, dict) and err.get("error"):
                raise OpenRouterError(f"{agent_key} agent: {err.get('error')}")
        except json.JSONDecodeError:
            pass
    return raw


def _parse_chair_json(final_raw: str) -> Dict[str, Any]:
    try:
        return json.loads(final_raw)
    except json.JSONDecodeError:
        data = extract_json(final_raw)
        if isinstance(data, dict) and data.get("error") and "sections" not in data:
            raise OpenRouterError(f"Chair JSON parse failed: {data.get('error')}") from None
        return data


def _user_context_block(gi: GenerationInput) -> str:
    headings_block = "\n".join([f"- {h}" for h in gi.headings])
    return (
        USER_SOURCE_RULES_TEXT
        + "\n"
        f"Project title: {gi.project_title}\n\n"
        "Template headings (titles only — ignore any sample body text you may have seen elsewhere; "
        "your output must reflect the user material below). Use these strings EXACTLY as headings:\n"
        f"{headings_block}\n\n"
        "User summary:\n"
        f"{gi.user_summary.strip()}\n\n"
        "User notes (pasted / as written):\n"
        f"{gi.user_notes.strip()}\n\n"
        "Additional context (uploads, code, files):\n"
        f"{gi.code_context.strip()}\n"
    )


def _round1_system(agent: DebateAgent) -> str:
    lens = {
        "gemini": "Focus on clear structure, logical flow, and scannable section outlines.",
        "chatgpt": "Focus on completeness: every user-stated fact appears somewhere; call out gaps.",
        "claude": "Focus on risks, assumptions, and what must be labeled uncertain or out-of-scope.",
    }
    return (
        f"You are advisor '{agent.display_name}' (one of three roles in a documentation panel). "
        f"{lens.get(agent.key, '')}\n"
        "The Word file only defines SECTION TITLES; all substantive text must come from the user's "
        "summary, notes, and uploads — not from unrelated sample documents.\n"
        "Rules:\n"
        "- For EVERY template heading, write that heading line once, then 8–14 '- ' bullets for what "
        "the final doc should say.\n"
        "- Ground bullets in the user's material; use 'Assumption: ' when inferring.\n"
        "- Do not reuse generic industry/case-study boilerplate unless the user wrote it.\n"
        "- No JSON, no markdown code fences.\n"
    )


def _round2_system(agent: DebateAgent) -> str:
    return (
        f"You are {agent.display_name} again. You see the other two advisors' Round 1 plans.\n"
        "Debate briefly: where you agree, where you disagree, and what should change.\n"
        "Then give your refined per-heading bullet plan (same format as Round 1: heading, then '- ' bullets).\n"
        "Stay grounded in the user's material. No JSON, no code fences.\n"
    )


def _chair_system() -> str:
    return (
        USER_SOURCE_RULES_TEXT
        + "\nYou merge three advisor plans into the final documentation.\n"
        "Output ONLY valid JSON matching the response schema.\n"
        "Rules:\n"
        "- Each 'heading' must match a template heading string EXACTLY (spelling and capitalization).\n"
        "- One entry per template heading, in the same order as listed in the user message.\n"
        "- 'content' is an array of lines; start bullet lines with '- '.\n"
        "- Merge advisor ideas but keep everything faithful to the user's pasted material.\n"
        "- No markdown fences.\n"
    )


def _chair_user_payload(gi: GenerationInput, r1: Dict[str, str], r2: Dict[str, str]) -> str:
    parts = [
        _user_context_block(gi),
        "\n--- Round 1 proposals ---\n",
    ]
    for k in ("gemini", "chatgpt", "claude"):
        parts.append(f"\n### {k}\n{r1.get(k, '')}\n")
    parts.append("\n--- Round 2 (debate + refined plans) ---\n")
    for k in ("gemini", "chatgpt", "claude"):
        parts.append(f"\n### {k}\n{r2.get(k, '')}\n")
    parts.append(
        "\nNow output JSON with key 'sections': array of {heading, content} for ALL template headings, "
        "with 'heading' copied EXACTLY from the template list.\n"
    )
    return "".join(parts)


def run_document_debate(cfg: OpenRouterConfig, gi: GenerationInput) -> Tuple[Dict[str, List[str]], List[Dict[str, Any]]]:
    """
    Run a 3-agent debate (separate models via OpenRouter) and return section lines per heading,
    plus a linear transcript for logging or MCP consumers.
    """
    gemini, chatgpt, claude, chair_model = _load_debate_agents()
    agents = (gemini, chatgpt, claude)
    transcript: List[Dict[str, Any]] = []
    ctx = _user_context_block(gi)

    r1: Dict[str, str] = {}
    for ag in agents:
        run = _agent_runner(ag.key)
        text = _unwrap_agent_response(
            run(
                _round1_system(ag),
                ctx,
                model=ag.model,
                temperature=0.45,
                max_tokens=2800,
                timeout_s=180,
            ),
            ag.key,
        )
        r1[ag.key] = text
        transcript.append({"round": 1, "agent": ag.key, "model": ag.model, "content": text})

    proposals = (
        f"=== Gemini ===\n{r1['gemini']}\n\n=== ChatGPT ===\n{r1['chatgpt']}\n\n=== Claude ===\n{r1['claude']}"
    )
    r2: Dict[str, str] = {}
    for ag in agents:
        run = _agent_runner(ag.key)
        text = _unwrap_agent_response(
            run(
                _round2_system(ag),
                ctx + "\n\n--- Other advisors' Round 1 proposals ---\n" + proposals,
                model=ag.model,
                temperature=0.35,
                max_tokens=3200,
                timeout_s=200,
            ),
            ag.key,
        )
        r2[ag.key] = text
        transcript.append({"round": 2, "agent": ag.key, "model": ag.model, "content": text})

    final_raw = chat_completions(
        cfg,
        messages=[
            {"role": "system", "content": _chair_system()},
            {"role": "user", "content": _chair_user_payload(gi, r1, r2)},
        ],
        model=chair_model,
        temperature=0.2,
        max_tokens=6500,
        response_format=DOC_SCHEMA_HINT,
        timeout_s=240,
        x_title_suffix="/debate-chair",
    )
    transcript.append({"round": 3, "agent": "chair", "model": chair_model, "content": final_raw})

    data = _parse_chair_json(final_raw)
    sections = data.get("sections", [])
    if not isinstance(sections, list):
        sections = []
    by_heading = align_sections_to_headings(gi.headings, sections)

    return by_heading, transcript
