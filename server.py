from __future__ import annotations

from doc_agent.project_env import load_dotenv_once

load_dotenv_once()

import io
import os
from datetime import date
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from doc_agent.debate import describe_configured_debate_models, run_document_debate
from doc_agent.docx_textbox_patch import patch_cover_date_in_textboxes, patch_docx_textboxes
from doc_agent.generator import GenerationInput, generate_sections
from doc_agent.openrouter_client import load_config_from_env
from doc_agent.template_docx import (
    build_heading_outline,
    format_cover_date,
    load_template,
    insert_dynamic_table_of_contents,
    remove_template_table_of_contents,
    replace_section_content,
    truncate_summary,
)


ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"

app = FastAPI(title="AI Documentation Generator")
app.mount("/static", StaticFiles(directory=str(WEB_DIR), html=False), name="static")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (WEB_DIR / "index.html").read_text(encoding="utf-8")


def _safe_template_path(template: str) -> Path:
    # Only allow templates within the project directory.
    candidate = (ROOT / template).resolve()
    if not str(candidate).startswith(str(ROOT.resolve())):
        raise ValueError("Invalid template path.")
    if not candidate.exists():
        raise ValueError(f"Template not found: {template}")
    return candidate


def _read_uploads_as_text(files: List[UploadFile]) -> str:
    chunks: List[str] = []
    for f in files:
        raw = f.file.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        chunks.append(f"FILE: {f.filename}\n{text}\n")
    return "\n".join(chunks).strip()


@app.post("/api/generate")
def generate(
    title: str = Form("Project Documentation"),
    summary: str = Form(""),
    notes: str = Form(""),
    template: str = Form("master_sample/Intelligent Automation & AI Transformation.docx"),
    files: Optional[List[UploadFile]] = File(None),
) -> Response:
    tpl_path = _safe_template_path(template)
    doc = load_template(str(tpl_path))
    headings = [h for h, _lvl in build_heading_outline(doc)]
    remove_template_table_of_contents(doc)
    insert_dynamic_table_of_contents(doc, headings=headings)

    code_context = ""
    if files:
        code_context = _read_uploads_as_text(files)

    cfg = load_config_from_env()
    gi = GenerationInput(
        project_title=title,
        user_summary=summary,
        user_notes=notes,
        code_context=code_context,
        headings=headings,
    )
    use_debate = os.environ.get("DEBATE_ENABLED", "true").strip().lower() in ("1", "true", "yes")
    debate_models_header = ""
    if use_debate:
        sections, _debate_transcript = run_document_debate(cfg, gi)
        debate_models_header = describe_configured_debate_models()
    else:
        sections = generate_sections(cfg, gi)

    for h in headings:
        replace_section_content(doc, heading_text=h, new_lines=sections[h])

    buf = io.BytesIO()
    # python-docx can save to a file-like object
    doc.save(buf)
    out = buf.getvalue()

    # Patch the template cover (textboxes/shapes) with user-provided values.
    # These are the 3 visible white lines in the master template cover.
    today = date.today()
    out, _patch = patch_docx_textboxes(
        out,
        replacements={
            "Intelligent Automation & AI Transformation": (title or "").strip() or "Project Documentation",
            "Comprehensive Solution Approach for News Corp": truncate_summary(summary),
        },
    )
    out, _patch2 = patch_cover_date_in_textboxes(out, created_on=today)

    safe = "".join([c for c in title.strip() if c not in '<>:"/\\\\|?*']).strip() or "Project Documentation"
    filename = f"{safe}.docx"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store, no-cache, must-revalidate",
        "Pragma": "no-cache",
    }
    if debate_models_header:
        headers["X-Documentation-Debate-Models"] = debate_models_header
    return Response(
        content=out,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=headers,
    )


@app.get("/health")
def health() -> dict:
    return {"ok": True}

