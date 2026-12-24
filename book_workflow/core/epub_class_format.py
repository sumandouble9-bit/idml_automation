import re
import html
import sys
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from book_workflow.env_loader import find_epub_file, load_repo_env

EM_PT = 12.0
_SKIP_STYLES = ("toc", "index", "chapter", "head", "title", "author",
                "caption", "verso", "copyright", "folio", "running", "doublenine")
_BLOCK_TAGS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "div", "blockquote", "li")


_FOOTNOTE_ENTRY = re.compile(r"^\s*\[\d{1,4}[a-z]?\]")
_INDEX_HEADING = re.compile(
    r"^\s*(?:index|índice|indice)(?:\s+(?:of\s+(?:authors|subjects|names|places|topics|contents|persons|titles)|de\s+\w+|general|alfab[ée]tico|onom[áa]stico|anal[íi]tico))?\.?\s*$",
    re.I,
)


def _lname(tag):
    return tag.rsplit("}", 1)[-1]
# local tag name without the XML namespace.


def _norm_key(text):
    t = html.unescape(text or "")
    t = re.sub(r"[\s\u00ad\u200b\ufeff\u2028\xa0]+", " ", t).strip().lower()
    return re.sub(r"[^a-z0-9\u00c0-\u017f]", "", t)[:60]
# punctuation/whitespace-insensitive key, matching epub_style_enricher.norm_key.


def _pt(decl, prop):
    m = re.search(prop + r"\s*:\s*(-?\d*\.?\d+)\s*(pt|em|rem|px)", decl, re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("em", "rem"):
        return val * EM_PT
    if unit == "px":
        return val * 0.75
    return val


def _format_from_decl(decl):
    fmt = {}
    ma = re.search(r"text-align\s*:\s*(center|right|justify|left)", decl, re.I)
    if ma:
        fmt["align"] = ma.group(1).lower()
    li_pt = 0.0
    ri_pt = 0.0
    for sh in ("margin", "padding"):
        m_sh = re.search(rf"(?<![a-z-]){sh}\s*:\s*([^;}}]+)", decl, re.I)
        if m_sh:
            toks = [t for t in m_sh.group(1).strip().split() if re.match(r"^-?\d*\.?\d+(?:pt|em|rem|px)?$", t, re.I) or t == "0"]
            def _tpt(tok):
                mt = re.match(r"^(-?\d*\.?\d+)(pt|em|rem|px)?$", tok.lower())
                if not mt:
                    return 0.0
                v, u = float(mt.group(1)), mt.group(2) or ""
                return v * EM_PT if u in ("em", "rem") else (v * 0.75 if u == "px" else v)
            if len(toks) == 1:
                v = _tpt(toks[0])
                li_pt, ri_pt = max(li_pt, v), max(ri_pt, v)
            elif len(toks) in (2, 3):
                v = _tpt(toks[1])
                li_pt, ri_pt = max(li_pt, v), max(ri_pt, v)
            elif len(toks) >= 4:
                ri_pt = max(ri_pt, _tpt(toks[1]))
                li_pt = max(li_pt, _tpt(toks[3]))
    for prop in ("margin-left", "padding-left"):
        v = _pt(decl, prop)
        if v and v > li_pt:
            li_pt = v
    for prop in ("margin-right", "padding-right"):
        v = _pt(decl, prop)
        if v and v > ri_pt:
            ri_pt = v
    if li_pt > 0:
        fmt["li"] = round(li_pt)
    if ri_pt > 0:
        fmt["ri"] = round(ri_pt)
    return fmt
# turns one CSS declaration block into an IDML formatting dict (align + block indents).


_FRONTMATTER_FILE_RE = re.compile(
    r"(?:^|[_-])(cover|titlepage|title|halftitle|half_title|copy|copyright|verso|colophon|frontmatter|dedication)\d*$",
    re.I,
)
_FRONTMATTER_TYPE_RE = re.compile(
    r'(?:epub:type|role)=["\'](?:copyright-page|titlepage|cover|halftitlepage|colophon|doc-cover)["\']',
    re.I,
)


def _is_frontmatter_xhtml(path_str, doc):
    """True for front-matter copyright/title/cover XHTML pages that must not override body rules."""
    if _FRONTMATTER_FILE_RE.search(Path(path_str).stem):
        return True
    if _FRONTMATTER_TYPE_RE.search(doc[:2500]) and not re.search(r'epub:type=["\']chapter["\']|role=["\']doc-chapter["\']', doc[:2500], re.I):
        return True
    return False


def _dominant_prose_classes(p_entries, class_fmt):
    """Return block/indented CSS classes used as the chapter's main running body prose (>=60% of <p>)."""
    if len(p_entries) < 6:
        return set()
    by_cls = {}
    for classes, plain, has_br in p_entries:
        for c in classes:
            by_cls.setdefault(c, []).append((plain, has_br))
    dom = set()
    for c, items in by_cls.items():
        if len(items) < 6 or (len(items) / len(p_entries)) < 0.60:
            continue
        cf = class_fmt.get(c, {})
        if not (cf.get("li", 0) >= 24 or cf.get("ri", 0) >= 24 or "block" in c or "quote" in c):
            continue
        word_counts = sorted(len(txt.split()) for txt, _ in items)
        med_words = word_counts[len(word_counts) // 2]
        br_ratio = sum(1 for _, hb in items if hb) / len(items)
        if med_words >= 15 and br_ratio < 0.4:
            dom.add(c)
    return dom


def _build_class_formats(epub_path):
    class_fmt = {}
    key_fmt = {}
    front_key_fmt = {}
    index_key_fmt = {}
    try:
        with zipfile.ZipFile(str(epub_path), "r") as zf:
            for n in zf.namelist():
                if n.lower().endswith(".css"):
                    css = zf.read(n).decode("utf-8", "ignore")
                    for m in re.finditer(r"\.([A-Za-z0-9_-]+)\s*\{([^}]*)\}", css):
                        f = _format_from_decl(m.group(2))
                        if f:
                            class_fmt[m.group(1).lower()] = f
            for n in sorted(zf.namelist()):
                if not n.lower().endswith((".xhtml", ".html", ".htm")):
                    continue
                doc = zf.read(n).decode("utf-8", "ignore")
                in_idx = "index" in Path(n).stem.lower()
                is_front = _is_frontmatter_xhtml(n, doc)
                parsed = []
                p_entries = []
                # Track document order of headings + blocks so index entries stay isolated.
                for m in re.finditer(r"<(h[1-6]|p|blockquote|li|div)\b([^>]*)>(.*?)</\1>", doc, re.I | re.S):
                    tag, attrs, inner = m.group(1).lower(), m.group(2), m.group(3)
                    if re.search(r"<(p|div|table|blockquote)\b", inner, re.I):
                        continue
                    plain_inner = re.sub(r"<[^>]+>", " ", inner)
                    mc = re.search(r'class=["\']([^"\']+)["\']', attrs)
                    classes = [c.lower() for c in mc.group(1).split()] if mc else []
                    has_br = "<br" in inner.lower()
                    parsed.append((tag, attrs, plain_inner, classes))
                    if tag == "p" and not in_idx and not is_front:
                        p_entries.append((classes, plain_inner, has_br))

                dom_prose = _dominant_prose_classes(p_entries, class_fmt) if not is_front else set()
                for tag, attrs, plain_inner, classes in parsed:
                    if tag.startswith("h"):
                        if _INDEX_HEADING.match(plain_inner):
                            in_idx = True
                        elif tag == "h1" and plain_inner.strip():
                            in_idx = False
                    fmt = {}
                    for c in classes:
                        fmt.update(class_fmt.get(c, {}))
                    ms = re.search(r'style=["\']([^"\']+)["\']', attrs)
                    if ms:
                        fmt.update(_format_from_decl(ms.group(1)))
                    if tag == "p" and dom_prose and any(c in dom_prose for c in classes) and fmt.get("align") not in ("center", "right"):
                        fmt = {"body_prose": True}
                    if fmt:
                        k = _norm_key(plain_inner)
                        if len(k) >= 2:
                            if in_idx:
                                index_key_fmt[k] = fmt
                            elif is_front:
                                front_key_fmt[k] = fmt
                            else:
                                key_fmt[k] = fmt
    except Exception:
        pass
    return key_fmt, index_key_fmt, front_key_fmt


def build_class_format(epub_path):
    key_fmt, _, front_key_fmt = _build_class_formats(epub_path)
    merged = dict(front_key_fmt)
    merged.update(key_fmt)
    return merged
# builds norm_key -> {align, li, ri} for every EPUB block carrying alignment/indent CSS.


_NOTES_HEADING = re.compile(r"^\s*(FOOT-?NOTES?|END-?NOTES?|NOTES?)\s*$", re.I)


def _is_notes_heading(psr):
    """True when the paragraph is the FOOTNOTES / NOTES heading that opens the notes section."""
    text = "".join(c.text or "" for c in psr.iter() if _lname(c.tag) == "Content")
    return bool(_NOTES_HEADING.match(text))


def _reset_note_indents(psr):
    """Remove the block indents from a notes-section paragraph the EPUB sets as plain text; True when changed."""
    changed = False
    for attr in ("LeftIndent", "RightIndent", "FirstLineIndent"):
        if psr.attrib.get(attr) not in (None, "0"):
            psr.set(attr, "0")
            changed = True
    return changed


def _next_notes_state(psr, in_notes):
    """Whether the notes section is open after this paragraph: opened by its heading, closed by the next chapter heading."""
    if _is_notes_heading(psr):
        return True
    style = psr.attrib.get("AppliedParagraphStyle", "").lower()
    return in_notes and not any(k in style for k in ("chapter_name", "chapter-name"))


def _is_note_continuation(style_lower, txt):
    """True for a quote-styled notes-section paragraph that is not a numbered [n] entry (a verse line or continuation)."""
    return "quote" in style_lower and not _FOOTNOTE_ENTRY.match(txt)


def _br_segment_keys(psr):
    """Yield _norm_key for each <Br />-delimited paragraph inside a ParagraphStyleRange."""
    buf = []
    for el in psr.iter():
        t = _lname(el.tag)
        if t == "Content" and el.text:
            buf.append(el.text)
        elif t == "Br":
            nk = _norm_key("".join(buf))
            buf.clear()
            if len(nk) >= 4:
                yield nk
    if buf:
        nk = _norm_key("".join(buf))
        if len(nk) >= 4:
            yield nk


def apply_class_format(story_root, key_fmt, index_key_fmt=None, front_key_fmt=None):
    changed = False
    in_notes = False
    in_index = False
    idx_map = index_key_fmt or {}
    front_map = front_key_fmt or {}
    parent_map = {ch: pr for pr in story_root.iter() for ch in pr}

    def _in_table_cell(node):
        cur = parent_map.get(node)
        while cur is not None:
            if _lname(cur.tag) in ("Cell", "Table"):
                return True
            cur = parent_map.get(cur)
        return False

    body_psrs = [
        psr for psr in story_root.iter()
        if _lname(psr.tag) == "ParagraphStyleRange" and not _in_table_cell(psr)
    ]
    if not body_psrs:
        return False
    last_toc_idx = -1
    for idx, p in enumerate(body_psrs):
        psl = (p.attrib.get("AppliedParagraphStyle", "")).lower()
        if any(k in psl for k in ("toc", "content_ch", "part_contents")):
            last_toc_idx = idx
    _fm_keys = ("verso", "copyright", "author", "doublenine", "master", "about_the_auther", "main_page", "half_title")
    if last_toc_idx < 0 and len(body_psrs) <= 25 and any(
        any(k in (p.attrib.get("AppliedParagraphStyle", "")).lower() for k in _fm_keys)
        for p in body_psrs
    ):
        return False

    for psr in body_psrs[last_toc_idx + 1:]:
        in_notes = _next_notes_state(psr, in_notes)
        sl = psr.attrib.get("AppliedParagraphStyle", "").lower()
        txt = "".join(c.text or "" for c in psr.iter() if _lname(c.tag) == "Content")
        if any(k in sl for k in _SKIP_STYLES):
            if any(k in sl for k in ("chapter", "head", "title")) and txt.strip():
                if _INDEX_HEADING.match(txt):
                    in_index = True
                elif "chapter_name" in sl or "chapter-name" in sl:
                    in_index = False
            continue
        if not txt.strip():
            continue
        if in_index:
            fmt = idx_map.get(_norm_key(txt))
            if not fmt:
                if "quote" in sl or "block" in sl:
                    if psr.attrib.get("Justification") != "LeftAlign":
                        psr.set("Justification", "LeftAlign")
                        changed = True
                    changed = _reset_note_indents(psr) or changed
                continue
        if in_notes and _is_note_continuation(sl, txt):
            changed = _reset_note_indents(psr) or changed
            continue
        if in_index:
            fmt = idx_map.get(_norm_key(txt))
        else:
            nk_full = _norm_key(txt)
            fmt = key_fmt.get(nk_full)
            if not fmt and ("quote" in sl or "block" in sl):
                for seg_k in _br_segment_keys(psr):
                    if seg_k in key_fmt:
                        fmt = key_fmt[seg_k]
                        break
            if not fmt:
                fmt = front_map.get(nk_full)
        if not fmt:
            continue
        align = fmt.get("align")
        if align == "center":
            if psr.attrib.get("Justification") != "CenterAlign":
                psr.set("Justification", "CenterAlign")
                changed = True
            for a in ("FirstLineIndent", "LeftIndent", "RightIndent"):
                if psr.attrib.get(a) not in (None, "0"):
                    psr.set(a, "0")
                    changed = True
            continue
        if align == "right":
            if psr.attrib.get("Justification") != "RightAlign":
                psr.set("Justification", "RightAlign")
                changed = True
            if psr.attrib.get("FirstLineIndent") not in (None, "0"):
                psr.set("FirstLineIndent", "0")
                changed = True
            continue
        if fmt.get("body_prose") and ("quote" in sl or "block" in sl):
            if psr.attrib.get("AppliedParagraphStyle") != "ParagraphStyle/body_text":
                psr.set("AppliedParagraphStyle", "ParagraphStyle/body_text")
                changed = True
            for attr, val in (("LeftIndent", "0"), ("RightIndent", "0"), ("FirstLineIndent", "18")):
                if psr.attrib.get(attr) != val:
                    psr.set(attr, val)
                    changed = True
            target_just = "LeftAlign" if ("\u2028" in txt or align == "left") else "LeftJustified"
            if psr.attrib.get("Justification") != target_just:
                psr.set("Justification", target_just)
                changed = True
            continue
        _is_calibre_block = bool(re.match(r"^(?:paragraphstyle/)?block_\d+$", sl))
        _is_block = (
            any(k in sl for k in ("quote", "epigraph", "verse", "poem", "extract"))
            or ("block" in sl and not _is_calibre_block)
            or (_is_calibre_block and (fmt.get("li", 0) >= 24 or fmt.get("ri", 0) >= 24))
        )
        _is_verse = any(k in sl for k in ("verse", "poem"))
        if _FOOTNOTE_ENTRY.match(txt):
            continue
        if _is_block:
            if "li" in fmt and psr.attrib.get("LeftIndent") != str(fmt["li"]):
                psr.set("LeftIndent", str(fmt["li"]))
                changed = True
            if "ri" in fmt and psr.attrib.get("RightIndent") != str(fmt["ri"]):
                psr.set("RightIndent", str(fmt["ri"]))
                changed = True
            if align == "left":
                if psr.attrib.get("Justification") != "LeftAlign":
                    psr.set("Justification", "LeftAlign")
                    changed = True
            elif ("li" in fmt or "ri" in fmt or align == "justify") and not _is_verse and "\u2028" not in txt and psr.attrib.get("Justification") != "LeftJustified":
                psr.set("Justification", "LeftJustified")
                changed = True
        else:
            if "li" in fmt and psr.attrib.get("LeftIndent") == str(fmt["li"]):
                psr.set("LeftIndent", "0")
                changed = True
            if "ri" in fmt and psr.attrib.get("RightIndent") == str(fmt["ri"]):
                psr.set("RightIndent", "0")
                changed = True
    return changed
# applies ONLY class formatting (never text): centre/right alignment and block
# left/right indents from the EPUB. Justify/left alignment is left alone so ordinary
# body paragraphs (which already work) are untouched; headings/TOC/front matter skipped.


def apply_epub_classes(idml_path):
    idml_path = Path(idml_path)
    stem = re.sub(r"(_injected|_normalized|_formatted|_FINAL)$", "", idml_path.stem, flags=re.I)
    load_repo_env(_REPO_ROOT / ".env")
    extra_dirs = []
    p = idml_path.resolve()
    for _ in range(6):
        p = p.parent
        extra_dirs.extend((p / "epub_input_files", p / "epub_input_files_Spanish"))
    epub = find_epub_file(stem, repo_dir=_REPO_ROOT, extra_dirs=extra_dirs, allow_substring=False)
    if epub is None:
        return 0
    key_fmt, index_key_fmt, front_key_fmt = _build_class_formats(epub)
    if not key_fmt and not index_key_fmt and not front_key_fmt:
        return 0
    with zipfile.ZipFile(str(idml_path), "r") as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    hits = 0
    for n in names:
        if n.startswith("Stories/") and n.endswith(".xml"):
            try:
                root = ET.fromstring(data[n])
            except Exception:
                continue
            if apply_class_format(root, key_fmt, index_key_fmt=index_key_fmt, front_key_fmt=front_key_fmt):
                data[n] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                hits += 1
    if hits:
        tmp = idml_path.with_suffix(".classfmt.tmp")
        with zipfile.ZipFile(str(tmp), "w", zipfile.ZIP_DEFLATED) as zout:
            for n in names:
                zout.writestr(n, data[n])
        tmp.replace(idml_path)
    return hits
# file-level entry point: finds the book EPUB, builds the class-format map, and projects
# alignment + indents onto matching paragraphs across every story, repackaging in place.
