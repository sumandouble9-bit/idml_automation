import re
import xml.etree.ElementTree as ET

LS = "\u2028"

_PREFIX = r"(?:BOOK|PART|CHAPTER|SECTION|CANTO|VOLUME|CAP\u00cdTULO|CAPITULO|PARTE|LIBRO|SECCI\u00d3N|SECCION|ACTO|TOMO)"
_DASH_RE = re.compile(r"^(" + _PREFIX + r"\b[^\u2014\u2013\-]*?)\s*[\u2014\u2013\-]\s*(\S.*)$", re.I)
_DOT_RE = re.compile(r"^(" + _PREFIX + r"\s+[IVXLCDM0-9]+)\s*[.:]+(?:\s*[\u2014\u2013\-])?\s*(\S.*)$", re.I)
_SPACE_RE = re.compile(r"^((?i:" + _PREFIX + r")\s+(?:[IVXLCDM]+|[0-9]+))\s+(\S.*)$")
_START_RE = re.compile(r"^\s*" + _PREFIX + r"\s+(?:[IVXLCDM0-9]+|[A-Z\u00c1\u00c9\u00cd\u00d3\u00da\u00d1][A-Z\u00c1\u00c9\u00cd\u00d3\u00da\u00d1.]+)\b", re.I)
_SEP_TRAIL_RE = re.compile(r"[\s.\-\u2014\u2013:]+$")
_SEP_LEAD_RE = re.compile(r"^[\s.\-\u2014\u2013:]+")
_HEAD_STYLE_KEYS = ("chapter", "sub-heading", "master_chapter", "after_chapter")
_ROMAN_ATTACHED = re.compile(
    r"^(M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))"
    r"\s*([A-ZÁÉÍÓÚÑ].*\s.*)$")
_SKIP_STYLE_KEYS = ("toc", "content", "index")


def _lname(tag):
    """Strips XML namespace, returning the local tag name."""
    return tag.rsplit("}", 1)[-1]


def _clean_pair(a, b):
    return _SEP_TRAIL_RE.sub("", a.strip()), _SEP_LEAD_RE.sub("", b.strip())


def _split_heading_text(txt):
    """Splits heading text into number and title separated by a soft break without (-)(.) punctuation."""
    if LS in txt:
        head, tail = txt.split(LS, 1)
        if _START_RE.match(head.strip()):
            a, b = _clean_pair(head, tail)
            if a and b and (a + LS + b) != txt:
                return a + LS + b
        return None
    t = re.sub(r"\s+", " ", txt).strip()
    m = _DOT_RE.match(t) or _DASH_RE.match(t) or _SPACE_RE.match(t)
    if not m:
        return None
    a, b = _clean_pair(m.group(1), m.group(2))
    if not a or not b:
        return None
    return a + LS + b


def _rewrite_content(psr, new_text):
    """Rewrites content text across CharacterStyleRange elements within a heading."""
    contents = [c for c in psr.iter() if _lname(c.tag) == "Content"]
    if not contents:
        return False
    contents[0].text = new_text
    for c in contents[1:]:
        c.text = ""
    return True


def _ensure_trailing_br(psr):
    """Guarantee the heading paragraph ends with a Br element."""
    csrs = [c for c in psr if _lname(c.tag) == "CharacterStyleRange"]
    if not csrs:
        return False
    last = csrs[-1]
    kids = list(last)
    if kids and _lname(kids[-1].tag) == "Br":
        return False
    ET.SubElement(last, "Br")
    return True


def normalize_headings(sroot):
    """Formats chapter and book headings under story root sroot while leaving TOC untouched."""
    changed = False
    psrs = [p for p in sroot.iter() if _lname(p.tag) == "ParagraphStyleRange"]

    def _style_l(p):
        return p.attrib.get("AppliedParagraphStyle", "").lower()

    def _is_toc(p):
        return any(k in _style_l(p) for k in _SKIP_STYLE_KEYS)

    def _txt(p):
        return "".join(c.text or "" for c in p.iter() if _lname(c.tag) == "Content").strip()

    def _rom2int(r):
        vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
        tot = 0
        prev = 0
        for ch in reversed(r):
            v = vals.get(ch, 0)
            tot += -v if v < prev else v
            prev = max(prev, v)
        return tot

    _rom_seq = []
    for p in psrs:
        if not any(k in _style_l(p) for k in _HEAD_STYLE_KEYS):
            continue
        if any(k in _style_l(p) for k in _SKIP_STYLE_KEYS):
            continue
        t = _txt(p)
        rom = None
        if LS in t:
            head0 = t.split(LS, 1)[0].strip()
            if re.fullmatch(r"[IVXLCDM]{1,4}", head0):
                rom = head0
        else:
            mr = _ROMAN_ATTACHED.match(t)
            if mr and mr.group(1):
                rom = mr.group(1)
        if rom:
            _rom_seq.append(_rom2int(rom))

    _romset = set(_rom_seq)
    _run = 0
    while (_run + 1) in _romset:
        _run += 1
    _do_roman = _run >= 3

    for i, psr in enumerate(psrs):
        style = psr.attrib.get("AppliedParagraphStyle", "")
        style_l = style.lower()
        if any(k in style_l for k in _SKIP_STYLE_KEYS):
            continue
        if (i + 1 < len(psrs) and _is_toc(psrs[i + 1])) or (i > 0 and _is_toc(psrs[i - 1])):
            continue
        txt = "".join(c.text or "" for c in psr.iter() if _lname(c.tag) == "Content").strip()
        if not txt or "###Insert" in txt:
            continue
        if any(_lname(e.tag) == "Rectangle" for e in psr.iter()):
            continue
        if re.search(r"(\.\s*){2,}\s*\d+", txt) or re.search(r"\t\s*\d+\s*$", txt) or re.search(r"\s{3,}\d{1,4}\s*$", txt):
            continue
        is_head_style = any(k in style_l for k in _HEAD_STYLE_KEYS)
        if not (is_head_style or (_START_RE.match(txt) and len(txt) < 110)):
            continue
        if (LS in txt) and (not _do_roman) and re.fullmatch(r"[IVXLCDM]{1,4}", txt.split(LS, 1)[0].strip()):
            txt = txt.replace(LS, "")
            if _rewrite_content(psr, txt):
                changed = True
        new = _split_heading_text(txt)
        if (not new) and is_head_style and _do_roman and ("\u2028" not in txt):
            mr = _ROMAN_ATTACHED.match(txt.strip())
            if mr and mr.group(1) and mr.group(2):
                new = mr.group(1).strip() + LS + mr.group(2).strip()
        if new and new != txt and _rewrite_content(psr, new):
            changed = True
        if _ensure_trailing_br(psr):
            changed = True
        if not is_head_style and _START_RE.match(txt):
            psr.set("AppliedParagraphStyle", "ParagraphStyle/chapter_name")
            changed = True
        if psr.attrib.get("Justification") != "CenterAlign":
            psr.set("Justification", "CenterAlign")
            changed = True
        for _attr in ("FirstLineIndent", "LeftIndent", "RightIndent"):
            if psr.attrib.get(_attr) not in (None, "0"):
                psr.set(_attr, "0")
                changed = True
    return changed


format_chapter_headings = normalize_headings
fix_chapter_headings = normalize_headings
