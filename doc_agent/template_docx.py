from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Tuple

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NSMAP = {"w": _W_NS}


@dataclass(frozen=True)
class TemplateSection:
    heading_text: str
    heading_style: str
    heading_level: int
    heading_paragraph_index: int


def _heading_level(style_name: str) -> Optional[int]:
    if not style_name:
        return None
    if style_name.startswith("Heading "):
        try:
            return int(style_name.split("Heading ", 1)[1].strip())
        except Exception:  # noqa: BLE001
            return None
    return None


def extract_sections(doc: Document) -> List[TemplateSection]:
    sections: List[TemplateSection] = []
    for idx, p in enumerate(doc.paragraphs):
        text = (p.text or "").strip()
        if not text:
            continue
        style = p.style.name if p.style else ""
        lvl = _heading_level(style)
        if lvl is None:
            continue
        sections.append(
            TemplateSection(
                heading_text=text,
                heading_style=style,
                heading_level=lvl,
                heading_paragraph_index=idx,
            )
        )
    return sections


def _delete_paragraph(paragraph: Paragraph) -> None:
    p = paragraph._element  # noqa: SLF001
    p.getparent().remove(p)
    paragraph._p = paragraph._element = None  # type: ignore[attr-defined]  # noqa: SLF001


def _insert_paragraph_after(paragraph: Paragraph, text: str = "", style: Optional[str] = None) -> Paragraph:
    new_p = OxmlElement("w:p")
    paragraph._p.addnext(new_p)  # noqa: SLF001
    new_para = Paragraph(new_p, paragraph._parent)  # noqa: SLF001
    if style:
        new_para.style = style
    if text:
        new_para.add_run(text)
    return new_para


def _has_style(doc: Document, style_name: str) -> bool:
    try:
        _ = doc.styles[style_name]
        return True
    except Exception:  # noqa: BLE001
        return False


def _remove_tables_between_headings(
    doc: Document,
    start_heading_para: Paragraph,
    end_heading_para: Optional[Paragraph],
) -> None:
    """
    python-docx paragraph iteration skips w:tbl blocks, so old tables would survive section rewrites.
    Remove every table whose w:tbl element lies strictly between the two heading paragraphs in document.xml order.
    """
    body = doc.element.body
    children = list(body)
    start_el = start_heading_para._element
    try:
        s = children.index(start_el)
    except ValueError:
        return
    if end_heading_para is None:
        e = len(children)
    else:
        try:
            e = children.index(end_heading_para._element)
        except ValueError:
            e = len(children)
    to_drop = [children[i] for i in range(s + 1, e) if children[i].tag == qn("w:tbl")]
    for el in to_drop:
        body.remove(el)


def remove_template_table_of_contents(doc: Document) -> int:
    """
    Remove the master template's static Word Table of Contents (TOC) so every generated doc
    can have a dynamic TOC based on the current headings.

    This template stores the TOC inside <w:sdt> blocks with field codes, which python-docx
    doesn't reliably expose via doc.paragraphs.
    """
    body = doc.element.body
    children = list(body)
    removed = 0

    for el in children:
        tag = el.tag

        # Remove any body element that contains a TOC field code.
        # (May appear inside sdt, or directly inside paragraphs.)
        try:
            has_toc_field = bool(el.xpath('.//w:instrText[contains(text(),"TOC")]', namespaces=_NSMAP))
        except Exception:  # noqa: BLE001
            has_toc_field = False
        if has_toc_field:
            body.remove(el)
            removed += 1
            continue

        # Some templates render TOC headings/entries as styled paragraphs (outside the field wrapper).
        if tag == qn("w:p"):
            try:
                p_style = el.xpath(".//w:pPr/w:pStyle/@w:val", namespaces=_NSMAP)
            except Exception:  # noqa: BLE001
                p_style = []
            if p_style and (str(p_style[0]).startswith("TOC") or str(p_style[0]) == "TOCHeading"):
                body.remove(el)
                removed += 1

    return removed


def insert_dynamic_table_of_contents(doc: Document, *, headings: List[str]) -> None:
    """
    Insert a simple, fully dynamic TOC (as normal paragraphs) right before the first Heading 1.
    Word won't treat it as an auto-updating field, but it will always match what we generated.
    """
    # Find first Heading 1 paragraph.
    first_h1: Optional[Paragraph] = None
    for p in doc.paragraphs:
        style = p.style.name if p.style else ""
        if style == "Heading 1":
            first_h1 = p
            break
    if first_h1 is None:
        return

    toc_heading_style = "TOC Heading" if _has_style(doc, "TOC Heading") else "Heading 1"
    toc_entry_style = "TOC 1" if _has_style(doc, "TOC 1") else "Normal"

    # With insert_paragraph_before, earlier inserts end up earlier in the document.
    title = first_h1.insert_paragraph_before("Table of Contents")
    try:
        title.style = toc_heading_style
    except Exception:  # noqa: BLE001
        pass

    for h in headings:
        p = first_h1.insert_paragraph_before(h)
        try:
            p.style = toc_entry_style
        except Exception:  # noqa: BLE001
            pass

    br = first_h1.insert_paragraph_before("")
    run = br.add_run()
    run.add_break(WD_BREAK.PAGE)


def replace_section_content(
    doc: Document,
    *,
    heading_text: str,
    new_lines: List[str],
    bullet_style: str = "List Bullet",
    normal_style: str = "Normal",
) -> None:
    paragraphs = doc.paragraphs
    heading_idx = None
    for i, p in enumerate(paragraphs):
        if (p.text or "").strip() == heading_text and (p.style.name if p.style else "").startswith("Heading"):
            heading_idx = i
            break
    if heading_idx is None:
        raise ValueError(f"Heading not found in template: {heading_text!r}")

    # Find the end of this section: next heading paragraph (any level).
    end_idx = len(paragraphs)
    for j in range(heading_idx + 1, len(paragraphs)):
        style = paragraphs[j].style.name if paragraphs[j].style else ""
        if _heading_level(style) is not None:
            end_idx = j
            break

    start_heading_para = paragraphs[heading_idx]
    end_heading_para = paragraphs[end_idx] if end_idx < len(paragraphs) else None
    _remove_tables_between_headings(doc, start_heading_para, end_heading_para)

    # Delete existing paragraphs between heading and next heading.
    # IMPORTANT: delete from bottom to top so indices don't shift.
    for k in range(end_idx - 1, heading_idx, -1):
        _delete_paragraph(paragraphs[k])

    # Re-grab paragraphs after deletions; get heading paragraph again.
    heading_para = None
    for p in doc.paragraphs:
        if (p.text or "").strip() == heading_text and (p.style.name if p.style else "").startswith("Heading"):
            heading_para = p
            break
    if heading_para is None:
        raise RuntimeError("Heading paragraph disappeared during edits.")

    # Insert new content.
    bullet_ok = _has_style(doc, bullet_style)
    normal_ok = _has_style(doc, normal_style)
    prev = heading_para
    pending_blank = False

    for raw in new_lines:
        line = raw.rstrip()
        if not line.strip():
            pending_blank = True
            continue

        if pending_blank:
            prev = _insert_paragraph_after(prev, "")
            pending_blank = False

        is_bullet = line.lstrip().startswith(("-", "*"))
        if is_bullet:
            text = line.lstrip()[1:].lstrip()
            style = bullet_style if bullet_ok else (normal_style if normal_ok else None)
            prev = _insert_paragraph_after(prev, text, style=style)
        else:
            style = normal_style if normal_ok else None
            prev = _insert_paragraph_after(prev, line, style=style)


def build_heading_outline(doc: Document) -> List[Tuple[str, int]]:
    out: List[Tuple[str, int]] = []
    for s in extract_sections(doc):
        out.append((s.heading_text, s.heading_level))
    return out


def load_template(path: str) -> Document:
    return Document(path)


def save_doc(doc: Document, path: str) -> None:
    doc.save(path)


def _ordinal(n: int) -> str:
    if 10 <= (n % 100) <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def format_cover_date(d: date) -> str:
    # Match the template vibe: "28th Jan 2026"
    month = d.strftime("%b")
    return f"{_ordinal(d.day)} {month} {d.year}"


def truncate_summary(summary: str, *, max_chars: int = 160) -> str:
    s = " ".join((summary or "").strip().split())
    if not s:
        return ""
    # Prefer first sentence if present and short enough.
    for sep in (". ", ".\n"):
        if sep in s:
            first = s.split(sep, 1)[0].strip()
            if 40 <= len(first) <= max_chars:
                return first + "."
            break
    if len(s) <= max_chars:
        return s
    return s[: max_chars - 1].rstrip() + "…"


def ensure_cover_page(doc: Document, *, project_title: str, short_summary: str, created_on: date) -> None:
    """
    The master template's cover appears to be built with Word shapes/textboxes,
    which python-docx cannot reliably edit. For v1, we prepend a simple cover page
    (title + short summary + date) and page-break into the rest of the template.
    """
    title = (project_title or "Project Documentation").strip()
    summary = (short_summary or "").strip()
    dt = format_cover_date(created_on)

    # Insert at the very top (before existing content).
    first_para = doc.paragraphs[0] if doc.paragraphs else doc.add_paragraph("")
    p1 = first_para.insert_paragraph_before(title)
    try:
        p1.style = "Title"
    except Exception:  # noqa: BLE001
        pass

    if summary:
        p2 = _insert_paragraph_after(p1, summary)
        try:
            p2.style = "Subtitle"
        except Exception:  # noqa: BLE001
            pass
    else:
        p2 = p1

    p3 = _insert_paragraph_after(p2, dt)
    try:
        p3.style = "Normal"
    except Exception:  # noqa: BLE001
        pass

    # Page break before the template contents.
    br = _insert_paragraph_after(p3, "")
    run = br.add_run()
    run.add_break(WD_BREAK.PAGE)

