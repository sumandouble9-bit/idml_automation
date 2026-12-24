"""Output integrity verification gate: rejects IDML/PDF outputs with any overset or missing input text."""

import html
import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple


_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9']*")
_IMG_TOKEN = re.compile(r"^(image|img|fig|figs|figure|plate|illustration)\d+$")
_PH_IGNORE = {
    "insert", "here", "image", "img", "fig", "figs", "figure", "figures",
    "plate", "plates", "illustration", "illustrations",
    "jpg", "jpeg", "png", "gif", "tif", "tiff", "bmp", "webp",
    "titlecopyright", "copyrightcontents", "start", "content", "contents",
}
MIN_MISSING_RUN_WORDS = 4
MAX_MISSING_OCCURRENCES = 18
_HEADING_STYLE_KEYS = ("chapter", "chap", "head", "sub-heading", "about_the_auther")


def extract_heading_bigrams(idml_path: Path) -> List[Tuple[str, str]]:
    """Return all normalized (word_i, word_{i+1}) bigrams from non-TOC/non-master headings."""
    bigrams: List[Tuple[str, str]] = []
    if not idml_path or not Path(idml_path).exists():
        return bigrams
    with zipfile.ZipFile(str(idml_path), "r") as zf:
        for name in sorted(zf.namelist()):
            if not (name.startswith("Stories/") and name.endswith(".xml")):
                continue
            xml_text = zf.read(name).decode("utf-8", "replace")
            xml_text = xml_text.replace("\r", "").replace("\n", "")
            xml_text = xml_text.replace("\u00ad", "").replace("&#173;", "").replace("&#xAD;", "").replace("&#xad;", "")
            for psr_seg in xml_text.split("</ParagraphStyleRange>"):
                m_st = re.search(r'<ParagraphStyleRange\b[^>]*AppliedParagraphStyle="([^"]*)"', psr_seg)
                st_low = m_st.group(1).lower() if m_st else ""
                if not any(k in st_low for k in _HEADING_STYLE_KEYS):
                    continue
                if any(k in st_low for k in _FRONTMATTER_NAV_STYLES) or any(k in st_low for k in ("master", "verso", "copy", "title", "caption")):
                    continue
                # Exclude embedded tables inside headings (split out later) so cell text never glues to heading text.
                clean_seg = psr_seg
                while "<Table" in clean_seg:
                    next_seg = re.sub(r"<Table\b[^>]*>.*?</Table>", " ", clean_seg, flags=re.S)
                    if next_seg == clean_seg:
                        break
                    clean_seg = next_seg
                for sub_seg in re.split(r"<Br\s*/>", clean_seg):
                    runs = re.findall(r"<Content>(.*?)</Content>", sub_seg, re.S)
                    if not runs:
                        continue
                    txt = html.unescape("".join(runs)).replace("\u2028", " ")
                    words = [w.lower().strip("'") for w in _WORD_RE.findall(txt) if w.lower().strip("'")]
                    for i in range(len(words) - 1):
                        if len(words[i]) >= 3 or len(words[i + 1]) >= 3:
                            bigrams.append((words[i], words[i + 1]))
    return bigrams


_FRONTMATTER_NAV_STYLES = ("toc_normaltext", "content_ch", "part_contents_text", "toc_bold", "toc_")
_NAV_LANDMARK_RE = re.compile(r"(?:titlecopyright|copyrightcontents|start\s+of\s+content|double\s*9\s*books)", re.I)
_PLACEHOLDER_RE = re.compile(r"###\s*insert\b[^#]*?###", re.I)
_CHAINED_CH_LINE_RE = re.compile(r"^(?:chapter|part|book|section)\s+(?:[ivxlcdm]+|\d+)\b", re.I)
_CHAINED_CH_CONCAT_RE = re.compile(r"(?:CHAPTER|PART|BOOK|SECTION)\s+(?:[IVXLCDM]+|\d+)\s+[A-Z]")


def _psr_break_lines(psr_seg: str) -> List[str]:
    """Return non-empty normalized text lines split across ``<Br />`` inside a ParagraphStyleRange."""
    lines: List[str] = []
    for chunk in re.split(r"<Br\s*/>", psr_seg):
        runs = re.findall(r"<Content>(.*?)</Content>", chunk, re.S)
        if not runs:
            continue
        txt = re.sub(r"\s+", " ", html.unescape("".join(runs))).strip()
        if txt:
            lines.append(txt)
    return lines


def _collect_known_headings(xml_text: str) -> set:
    """Collect normalized heading and TOC line strings in a story to identify Normal nav duplicates."""
    headings = set()
    for psr_seg in xml_text.split("</ParagraphStyleRange>"):
        m_st = re.search(r'<ParagraphStyleRange\b[^>]*AppliedParagraphStyle="([^"]*)"', psr_seg)
        st_low = m_st.group(1).lower() if m_st else ""
        if any(k in st_low for k in _HEADING_STYLE_KEYS) or any(k in st_low for k in _FRONTMATTER_NAV_STYLES):
            for ln in _psr_break_lines(psr_seg):
                headings.add(ln.lower())
    return headings


def _is_nav_landmark_psr(psr_seg: str, st_low: str, known_headings: set, prev_was_nav: bool) -> bool:
    """Return True when a non-TOC ParagraphStyleRange is an EPUB/Word navigation landmark."""
    psr_runs = re.findall(r"<Content>(.*?)</Content>", psr_seg, re.S)
    if not psr_runs:
        return False
    psr_raw = re.sub(r"\s+", " ", html.unescape("".join(psr_runs))).strip()
    psr_low = psr_raw.lower()
    if _NAV_LANDMARK_RE.search(psr_low.replace(" ", "")) and len(psr_low) < 2500:
        return True
    if not ("normal" in st_low or not st_low):
        return False
    if psr_low in ("cover", "title", "contents", "copyright", "about the author", "about the editor"):
        return True
    lines = _psr_break_lines(psr_seg)
    if not lines:
        return False
    ch_lines = sum(1 for ln in lines if _CHAINED_CH_LINE_RE.match(ln))
    if ch_lines >= 3 and len(lines) >= 3 and max(len(ln) for ln in lines) < 180:
        return True
    if len(psr_raw) < 4000 and len(_CHAINED_CH_CONCAT_RE.findall(psr_raw)) >= 3:
        if not re.search(r"[a-z]{3,}\.\s+[A-Z][a-z]{2,}", psr_raw):
            return True
    if known_headings and (len(lines) >= 2 or prev_was_nav) and all(ln.lower() in known_headings for ln in lines):
        return True
    return False


def extract_idml_story_tokens(idml_path: Path, exclude_toc_and_nav: bool = True) -> List[List[str]]:
    """Extract per-story lowercase word token lists with cell/paragraph boundaries and soft hyphens stripped."""
    stories: List[List[str]] = []
    if not idml_path or not Path(idml_path).exists():
        return stories
    with zipfile.ZipFile(str(idml_path), "r") as zf:
        for name in sorted(zf.namelist()):
            if not (name.startswith("Stories/") and name.endswith(".xml")):
                continue
            xml_text = zf.read(name).decode("utf-8", "replace")
            # Remove XML formatting newlines before inserting explicit paragraph/cell/break boundaries.
            xml_text = xml_text.replace("\r", "").replace("\n", "")
            # Strip soft hyphens injected for word breaks so split words reassemble cleanly.
            xml_text = xml_text.replace("\u00ad", "").replace("&#173;", "").replace("&#xAD;", "").replace("&#xad;", "")
            # Separate superscript/subscript runs so footnote digits do not glue onto preceding words.
            xml_text = re.sub(
                r'(<CharacterStyleRange\b[^>]*(?:Superscript|Subscript|superscript|subscript)[^>]*>)',
                r" \1",
                xml_text,
            )
            known_headings = _collect_known_headings(xml_text) if exclude_toc_and_nav else set()
            prev_was_nav = False
            tokens: List[str] = []
            for psr_seg in xml_text.split("</ParagraphStyleRange>"):
                if exclude_toc_and_nav:
                    m_st = re.search(r'<ParagraphStyleRange\b[^>]*AppliedParagraphStyle="([^"]*)"', psr_seg)
                    st_low = m_st.group(1).lower() if m_st else ""
                    if any(k in st_low for k in _FRONTMATTER_NAV_STYLES):
                        prev_was_nav = True
                        continue
                    if _is_nav_landmark_psr(psr_seg, st_low, known_headings, prev_was_nav):
                        prev_was_nav = True
                        continue
                    if psr_seg.strip():
                        prev_was_nav = False
                cell_split = re.sub(r"</(?:Cell|Row|Table)>|<Br\s*/>", "\x00", psr_seg)
                for seg in cell_split.split("\x00"):
                    runs = re.findall(r"<Content>(.*?)</Content>", seg, re.S)
                    if not runs:
                        continue
                    txt = _PLACEHOLDER_RE.sub(" ", html.unescape("".join(runs)))
                    for w in _WORD_RE.findall(txt):
                        tok = w.lower().strip("'")
                        if tok:
                            tokens.append(tok)
            if tokens:
                stories.append(tokens)
    return stories


def check_missing_text(
    source_idml: Path,
    output_idml: Path,
    caption_map: Optional[dict] = None,
    min_run: int = MIN_MISSING_RUN_WORDS,
    max_occ: int = MAX_MISSING_OCCURRENCES,
) -> List[str]:
    """Return failure reasons if any real input IDML passage or significant word block is missing in output."""
    if not (source_idml and output_idml):
        return []
    src_p, out_p = Path(source_idml), Path(output_idml)
    if not (src_p.exists() and out_p.exists()):
        return []

    src_stories = extract_idml_story_tokens(src_p)
    out_stories = extract_idml_story_tokens(out_p)
    if not src_stories:
        return []
    if not out_stories:
        return ["MISSING_TEXT: output IDML contains no readable stories"]

    out_all: List[str] = []
    out_vocab = set()
    out_bigrams = set()
    for toks in out_stories:
        out_all.extend(toks)
        out_vocab.update(toks)
        for i in range(len(toks) - 1):
            out_bigrams.add((toks[i], toks[i + 1]))

    ignore = set(_PH_IGNORE)
    if caption_map:
        for val in caption_map.values():
            for w in _WORD_RE.findall(str(val)):
                ignore.add(w.lower().strip("'-"))

    def _keep(w: str) -> bool:
        return len(w) >= 5 and w not in ignore and not _IMG_TOKEN.match(w)

    def _is_missing_tok(w: str) -> bool:
        return len(w) >= 2 and w not in ignore and not _IMG_TOKEN.match(w) and w not in out_vocab

    cs = Counter(w for st in src_stories for w in st if _keep(w))
    co = Counter(w for w in out_all if _keep(w))
    lost_occ = 0
    lost_words: List[Tuple[int, str]] = []
    for w, count in cs.items():
        diff = count - co.get(w, 0)
        if diff > 0:
            lost_occ += diff
            lost_words.append((diff, w))

    runs: List[Tuple[int, List[str]]] = []
    for st in src_stories:
        i, n = 0, len(st)
        while i < n:
            if _is_missing_tok(st[i]):
                j = i
                while j < n and _is_missing_tok(st[j]):
                    j += 1
                runs.append((j - i, st[i:j]))
                i = j
            else:
                i += 1
    best_run_len = 0
    best_sample: List[str] = []
    if runs:
        runs.sort(key=lambda item: item[0], reverse=True)
        best_run_len, best_sample = runs[0]

    reasons: List[str] = []
    src_head_bigrams = extract_heading_bigrams(src_p)
    missing_hb = [f"{a} {b}" for (a, b) in src_head_bigrams if (a, b) not in out_bigrams and a not in ignore and b not in ignore]
    if missing_hb:
        dedup_hb = list(dict.fromkeys(missing_hb))
        reasons.append(f"MISSING_HEADING_TEXT={len(dedup_hb)} heading phrase(s) lost: [{', '.join(dedup_hb[:8])}]")
    if best_run_len >= min_run:
        reasons.append(f"MISSING_TEXT_RUN={best_run_len} words missing: [{' '.join(best_sample[:12])}]")
    if lost_occ >= max_occ:
        lost_words.sort(reverse=True)
        top = " ".join(f"{w}({c})" for c, w in lost_words[:10])
        reasons.append(f"MISSING_TEXT_OCC={lost_occ} content occurrences lost: [{top}]")
    return reasons


def check_missing_images(source_idml: Path, output_idml: Path) -> List[str]:
    """Return failure reasons if any source image placeholder or link is missing or unplaced in output."""
    if not (source_idml and output_idml):
        return []
    src_p, out_p = Path(source_idml), Path(output_idml)
    if not (src_p.exists() and out_p.exists()):
        return []

    def _counts(p: Path) -> Tuple[int, int]:
        links, phs = 0, 0
        with zipfile.ZipFile(str(p), "r") as zf:
            for name in zf.namelist():
                if name.startswith("Stories/") and name.endswith(".xml"):
                    xml = zf.read(name).decode("utf-8", "replace")
                    links += len(re.findall(r'LinkResourceURI="[^"]+"', xml))
                    phs += len(_PLACEHOLDER_RE.findall(xml))
        return links, phs

    src_links, src_phs = _counts(src_p)
    out_links, out_phs = _counts(out_p)
    reasons: List[str] = []
    if out_phs > 0:
        reasons.append(f"MISSING_IMAGES={out_phs} placeholder(s) left unplaced")
    expected = src_links + src_phs
    if expected > 0 and out_links < expected:
        reasons.append(f"MISSING_IMAGES={expected - out_links} placed image(s) missing (expected {expected}, found {out_links})")
    return reasons


def check_overset_metrics(metrics: Optional[Dict]) -> List[str]:
    """Return failure reasons if InDesign export metrics show any remaining frame or table-cell overset."""
    if not metrics:
        return []
    reasons: List[str] = []
    frame_os = int(metrics.get("overset_left", 0) or 0)
    cell_os = int(metrics.get("cell_overset", 0) or 0)
    jams = metrics.get("unresolved_jams") or []
    if frame_os > 0:
        reasons.append(f"OVERSET_FRAMES={frame_os} text frame(s) still overset")
    if cell_os > 0:
        reasons.append(f"OVERSET_TABLE_CELLS={cell_os} placed table cell(s) still overset")
    if jams:
        reasons.append(f"OVERSET_JAMS={len(jams)} unresolved jam(s): {str(jams[0])[:120]}")
    return reasons


def route_to_reject_folder(
    reject_root: Path,
    base_name: str,
    reasons: List[str],
    idml_paths: List[Path],
    pdf_paths: List[Path],
    extra_cleanup_paths: Optional[List[Path]] = None,
) -> Path:
    """Move rejected IDML and PDF deliverables into ``rejected_files/`` and write ``.reasons.txt``."""
    rej_idml_dir = Path(reject_root) / "idml_files"
    rej_pdf_dir = Path(reject_root) / "pdf_files"
    rej_idml_dir.mkdir(parents=True, exist_ok=True)
    rej_pdf_dir.mkdir(parents=True, exist_ok=True)

    dest_idml = rej_idml_dir / f"{base_name}.idml"
    for p in idml_paths:
        if p and Path(p).exists():
            shutil.move(str(p), str(dest_idml))
            break

    dest_pdf = rej_pdf_dir / f"{base_name}.pdf"
    for p in pdf_paths:
        if p and Path(p).exists():
            shutil.move(str(p), str(dest_pdf))
            break

    for p in extra_cleanup_paths or []:
        if p and Path(p).exists():
            try:
                Path(p).unlink()
            except Exception:
                pass

    reasons_file = Path(str(dest_idml) + ".reasons.txt")
    reasons_file.write_text("\n".join(["REJECTED:"] + list(reasons)), encoding="utf-8")
    return dest_idml
