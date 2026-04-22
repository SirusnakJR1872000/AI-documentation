"""
MCP server: three-model documentation debate (Gemini, ChatGPT, Claude via OpenRouter).

Register in Cursor (example, adjust paths):

{
  "mcpServers": {
    "doc-debate": {
      "command": "python",
      "args": ["mcp_debate_server.py"],
      "cwd": "C:\\\\Users\\\\...\\\\AI documentation"
    }
  }
}

Requires OPENROUTER_API_KEY and optional DEBATE_MODEL_* / DEBATE_CHAIR_MODEL in .env.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from doc_agent.project_env import load_dotenv_once

load_dotenv_once()

from mcp.server.fastmcp import FastMCP

from doc_agent.debate import run_document_debate
from doc_agent.generator import GenerationInput
from doc_agent.openrouter_client import load_config_from_env

mcp = FastMCP("Documentation debate panel", json_response=True)


@mcp.tool()
def debate_document_sections(
    project_title: str,
    user_summary: str,
    user_notes: str,
    code_context: str,
    template_headings_json: str,
) -> dict:
    """
    Run a 3-agent debate (Gemini, ChatGPT, Claude on OpenRouter): each proposes a section plan,
    then critiques the others, then a chair model merges into final per-heading content.

    template_headings_json: JSON array of strings, e.g. '["Overview","Architecture"]'
    Returns: { "sections": { heading: [lines...] }, "debate_transcript": [ ... ] }
    """
    headings = json.loads(template_headings_json)
    if not isinstance(headings, list) or not all(isinstance(x, str) for x in headings):
        raise ValueError("template_headings_json must be a JSON array of strings")

    cfg = load_config_from_env()
    gi = GenerationInput(
        project_title=project_title or "Project Documentation",
        user_summary=user_summary or "",
        user_notes=user_notes or "",
        code_context=code_context or "",
        headings=list(headings),
    )
    sections, transcript = run_document_debate(cfg, gi)
    return {"sections": sections, "debate_transcript": transcript}


if __name__ == "__main__":
    mcp.run(transport="stdio")
