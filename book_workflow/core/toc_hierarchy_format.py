"""Hierarchical TOC layout formatter: splits division labels above indented subtitles and keeps page numbers right-aligned."""

import copy
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_FRAME_WIDTH = 324.0
SUBTITLE_LEFT_INDENT = 18.0
RIGHT_INDENT_RESERVE = 36.0
PAGE_COL_RESERVE = 38.0
LABEL_SPACE_AFTER = "6"
ENTRY_SPACE_AFTER = "10"
DIVISION_SPACE_BEFORE = "20"
DIVISION_SPACE_AFTER = "6"
MAJOR_DIV_FONT_SIZE = "10.5"
ENTRY_FONT_SIZE = "9.65"

TOC_STYLE_KEYS = ("toc", "content_ch", "part_contents")

_DIV_KEYWORDS = (
    r"CHAPTER|CAP[ÍI]TULO|CAPITULO|"
    r"BOOK|LIBRO|"
    r"PART|PARTE|"
    r"APPENDIX|AP[ÉE]NDICE|APENDICE|"
    r"SECTION|SECCI[ÓO]N|SECCION|"
    r"VOLUME|VOLUMEN|TOMO|"
    r"DISCOURSE|DISCURSO|"
    r"ACT|ACTO|LESSON|LECTURE|LECCI[ÓO]N|LECCION|"
    r"SERMON|LETTER|CARTA|ESSAY|ENSAYO|CANTO|SCENE|ESCENA"
)
_NUMERALS = (
    r"[IVXLCDM]+|\d{1,3}|"
    r"FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|"
    r"ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|"
    r"PRIMER[OA]?|SEGUND[OA]|TERCER[OA]?|CUART[OA]|QUINT[OA]|"
    r"SEXT[OA]|S[ÉE]PTIM[OA]|SEPTIM[OA]|OCTAV[OA]|NOVEN[OA]|D[ÉE]CIM[OA]|DECIM[OA]"
)

DIVISION_SUBTITLE_RE = re.compile(
    rf"^\s*({_DIV_KEYWORDS})\s+({_NUMERALS})([.\u00ba\u00aa°:]?)"
    rf"(?:\s*[—–\-:]+\s*|\s+)(.+?)\s*$",
    re.I,
)

DIVISION_LABEL_ONLY_RE = re.compile(
    rf"^\s*(?:{_DIV_KEYWORDS})\s+(?:{_NUMERALS})[.\u00ba\u00aa°:]*\s*$",
    re.I,
)

_WIDE_CAPS = frozenset("MWQGOD")
_NARROW_CHARS = frozenset("iljtfrI1.,:;!'\"()[]|/\\- ")

_NUMBERING_ATTRS = (
    "BulletsAndNumberingListType",
    "NumberingContinue",
    "NumberingApplyRestartPolicy",
    "NumberingExpression",
    "NumberingStartAt",
)
_NUMBERING_PROP_TAGS = frozenset({"AppliedNumberingList", "NumberingCharacterStyle"})


def has_numbering_metadata(elem) -> bool:
    """Return True if an XML element carries Word-imported bullet/list numbering."""
    if any(attr in elem.attrib for attr in _NUMBERING_ATTRS):
        return True
    for child in elem:
        if _lname(child.tag) == "Properties":
            if any(_lname(sub.tag) in _NUMBERING_PROP_TAGS for sub in child):
                return True
    return False


def strip_numbering_metadata(elem) -> bool:
    """Remove Word-imported numbering attributes/properties so auto-tabs do not hijack TOC tab stops."""
    changed = False
    for attr in _NUMBERING_ATTRS:
        if attr in elem.attrib:
            del elem.attrib[attr]
            changed = True
    for child in elem:
        if _lname(child.tag) == "Properties":
            for sub in list(child):
                if _lname(sub.tag) in _NUMBERING_PROP_TAGS:
                    child.remove(sub)
                    changed = True
    return changed


def _lname(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _char_width(ch, font_size):
    """Conservative Palatino glyph width estimate in points (padded ~8% for wrapping safety)."""
    if ch in _NARROW_CHARS:
        return font_size * 0.34
    if ch in _WIDE_CAPS:
        return font_size * 0.84
    if ch.isupper():
        return font_size * 0.68
    if ch.isdigit():
        return font_size * 0.55
    return font_size * 0.50


def estimate_text_width(text, font_size=10.0):
    return sum(_char_width(ch, font_size) for ch in text)


def split_division_and_subtitle(title):
    """Split 'CHAPTER I. COUNTING' / 'BOOK II THE FALL' / 'PART I. INTRO' into (label, subtitle) or None."""
    clean = re.sub(r"[\u2028\r\n\s]+", " ", title or "").strip()
    m = DIVISION_SUBTITLE_RE.match(clean)
    if not m:
        return None
    kw, num, punct, subtitle = m.group(1), m.group(2), m.group(3), m.group(4).strip()
    if not subtitle:
        return None
    label = f"{kw} {num}{punct}".strip()
    return label, subtitle


_MAJOR_DIV_RE = re.compile(
    r"^\s*(?:(?:THE\s+)?(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|PRELIMINARY|FINAL)\s+)?"
    r"(?:VOLUME|VOLUMEN|TOMO|PART|PARTE|BOOK|LIBRO)(?:\s+|$|[.:—–-])",
    re.I,
)
_MINOR_DIV_RE = re.compile(
    r"^\s*(?:CHAPTER|CAP[ÍI]TULO|CAPITULO|SECTION|SECCI[ÓO]N|SECCION|"
    r"LESSON|LECTURE|LECCI[ÓO]N|LECCION|APPENDIX|AP[ÉE]NDICE|APENDICE)\b",
    re.I,
)


def is_major_division_label(text, style=""):
    """True only for top-level Volume/Part/Book TOC headings styled at 10.5pt Bold."""
    clean = re.sub(r"[\u2028\r\n\s]+", " ", text or "").strip()
    if _MINOR_DIV_RE.match(clean):
        return False
    if _MAJOR_DIV_RE.match(clean):
        return True
    sl = (style or "").lower()
    return ("content_ch" in sl or "part_contents" in sl) and bool(clean)


def is_division_label_only(text, style=""):
    """True when text is a standalone division/part heading (e.g. 'CHAPTER I.', 'BOOK I', 'PART II')."""
    sl = (style or "").lower()
    if "content_ch" in sl or "part_contents" in sl:
        return True
    clean = re.sub(r"[\u2028\r\n\s]+", " ", text or "").strip()
    return bool(DIVISION_LABEL_ONLY_RE.match(clean))


def _break_tokens(text):
    """Split text into wrappable tokens preserving hyphenated split points ('GLASS-' / 'BLOWING')."""
    tokens = []
    for word in text.split(" "):
        if not word:
            continue
        if "-" in word and len(word) > 6:
            parts = word.split("-")
            for idx, part in enumerate(parts):
                piece = (part + "-") if idx < len(parts) - 1 else part
                if piece:
                    tokens.append((piece, idx > 0))
        else:
            tokens.append((word, False))
    return tokens


def wrap_toc_title(title, page, left_indent=0.0, frame_width=DEFAULT_FRAME_WIDTH, font_size=10.0):
    """Cleanly wrap long TOC titles so the final line always leaves room on the right for dot leader + page."""
    clean = re.sub(r"[\u2028\r\n\s]+", " ", title or "").strip()
    if not clean or not page:
        return clean

    page_reserve = max(PAGE_COL_RESERVE, estimate_text_width(str(page).strip(), font_size) + 22.0)
    avail = max(120.0, frame_width - left_indent)
    wrap_w = max(100.0, avail - RIGHT_INDENT_RESERVE)
    tail_max_w = max(90.0, avail - page_reserve)

    if estimate_text_width(clean, font_size) <= tail_max_w:
        return clean

    tokens = _break_tokens(clean)
    lines = []
    cur = ""
    space_w = _char_width(" ", font_size)

    for tok, after_hyphen in tokens:
        if not cur:
            cur = tok
            continue
        candidate = (cur + tok) if (after_hyphen and cur.endswith("-")) else (cur + " " + tok)
        if estimate_text_width(candidate, font_size) <= wrap_w:
            cur = candidate
        else:
            lines.append(cur)
            cur = tok
    if cur:
        lines.append(cur)

    # Guard the final line: if its tail exceeds tail_max_w, move its last word(s) to a new line
    # so InDesign never pushes \t<page> onto the left margin.
    if lines and estimate_text_width(lines[-1], font_size) > tail_max_w:
        last = lines.pop()
        last_tokens = _break_tokens(last)
        split_at = len(last_tokens)
        prefix = ""
        for idx in range(len(last_tokens) - 1, 0, -1):
            cand_prefix = "".join(
                (t if (ah and i > 0 and last_tokens[i - 1][0].endswith("-")) else (" " + t if i > 0 else t))
                for i, (t, ah) in enumerate(last_tokens[:idx])
            )
            if estimate_text_width(cand_prefix, font_size) <= tail_max_w:
                split_at = idx
                prefix = cand_prefix
                break
        if 0 < split_at < len(last_tokens):
            tail = "".join(
                (t if (ah and i > 0 and last_tokens[split_at + i - 1][0].endswith("-")) else (" " + t if i > 0 else t))
                for i, (t, ah) in enumerate(last_tokens[split_at:])
            )
            lines.append(prefix)
            if tail:
                lines.append(tail)
        else:
            lines.append(last)

    # Only join with soft breaks where we actually had to force-break past InDesign's wrap width
    # (for multi-line tails or borderline single lines); let lines inside wrap_w flow smoothly.
    if len(lines) <= 1:
        return clean
    if len(lines) == 2 and estimate_text_width(lines[0], font_size) <= wrap_w:
        # Insert soft break only if the last line needed protection or single-line exceeded tail_max_w
        return "\u2028".join(lines)
    return "\u2028".join(lines)


def detect_frame_width_from_dir(extracted_dir: Path) -> float:
    """Detect the primary body/TOC text frame width from Spreads XML, defaulting to 324.0 pt."""
    spreads_dir = Path(extracted_dir) / "Spreads"
    if not spreads_dir.is_dir():
        return DEFAULT_FRAME_WIDTH
    for sp in sorted(spreads_dir.glob("Spread_*.xml")):
        try:
            root = ET.parse(sp).getroot()
            for tf in root.iter():
                if _lname(tf.tag) != "TextFrame":
                    continue
                pts = [p for p in tf.iter() if _lname(p.tag) == "PathPointType"]
                if len(pts) >= 3:
                    xs = [float(p.attrib["Anchor"].split()[0]) for p in pts if "Anchor" in p.attrib]
                    if xs:
                        w = round(max(xs) - min(xs), 2)
                        if 180.0 <= w <= 600.0:
                            return w
        except Exception:
            pass
    return DEFAULT_FRAME_WIDTH


def detect_frame_width_from_zip(zin: zipfile.ZipFile) -> float:
    """Detect the primary text frame width from an open IDML ZipFile, defaulting to 324.0 pt."""
    for name in sorted(zin.namelist()):
        if name.startswith("Spreads/Spread_") and name.endswith(".xml"):
            try:
                root = ET.fromstring(zin.read(name))
                for tf in root.iter():
                    if _lname(tf.tag) != "TextFrame":
                        continue
                    pts = [p for p in tf.iter() if _lname(p.tag) == "PathPointType"]
                    if len(pts) >= 3:
                        xs = [float(p.attrib["Anchor"].split()[0]) for p in pts if "Anchor" in p.attrib]
                        if xs:
                            w = round(max(xs) - min(xs), 2)
                            if 180.0 <= w <= 600.0:
                                return w
            except Exception:
                pass
    return DEFAULT_FRAME_WIDTH


def ensure_toc_tab_styles(styles_root, frame_width=DEFAULT_FRAME_WIDTH):
    """Ensure ParagraphStyle/toc_normaltext has a RightAlign dot-leader tab at frame_width."""
    changed = False
    pos_str = str(int(frame_width) if float(frame_width).is_integer() else round(frame_width, 2))
    for ps in styles_root.iter():
        if _lname(ps.tag) != "ParagraphStyle":
            continue
        self_id = ps.attrib.get("Self", "")
        if self_id not in (
            "ParagraphStyle/toc_normaltext",
            "ParagraphStyle/toc_bold",
            "ParagraphStyle/content_ch",
            "ParagraphStyle/part_contents_text",
        ):
            continue
        if strip_numbering_metadata(ps):
            changed = True
        if self_id in ("ParagraphStyle/content_ch", "ParagraphStyle/part_contents_text"):
            if ps.attrib.get("SpaceBefore") != DIVISION_SPACE_BEFORE:
                ps.set("SpaceBefore", DIVISION_SPACE_BEFORE)
                changed = True
            if ps.attrib.get("SpaceAfter") != DIVISION_SPACE_AFTER:
                ps.set("SpaceAfter", DIVISION_SPACE_AFTER)
                changed = True
            if ps.attrib.get("PointSize") != MAJOR_DIV_FONT_SIZE:
                ps.set("PointSize", MAJOR_DIV_FONT_SIZE)
                changed = True
            if ps.attrib.get("FontStyle") != "Bold":
                ps.set("FontStyle", "Bold")
                changed = True
            continue
        if self_id == "ParagraphStyle/toc_bold":
            if ps.attrib.get("FontStyle") != "Regular":
                ps.set("FontStyle", "Regular")
                changed = True
            if ps.attrib.get("PointSize") != ENTRY_FONT_SIZE:
                ps.set("PointSize", ENTRY_FONT_SIZE)
                changed = True
            if ps.attrib.get("SpaceAfter") != ENTRY_SPACE_AFTER:
                ps.set("SpaceAfter", ENTRY_SPACE_AFTER)
                changed = True
            continue
        if self_id != "ParagraphStyle/toc_normaltext":
            continue
        if ps.attrib.get("PointSize") != ENTRY_FONT_SIZE:
            ps.set("PointSize", ENTRY_FONT_SIZE)
            changed = True
        if ps.attrib.get("FontStyle") != "Regular":
            ps.set("FontStyle", "Regular")
            changed = True
        if ps.attrib.get("SpaceBefore") != "0":
            ps.set("SpaceBefore", "0")
            changed = True
        if ps.attrib.get("SpaceAfter") != ENTRY_SPACE_AFTER:
            ps.set("SpaceAfter", ENTRY_SPACE_AFTER)
            changed = True
        if ps.attrib.get("Hyphenation", "true").lower() != "false":
            ps.set("Hyphenation", "false")
            changed = True
        props = next((c for c in ps if _lname(c.tag) == "Properties"), None)
        if props is None:
            props = ET.Element(ps.tag.replace("ParagraphStyle", "Properties"))
            ps.insert(0, props)
            changed = True
        tl = next((c for c in props if _lname(c.tag) == "TabList"), None)
        if tl is None:
            tl = ET.Element(props.tag.replace("Properties", "TabList"))
            tl.set("type", "list")
            props.append(tl)
            changed = True
        desired = [("RightAlign", ".", ".", pos_str)]
        cur_items = [
            tuple((next((c.text for c in li if _lname(c.tag) == k), "") for k in ("Alignment", "AlignmentCharacter", "Leader", "Position")))
            for li in tl
            if _lname(li.tag) == "ListItem"
        ]
        if cur_items != desired:
            for c in list(tl):
                tl.remove(c)
            li = ET.Element("ListItem", {"type": "record"})
            al = ET.SubElement(li, "Alignment", {"type": "enumeration"})
            al.text = "RightAlign"
            ac = ET.SubElement(li, "AlignmentCharacter", {"type": "string"})
            ac.text = "."
            lead = ET.SubElement(li, "Leader", {"type": "string"})
            lead.text = "."
            pos = ET.SubElement(li, "Position", {"type": "unit"})
            pos.text = pos_str
            tl.append(li)
            changed = True
    return changed


def _is_toc_entry_psr(psr):
    style = psr.attrib.get("AppliedParagraphStyle", "").lower()
    return ("toc_" in style or "toc/" in style or "content_ch" in style or "part_contents" in style)


def _has_hyperlink_source(psr):
    return any(_lname(e.tag) == "HyperlinkTextSource" for e in psr.iter())


def _extract_psr_lines_with_sample(psr):
    """Split one PSR into [(line_text, sample_csr_attrib, sample_props)] at <Br /> / '\\r'."""
    lines = []
    cur_chunks = []
    sample_csr = None

    def _csr_meta(csr):
        attr = dict(csr.attrib)
        props = next((copy.deepcopy(c) for c in csr if _lname(c.tag) == "Properties"), None)
        return attr, props

    for csr in list(psr):
        if _lname(csr.tag) != "CharacterStyleRange":
            continue
        meta = _csr_meta(csr)
        for child in list(csr):
            tag = _lname(child.tag)
            if tag == "Properties":
                continue
            if tag == "Content":
                txt = child.text or ""
                if "\r" in txt:
                    parts = txt.split("\r")
                    for idx, part in enumerate(parts):
                        if part:
                            if sample_csr is None:
                                sample_csr = meta
                            cur_chunks.append(part)
                        if idx < len(parts) - 1:
                            lines.append(("".join(cur_chunks), sample_csr or meta))
                            cur_chunks = []
                            sample_csr = None
                elif txt:
                    if sample_csr is None:
                        sample_csr = meta
                    cur_chunks.append(txt)
            elif tag == "Br":
                lines.append(("".join(cur_chunks), sample_csr or meta))
                cur_chunks = []
                sample_csr = None

    if cur_chunks:
        lines.append(("".join(cur_chunks), sample_csr))
    return lines


def _build_toc_psr(text, base_psr_attrib, sample_meta, left_indent, right_indent, last_line_indent, space_after, keep_with_next=False, remove_tab_override=True, space_before="0", force_bold=False, point_size=None):
    """Construct a clean single-paragraph TOC ParagraphStyleRange."""
    attrib = dict(base_psr_attrib)
    attrib.pop("ParagraphBreakType", None)
    for attr in _NUMBERING_ATTRS:
        attrib.pop(attr, None)
    attrib["Justification"] = "LeftAlign"
    attrib["Hyphenation"] = "false"
    attrib["FirstLineIndent"] = "0"
    attrib["LeftIndent"] = str(int(left_indent) if float(left_indent).is_integer() else round(left_indent, 2))
    attrib["RightIndent"] = str(int(right_indent) if float(right_indent).is_integer() else round(right_indent, 2))
    attrib["LastLineIndent"] = str(int(last_line_indent) if float(last_line_indent).is_integer() else round(last_line_indent, 2))
    attrib["SpaceBefore"] = str(space_before)
    attrib["SpaceAfter"] = str(space_after)
    if keep_with_next:
        attrib["KeepWithNext"] = "1"
    else:
        attrib.pop("KeepWithNext", None)

    psr = ET.Element("ParagraphStyleRange", attrib)
    csr_attrib, csr_props = sample_meta if sample_meta else ({}, None)
    clean_csr_attrib = dict(csr_attrib) if csr_attrib else {}
    clean_csr_attrib["AppliedCharacterStyle"] = r"CharacterStyle/$ID/[No character style]"
    clean_csr_attrib.pop("ParagraphBreakType", None)
    if force_bold:
        clean_csr_attrib["FontStyle"] = "Bold"
        clean_csr_attrib["PointSize"] = str(point_size or MAJOR_DIV_FONT_SIZE)
    else:
        clean_csr_attrib["FontStyle"] = "Regular"
        clean_csr_attrib["PointSize"] = str(point_size or ENTRY_FONT_SIZE)

    csr = ET.SubElement(psr, "CharacterStyleRange", clean_csr_attrib)
    if csr_props is not None:
        csr.append(copy.deepcopy(csr_props))
    else:
        props = ET.SubElement(csr, "Properties")
        af = ET.SubElement(props, "AppliedFont", {"type": "string"})
        af.text = "Palatino Linotype"
    cnt = ET.SubElement(csr, "Content")
    cnt.text = text
    ET.SubElement(csr, "Br")
    return psr


def _psr_font_size(sample_meta, style_font_size=10.0):
    if sample_meta:
        attr, _ = sample_meta
        if "PointSize" in attr:
            try:
                return float(attr["PointSize"])
            except Exception:
                pass
    return style_font_size


def _get_toc_style_font_size(styles_root, default=10.0):
    for ps in styles_root.iter():
        if _lname(ps.tag) == "ParagraphStyle" and ps.attrib.get("Self") == "ParagraphStyle/toc_normaltext":
            if "PointSize" in ps.attrib:
                try:
                    return float(ps.attrib["PointSize"])
                except Exception:
                    pass
    return default


def format_toc_story(story_root, frame_width=DEFAULT_FRAME_WIDTH, style_font_size=10.0) -> bool:
    """Reformat TOC paragraphs in story_root to hierarchical label + indented right-tabbed subtitles."""
    changed = False
    parent_map = {child: parent for parent in story_root.iter() for child in parent}

    toc_psrs = [
        psr for psr in list(story_root.iter())
        if _lname(psr.tag) == "ParagraphStyleRange"
        and _is_toc_entry_psr(psr)
        and not _has_hyperlink_source(psr)
    ]
    if not toc_psrs:
        return False

    for psr in toc_psrs:
        parent = parent_map.get(psr)
        if parent is None or psr not in list(parent):
            continue

        style = psr.attrib.get("AppliedParagraphStyle", "")
        style_low = style.lower()
        # Preserve bold standalone division headings (ParagraphStyle/content_ch, ParagraphStyle/part_contents_text)
        # when they do not carry a '\t<page>' split candidate.
        entries = _extract_psr_lines_with_sample(psr)
        if not entries:
            continue

        is_div_style = ("content_ch" in style_low or "part_contents" in style_low or "toc_bold" in style_low)
        if is_div_style and all("\t" not in txt for txt, _ in entries):
            rebuilt_div = []
            for line_txt, sample_meta in entries:
                clean_lbl = re.sub(r"[\u2028\r\n\s]+", " ", line_txt).strip()
                if not clean_lbl:
                    continue
                is_major = is_major_division_label(clean_lbl, style)
                rebuilt_div.append(
                    _build_toc_psr(
                        clean_lbl,
                        dict(psr.attrib),
                        sample_meta,
                        left_indent=0,
                        right_indent=0,
                        last_line_indent=0,
                        space_after=DIVISION_SPACE_AFTER if is_major else LABEL_SPACE_AFTER,
                        keep_with_next=True,
                        space_before=DIVISION_SPACE_BEFORE if is_major else "0",
                        force_bold=is_major,
                        point_size=MAJOR_DIV_FONT_SIZE if is_major else ENTRY_FONT_SIZE,
                    )
                )
            if not rebuilt_div:
                continue
            orig_snap = ET.tostring(psr, encoding="unicode")
            if len(rebuilt_div) == 1 and ET.tostring(rebuilt_div[0], encoding="unicode") == orig_snap:
                continue
            idx = list(parent).index(psr)
            parent.remove(psr)
            for off, new_psr in enumerate(rebuilt_div):
                parent.insert(idx + off, new_psr)
                parent_map[new_psr] = parent
            changed = True
            continue

        rebuilt = []
        base_attrib = dict(psr.attrib)
        visual_diff = False
        for line_txt, sample_meta in entries:
            if not line_txt or not line_txt.strip():
                continue
            font_sz = _psr_font_size(sample_meta, style_font_size=style_font_size)

            if "\t" in line_txt:
                raw_title, raw_page = line_txt.split("\t", 1)
                page_str = raw_page.strip()
                split = split_division_and_subtitle(raw_title)
                if split:
                    visual_diff = True
                    label, subtitle = split
                    is_major = is_major_division_label(label)
                    rebuilt.append(
                        _build_toc_psr(
                            label,
                            base_attrib,
                            sample_meta,
                            left_indent=0,
                            right_indent=0,
                            last_line_indent=0,
                            space_after=DIVISION_SPACE_AFTER if is_major else LABEL_SPACE_AFTER,
                            keep_with_next=True,
                            space_before=DIVISION_SPACE_BEFORE if is_major else "0",
                            force_bold=is_major,
                            point_size=MAJOR_DIV_FONT_SIZE if is_major else ENTRY_FONT_SIZE,
                        )
                    )
                    wrapped_sub = wrap_toc_title(
                        subtitle,
                        page_str,
                        left_indent=SUBTITLE_LEFT_INDENT,
                        frame_width=frame_width,
                        font_size=font_sz,
                    )
                    rebuilt.append(
                        _build_toc_psr(
                            f"{wrapped_sub}\t{page_str}",
                            base_attrib,
                            sample_meta,
                            left_indent=SUBTITLE_LEFT_INDENT,
                            right_indent=RIGHT_INDENT_RESERVE,
                            last_line_indent=-RIGHT_INDENT_RESERVE,
                            space_after=ENTRY_SPACE_AFTER,
                            keep_with_next=False,
                        )
                    )
                else:
                    # Keep existing LeftIndent when re-running on an already-split indented subtitle!
                    try:
                        cur_left = float(base_attrib.get("LeftIndent", 0) or 0)
                    except Exception:
                        cur_left = 0.0
                    keep_left = SUBTITLE_LEFT_INDENT if cur_left >= 10.0 else 0.0
                    wrapped_title = wrap_toc_title(
                        raw_title,
                        page_str,
                        left_indent=keep_left,
                        frame_width=frame_width,
                        font_size=font_sz,
                    )
                    if wrapped_title != raw_title:
                        visual_diff = True
                    rebuilt.append(
                        _build_toc_psr(
                            f"{wrapped_title}\t{page_str}",
                            base_attrib,
                            sample_meta,
                            left_indent=keep_left,
                            right_indent=RIGHT_INDENT_RESERVE,
                            last_line_indent=-RIGHT_INDENT_RESERVE,
                            space_after=ENTRY_SPACE_AFTER,
                            keep_with_next=False,
                        )
                    )
            else:
                # Tabless line inside toc_normaltext (already-split division label or part header)
                clean_lbl = re.sub(r"[\u2028\r\n\s]+", " ", line_txt).strip()
                is_major = is_major_division_label(clean_lbl, style)
                is_lbl = is_division_label_only(clean_lbl, style)
                visual_diff = True
                rebuilt.append(
                    _build_toc_psr(
                        clean_lbl,
                        base_attrib,
                        sample_meta,
                        left_indent=0,
                        right_indent=0,
                        last_line_indent=0,
                        space_after=DIVISION_SPACE_AFTER if is_major else (LABEL_SPACE_AFTER if is_lbl else ENTRY_SPACE_AFTER),
                        keep_with_next=(is_major or is_lbl),
                        space_before=DIVISION_SPACE_BEFORE if is_major else "0",
                        force_bold=is_major,
                        point_size=MAJOR_DIV_FONT_SIZE if is_major else ENTRY_FONT_SIZE,
                    )
                )

        if not rebuilt:
            continue

        if not visual_diff and not has_numbering_metadata(psr):
            # Skip splitting an InDesign-merged PSR whose right-tab indents already match.
            try:
                cur_ri = float(base_attrib.get("RightIndent", 0) or 0)
                cur_lli = float(base_attrib.get("LastLineIndent", 0) or 0)
                if abs(cur_ri - RIGHT_INDENT_RESERVE) < 0.1 and abs(cur_lli + RIGHT_INDENT_RESERVE) < 0.1:
                    continue
            except Exception:
                pass
        elif has_numbering_metadata(psr):
            visual_diff = True

        orig_snap = ET.tostring(psr, encoding="unicode")
        if len(rebuilt) == 1 and ET.tostring(rebuilt[0], encoding="unicode") == orig_snap:
            continue

        idx = list(parent).index(psr)
        parent.remove(psr)
        for off, new_psr in enumerate(rebuilt):
            parent.insert(idx + off, new_psr)
            parent_map[new_psr] = parent
        changed = True

    return changed


def apply_toc_hierarchy_to_extracted(extracted_dir: Path) -> bool:
    """Apply hierarchical TOC formatting and right-aligned tab layout inside an unpacked IDML directory."""
    extracted_dir = Path(extracted_dir)
    frame_width = detect_frame_width_from_dir(extracted_dir)
    any_changed = False

    style_font_size = float(ENTRY_FONT_SIZE)
    styles_path = extracted_dir / "Resources" / "Styles.xml"
    if styles_path.is_file():
        stree = ET.parse(styles_path)
        style_font_size = _get_toc_style_font_size(stree.getroot(), default=style_font_size)
        if ensure_toc_tab_styles(stree.getroot(), frame_width=frame_width):
            stree.write(styles_path, encoding="utf-8", xml_declaration=True)
            any_changed = True

    stories_dir = extracted_dir / "Stories"
    if stories_dir.is_dir():
        for sf in sorted(stories_dir.glob("Story_*.xml")):
            try:
                tree = ET.parse(sf)
                if format_toc_story(tree.getroot(), frame_width=frame_width, style_font_size=style_font_size):
                    tree.write(sf, encoding="utf-8", xml_declaration=True)
                    any_changed = True
            except Exception:
                pass
    return any_changed


def apply_toc_hierarchy_to_idml(idml_path: Path) -> bool:
    """Apply hierarchical TOC formatting in place on an .idml package; return True if modified."""
    idml_path = Path(idml_path)
    if not idml_path.is_file():
        return False

    changed = False
    tmp = idml_path.with_suffix(".tochier.tmp")
    with zipfile.ZipFile(idml_path, "r") as zin:
        frame_width = detect_frame_width_from_zip(zin)
        style_font_size = float(ENTRY_FONT_SIZE)
        if "Resources/Styles.xml" in zin.namelist():
            try:
                style_font_size = _get_toc_style_font_size(ET.fromstring(zin.read("Resources/Styles.xml")), default=10.0)
            except Exception:
                pass
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "Resources/Styles.xml":
                    try:
                        sroot = ET.fromstring(data)
                        if ensure_toc_tab_styles(sroot, frame_width=frame_width):
                            data = ET.tostring(sroot, encoding="utf-8", xml_declaration=True)
                            changed = True
                    except Exception:
                        pass
                elif item.filename.startswith("Stories/Story_") and item.filename.endswith(".xml"):
                    raw = data.decode("utf-8", errors="ignore")
                    if any(k in raw.lower() for k in ("toc_", "toc/", "content_ch", "part_contents")):
                        try:
                            root = ET.fromstring(data)
                            if format_toc_story(root, frame_width=frame_width, style_font_size=style_font_size):
                                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                                changed = True
                        except Exception:
                            pass
                zout.writestr(item, data)

    if changed:
        tmp.replace(idml_path)
    else:
        tmp.unlink(missing_ok=True)
    return changed


if __name__ == "__main__":
    import sys
    for arg in sys.argv[1:]:
        p = Path(arg)
        ok = apply_toc_hierarchy_to_idml(p) if p.is_file() else apply_toc_hierarchy_to_extracted(p)
        print(f"{p}: changed={ok}")
