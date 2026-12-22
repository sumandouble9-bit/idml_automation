"""Paragraph Spacing Manager.

Enforces standard normal paragraph spacing across all body and block/quote styles:
- SpaceBefore: 1.5 pt
- SpaceAfter: 3.0 pt

Normalizes baseline-to-baseline distance to standard 16.50 pt (net blank gap: 6.85 pt)
by updating paragraph style definitions in Resources/Styles.xml and trimming redundant
trailing <Br /> line breaks on body/block paragraphs, while preserving all existing
elements, paragraph structure, alignment, indents, and front-matter layout.
"""

import os
import shutil
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union


def _lname(tag: str) -> str:
    """Return local XML tag name without namespace."""
    return tag.rsplit("}", 1)[-1]


# Styles that represent standard prose / body text and block quotes
TARGET_STYLE_KEYWORDS = (
    "body_text",
    "normal",
    "copybody",
    "noindent",
    "noindentj",
    "noindent1",
    "bodytext_noendent",
    "bodytext_noendent",
    "block",
    "quote",
    "verse",
    "poem",
    "extract",
)

# Styles to explicitly exclude (headings, front-matter titles, captions, etc.)
EXCLUDED_STYLE_KEYWORDS = (
    "chapter",
    "sub-heading",
    "heading",
    "head",
    "title",
    "toc",
    "author",
    "caption",
    "verso",
    "copyright",
    "index",
    "folio",
    "running",
    "doublenine",
    "about_the_auth",
)

DEFAULT_SPACE_BEFORE = "1.5"
DEFAULT_SPACE_AFTER = "3"


def is_target_paragraph_style(style_name: str) -> bool:
    """Return True if style_name is a body or block/quote style."""
    s_lower = style_name.lower().replace("paragraphstyle/", "")
    if any(ex in s_lower for ex in EXCLUDED_STYLE_KEYWORDS):
        return False
    return any(k in s_lower for k in TARGET_STYLE_KEYWORDS)


def get_normal_spacing(styles_root: ET.Element) -> Tuple[str, str]:
    """Detect standard body text spacing from the document, falling back to defaults."""
    sb = None
    sa = None
    for ps in styles_root.iter():
        if _lname(ps.tag) != "ParagraphStyle":
            continue
        sid = ps.attrib.get("Self", ps.attrib.get("Name", ""))
        s_lower = sid.lower().replace("paragraphstyle/", "")
        if s_lower in ("body_text", "normal"):
            ps_sb = ps.attrib.get("SpaceBefore")
            ps_sa = ps.attrib.get("SpaceAfter")
            if ps_sb is not None and ps_sb != "None":
                sb = ps_sb
            if ps_sa is not None and ps_sa != "None":
                sa = ps_sa
            if sb and sa:
                break
    return (sb or DEFAULT_SPACE_BEFORE, sa or DEFAULT_SPACE_AFTER)


def apply_spacing_to_styles(styles_root: ET.Element, space_before: str, space_after: str) -> int:
    """Update SpaceBefore and SpaceAfter on all target styles in Styles.xml."""
    updated = 0
    for ps in styles_root.iter():
        if _lname(ps.tag) != "ParagraphStyle":
            continue
        sid = ps.attrib.get("Self", ps.attrib.get("Name", ""))
        if is_target_paragraph_style(sid):
            changed = False
            if ps.attrib.get("SpaceBefore") != space_before:
                ps.set("SpaceBefore", space_before)
                changed = True
            if ps.attrib.get("SpaceAfter") != space_after:
                ps.set("SpaceAfter", space_after)
                changed = True
            if changed:
                updated += 1
    return updated


def normalize_trailing_breaks(psr: ET.Element) -> int:
    """If a body or block paragraph ends with multiple trailing <Br /> line breaks,

    trims extra breaks so exactly one closing <Br /> remains. This ensures the
    inter-paragraph distance matches the standard normal 16.50 pt (6.85 pt gap)
    without merging paragraphs or altering front-matter spacers.
    """
    style = psr.attrib.get("AppliedParagraphStyle", "")
    if not is_target_paragraph_style(style):
        return 0

    txt = "".join(c.text or "" for c in psr.iter() if _lname(c.tag) == "Content").strip()
    if not txt:
        # Never touch empty paragraphs or spacers
        return 0

    # Collect Content and Br elements in document order
    nodes = []
    for elem in psr.iter():
        t = _lname(elem.tag)
        if t == "Content":
            nodes.append(("Content", elem, (elem.text or "").strip()))
        elif t == "Br":
            nodes.append(("Br", elem, ""))

    trailing_brs = []
    for kind, elem, text in reversed(nodes):
        if kind == "Br":
            trailing_brs.append(elem)
        elif kind == "Content" and text:
            break

    # If there are 2 or more trailing Brs at the end, remove the extra ones (keep 1)
    removed = 0
    if len(trailing_brs) > 1:
        for br_to_remove in trailing_brs[:-1]:
            for parent in psr.iter():
                if br_to_remove in list(parent):
                    try:
                        parent.remove(br_to_remove)
                        removed += 1
                        break
                    except ValueError:
                        pass
    return removed


def _collapse_consecutive_internal_brs(psr: ET.Element) -> int:
    """Collapse consecutive blank <Br /> breaks inside a body/block ParagraphStyleRange."""
    removed = 0
    for csr in list(psr):
        if _lname(csr.tag) != "CharacterStyleRange":
            continue
        prev_was_br = False
        for k in list(csr):
            t = _lname(k.tag)
            if t == "Properties":
                continue
            if t == "Br":
                if prev_was_br:
                    csr.remove(k)
                    removed += 1
                else:
                    prev_was_br = True
            elif t == "Content":
                clean_t = (k.text or "").replace("\u2028", "").replace("\ufeff", "").replace("\xa0", "").strip()
                if clean_t:
                    prev_was_br = False
    return removed


def _remove_empty_body_spacer_psrs(story_root: ET.Element) -> int:
    """Remove stray blank spacer PSRs sitting strictly between normal prose paragraphs."""
    removed = 0
    for parent in [el for el in story_root.iter() if any(_lname(c.tag) == "ParagraphStyleRange" for c in list(el))]:
        children = list(parent)
        to_drop = []
        for idx, ch in enumerate(children):
            if _lname(ch.tag) != "ParagraphStyleRange":
                continue
            if _is_protected_post_table_psr(ch):
                continue
            st = ch.attrib.get("AppliedParagraphStyle", "")
            if not is_target_paragraph_style(st):
                continue
            # Require immediate non-empty body neighbors before and after so headings/front-matter spacers stay safe.
            prev_p = next((children[j] for j in range(idx - 1, -1, -1) if _lname(children[j].tag) == "ParagraphStyleRange"), None)
            next_p = next((children[j] for j in range(idx + 1, len(children)) if _lname(children[j].tag) == "ParagraphStyleRange"), None)
            if prev_p is None or next_p is None:
                continue
            prev_st = prev_p.attrib.get("AppliedParagraphStyle", "")
            next_st = next_p.attrib.get("AppliedParagraphStyle", "")
            if not (is_target_paragraph_style(prev_st) and is_target_paragraph_style(next_st)):
                continue
            prev_txt = "".join(c.text or "" for c in prev_p.iter() if _lname(c.tag) == "Content").strip()
            next_txt = "".join(c.text or "" for c in next_p.iter() if _lname(c.tag) == "Content").strip()
            if not (prev_txt and next_txt) or _is_protected_post_table_psr(next_p) and (next_p.attrib.get("StartParagraph") in ("NextPage", "NextOddPage", "NextColumn")):
                continue
            if len(next_txt) <= 60 and next_txt.isupper():
                continue
            if any(_lname(e.tag) == "Table" for e in prev_p.iter()) or any(_lname(e.tag) == "Table" for e in next_p.iter()):
                continue
            to_drop.append(ch)
        for ch in to_drop:
            try:
                parent.remove(ch)
                removed += 1
            except ValueError:
                pass
    return removed


def apply_spacing_to_stories(story_root: ET.Element, space_before: str, space_after: str) -> Tuple[int, int]:
    """Update inline SpaceBefore/SpaceAfter overrides and trim redundant trailing breaks.

    Returns:
        (overrides_updated, trailing_breaks_trimmed)
    """
    overrides_updated = 0
    breaks_trimmed = _remove_empty_body_spacer_psrs(story_root)

    for psr in story_root.findall(".//ParagraphStyleRange"):
        style = psr.attrib.get("AppliedParagraphStyle", "")
        if is_target_paragraph_style(style):
            changed = False
            if "SpaceBefore" in psr.attrib and psr.attrib["SpaceBefore"] != space_before:
                psr.set("SpaceBefore", space_before)
                changed = True
            if "SpaceAfter" in psr.attrib and psr.attrib["SpaceAfter"] != space_after:
                psr.set("SpaceAfter", space_after)
                changed = True
            if changed:
                overrides_updated += 1

            # Trim redundant trailing and consecutive internal Brs on content paragraphs
            b_rem = normalize_trailing_breaks(psr) + _collapse_consecutive_internal_brs(psr)
            if b_rem > 0:
                breaks_trimmed += b_rem

    return overrides_updated, breaks_trimmed


def _has_non_ws_after_table_or_obj(elem: ET.Element) -> bool:
    """True if elem holds real non-whitespace text, a table, graphic, or footnote."""
    for e in elem.iter():
        t = _lname(e.tag)
        if t in ("Table", "Rectangle", "Image", "Footnote", "Note", "GraphicLine", "Polygon", "Oval"):
            return True
        if t == "Content" and (e.text or "").replace("\u2028", "").replace("\ufeff", "").replace("\xa0", "").strip():
            return True
    return False


def _is_protected_post_table_psr(psr: ET.Element) -> bool:
    """True if psr must never be removed (chapter/page break, heading, spacer, or object)."""
    if psr.attrib.get("StartParagraph") in ("NextPage", "NextOddPage", "NextColumn"):
        return True
    if psr.attrib.get("BlankPageSpacer") == "true" or psr.attrib.get("BlankPageProtected") == "true":
        return True
    st = (psr.attrib.get("AppliedParagraphStyle", "") or "").lower()
    if any(k in st for k in EXCLUDED_STYLE_KEYWORDS) or "spacer" in st or "blank" in st:
        return True
    return _has_non_ws_after_table_or_obj(psr)


def _collapse_post_table_brs_in_psr(psr: ET.Element) -> Tuple[bool, int]:
    """Return (ends_with_br_after_table, extra_brs_removed) for a table-hosting PSR."""
    last_tbl_csr = -1
    last_tbl_k = -1
    csrs = [c for c in list(psr) if _lname(c.tag) == "CharacterStyleRange"]
    for ci, csr in enumerate(csrs):
        for ki, k in enumerate(list(csr)):
            if _lname(k.tag) == "Table":
                last_tbl_csr, last_tbl_k = ci, ki
    if last_tbl_csr < 0:
        return False, 0

    after_brs = []
    for ci in range(last_tbl_csr, len(csrs)):
        csr = csrs[ci]
        start_k = (last_tbl_k + 1) if ci == last_tbl_csr else 0
        kids = list(csr)
        for ki in range(start_k, len(kids)):
            k = kids[ki]
            t = _lname(k.tag)
            if t == "Properties":
                continue
            if t == "Br":
                after_brs.append((csr, k))
            elif t == "Content" and not (k.text or "").replace("\u2028", "").replace("\ufeff", "").replace("\xa0", "").strip():
                continue
            else:
                return False, 0

    removed = 0
    if len(after_brs) > 1:
        for csr, br in after_brs[:-1]:
            try:
                csr.remove(br)
                removed += 1
            except ValueError:
                pass
    return len(after_brs) >= 1, removed


def _strip_leading_brs_in_psr(psr: ET.Element) -> int:
    """Remove leading <Br /> (and blank separator <Content>) before the first real content."""
    removed = 0
    for csr in list(psr):
        if _lname(csr.tag) != "CharacterStyleRange":
            continue
        kids = list(csr)
        stop = False
        for k in kids:
            t = _lname(k.tag)
            if t == "Properties":
                continue
            if t == "Br":
                csr.remove(k)
                removed += 1
            elif t == "Content" and not (k.text or "").replace("\u2028", "").replace("\ufeff", "").replace("\xa0", "").strip():
                csr.remove(k)
                removed += 1
            else:
                stop = True
                break
        if len([x for x in list(csr) if _lname(x.tag) != "Properties"]) == 0:
            try:
                psr.remove(csr)
            except ValueError:
                pass
        if stop:
            break
    return removed


def normalize_table_post_gaps_in_story(
    story_root: ET.Element,
    space_before: str = DEFAULT_SPACE_BEFORE,
    space_after: str = DEFAULT_SPACE_AFTER,
) -> Tuple[int, int]:
    """Remove extra blank lines after text tables and match SpaceAfter to normal paragraph gap.

    Returns:
        (gaps_trimmed, table_spacings_updated)
    """
    gaps_trimmed = 0
    tables_updated = 0
    norm_gap = f"{float(space_before) + float(space_after):g}"

    # Inspect direct sibling sequences under Story or XML wrapper elements.
    parents = [el for el in story_root.iter() if any(_lname(c.tag) == "ParagraphStyleRange" for c in list(el))]
    for parent in parents:
        children = list(parent)
        to_remove = set()
        for idx, ch in enumerate(children):
            if id(ch) in to_remove or _lname(ch.tag) != "ParagraphStyleRange":
                continue
            tables = [
                e for e in ch.iter()
                if _lname(e.tag) == "Table"
                and not any(_lname(d.tag) in ("Rectangle", "Image") for d in e.iter())
            ]
            if not tables:
                continue

            ends_br, extra_in_psr = _collapse_post_table_brs_in_psr(ch)
            gaps_trimmed += extra_in_psr

            next_real_psr = None
            if ends_br:
                j = idx + 1
                while j < len(children):
                    nxt = children[j]
                    j += 1
                    if _lname(nxt.tag) != "ParagraphStyleRange":
                        break
                    if not _is_protected_post_table_psr(nxt):
                        to_remove.add(id(nxt))
                        gaps_trimmed += 1
                        continue
                    # Protected empty spacer -> stop without altering it
                    if not _has_non_ws_after_table_or_obj(nxt):
                        break
                    # Real content PSR right after table: strip leading <Br /> if non-heading
                    nxt_style = (nxt.attrib.get("AppliedParagraphStyle", "") or "").lower()
                    if (
                        nxt.attrib.get("StartParagraph") not in ("NextPage", "NextOddPage", "NextColumn")
                        and not any(k in nxt_style for k in EXCLUDED_STYLE_KEYWORDS)
                    ):
                        gaps_trimmed += _strip_leading_brs_in_psr(nxt)
                    next_real_psr = nxt
                    break

            # Align Table SpaceAfter with normal paragraph gap (SpaceBefore + SpaceAfter)
            target_after = space_after if (
                next_real_psr is not None
                and is_target_paragraph_style(next_real_psr.attrib.get("AppliedParagraphStyle", ""))
            ) else norm_gap
            for tb in tables:
                if tb.attrib.get("SpaceAfter") != target_after:
                    tb.set("SpaceAfter", target_after)
                    tables_updated += 1
            if ends_br and ch.attrib.get("SpaceAfter") != "0":
                # Only zero SpaceAfter on table-only paragraphs (no text before table)
                has_pre_text = False
                for e in ch.iter():
                    if _lname(e.tag) == "Table":
                        break
                    if _lname(e.tag) == "Content" and (e.text or "").strip():
                        has_pre_text = True
                        break
                if not has_pre_text:
                    ch.set("SpaceAfter", "0")
                    tables_updated += 1

        if to_remove:
            for ch in list(parent):
                if id(ch) in to_remove:
                    parent.remove(ch)

    return gaps_trimmed, tables_updated


def normalize_table_post_gaps(idml_path: Union[str, Path]) -> Dict[str, Union[int, str]]:
    """Normalize vertical gaps immediately after text tables in an IDML file to match normal paragraphs."""
    idml_path = Path(idml_path)
    if not idml_path.exists():
        raise FileNotFoundError(f"IDML not found: {idml_path}")

    total_gaps_trimmed = 0
    total_tables_updated = 0
    sb, sa = DEFAULT_SPACE_BEFORE, DEFAULT_SPACE_AFTER
    temp_dir = Path(tempfile.mkdtemp(prefix="idml_tbl_gap_"))

    try:
        with zipfile.ZipFile(idml_path, "r") as zin:
            zin.extractall(temp_dir)

        styles_file = temp_dir / "Resources" / "Styles.xml"
        if styles_file.exists():
            s_root = ET.parse(styles_file).getroot()
            sb, sa = get_normal_spacing(s_root)

        stories_dir = temp_dir / "Stories"
        if stories_dir.exists():
            for sf in stories_dir.glob("Story_*.xml"):
                st_tree = ET.parse(sf)
                st_root = st_tree.getroot()
                gt, tu = normalize_table_post_gaps_in_story(st_root, sb, sa)
                if gt > 0 or tu > 0:
                    st_tree.write(sf, encoding="utf-8", xml_declaration=True)
                    total_gaps_trimmed += gt
                    total_tables_updated += tu

        if total_gaps_trimmed > 0 or total_tables_updated > 0:
            temp_zip = temp_dir.parent / f"{idml_path.stem}_tbl_gap_fixed.zip"
            with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                mimetype_file = temp_dir / "mimetype"
                if mimetype_file.exists():
                    zout.write(mimetype_file, "mimetype", compress_type=zipfile.ZIP_STORED)
                for root_dir, _, files in os.walk(temp_dir):
                    for file in files:
                        full_p = Path(root_dir) / file
                        arcname = full_p.relative_to(temp_dir).as_posix()
                        if arcname == "mimetype":
                            continue
                        zout.write(full_p, arcname)
            shutil.move(str(temp_zip), str(idml_path))
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return {
        "gaps_trimmed": total_gaps_trimmed,
        "tables_updated": total_tables_updated,
        "space_before": sb,
        "space_after": sa,
    }


def apply_normal_paragraph_spacing(idml_path: Union[str, Path]) -> Dict[str, Union[int, str]]:
    """Apply standard normal paragraph spacing to an IDML file."""
    idml_path = Path(idml_path)
    if not idml_path.exists():
        raise FileNotFoundError(f"IDML not found: {idml_path}")

    styles_updated = 0
    total_overrides = 0
    total_breaks_trimmed = 0
    temp_dir = Path(tempfile.mkdtemp(prefix="idml_para_spc_"))

    try:
        with zipfile.ZipFile(idml_path, "r") as zin:
            zin.extractall(temp_dir)

        # 1. Update Styles.xml
        styles_file = temp_dir / "Resources" / "Styles.xml"
        sb, sa = DEFAULT_SPACE_BEFORE, DEFAULT_SPACE_AFTER
        if styles_file.exists():
            s_tree = ET.parse(styles_file)
            s_root = s_tree.getroot()
            sb, sa = get_normal_spacing(s_root)
            styles_updated = apply_spacing_to_styles(s_root, sb, sa)
            if styles_updated > 0:
                s_tree.write(styles_file, encoding="utf-8", xml_declaration=True)

        # 2. Update Stories (pure attribute updates and redundant break trimming)
        stories_dir = temp_dir / "Stories"
        if stories_dir.exists():
            for sf in stories_dir.glob("Story_*.xml"):
                st_tree = ET.parse(sf)
                st_root = st_tree.getroot()
                ov, br = apply_spacing_to_stories(st_root, sb, sa)
                if ov > 0 or br > 0:
                    st_tree.write(sf, encoding="utf-8", xml_declaration=True)
                    total_overrides += ov
                    total_breaks_trimmed += br

        # 3. Re-pack IDML if any changes made
        if styles_updated > 0 or total_overrides > 0 or total_breaks_trimmed > 0:
            temp_zip = temp_dir.parent / f"{idml_path.stem}_spc_fixed.zip"
            with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                mimetype_file = temp_dir / "mimetype"
                if mimetype_file.exists():
                    zout.write(mimetype_file, "mimetype", compress_type=zipfile.ZIP_STORED)

                for root, _, files in os.walk(temp_dir):
                    for file in files:
                        full_p = Path(root) / file
                        arcname = full_p.relative_to(temp_dir).as_posix()
                        if arcname == "mimetype":
                            continue
                        zout.write(full_p, arcname)

            shutil.move(str(temp_zip), str(idml_path))

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return {
        "styles_updated": styles_updated,
        "story_overrides_updated": total_overrides,
        "breaks_trimmed": total_breaks_trimmed,
        "space_before": sb,
        "space_after": sa,
    }


def normalize_paragraph_spacing_batch(targets: Union[str, Path, List[Union[str, Path]]]) -> List[Tuple[Path, dict]]:
    """Apply standard normal paragraph spacing to multiple IDML files."""
    files: List[Path] = []
    if isinstance(targets, (str, Path)):
        p = Path(targets)
        if p.is_dir():
            files = sorted(p.glob("*.idml"))
        elif p.is_file() and p.suffix.lower() == ".idml":
            files = [p]
    else:
        for t in targets:
            tp = Path(t)
            if tp.is_file() and tp.suffix.lower() == ".idml":
                files.append(tp)
            elif tp.is_dir():
                files.extend(sorted(tp.glob("*.idml")))

    results = []
    for f in files:
        stats = apply_normal_paragraph_spacing(f)
        results.append((f, stats))
    return results
