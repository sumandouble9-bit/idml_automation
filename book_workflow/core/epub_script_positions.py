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


def clear_false_positions(story_root, texts):
    """Clear superscript/subscript runs the EPUB does not set that way; return True when anything changed."""
    changed = False
    for csr in story_root.iter():
        if _lname(csr.tag) != "CharacterStyleRange":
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
    hits = 0
    for story_file in stories.glob("Story_*.xml"):
        tree = ET.parse(story_file)
        if clear_false_positions(tree.getroot(), texts):
            tree.write(story_file, encoding="utf-8", xml_declaration=True)
            hits += 1
    return hits
