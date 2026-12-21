"""Modular guards for numbered/bulleted lists and justified prose blocks with soft breaks."""

import copy
import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional


_LIST_ITEM_RE = re.compile(
    r"^\s*(?:\d{1,3}[.)]|[ivxlcdmIVXLCDM]{1,5}[.)]|\(\d{1,3}\)|\([a-zA-Z]\)|[a-zA-Z][.)]|[\u2022\u2023\u25e6\-\u2013\u2014])\s+\S"
)
_HEADING_SKIP = ("chapter", "head", "toc", "title", "author", "caption", "verso", "copyright", "index")


def _ln(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def is_numbered_or_bullet_list(lines: List[str]) -> bool:
    """True if lines form a numbered/bulleted list rather than verse poetry."""
    clean = [ln.strip() for ln in lines if ln and ln.strip()]
    if len(clean) < 2:
        return False
    hits = sum(1 for ln in clean if _LIST_ITEM_RE.match(ln))
    return hits >= 2 and (hits * 10 >= len(clean) * 6)


def is_verse_lines(lines: List[str], min_lines: int = 2) -> bool:
    """True only for genuine verse/poetry lines (never numbered lists or full-width prose)."""
    clean = [ln.strip() for ln in lines if ln and ln.strip()]
    if len(clean) < min_lines or is_numbered_or_bullet_list(clean):
        return False
    short = [ln for ln in clean if len(ln) < 60]
    long_ = [ln for ln in clean if len(ln) > 80]
    return not long_ and len(short) == len(clean)


def _seg_text(csrs: List[ET.Element]) -> str:
    return "".join(
        cc.text or ""
        for csr in csrs
        for cc in csr.iter()
        if _ln(cc.tag) == "Content"
    )


def _split_csrs_at_soft_breaks(csrs: List[ET.Element]) -> List[List[ET.Element]]:
    """Split a list of CharacterStyleRange nodes into segments separated by U+2028 soft line breaks."""
    segments: List[List[ET.Element]] = [[]]
    for csr in csrs:
        if _ln(csr.tag) != "CharacterStyleRange":
            segments[-1].append(csr)
            continue
        props = [copy.deepcopy(c) for c in csr if _ln(c.tag) == "Properties"]
        base_attrs = dict(csr.attrib)
        cur_csr = ET.Element(csr.tag, base_attrs)
        for pr in props:
            cur_csr.append(copy.deepcopy(pr))

        for child in list(csr):
            if _ln(child.tag) == "Properties":
                continue
            if _ln(child.tag) == "Content" and child.text and "\u2028" in child.text:
                parts = child.text.split("\u2028")
                for idx, part in enumerate(parts):
                    if part:
                        ce = ET.SubElement(cur_csr, child.tag, dict(child.attrib))
                        ce.text = part
                    if idx < len(parts) - 1:
                        if len(cur_csr) > len(props):
                            segments[-1].append(cur_csr)
                        segments.append([])
                        cur_csr = ET.Element(csr.tag, base_attrs)
                        for pr in props:
                            cur_csr.append(copy.deepcopy(pr))
            else:
                cur_csr.append(copy.deepcopy(child))
        if len(cur_csr) > len(props):
            segments[-1].append(cur_csr)
    return [seg for seg in segments if _seg_text(seg).strip()]


def split_prose_soft_breaks_in_story(story_root: ET.Element) -> bool:
    """Split multi-paragraph prose blocks packed with U+2028 into real Br paragraphs.

    Converts packed letter/blockquote paragraphs (which mix short header/dateline
    lines and long justified prose sentences using U+2028) into individual
    ParagraphStyleRange elements so prose stays cleanly justified without stretching
    preceding short lines. Genuine verse/poetry blocks are left untouched.
    """
    parent_map: Dict[ET.Element, ET.Element] = {c: p for p in story_root.iter() for c in p}
    changed = False

    for psr in list(story_root.iter()):
        if _ln(psr.tag) != "ParagraphStyleRange":
            continue
        style = psr.attrib.get("AppliedParagraphStyle", "")
        style_l = style.lower()
        if any(k in style_l for k in _HEADING_SKIP):
            continue
        if any(_ln(c.tag) in ("Table", "Rectangle", "Image") for c in psr.iter()):
            continue

        txt = "".join(c.text or "" for c in psr.iter() if _ln(c.tag) == "Content")
        if "\u2028" not in txt:
            continue
        lines = [ln.strip() for ln in txt.split("\u2028") if ln.strip()]
        if len(lines) < 2 or is_verse_lines(lines, min_lines=2) or is_numbered_or_bullet_list(lines):
            continue
        # Only split when at least one segment is real multi-word prose (>= 80 chars)
        if max(len(ln) for ln in lines) < 80:
            continue

        parent = parent_map.get(psr)
        if parent is None:
            continue
        csrs = [c for c in list(psr) if _ln(c.tag) == "CharacterStyleRange"]
        segs = _split_csrs_at_soft_breaks(csrs)
        if len(segs) < 2:
            continue

        idx = list(parent).index(psr)
        base_attrib = dict(psr.attrib)
        for offset, seg in enumerate(segs):
            seg_txt = _seg_text(seg).strip()
            new_psr = ET.Element(psr.tag, dict(base_attrib))
            for node in seg:
                new_psr.append(node)
            has_br = any(_ln(ch.tag) == "Br" for node in seg for ch in node.iter())
            if not has_br:
                brc = ET.SubElement(new_psr, "CharacterStyleRange", {
                    "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]"
                })
                ET.SubElement(brc, "Br")
            is_short_line = len(seg_txt) < 55 and not re.search(r"\s{1}.{45,}", seg_txt)
            if base_attrib.get("Justification") in ("CenterAlign", "RightAlign"):
                pass
            elif is_short_line:
                new_psr.set("Justification", "LeftAlign")
            else:
                new_psr.set("Justification", "LeftJustified")
            new_psr.set("FirstLineIndent", "0" if ("quote" in style_l or is_short_line) else base_attrib.get("FirstLineIndent", "0"))
            parent.insert(idx + offset, new_psr)
            parent_map[new_psr] = parent
        parent.remove(psr)
        changed = True
    return changed
