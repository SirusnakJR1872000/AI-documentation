from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from typing import Dict, Iterable, Tuple

from lxml import etree


_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NSMAP = {"w": _W_NS}


@dataclass(frozen=True)
class PatchResult:
    replaced: int
    files_touched: Tuple[str, ...]


def _iter_word_xml_names(z: zipfile.ZipFile) -> Iterable[str]:
    for name in z.namelist():
        if not name.startswith("word/"):
            continue
        if not name.endswith(".xml"):
            continue
        # document + headers + footers are enough for this template
        if name == "word/document.xml" or name.startswith("word/header") or name.startswith("word/footer"):
            yield name


def patch_docx_textboxes(docx_bytes: bytes, replacements: Dict[str, str]) -> tuple[bytes, PatchResult]:
    """
    Best-effort patch for text inside Word shapes/textboxes.
    It replaces exact matches of a full string inside individual <w:t> nodes.

    This works for templates where each visible line is stored as a single w:t.
    If Word splits runs, the replacement may not trigger (replaced=0).
    """
    if not replacements:
        return docx_bytes, PatchResult(replaced=0, files_touched=())

    in_buf = BytesIO(docx_bytes)
    out_buf = BytesIO()
    replaced_total = 0
    touched: list[str] = []

    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        # Copy everything, patching selected XML files
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in set(_iter_word_xml_names(zin)):
                try:
                    root = etree.fromstring(data)
                except Exception:  # noqa: BLE001
                    zout.writestr(item, data)
                    continue

                local_replaced = 0
                for t in root.xpath(".//w:t", namespaces=_NSMAP):
                    if t.text is None:
                        continue
                    if t.text in replacements:
                        t.text = replacements[t.text]
                        local_replaced += 1

                if local_replaced:
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=None)
                    replaced_total += local_replaced
                    touched.append(item.filename)

            zout.writestr(item, data)

    return out_buf.getvalue(), PatchResult(replaced=replaced_total, files_touched=tuple(touched))


def patch_docx_textboxes_regex(docx_bytes: bytes, pattern_to_replacement: Dict[str, str]) -> tuple[bytes, PatchResult]:
    """
    Regex-based patch for text inside Word shapes/textboxes.
    Each <w:t> is tested with re.fullmatch(pattern).
    """
    if not pattern_to_replacement:
        return docx_bytes, PatchResult(replaced=0, files_touched=())

    compiled = [(re.compile(p), r) for p, r in pattern_to_replacement.items()]

    in_buf = BytesIO(docx_bytes)
    out_buf = BytesIO()
    replaced_total = 0
    touched: list[str] = []

    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in set(_iter_word_xml_names(zin)):
                try:
                    root = etree.fromstring(data)
                except Exception:  # noqa: BLE001
                    zout.writestr(item, data)
                    continue

                local_replaced = 0
                for t in root.xpath(".//w:t", namespaces=_NSMAP):
                    if t.text is None:
                        continue
                    for cre, repl in compiled:
                        if cre.fullmatch(t.text):
                            t.text = repl
                            local_replaced += 1
                            break

                if local_replaced:
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=None)
                    replaced_total += local_replaced
                    touched.append(item.filename)

            zout.writestr(item, data)

    return out_buf.getvalue(), PatchResult(replaced=replaced_total, files_touched=tuple(touched))


def _ordinal_suffix(day: int) -> str:
    if 10 <= (day % 100) <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def patch_cover_date_in_textboxes(docx_bytes: bytes, *, created_on: date) -> tuple[bytes, PatchResult]:
    """
    Patch the master template cover date where Word splits the date across runs:
      "28" + "th" + "Jan" + " 202" + "6"

    We find paragraphs containing a month abbreviation and then replace the nearby
    day/suffix/month/year token elements.
    """
    months = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"}
    day_s = str(created_on.day)
    suf = _ordinal_suffix(created_on.day)
    mon = created_on.strftime("%b")
    year = str(created_on.year)

    in_buf = BytesIO(docx_bytes)
    out_buf = BytesIO()
    replaced_total = 0
    touched: list[str] = []

    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in set(_iter_word_xml_names(zin)):
                try:
                    root = etree.fromstring(data)
                except Exception:  # noqa: BLE001
                    zout.writestr(item, data)
                    continue

                local_replaced = 0
                # Iterate paragraphs and patch first date-like sequence found.
                for p in root.xpath(".//w:p", namespaces=_NSMAP):
                    ts = p.xpath(".//w:t", namespaces=_NSMAP)
                    if not ts:
                        continue
                    texts = [(t.text or "") for t in ts]
                    # Find month token position.
                    mi = None
                    for i, txt in enumerate(texts):
                        if txt in months:
                            mi = i
                            break
                    if mi is None:
                        continue

                    # Try to locate day and suffix immediately before month.
                    if mi - 2 < 0:
                        continue
                    day_tok = texts[mi - 2]
                    suf_tok = texts[mi - 1]
                    if not re.fullmatch(r"\d{1,2}", day_tok):
                        continue
                    if suf_tok not in {"st", "nd", "rd", "th"}:
                        continue

                    # Year tokens: after month there may be " 202" + "6" or " 2026"
                    y1i = mi + 1
                    if y1i >= len(texts):
                        continue
                    y1 = texts[y1i]
                    y2i = mi + 2 if (mi + 2) < len(texts) else None
                    y2 = texts[y2i] if y2i is not None else ""

                    # Apply replacements
                    ts[mi - 2].text = day_s
                    ts[mi - 1].text = suf
                    ts[mi].text = mon
                    local_replaced += 3

                    # Year replacement strategies
                    if re.fullmatch(r"\s*\d{4}", y1):
                        # Single token year with optional leading space
                        lead = " " if y1.startswith(" ") else ""
                        ts[y1i].text = lead + year
                        local_replaced += 1
                    elif re.fullmatch(r"\s*\d{3}", y1) and re.fullmatch(r"\d", y2):
                        lead = " " if y1.startswith(" ") else ""
                        ts[y1i].text = lead + year[:3]
                        ts[y2i].text = year[3]  # type: ignore[index]
                        local_replaced += 2
                    elif re.fullmatch(r"\s*\d{3}", y1):
                        lead = " " if y1.startswith(" ") else ""
                        ts[y1i].text = lead + year[:3]
                        local_replaced += 1

                    # Only patch the first matching paragraph per file.
                    break

                if local_replaced:
                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=None)
                    replaced_total += local_replaced
                    touched.append(item.filename)

            zout.writestr(item, data)

    return out_buf.getvalue(), PatchResult(replaced=replaced_total, files_touched=tuple(touched))

