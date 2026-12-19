import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


def lname(tag):
    return tag.split("}")[-1] if "}" in tag else tag


JS_TOC_SYNC = """
(function(){
    var doc = app.activeDocument;
    var chapMap = {};
    var chapList = [];

    // Helper: clean string
    function cleanStr(s){
        return s.replace(/[\\r\\n\\t\\u00A0\\u2028\\uFEFF]/g, " ").replace(/\\s+/g, " ").replace(/^\\s+|\\s+$/g, "");
    }

    // 1. Scan stories for chapter headings and record their actual page numbers
    for (var s = 0; s < doc.stories.length; s++) {
        var story = doc.stories[s];
        var paras = story.paragraphs;
        for (var p = 0; p < paras.length; p++) {
            var para = paras[p];
            var sName = para.appliedParagraphStyle.name.toLowerCase();
            var isChapStyle = (sName.indexOf("chapter") !== -1 || sName.indexOf("chap") !== -1 || sName.indexOf("sub-heading") !== -1);
            if (isChapStyle) {
                try {
                    var pFrame = (para.insertionPoints.length > 0 && para.insertionPoints[0].parentTextFrames.length > 0) ?
                                 para.insertionPoints[0].parentTextFrames[0] :
                                 (para.parentTextFrames.length > 0 ? para.parentTextFrames[0] : null);
                    if (pFrame !== null && pFrame.parentPage !== null) {
                        var pNum = pFrame.parentPage.name;
                        var rawTxt = cleanStr(para.contents);
                        if (rawTxt.length >= 1 && rawTxt.length <= 140) {
                            var low = rawTxt.toLowerCase();
                            chapMap[low] = pNum;
                            chapList.push({title: low, page: pNum, raw: rawTxt});
                            // Also map numeral
                            var m = low.match(/^(?:chapter|cap[íi]tulo)?\\s*([ivxlcdm0-9]+)\\b/);
                            if (m) {
                                chapMap[m[1]] = pNum;
                            }
                        }
                    }
                } catch(e) {}
            }
        }
    }

    // 2. Scan stories for TOC entries and update page numbers
    var updatedCount = 0;
    for (var s = 0; s < doc.stories.length; s++) {
        var story = doc.stories[s];
        var paras = story.paragraphs;
        for (var p = 0; p < paras.length; p++) {
            var para = paras[p];
            var sName = para.appliedParagraphStyle.name.toLowerCase();
            if (sName.indexOf("toc") !== -1 || sName.indexOf("content") !== -1) {
                var contents = para.contents;
                if (contents.indexOf("\\t") !== -1) {
                    var lines = contents.split(/[\\r\\n]/);
                    var newLines = [];
                    var paraChanged = false;
                    for (var li = 0; li < lines.length; li++) {
                        var line = lines[li];
                        if (line.indexOf("\\t") !== -1) {
                            var parts = line.split("\\t");
                            var entryTitle = cleanStr(parts[0]).toLowerCase();
                            var oldP = parts[1].replace(/^[\\s\\r\\n]+|[\\s\\r\\n]+$/g, "");
                            var matchedPage = null;

                            // 1. Exact match
                            if (chapMap[entryTitle]) {
                                matchedPage = chapMap[entryTitle];
                            } else {
                                // 2. Substring match (only for long titles)
                                if (entryTitle.length > 4) {
                                    for (var i = 0; i < chapList.length; i++) {
                                        var c = chapList[i];
                                        if (c.title.length > 4 && (c.title.indexOf(entryTitle) !== -1 || entryTitle.indexOf(c.title) !== -1)) {
                                            matchedPage = c.page;
                                            break;
                                        }
                                    }
                                }
                                // 2b. Whitespace-insensitive match (e.g. TIFÓN I vs TIFÓNI)
                                if (!matchedPage) {
                                    var cleanEntry = entryTitle.replace(/[\s\.\-_]+/g, "");
                                    if (cleanEntry.length > 3) {
                                        for (var i = 0; i < chapList.length; i++) {
                                            var cleanTitle = chapList[i].title.replace(/[\s\.\-_]+/g, "");
                                            if (cleanTitle === cleanEntry || cleanTitle.indexOf(cleanEntry) !== -1 || cleanEntry.indexOf(cleanTitle) !== -1) {
                                                matchedPage = chapList[i].page;
                                                break;
                                            }
                                        }
                                    }
                                }
                                // 3. Numeral match
                                if (!matchedPage) {
                                    var m1 = entryTitle.match(/^(?:chapter|cap[íi]tulo)?\\s*([ivxlcdm0-9]+)\\b/);
                                    if (m1 && chapMap[m1[1]]) {
                                        matchedPage = chapMap[m1[1]];
                                    }
                                }
                            }

                            if (matchedPage !== null && matchedPage !== oldP) {
                                newLines.push(parts[0] + "\\t" + matchedPage);
                                paraChanged = true;
                                updatedCount++;
                            } else {
                                newLines.push(line);
                            }
                        } else {
                            newLines.push(line);
                        }
                    }
                    if (paraChanged) {
                        para.contents = newLines.join("\\r") + "\\r";
                    }
                }
            }
        }
    }
    return updatedCount + "";
})();
"""


def sync_toc_via_indesign(app) -> int:
    """Live InDesign TOC sync is deferred to Step 4 (sync_idml_toc_from_pdf)
    which uses PyMuPDF on the exported PDF for 100% precision and stability."""
    return 0


import unicodedata

def normalize_heading(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[\u2014\u2013\-\:\_\/\.\,\;\t\r\n\u2028]+", " ", s)
    s = re.sub(r"[^\w\s]", "", s)
    return " ".join(s.upper().split())


# The TOC heading is always in the front matter, so only where the TOC STARTS is searched in a bounded span;
# its LENGTH is not bounded (a long TOC can run over any number of pages).
TOC_START_SEARCH_PAGES = 12
TOC_HEADING_TEXTS = [
    "CONTENTS", "TABLE OF CONTENTS",
    "CONTENIDO", "TABLA DE CONTENIDO", "TABLA DE CONTENIDOS",
    "INDICE", "INDICE GENERAL", "SUMARIO",
    "TABLE DES MATIERES", "SOMMAIRE", "INHALT", "INHALTSVERZEICHNIS", "INDICE GENERALE",
]
TOC_STYLE_KEYS = ("toc", "content", "contenido", "indice", "sumario")
CHAPTER_LABEL_WORDS = frozenset({
    "CHAPTER", "CHAPTERS", "CAPITULO", "CAPITULOS", "CHAPITRE", "CAPITOLO", "KAPITEL",
    "BOOK", "LIBRO", "LIVRE", "BUCH",
    "PART", "PARTE", "PARTIE", "TEIL",
    "SECTION", "SECCION", "SEZIONE",
    "DISCOURSE", "DISCURSO", "LETTER", "CARTA", "LETTRE",
    "LECTURE", "LECCION", "SERMON", "CANTO", "ACT", "ACTO", "ACTE",
    "SCENE", "ESCENA", "ESSAY", "ENSAYO", "APPENDIX", "APENDICE",
    "VOLUME", "VOLUMEN", "TOMO", "TOME", "TREATISE", "TRATADO",
    "ARTICLE", "ARTICULO", "LESSON", "STORY", "CUENTO",
})
NON_LABEL_SHORT_WORDS = frozenset({"A", "AN", "AND", "AT", "BY", "DE", "DEL", "EL", "EN", "ET", "FOR", "IN", "LA", "LAS", "LE", "LES", "LOS", "OF", "ON", "OR", "THE", "TO", "UN", "UNA", "WITH", "Y"})
# A continuation page counts as TOC when this share of its lines end in a page number.
TOC_NUMBERED_LINE_SHARE = 0.5
TOC_MIN_LINES = 3
# A dot-leader line holds a RUN of dots ("...." or ". . . ."); prose with abbreviations ("6s. 8d.") never does.
TOC_LEADER_RUN = re.compile(r"(?:\.\s?){4,}")
TOC_LEADER_LINE_SHARE = 0.25
# A numbered-list TOC shows bare list numbers ("3.") on their own lines; this share of such lines marks a TOC page.
TOC_BARE_NUMBER_SHARE = 0.25
TOC_BARE_NUMBER = re.compile(r"^(?:\d{1,3}|[IVXLCDM]{1,7})[.)]?$")


def looks_like_toc_page(lines):
    """True when the page lines are TOC entries: dot leaders, or most lines ending in a page number."""
    if not lines:
        return False
    leader_lines = sum(1 for l in lines if TOC_LEADER_RUN.search(l))
    if leader_lines / len(lines) >= TOC_LEADER_LINE_SHARE:
        return True
    numbered = sum(1 for l in lines if re.search(r"\d{1,4}\s*$", l))
    bare = sum(1 for l in lines if TOC_BARE_NUMBER.match(l))
    if len(lines) < TOC_MIN_LINES:
        return False
    return numbered / len(lines) >= TOC_NUMBERED_LINE_SHARE or bare / len(lines) >= TOC_BARE_NUMBER_SHARE


def _text_lines(text):
    """The non-empty, stripped lines of a page's text."""
    return [l.strip() for l in text.split("\n") if l.strip()]


def _has_toc_heading(text, lines, heading_in_top_lines):
    """True when the page carries the TOC heading: in its first lines, or anywhere on the page."""
    if heading_in_top_lines:
        top_norm = {normalize_heading(l) for l in lines[:3]}
        return any(h in top_norm for h in TOC_HEADING_TEXTS)
    full_norm = normalize_heading(text)
    return any(re.search(rf"(?:^|\s){re.escape(h)}(?:\s|$)", full_norm) for h in TOC_HEADING_TEXTS)


def detect_toc_pages(doc, start_page_index=0, heading_in_top_lines=True):
    """Return the 1-based PDF pages of the table of contents, however many there are.

    The TOC starts at the first page (searched within the front matter) holding the TOC heading, continues on every
    following page that still looks like TOC entries, and stops at the first page that does not.
    """
    pages = set()
    for pno in range(start_page_index, len(doc)):
        text = doc[pno].get_text()
        lines = _text_lines(text)
        if not pages:
            if pno >= TOC_START_SEARCH_PAGES:
                break
            if _has_toc_heading(text, lines, heading_in_top_lines):
                pages.add(pno + 1)
        elif looks_like_toc_page(lines):
            pages.add(pno + 1)
        else:
            break
    return pages


def extract_pdf_chapter_pages(pdf_path: Path):
    """
    Extracts real page numbers for each chapter heading directly from the generated PDF using PyMuPDF.
    Carefully isolates body chapters from multi-page TOCs and preserves sequential chapter order.
    """
    import pymupdf

    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return []

    doc = pymupdf.open(str(pdf_path))
    toc_pages = detect_toc_pages(doc, heading_in_top_lines=False)

    chaps = []
    curr_part = ""
    for pno in range(len(doc)):
        pnum = pno + 1
        if pnum in toc_pages or pnum <= 2:
            continue
        txt = doc[pno].get_text()
        lines = [l.strip() for l in txt.split("\n") if l.strip()]
        top_lines = [l for l in lines[:8] if "|" not in l and not l.isdigit()]
        if not top_lines:
            continue

        for idx, line in enumerate(top_lines):
            norm = normalize_heading(line)
            if not norm or len(norm) < 1:
                continue

            if re.match(r"^(?:BOOK|LIBRO|PART|PARTE)\b", norm):
                curr_part = norm

            is_chap = (
                re.match(
                    r"^(?:CHAPTER|CAPITULO|DISCURSO|BOOK|LIBRO|PART|PARTE|SECCION|SECTION|CARTA|LETTER|LECTURE|LECCION|SERMON|CANTO|ACT|ACTO|ESSAY|ENSAYO|TRATADO|TOMO|VOLUME|VOLUMEN|PREFACE|PREFACIO|PROLOGO|INTRODUCCION|NOTA|APPENDIX|APENDICE|POSDATA)\b",
                    norm,
                )
                or re.match(r"^(?:[IVXLCDM]+|\d{1,3}(?:\.|\s+[A-Z]))\b", norm)
            )
            if is_chap:
                sub = ""
                if idx + 1 < len(top_lines):
                    sub_norm = normalize_heading(top_lines[idx + 1])
                    if sub_norm and len(sub_norm) < 80 and not re.match(r"^(?:CHAPTER|CAPITULO|BOOK|LIBRO|PART|PARTE)\b", sub_norm):
                        sub = sub_norm

                m_num = re.match(r"^(?:CHAPTER|CAPITULO)?\s*([IVXLCDM0-9]+)\b", norm)
                chap_num = m_num.group(1) if m_num else ""

                chaps.append({
                    "page": pnum,
                    "raw": line,
                    "norm": norm,
                    "sub": sub,
                    "num": chap_num,
                    "part": curr_part,
                })

    doc.close()
    return chaps


def _is_toc_style(style: str) -> bool:
    """True if paragraph style name belongs to a TOC entry (language-agnostic)."""
    sl = (style or "").lower()
    return any(k in sl for k in TOC_STYLE_KEYS)


def _parse_toc_heading_parts(norm_t: str):
    """Extract (prefix_word, num_str, sub_words, sub_title) from a normalized TOC title."""
    tokens = norm_t.split()
    prefix_word = ""
    num_str = ""
    sub_start = 0

    if len(tokens) >= 2 and (
        tokens[0] in CHAPTER_LABEL_WORDS
        or (tokens[0] not in NON_LABEL_SHORT_WORDS and re.fullmatch(r"[A-Z]+", tokens[0]) and len(tokens[0]) >= 3)
    ) and re.fullmatch(r"(?:[IVXLCDM]+|\d{1,3})", tokens[1]):
        prefix_word = tokens[0]
        num_str = tokens[1]
        sub_start = 2
    elif tokens and re.fullmatch(r"(?:[IVXLCDM]+|\d{1,3})", tokens[0]):
        num_str = tokens[0]
        sub_start = 1

    sub_words = [w for w in tokens[sub_start:] if len(w) >= 2]
    sub_title = " ".join(sub_words)
    return prefix_word, num_str, sub_words, sub_title


def _word_found(needle: str, haystack: str) -> bool:
    """Whole-word/phrase boundary match so e.g. DISCURSO I never matches DISCURSO II."""
    if not needle or not haystack:
        return False
    return bool(re.search(rf"(?:^|\s){re.escape(needle)}(?:\s|$)", haystack))


def _compact_found(clean_needle: str, clean_haystack: str) -> bool:
    """Boundary-safe whitespace-stripped match (allows TIFONI while blocking CHAPTERII in CHAPTERIII)."""
    if len(clean_needle) < 4 or not clean_haystack:
        return False
    if clean_needle[-1].isdigit() or clean_needle[-1] in "IVXLCDM":
        pat = rf"(?<![A-Z0-9]){re.escape(clean_needle)}(?![IVXLCDM0-9])"
    else:
        pat = rf"(?<![A-Z0-9]){re.escape(clean_needle)}"
    return bool(re.search(pat, clean_haystack))


def _page_top_numeral(top_lines, prefix_word: str):
    """If the top heading lines declare a numbered chapter/division, return its numeral token."""
    for ln in top_lines[:3]:
        tokens = ln.split()
        if not tokens:
            continue
        if len(tokens) >= 2 and (tokens[0] in CHAPTER_LABEL_WORDS or (prefix_word and tokens[0] == prefix_word)):
            if re.fullmatch(r"(?:[IVXLCDM]+|\d{1,3})", tokens[1]):
                return tokens[1]
        if len(tokens) == 1 and re.fullmatch(r"(?:[IVXLCDM]+|\d{1,3})", tokens[0]):
            return tokens[0]
    return ""


def _match_toc_title_page(title: str, pages_data, curr_min: int):
    """Find the earliest page >= curr_min matching `title`, preferring top-of-page matches across all pages."""
    norm_t = normalize_heading(title)
    if not norm_t:
        return None
    prefix_word, num_str, sub_words, sub_title = _parse_toc_heading_parts(norm_t)
    clean_norm_t = re.sub(r"[\s\.\-_]+", "", norm_t)
    sub_2 = " ".join(sub_words[:2]) if len(sub_words) >= 2 else ""
    sub_3 = " ".join(sub_words[:3]) if len(sub_words) >= 3 else ""

    candidates = [(pnum, norm_lines) for pnum, norm_lines in pages_data if pnum >= curr_min and norm_lines]

    # Tier 1: Exact whole-phrase (or boundary-safe compact) match in top heading block across remaining pages
    for pnum, norm_lines in candidates:
        heading_block = " ".join(norm_lines[:6])
        if _word_found(norm_t, heading_block):
            return pnum
        page_num = _page_top_numeral(norm_lines[:3], prefix_word) if num_str else ""
        if page_num and page_num != num_str:
            continue
        if any(_compact_found(clean_norm_t, re.sub(r"[\s\.\-_]+", "", l)) for l in norm_lines[:4]):
            return pnum
        if len(clean_norm_t) >= 12:
            clean_head = re.sub(r"[\s\.\-_]+", "", " ".join(norm_lines[:3]))
            if _compact_found(clean_norm_t, clean_head):
                return pnum

    # Tier 2: Chapter numeral line in top[:4] + prefix/subtitle confirmation
    if num_str:
        num_pat = (
            rf"^(?:{re.escape(prefix_word)}|CHAPTER|CAPITULO|PART|PARTE|BOOK|LIBRO|DISCURSO|SECCION|SECTION|CARTA|ACT|ACTO)?\s*{re.escape(num_str)}$"
            if prefix_word else rf"^{re.escape(num_str)}$"
        )
        for pnum, norm_lines in candidates:
            top = norm_lines[:6]
            heading_block = " ".join(top)
            has_num = any(re.match(num_pat, l) for l in top[:4])
            if not has_num and prefix_word:
                has_num = any(_word_found(f"{prefix_word} {num_str}", l) for l in top[:4])
            if has_num:
                if not sub_title or _word_found(sub_title, heading_block) or (sub_2 and _word_found(sub_2, heading_block)):
                    return pnum

    # Tier 3: Subtitle phrase in top heading block (only when no conflicting chapter number on that page)
    if sub_title and len(sub_title) >= 6:
        for pnum, norm_lines in candidates:
            top = norm_lines[:6]
            if num_str:
                page_num = _page_top_numeral(top, prefix_word)
                if page_num and page_num != num_str:
                    continue
            heading_block = " ".join(top)
            if _word_found(sub_title, heading_block) or (sub_3 and _word_found(sub_3, heading_block)):
                return pnum

    # Tier 4: Full-page fallback for mid-page headings / appendices (e.g. POSDATA), respecting chapter numerals
    if len(norm_t) >= 4:
        for pnum, norm_lines in candidates:
            if num_str:
                page_num = _page_top_numeral(norm_lines, prefix_word)
                if page_num and page_num != num_str:
                    continue
            if any(norm_t == l for l in norm_lines):
                return pnum
        if len(norm_t) >= 6:
            for pnum, norm_lines in candidates:
                if num_str:
                    page_num = _page_top_numeral(norm_lines, prefix_word)
                    if page_num and page_num != num_str:
                        continue
                all_block = " ".join(norm_lines)
                if _word_found(norm_t, all_block):
                    return pnum

    return None


def sync_idml_toc_from_pdf(idml_path: Path, pdf_path: Path) -> int:
    """
    Updates the TOC story in an IDML file directly based on real page numbers
    extracted from the generated PDF using PyMuPDF.
    Preserves dot leaders, tab stops, and guarantees monotonically non-decreasing page numbers.
    """
    import pymupdf
    idml_path = Path(idml_path)
    pdf_path = Path(pdf_path)
    if not idml_path.exists() or not pdf_path.exists():
        return 0

    doc = pymupdf.open(str(pdf_path))
    if len(doc) <= 2:
        return 0

    # 1. Identify front matter / TOC pages strictly in front matter
    toc_pages = detect_toc_pages(doc, start_page_index=2)

    last_toc_page = max(toc_pages) if toc_pages else 5
    if last_toc_page % 2 == 1:
        first_content_page = last_toc_page + 2
    else:
        first_content_page = last_toc_page + 1

    front_matter_pages = set(range(1, first_content_page))

    # Pre-parse body pages into normalized lines, skipping running headers
    pages_data = []
    for pno in range(len(doc)):
        pnum = pno + 1
        if pnum in front_matter_pages:
            pages_data.append((pnum, []))
            continue
        txt = doc[pno].get_text()
        raw_lines = [l.strip() for l in txt.split("\n") if l.strip()]
        clean_lines = [l for l in raw_lines if "|" not in l and not re.match(r"^\d+$", l)]
        norm_lines = [normalize_heading(l) for l in clean_lines]
        pages_data.append((pnum, norm_lines))

    doc.close()

    # 2. Extract TOC items from IDML story (understanding split division-label + subtitle pairs)
    from .toc_hierarchy_format import apply_toc_hierarchy_to_idml, is_division_label_only, strip_numbering_metadata

    toc_entries = []  # list of (entry_idx, match_title, raw_title, old_p)
    has_tabbed_toc = False
    raw_toc_lines = []
    with zipfile.ZipFile(idml_path, "r") as zin:
        for item in zin.infolist():
            if item.filename.startswith("Stories/Story_"):
                raw = zin.read(item.filename).decode("utf-8", errors="ignore")
                if any(k in raw.lower() for k in TOC_STYLE_KEYS):
                    try:
                        root = ET.fromstring(raw)
                        for psr in root.findall(".//ParagraphStyleRange"):
                            style = psr.attrib.get("AppliedParagraphStyle", "")
                            if _is_toc_style(style):
                                for csr in psr.findall(".//CharacterStyleRange"):
                                    for cnt in csr.findall(".//Content"):
                                        if not cnt.text:
                                            continue
                                        for line in cnt.text.split("\r"):
                                            if "\t" in line:
                                                has_tabbed_toc = True
                                            raw_toc_lines.append((item.filename, style, line))
                    except Exception:
                        pass

    pending_label = ""
    entry_idx = 0
    for _fname, style, line in raw_toc_lines:
        if "\t" in line:
            parts = line.split("\t", 1)
            t = re.sub(r"[\u2028\r\n\s]+", " ", parts[0]).strip()
            old_p = parts[1].strip()
            if t:
                match_title = f"{pending_label} {t}".strip() if pending_label else t
                toc_entries.append((entry_idx, match_title, t, old_p))
                entry_idx += 1
            pending_label = ""
        else:
            t = re.sub(r"[\u2028\r\n\s]+", " ", line).strip()
            if not t:
                continue
            if has_tabbed_toc or is_division_label_only(t, style):
                pending_label = t
            else:
                toc_entries.append((entry_idx, t, t, ""))
                entry_idx += 1

    if not toc_entries:
        if apply_toc_hierarchy_to_idml(idml_path):
            return 1
        return 0

    # 3. Match each TOC item to its exact landing page in the PDF
    page_mapping = {}
    curr_min = max(front_matter_pages) + 1

    for idx_e, match_title, sub_title, _old_p in toc_entries:
        matched_p = _match_toc_title_page(match_title, pages_data, curr_min)
        if matched_p is None and match_title != sub_title:
            matched_p = _match_toc_title_page(sub_title, pages_data, curr_min)

        if matched_p is not None:
            curr_min = matched_p
            page_mapping[idx_e] = matched_p
        else:
            page_mapping[idx_e] = curr_min

    # 4. Write synchronized page numbers back into IDML story
    updated_count = 0
    xml_changed = False
    temp_zip = idml_path.with_suffix(".temp.idml")

    # Style name keywords for styles whose non-table PSRs must always have
    # Hyphenation="false" (TOC lines, title page, copyright page). Note: "centre_align"
    # is also used inside data tables, so we apply Hyphenation="false" to non-table
    # PSRs only (never inside <Cell> / <Table>) and avoid forcing it on the shared
    # "centre_align" style definition in Styles.xml.
    NO_HYPH_KEYS = (
        "toc", "content",
        "main_page_title", "author_name",
        "verso_title", "verso_author",
        "copyright_text", "doublenine_books",
        "centre_align", "about_the_auther",
    )
    STYLE_NO_HYPH_KEYS = tuple(k for k in NO_HYPH_KEYS if k != "centre_align")

    def _iter_non_table_psrs(node):
        """Yield ParagraphStyleRange elements outside <Table> / <Cell>."""
        stack = [node]
        while stack:
            cur = stack.pop()
            tag = lname(cur.tag)
            if tag in ("Table", "Cell"):
                continue
            if tag == "ParagraphStyleRange":
                yield cur
            stack.extend(reversed(list(cur)))

    with zipfile.ZipFile(idml_path, "r") as zin, zipfile.ZipFile(temp_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        write_entry_idx = 0
        for item in zin.infolist():
            data = zin.read(item.filename)
            # Re-apply Hyphenation="false" on non-table title / copyright / TOC PSRs in every Story.
            # Count changes into updated_count so the export stage re-exports the PDF.
            if item.filename.startswith("Stories/Story_"):
                try:
                    _hroot = ET.fromstring(data)
                    _hchanged = False
                    for _psr in _iter_non_table_psrs(_hroot):
                        _st = _psr.attrib.get("AppliedParagraphStyle", "").lower()
                        if any(k in _st for k in NO_HYPH_KEYS):
                            if _psr.attrib.get("Hyphenation", "true").lower() != "false":
                                _psr.attrib["Hyphenation"] = "false"
                                _hchanged = True
                    if _hchanged:
                        data = ET.tostring(_hroot, encoding="utf-8", xml_declaration=True)
                        xml_changed = True
                except Exception:
                    pass
            # Also force Hyphenation="false" on non-table-shared ParagraphStyle definitions.
            if item.filename.endswith("Resources/Styles.xml"):
                try:
                    _sroot = ET.fromstring(data)
                    _schanged = False
                    for _ps in _sroot.iter():
                        if lname(_ps.tag) != "ParagraphStyle":
                            continue
                        _nm = (_ps.attrib.get("Name", "") + " " + _ps.attrib.get("Self", "")).lower()
                        if any(k in _nm for k in STYLE_NO_HYPH_KEYS):
                            if _ps.attrib.get("Hyphenation", "true").lower() != "false":
                                _ps.attrib["Hyphenation"] = "false"
                                _schanged = True
                    if _schanged:
                        data = ET.tostring(_sroot, encoding="utf-8", xml_declaration=True)
                        xml_changed = True
                except Exception:
                    pass
            if item.filename.startswith("Stories/Story_"):
                raw = data.decode("utf-8", errors="ignore")
                if any(k in raw.lower() for k in TOC_STYLE_KEYS):
                    try:
                        root = ET.fromstring(data)
                        story_changed = False
                        for psr in root.findall(".//ParagraphStyleRange"):
                            style = psr.attrib.get("AppliedParagraphStyle", "")
                            if _is_toc_style(style):
                                # Disable hyphenation on TOC paragraphs so a long title wraps
                                # to the next line instead of breaking with a "-".
                                if psr.attrib.get("Hyphenation", "true").lower() != "false":
                                    psr.attrib["Hyphenation"] = "false"
                                    story_changed = True
                                if strip_numbering_metadata(psr):
                                    story_changed = True
                                for csr in psr.findall(".//CharacterStyleRange"):
                                    for cnt in csr.findall(".//Content"):
                                        if not cnt.text:
                                            continue
                                        lines = cnt.text.split("\r")
                                        new_lines = []
                                        cnt_changed = False
                                        for line in lines:
                                            if "\t" in line:
                                                parts = line.split("\t", 1)
                                                t = re.sub(r"[\u2028\r\n\s]+", " ", parts[0]).strip()
                                                old_p = parts[1].strip()
                                                if t and write_entry_idx in page_mapping:
                                                    real_p = str(page_mapping[write_entry_idx])
                                                    write_entry_idx += 1
                                                    if real_p != old_p:
                                                        new_lines.append(f"{parts[0]}\t{real_p}")
                                                        cnt_changed = True
                                                        updated_count += 1
                                                    else:
                                                        new_lines.append(line)
                                                else:
                                                    if t:
                                                        write_entry_idx += 1
                                                    new_lines.append(line)
                                            else:
                                                t = re.sub(r"[\u2028\r\n\s]+", " ", line).strip()
                                                if t and not has_tabbed_toc and not is_division_label_only(t, style) and write_entry_idx in page_mapping:
                                                    real_p = str(page_mapping[write_entry_idx])
                                                    write_entry_idx += 1
                                                    new_lines.append(f"{line}\t{real_p}")
                                                    cnt_changed = True
                                                    updated_count += 1
                                                else:
                                                    if t and not has_tabbed_toc and not is_division_label_only(t, style):
                                                        write_entry_idx += 1
                                                    new_lines.append(line)

                                        if cnt_changed:
                                            cnt.text = "\r".join(new_lines)
                                            story_changed = True

                        if story_changed:
                            data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                            xml_changed = True
                    except Exception:
                        pass

            zout.writestr(item, data)

    if xml_changed:
        temp_zip.replace(idml_path)
    else:
        temp_zip.unlink(missing_ok=True)
    # Apply hierarchical TOC cleanup without forcing a redundant PDF re-export when 0 page numbers changed.
    apply_toc_hierarchy_to_idml(idml_path)
    return updated_count


