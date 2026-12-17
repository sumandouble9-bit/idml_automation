import html
import re
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

SCRIPTS = {"Superscript": "sup", "Subscript": "sub"}
MARKER_PATTERN = re.compile(r"^\[[^\]\s]{1,6}\]$")
TAG_PATTERN = re.compile(r"<[^>]+>")
NO_STYLE = "CharacterStyle/$ID/[No character style]"


class _ScriptHTMLParser(HTMLParser):
    """Collects text inside <sup>, <sub>, or CSS/inline vertical-align super/sub spans."""

    _VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})

    def __init__(self, super_classes, sub_classes, found):
        super().__init__(convert_charrefs=True)
        self.super_classes = super_classes
        self.sub_classes = sub_classes
        self.found = found
        self.stack = []  # list of (tag, pos_or_none, buf_list)

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in self._VOID_TAGS:
            return
        ad = {k.lower(): v for k, v in attrs if k}
        pos = None
        if t == "sup":
            pos = "Superscript"
        elif t == "sub":
            pos = "Subscript"
        elif t not in ("table", "tr", "td", "th", "script", "style"):
            cls_s = ad.get("class") or ""
            sty_s = (ad.get("style") or "").lower()
            classes = set(cls_s.split())
            if (classes & self.super_classes) or re.search(r"vertical-align\s*:\s*super\b", sty_s):
                pos = "Superscript"
            elif (classes & self.sub_classes) or re.search(r"vertical-align\s*:\s*(?:sub|text-bottom)\b", sty_s):
                pos = "Subscript"
        buf = [] if pos else None
        self.stack.append((t, pos, buf))

    def handle_data(self, data):
        if not data:
            return
        for _, pos, buf in self.stack:
            if pos and buf is not None:
                buf.append(data)

    def handle_endtag(self, tag):
        t = tag.lower()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == t:
                for _, pos, buf in self.stack[i:]:
                    if pos and buf:
                        txt = _clean("".join(buf))
                        if txt:
                            self.found[pos].add(txt)
                del self.stack[i:]
                break


def _lname(tag):
    """Local tag name without the XML namespace."""
    return tag.rsplit("}", 1)[-1]


def _clean(text):
    """Text with entities decoded and all whitespace removed, so EPUB and IDML runs compare equal."""
    return re.sub(r"[\s  ]+", "", html.unescape(text or ""))


def epub_script_texts(epub_path):
    """For each position ("Superscript", "Subscript"), the set of texts the EPUB really sets that way."""
    found = {position: set() for position in SCRIPTS}
    with zipfile.ZipFile(str(epub_path), "r") as zf:
        super_classes = set()
        sub_classes = set()
        for name in zf.namelist():
            if name.lower().endswith(".css"):
                css = re.sub(r"/\*.*?\*/", "", zf.read(name).decode("utf-8", "ignore"), flags=re.DOTALL)
                for m in re.finditer(r"([^{}]+)\{([^}]*)\}", css):
                    sel_raw, body = m.group(1), m.group(2).lower()
                    is_sup = bool(re.search(r"vertical-align\s*:\s*super\b", body))
                    is_sub = bool(re.search(r"vertical-align\s*:\s*(?:sub|text-bottom)\b", body))
                    if not (is_sup or is_sub):
                        continue
                    for sel in sel_raw.split(","):
                        if re.match(r"^\s*(?:table|tr|td|th)\b", sel, re.I):
                            continue
                        for cm in re.finditer(r"\.([A-Za-z0-9_-]+)", sel):
                            if is_sup:
                                super_classes.add(cm.group(1))
                            if is_sub:
                                sub_classes.add(cm.group(1))

        for name in zf.namelist():
            if name.lower().endswith((".xhtml", ".html", ".htm")):
                doc = zf.read(name).decode("utf-8", "ignore")
                parser = _ScriptHTMLParser(super_classes, sub_classes, found)
                parser.feed(doc)
                parser.close()
    for texts in found.values():
        texts.discard("")
    return found


def _run_text(csr):
    """Visible text of one CharacterStyleRange."""
    return "".join(c.text or "" for c in csr.iter() if _lname(c.tag) == "Content")


def _script_of(csr):
    """The script position a run carries, by attribute or by character style name, else None."""
    position = csr.attrib.get("Position")
    if position in SCRIPTS:
        return position
    style = csr.attrib.get("AppliedCharacterStyle", "").lower()
    return next((p for p in SCRIPTS if style.endswith(p.lower())), None)


def _is_genuine(text, position, texts):
    """True when a script run is a footnote marker or text the EPUB sets the same way."""
    clean = _clean(text)
    if not clean or (position == "Superscript" and MARKER_PATTERN.match(clean)):
        return True
    if clean not in texts[position]:
        return False
    # Allow small leading/trailing spaces (e.g. '<Content> 364 </Content>' imported from EPUB)
    # while still rejecting heavily padded prose runs.
    return (len(text) - len(text.strip())) <= 4


def _clear_script(csr):
    """Remove the script position and script character style from a run."""
    csr.attrib.pop("Position", None)
    if _script_of(csr):
        csr.set("AppliedCharacterStyle", NO_STYLE)


def _iter_psr_lines(psr):
    """Yield logical paragraph lists of (csr, text, s_off, e_off) inside psr, split at <Br />."""
    line_runs = []
    cur_text = []
    offset = 0

    def _collect(node, cur_csr):
        nonlocal offset
        tag = _lname(node.tag)
        if tag == "Properties":
            return
        if tag == "Table":
            return
        if tag == "Content":
            txt = node.text or ""
            if txt:
                s_off = offset
                cur_text.append(txt)
                offset += len(txt)
                line_runs.append((cur_csr, s_off, offset))
        elif tag == "Br":
            yield "".join(cur_text), line_runs[:]
            cur_text.clear()
            line_runs.clear()
            offset = 0
        elif tag == "Change" and node.attrib.get("ChangeType") == "InsertedText":
            for sub in list(node):
                if _lname(sub.tag) == "CharacterStyleRange":
                    for gsub in list(sub):
                        yield from _collect(gsub, sub)
                else:
                    yield from _collect(sub, cur_csr)

    for csr in list(psr):
        if _lname(csr.tag) != "CharacterStyleRange":
            continue
        if any(_lname(c.tag) == "Table" for c in csr.iter()):
            continue
        for child in list(csr):
            yield from _collect(child, csr)

    if cur_text or line_runs:
        yield "".join(cur_text), line_runs


def _build_epub_pos_map(p_text, para_map):
    """Return list of EPUB target positions ('Superscript'/'Subscript'/'') per char of p_text, or None if not cleanly matched."""
    if not para_map or not p_text:
        return None
    from difflib import SequenceMatcher
    from .epub_style_enricher import (
        _align_epub_spans_to_p_text,
        _match_epub_para,
        _norm_for_match,
        norm,
        norm_key,
    )

    clean_p = norm(p_text)
    if len(clean_p) < 3:
        return None
    nk = norm_key(clean_p)
    epub_info = _match_epub_para(clean_p, para_map.get(nk)) if nk and nk in para_map else None
    if epub_info is None:
        return None

    spans = epub_info["spans"]
    ep_norm = epub_info.get("norm_match") or _norm_for_match(epub_info["plain"])
    if spans:
        intervals, any_unmapped = _align_epub_spans_to_p_text(ep_norm, spans, p_text)
        if intervals is None or any_unmapped:
            return None
        ep_pos = [""] * len(p_text)
        for start, end, _stype, sp_pos in intervals:
            if sp_pos:
                for idx_c in range(start, end):
                    ep_pos[idx_c] = sp_pos
        return ep_pos

    idml_norm = _norm_for_match(p_text)
    if not idml_norm or not ep_norm:
        return None
    if idml_norm == ep_norm or SequenceMatcher(None, ep_norm, idml_norm, autojunk=False).ratio() >= 0.85:
        return [""] * len(p_text)
    return None


def clear_false_positions(story_root, texts, para_map=None):
    """Clear superscript/subscript runs the EPUB does not set that way; return True when anything changed."""
    changed = False
    handled_csrs = set()

    if para_map:
        for psr in story_root.iter():
            if _lname(psr.tag) != "ParagraphStyleRange":
                continue
            for p_text, line_runs in _iter_psr_lines(psr):
                ep_pos = _build_epub_pos_map(p_text, para_map)
                if ep_pos is None:
                    continue
                for csr, s_off, e_off in line_runs:
                    handled_csrs.add(csr)
                    position = _script_of(csr)
                    if not position:
                        continue
                    clean = _clean(_run_text(csr))
                    if not clean or (position == "Superscript" and MARKER_PATTERN.match(clean)):
                        continue
                    has_matching_ep_pos = any(
                        not p_text[k].isspace() and ep_pos[k] == position
                        for k in range(s_off, min(e_off, len(ep_pos)))
                    )
                    if not has_matching_ep_pos:
                        _clear_script(csr)
                        changed = True

    for csr in story_root.iter():
        if _lname(csr.tag) != "CharacterStyleRange" or csr in handled_csrs:
            continue
        position = _script_of(csr)
        if position and not _is_genuine(_run_text(csr), position, texts):
            _clear_script(csr)
            changed = True
    return changed


def clear_extracted(extracted_dir, epub_path):
    """Clear false superscripts/subscripts in every story of an unpacked IDML; return stories changed."""
    stories = Path(extracted_dir) / "Stories"
    if not epub_path or not stories.is_dir():
        return 0
    texts = epub_script_texts(epub_path)
    para_map = None
    try:
        from .epub_style_enricher import extract_epub_formatting
        para_map = extract_epub_formatting(epub_path).get("para_map") or None
    except Exception:
        para_map = None
    hits = 0
    for story_file in stories.glob("Story_*.xml"):
        tree = ET.parse(story_file)
        if clear_false_positions(tree.getroot(), texts, para_map=para_map):
            tree.write(story_file, encoding="utf-8", xml_declaration=True)
            hits += 1
    return hits
