from __future__ import annotations

import argparse
import os
from datetime import date
from pathlib import Path
from typing import List

from doc_agent.project_env import load_dotenv_once

load_dotenv_once()

from doc_agent.debate import run_document_debate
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
    save_doc,
    truncate_summary,
)


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


def _gather_code_context(paths: List[Path]) -> str:
    chunks: List[str] = []
    for p in paths:
        if p.is_dir():
            continue
        text = _read_text_file(p)
        chunks.append(f"FILE: {p.as_posix()}\n{text}\n")
    return "\n".join(chunks).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate a full documentation docx using an OpenRouter model and a master template.")
    ap.add_argument(
        "--template",
        default=str(Path("master_sample") / "Intelligent Automation & AI Transformation.docx"),
        help="Path to the master .docx template.",
    )
    ap.add_argument("--title", default="Project Documentation", help="Project title.")
    ap.add_argument("--summary", default="", help="Short summary of what you did.")
    ap.add_argument("--notes", default="", help="Notes / working as per your understanding.")
    ap.add_argument(
        "--code",
        action="append",
        default=[],
        help="Path to a code file to include as context (repeatable).",
    )
    ap.add_argument("--out", default=str(Path("output") / "Generated Documentation.docx"), help="Output .docx path.")
    ap.add_argument(
        "--no-debate",
        action="store_true",
        help="Skip Gemini/ChatGPT/Claude debate; use a single OpenRouter model (faster, cheaper).",
    )
    args = ap.parse_args()

    template_path = Path(args.template)
    if not template_path.exists():
        raise SystemExit(f"Template not found: {template_path}")

    doc = load_template(str(template_path))
    outline = build_heading_outline(doc)
    headings = [t for t, _lvl in outline]
    remove_template_table_of_contents(doc)
    insert_dynamic_table_of_contents(doc, headings=headings)

    code_paths = [Path(p) for p in args.code]
    code_context = _gather_code_context(code_paths)

    cfg = load_config_from_env()
    gi = GenerationInput(
        project_title=args.title,
        user_summary=args.summary,
        user_notes=args.notes,
        code_context=code_context,
        headings=headings,
    )
    use_debate = not args.no_debate and os.environ.get("DEBATE_ENABLED", "true").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    if use_debate:
        sections, _t = run_document_debate(cfg, gi)
    else:
        sections = generate_sections(cfg, gi)

    for h in headings:
        replace_section_content(doc, heading_text=h, new_lines=sections[h])

    out_path = Path(args.out)
    if str(out_path).endswith("Generated Documentation.docx") or out_path.name == "Generated Documentation.docx":
        safe = "".join([c for c in args.title.strip() if c not in '<>:"/\\\\|?*']).strip() or "Project Documentation"
        out_path = out_path.with_name(f"{safe}.docx")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Save, then patch cover textboxes, then write final file.
    tmp = out_path.with_suffix(".tmp.docx")
    save_doc(doc, str(tmp))
    b = tmp.read_bytes()
    today = date.today()
    b2, _patch = patch_docx_textboxes(
        b,
        replacements={
            "Intelligent Automation & AI Transformation": (args.title or "").strip() or "Project Documentation",
            "Comprehensive Solution Approach for News Corp": truncate_summary(args.summary),
        },
    )
    b2, _patch2 = patch_cover_date_in_textboxes(b2, created_on=today)
    out_path.write_bytes(b2)
    tmp.unlink(missing_ok=True)
    print(f"Wrote: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

