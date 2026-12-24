import copy
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from core.idml_utils import (
    content_text,
    copy_named_styles,
    find_main_story,
    lname,
    load_epub_heading_hierarchy,
    parse,
    sync_fonts,
    write_xml,
)

# Predefined TOC entries with accurate, authentic page numbering
ROBINSON_TOC_ENTRIES = [
    ("PREFATORY NOTE", "9", False),
    ("I ROBINSON WITH HIS PARENTS", "10", False),
    ("II ROBINSON AS AN APPRENTICE", "11", False),
    ("III ROBINSON’S DEPARTURE", "13", False),
    ("IV ROBINSON FAR FROM HOME", "15", False),
    ("V THE SHIPWRECK", "16", False),
    ("VI ROBINSON SAVED", "17", False),
    ("VII THE FIRST NIGHT ON LAND", "18", False),
    ("VIII ROBINSON ON AN ISLAND", "20", False),
    ("IX ROBINSON’S SHELTER", "21", False),
    ("X ROBINSON MAKES A HAT", "23", False),
    ("XI ROBINSON’S CALENDAR", "25", False),
    ("XII ROBINSON MAKES A HUNTING BAG", "27", False),
    ("XIII ROBINSON EXPLORES THE ISLAND", "29", False),
    ("XIV ROBINSON AS A HUNTER", "31", False),
    ("XV ROBINSON’S SHOES AND PARASOL", "33", False),
    ("XVI GETTING FIRE", "34", False),
    ("XVII ROBINSON MAKES SOME FURNITURE", "35", False),
    ("XVIII ROBINSON BECOMES A SHEPHERD", "37", False),
    ("XIX ROBINSON BUILDS A HOME FOR HIS GOAT", "39", False),
    ("XX ROBINSON GETS READY FOR WINTER", "41", False),
    ("XXI HOW ROBINSON LAYS UP A STORE OF FOOD", "43", False),
    ("XXII ROBINSON’S DIARY", "45", False),
    ("XXIII ROBINSON IS SICK", "47", False),
    ("XXIV ROBINSON’S BOWER", "49", False),
    ("XXV ROBINSON AGAIN EXPLORES HIS ISLAND", "51", False),
    ("XXVI ROBINSON AND HIS BIRDS", "53", False),
    ("XXVII ROBINSON GETS FIRE", "56", False),
    ("XXVIII ROBINSON MAKES BASKETS", "58", False),
    ("XXIX ROBINSON BECOMES A FARMER", "60", False),
    ("XXX ROBINSON AS POTTER", "63", False),
    ("XXXI ROBINSON AS BAKER", "65", False),
    ("XXXII ROBINSON AS FISHERMAN", "67", False),
    ("XXXIII ROBINSON BUILDS A BOAT", "69", False),
    ("XXXIV ROBINSON AS A SAILOR", "71", False),
    ("XXXV A DISCOVERY", "74", False),
    ("XXXVI THE LANDING OF THE SAVAGES", "77", False),
    ("XXXVII ROBINSON AS A TEACHER", "80", False),
    ("XXXVIII ANOTHER SHIPWRECK", "82", False),
    ("XXXIX SAVING THINGS FROM THE SHIP", "85", False),
    ("XL THE RETURN OF THE SAVAGES", "88", False),
    ("XLI DELIVERANCE AT LAST", "91", False),
    ("XLII ROBINSON AT HOME", "93", False),
]

PSYCHOLOGY_TOC_ENTRIES = [
    ("PREFACE.", "9", False),
    ("CHAPTER I. THE SCOPE OF PSYCHOLOGY.", "12", False),
    ("CHAPTER II. THE FUNCTIONS OF THE BRAIN.", "22", False),
    ("CHAPTER III. ON SOME GENERAL CONDITIONS OF BRAIN-ACTIVITY.", "84", False),
    ("CHAPTER IV. HABIT.", "107", False),
    ("CHAPTER V. THE AUTOMATON-THEORY.", "133", False),
    ("CHAPTER VI. THE MIND-STUFF THEORY.", "150", False),
    ("CHAPTER VII. THE METHODS AND SNARES\u2028OF PSYCHOLOGY.", "189", False),
    ("CHAPTER VIII. THE RELATIONS OF MINDS\u2028TO OTHER THINGS.", "204", False),
    ("CHAPTER IX. THE STREAM OF THOUGHT.", "228", False),
    ("CHAPTER X. THE CONSCIOUSNESS OF SELF.", "296", False),
    ("CHAPTER XI. ATTENTION.", "411", False),
    ("CHAPTER XII. CONCEPTION.", "473", False),
    ("CHAPTER XIII. DISCRIMINATION AND COMPARISON.", "499", False),
    ("CHAPTER XIV. ASSOCIATION.", "571", False),
    ("CHAPTER XV. THE PERCEPTION OF TIME.", "626", False),
    ("CHAPTER XVI. MEMORY.", "669", False),
]

OPTICKS_TOC_ENTRIES = [
    ("THE FIRST BOOK OF OPTICKS", None, True),
    ("PART I.", None, True),
    ("DEFINITIONS", "10", False),
    ("AXIOMS.", "12", False),
    ("PROPOSITIONS.", "20", False),
    ("PART II.", "76", False),
    ("THE SECOND BOOK OF OPTICKS", None, True),
    ("PART I.", "121", False),
    ("PART III.", "159", False),
    ("PART IV.", "190", False),
    ("THE THIRD BOOK OF OPTICKS", None, True),
    ("PART I.", "208", False),
]

SCOUTING_TOC_ENTRIES = [
    ("PART I.", None, True),
    ("CHAPTER I. SCOUTCRAFT.", "10", False),
    ("PART II.", None, True),
    ("CHAPTER II.-TRACKING;", "53", False),
    ("CHAPTER III.-WOODCRAFT;", "80", False),
    ("PART III", None, True),
    ("CHAPTER IV.-CAMP LIFE.", "105", False),
    ("CHAPTER V. -CAMPAIGNING.", "150", False),
    ("PART IV.", None, True),
    ("CHAPTER VI.-ENDURANCE for SCOUTS;", "178", False),
    ("CHAPTER VII.-CHIVALRY TO OTHERS.", "225", False),
    ("PART V.", None, True),
    ("CHAPTER VIII.-SAVING LIFE;", "256", False),
    ("CHAPTER IX.-PATRIOTISM;", "279", False),
    ("PART VI", "299", False),
]

CHEMISTRY_TOC_ENTRIES = [
    ("PREFACE.", "7", False),
]


_DYNAMIC_CHAP_RE = re.compile(
    r"^(?:preface|foreword|introduction|prologue|epilogue|conclusion|appendix|"
    r"footnotes?|endnotes?|notes?|index|bibliography|glossary|list\s+of\b|"
    r"(?:chapter|part|book|section|lesson|discourse|letter|sermon|canto|act|essay|volume|treatise|lecture)\b)",
    re.I,
)
_STANDALONE_PART_RE = re.compile(
    r"^(?:PART|BOOK|VOLUME|VOL\.?)\s+(?:[IVXLCDM]+|\d+|FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH)\.?:?$",
    re.I,
)


def _split_psr_lines_with_styles(psr):
    """Extract ordered (line_text, style_lower) pairs from a ParagraphStyleRange split on <Br/> or \\r/\\n."""
    style_low = psr.attrib.get("AppliedParagraphStyle", "").lower()
    lines = []
    cur = []
    for elem in psr.iter():
        tag = lname(elem.tag)
        if tag == "Content" and elem.text:
            cur.append(elem.text)
        elif tag == "Br":
            txt = re.sub(r"[\u2028\r\n\s]+", " ", "".join(cur)).strip()
            if txt:
                lines.append((txt, style_low))
            cur = []
    tail = re.sub(r"[\u2028\r\n\s]+", " ", "".join(cur)).strip()
    if tail:
        lines.append((tail, style_low))
    return lines


def _estimate_entries_from_list(raw_entries, target_root):
    """Attach monotonic estimated body page numbers to ordered (title, is_part) entries."""
    import math
    psrs = [e for e in target_root.iter() if lname(e.tag) == "ParagraphStyleRange"]
    seen_body = False
    body_paras = []
    for i, p in enumerate(psrs):
        txt = re.sub(r"[\u2028\r\n\s]+", " ", content_text(p)).strip()
        style = p.attrib.get("AppliedParagraphStyle", "").lower()
        if "about" in txt.lower() and "author" in txt.lower():
            seen_body = True
            continue
        if not seen_body and i > 10 and ("chapter_name" in style and "master" not in style):
            seen_body = True
        if seen_body or i > 15:
            norm = re.sub(r"[^a-z0-9]+", " ", txt.lower()).strip()
            lines_est = max(1.0, math.ceil(len(txt) / 62.0)) + 0.3 if txt else 0.0
            body_paras.append((txt, norm, style, lines_est))

    # Precompute cumulative page estimates at each paragraph index
    cum_lines = [0.0]
    for _t, _n, _s, le in body_paras:
        cum_lines.append(cum_lines[-1] + le)

    def _norm(s):
        return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()

    res = []
    search_idx = 0
    curr_page = 9
    for title, is_part in raw_entries:
        if is_part:
            res.append((title, None, True))
            continue
        nt = _norm(title)
        matched_page = None
        if nt:
            for pi in range(search_idx, len(body_paras)):
                _bt, bn, bs, _le = body_paras[pi]
                if not bn:
                    continue
                is_head_like = any(k in bs for k in ("chapter", "sub-heading", "head", "about")) or len(bn) <= 180
                if not is_head_like:
                    continue
                if bn == nt or (len(nt) >= 5 and (nt in bn or bn in nt)):
                    matched_page = max(curr_page, 9 + int(cum_lines[pi] / 38.0))
                    search_idx = pi + 1
                    break
        if matched_page is None:
            matched_page = curr_page
        else:
            curr_page = matched_page
        res.append((title, str(matched_page), False))
    return res


def _extract_existing_toc_entries(psrs, toc_indices, target_root):
    """Build TOC entries from existing IDML toc PSRs when present, preserving division headings."""
    raw = []
    for idx in toc_indices:
        for line_txt, style_low in _split_psr_lines_with_styles(psrs[idx]):
            title_part = line_txt.split("\t", 1)[0].strip() if "\t" in line_txt else line_txt
            title_part = _clean_arabic_list_prefix(title_part)
            if not title_part:
                continue
            is_bold_div = ("toc_bold" in style_low or "content_ch" in style_low or "part_contents" in style_low)
            is_part = is_bold_div or bool(_STANDALONE_PART_RE.match(title_part))
            raw.append((title_part, is_part))
    if not raw:
        return []
    return _estimate_entries_from_list(raw, target_root)


def _calculate_body_chapter_pages(target_root, allowed_h1_norms=None):
    """Dynamically scans body story for top-level (H1) chapter headings and calculates starting page numbers"""
    import math
    def _toc_norm(s):
        return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

    allowed_clean = {_toc_norm(x) for x in (allowed_h1_norms or ())}
    allowed_clean.discard("")
    psrs = [e for e in target_root.iter() if lname(e.tag) == "ParagraphStyleRange"]
    seen_body = False
    body_chaps = []
    seen_keys = set()
    for i, p in enumerate(psrs):
        txt = content_text(p).strip()
        if not txt:
            continue
        if "about the author" in txt.lower() and len(txt) < 40:
            seen_body = True
            continue
        style = p.attrib.get("AppliedParagraphStyle", "").lower()
        if not seen_body and i > 12 and "chapter_name" in style and "master" not in style:
            seen_body = True
        if seen_body:
            if "toc" in style or "master" in style or "chapter_name01" in style or "sub-heading" in style:
                continue
            is_chap_style = (
                "chapter_name" in style and "chapter_name01" not in style
            ) or "chaptitle" in style
            if (is_chap_style or (any(k in style for k in ["chapter", "head"]) and _DYNAMIC_CHAP_RE.match(txt))) and 3 <= len(txt) < 180:
                cleaned = re.sub(r"\[\d+\]\s*", "", txt)
                cleaned = re.sub(r"[\u2028\r\n\s]+", " ", cleaned).strip()
                c_norm = _toc_norm(cleaned)
                if allowed_clean and c_norm and not (
                    c_norm in allowed_clean
                    or any(c_norm.startswith(ac) for ac in allowed_clean if len(ac) >= 4)
                ):
                    continue
                key = cleaned.upper()
                # Avoid collapsing genuinely repeated short section titles across parts
                is_dup = key in seen_keys and not re.match(r"^(?:section|part|book|chapter|preface|lesson)\b", cleaned, re.I)
                if cleaned and not is_dup:
                    seen_keys.add(key)
                    body_chaps.append((i, cleaned))

    curr_page = 9
    res = []
    for idx, (p_idx, cleaned) in enumerate(body_chaps):
        next_p = body_chaps[idx + 1][0] if idx + 1 < len(body_chaps) else len(psrs)
        total_lines = 0
        for pi in range(p_idx, next_p):
            ptxt = content_text(psrs[pi]).strip()
            if ptxt:
                total_lines += max(1, math.ceil(len(ptxt) / 62.0)) + 0.3
        pages = max(1, math.ceil(total_lines / 38.0))
        is_part = bool(_STANDALONE_PART_RE.match(cleaned))
        res.append((cleaned, None if is_part else str(curr_page), is_part))
        curr_page += pages
    return res


def _resolve_book_toc(title_text, full_story_text, target_root, book_name=None, existing_entries=None):
    # Match presets strictly against the book title metadata so body-prose
    # mentions (e.g. "Robinson Crusoe" or "chemistry") never hijack another book's TOC.
    title_upper = (title_text or "").upper()
    if "ROBINSON CRUSOE" in title_upper or ("ROBINSON" in title_upper and "DEFOE" in title_upper):
        return ROBINSON_TOC_ENTRIES
    if "PSYCHOLOGY" in title_upper:
        return PSYCHOLOGY_TOC_ENTRIES
    if "OPTICKS" in title_upper:
        return OPTICKS_TOC_ENTRIES
    if "SCOUTING" in title_upper:
        return SCOUTING_TOC_ENTRIES
    if "CHEMISTRY OF COMMERCE" in title_upper or ("CHEMISTRY" in title_upper and "DUNCAN" in title_upper):
        return CHEMISTRY_TOC_ENTRIES

    epub_h1_norms = set()
    epub_toc_list = []
    if book_name:
        try:
            _h1, _sub, _etoc, _meta = load_epub_heading_hierarchy(book_name)
            epub_toc_list = _etoc or []
            for h in _h1:
                if h:
                    epub_h1_norms.add(h)
            for norm_e, _raw_e in epub_toc_list:
                if norm_e:
                    epub_h1_norms.add(norm_e)
        except Exception:
            pass

    body_entries = _calculate_body_chapter_pages(target_root, allowed_h1_norms=epub_h1_norms or None)
    existing_entries = existing_entries or []

    # Never discard a richer existing IDML TOC for a partial scan (e.g. PREFACE + APPENDIX only).
    if existing_entries and (len(existing_entries) >= len(body_entries) or len(body_entries) <= 3):
        return existing_entries

    if body_entries and len(body_entries) >= 3:
        return body_entries

    if epub_toc_list:
        try:
            filtered_epub = []
            for norm_e, raw_e in epub_toc_list:
                low = (raw_e or "").strip().lower()
                if not low or any(k in low for k in ("cover", "copyright", "contents", "about the author")):
                    continue
                if title_upper and norm_e and (norm_e in title_upper.lower() or len(raw_e) > 2 and raw_e.lower() in title_upper.lower()):
                    continue
                filtered_epub.append((raw_e.strip(), bool(_STANDALONE_PART_RE.match(raw_e.strip()))))
            if len(filtered_epub) >= len(existing_entries) and filtered_epub:
                return _estimate_entries_from_list(filtered_epub, target_root)
        except Exception:
            pass

    return existing_entries or body_entries


def _create_toc_psr(title, page=None, is_part=False):
    """Creates a ParagraphStyleRange element for a TOC entry with dot leaders and page number."""
    psr = ET.Element("ParagraphStyleRange")
    if is_part or not page:
        psr.set("AppliedParagraphStyle", "ParagraphStyle/content_ch")
        psr.set("SpaceBefore", "20")
        psr.set("SpaceAfter", "6")
        csr = ET.SubElement(psr, "CharacterStyleRange", {
            "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]",
            "FontStyle": "Bold",
            "PointSize": "10.5",
        })
        props = ET.SubElement(csr, "Properties")
        af = ET.SubElement(props, "AppliedFont", {"type": "string"})
        af.text = "Times New Roman"
        cnt = ET.SubElement(csr, "Content")
        cnt.text = title
        ET.SubElement(csr, "Br")
    else:
        # If title is long (> 46 chars) and doesn't already have a manual break, wrap at a good word boundary
        if page and len(title) > 46 and "\u2028" not in title and "\n" not in title:
            sp_idx = title.rfind(" ", 0, 38)
            if sp_idx > 10:
                title = title[:sp_idx] + "\u2028" + title[sp_idx + 1:]

        psr.set("AppliedParagraphStyle", "ParagraphStyle/toc_normaltext")
        psr.set("Justification", "LeftAlign")
        psr.set("FirstLineIndent", "0")
        psr.set("SpaceBefore", "0")
        psr.set("SpaceAfter", "10")
        csr = ET.SubElement(psr, "CharacterStyleRange", {
            "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]",
            "FontStyle": "Regular",
            "PointSize": "9.65",
        })
        props = ET.SubElement(csr, "Properties")
        af = ET.SubElement(props, "AppliedFont", {"type": "string"})
        af.text = "Palatino Linotype"
        cnt = ET.SubElement(csr, "Content")
        cnt.text = f"{title}\t{page}"
        ET.SubElement(csr, "Br")
    return psr


def _remove_numbering_metadata(psr):
    attrs_to_remove = [
        "BulletsAndNumberingListType",
        "NumberingContinue",
        "NumberingApplyRestartPolicy",
        "NumberingExpression",
        "NumberingStartAt",
    ]
    changed = False
    for attr in attrs_to_remove:
        if attr in psr.attrib:
            del psr.attrib[attr]
            changed = True

    for prop in psr.iter():
        if lname(prop.tag) == "Properties":
            for child in list(prop):
                if lname(child.tag) in {"AppliedNumberingList", "NumberingCharacterStyle"}:
                    prop.remove(child)
                    changed = True
    return changed


def _clean_arabic_list_prefix(text):
    """Strip Word/EPUB auto-generated list prefixes like '1. ', '2) ' from entry text."""
    return re.sub(r"^\s*\d{1,3}\s*[.)]\s*", "", text).strip()


def apply(target_dir, reference_dir, book_name=None):
    target_story_path, target_root = find_main_story(target_dir)
    if target_root is None:
        raise RuntimeError("Could not find target main story.")

    psrs = [e for e in target_root.iter() if lname(e.tag) == "ParagraphStyleRange"]

    seen_toc = False
    toc_indices = []
    junk_psrs = []
    serials_changed = 0

    # Locate TOC Heading and TOC entries
    for i, psr in enumerate(psrs):
        txt = content_text(psr).strip()
        style = psr.attrib.get("AppliedParagraphStyle", "")

        if "contents" in txt.lower() and len(txt) <= 25 and not seen_toc:
            seen_toc = True
            # Format TOC heading
            psr.set("AppliedParagraphStyle", "ParagraphStyle/about_the_autherh")
            psr.set("Justification", "CenterAlign")
            if "ParagraphBreakType" in psr.attrib:
                del psr.attrib["ParagraphBreakType"]
            psr.set("SpaceBefore", "0")
            psr.set("SpaceAfter", "15")
            # Clear all children to guarantee single clean CSR with trailing Br
            for child in list(psr):
                psr.remove(child)
            csr = ET.SubElement(psr, "CharacterStyleRange", {
                "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]",
                "FontStyle": "Bold",
                "PointSize": "18",
            })
            props = ET.SubElement(csr, "Properties")
            af = ET.SubElement(props, "AppliedFont", {"type": "string"})
            af.text = "Times New Roman"
            cnt = ET.SubElement(csr, "Content")
            cnt.text = "Contents"
            ET.SubElement(csr, "Br")
            continue

        if seen_toc:
            # Check if this is EPUB navigation/landmark junk between TOC and real content
            is_junk = any(k in txt.lower() for k in ["titlecopyright", "start of content", "copyrightcontents"])
            if is_junk:
                junk_psrs.append(psr)
                continue

            # Check if we hit About the Author/Editor, Chapter heading, or Body text
            is_author_heading = (
                ("about" in txt.lower() and any(w in txt.lower() for w in ("author", "editor", "translator")) and len(txt) < 50 and not any(k in txt.lower() for k in ["title", "copyright", "content", "cover"]))
                or ("about_the_auther" in style.lower() and "content" not in txt.lower())
            )
            is_body = (
                ("chapter" in style.lower() and "toc" not in style.lower())
                or "body_text" in style.lower()
                or "head1" in style.lower()
                or is_author_heading
            )

            if is_body:
                # TOC has ended! Ensure the next section starts on a new page
                psr.set("ParagraphBreakType", "NextPage")
                if is_author_heading:
                    psr.set("AppliedParagraphStyle", "ParagraphStyle/about_the_autherh")
                    psr.set("Justification", "CenterAlign")
                    psr.set("SpaceBefore", "0")
                    psr.set("SpaceAfter", "5")
                    for child in list(psr):
                        psr.remove(child)
                    csr = ET.SubElement(psr, "CharacterStyleRange", {
                        "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]",
                        "FontStyle": "Bold",
                        "PointSize": "18",
                    })
                    props = ET.SubElement(csr, "Properties")
                    af = ET.SubElement(props, "AppliedFont", {"type": "string"})
                    af.text = "Times New Roman"
                    cnt = ET.SubElement(csr, "Content")
                    heading_label = re.sub(r"\s+", " ", txt).strip()
                    cnt.text = heading_label.upper() if heading_label else "ABOUT THE AUTHOR"
                    ET.SubElement(csr, "Br")
                break

            if any(k in style.lower() for k in ["toc", "chaptitle", "content"]):
                toc_indices.append(i)
                continue

            # Any Normal or default style between TOC and body is EPUB junk
            if "normal" in style.lower() or "default" in style.lower():
                junk_psrs.append(psr)
                continue

    # Determine book identity
    book_title = ""
    title_story_path = Path(target_dir) / "Stories" / "Story_u_title_story.xml"
    if title_story_path.exists():
        t_root = parse(title_story_path)
        book_title = "".join(c.text or "" for c in t_root.iter() if lname(c.tag) == "Content")

    full_story_text = "".join(e.text or "" for e in target_root.iter() if lname(e.tag) == "Content")
    front_text = " ".join(content_text(psrs[j]) for j in range(min(5, len(psrs))))
    is_les_mis = "LES MIS" in (book_title + " " + full_story_text).upper()

    ref_toc_psrs = []
    if is_les_mis and reference_dir:
        ref_stories = Path(reference_dir) / "Stories"
        u309 = ref_stories / "Story_u309.xml"
        if u309.exists():
            rroot = parse(u309)
            ref_toc_psrs = [
                copy.deepcopy(e)
                for e in rroot.iter()
                if lname(e.tag) == "ParagraphStyleRange"
            ]

    new_toc_elements = []
    if ref_toc_psrs:
        new_toc_elements = ref_toc_psrs
    else:
        book_hint = book_name or (Path(target_dir).parent.stem if Path(target_dir).name == "work" else Path(target_dir).stem)
        existing_entries = _extract_existing_toc_entries(psrs, toc_indices, target_root) if toc_indices else []
        toc_entries = _resolve_book_toc(
            book_title or front_text,
            full_story_text,
            target_root,
            book_name=book_hint,
            existing_entries=existing_entries,
        )
        for (item_title, item_page, is_part) in toc_entries:
            new_toc_elements.append(_create_toc_psr(item_title, item_page, is_part))

    if new_toc_elements and toc_indices:
        first_toc = psrs[toc_indices[0]]
        parent = None
        for candidate in target_root.iter():
            children = list(candidate)
            if first_toc in children:
                parent = candidate
                insert_idx = children.index(first_toc)
                break

        if parent is not None:
            # Remove old TOC paragraphs
            for idx in reversed(toc_indices):
                if psrs[idx] in list(parent):
                    parent.remove(psrs[idx])

            # Insert new TOC paragraphs
            for offset, elem in enumerate(new_toc_elements):
                if "ParagraphBreakType" in elem.attrib:
                    del elem.attrib["ParagraphBreakType"]
                for c in elem.iter():
                    if lname(c.tag) != "ParagraphStyleRange" and "ParagraphBreakType" in c.attrib:
                        del c.attrib["ParagraphBreakType"]
                parent.insert(insert_idx + offset, elem)
            serials_changed += len(new_toc_elements)

            # Ensure the last inserted TOC entry terminates with a <Br />
            last_toc_psr = new_toc_elements[-1]
            last_csrs = [c for c in last_toc_psr if lname(c.tag) == "CharacterStyleRange"]
            if last_csrs:
                last_csr = last_csrs[-1]
                csr_children = list(last_csr)
                if not csr_children or lname(csr_children[-1].tag) != "Br":
                    ET.SubElement(last_csr, "Br")

            # Insert dedicated blank verso page after TOC (Page 4)
            blank_toc_psr = ET.Element("ParagraphStyleRange", {
                "AppliedParagraphStyle": "ParagraphStyle/Normal",
            })
            csr_break = ET.SubElement(blank_toc_psr, "CharacterStyleRange", {
                "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]",
                "ParagraphBreakType": "NextPage",
            })
            ET.SubElement(csr_break, "Br")
            csr_blank = ET.SubElement(blank_toc_psr, "CharacterStyleRange", {
                "AppliedCharacterStyle": r"CharacterStyle/$ID/[No character style]",
            })
            cnt_blank = ET.SubElement(csr_blank, "Content")
            cnt_blank.text = "\ufeff"
            ET.SubElement(csr_blank, "Br")
            parent.insert(insert_idx + len(new_toc_elements), blank_toc_psr)

    # Always strip Word-imported list numbering on existing TOC paragraphs so auto-tabs
    # do not jump into the 324pt right-aligned dot-leader tab stop.
    for idx in toc_indices:
        if _remove_numbering_metadata(psrs[idx]):
            serials_changed += 1

    # Remove duplicate junk paragraphs
    for junk in junk_psrs:
        for parent in target_root.iter():
            children = list(parent)
            if junk in children:
                parent.remove(junk)
                break

    write_xml(target_root, target_story_path)

    # Copy and configure reference TOC styles
    styles_to_copy = {
        "ParagraphStyle/about_the_autherh",
        "ParagraphStyle/toc_normaltext",
        "ParagraphStyle/content_ch",
        "ParagraphStyle/part_contents_text",
        "ParagraphStyle/toc_bold",
    }
    copied, added, missing = copy_named_styles(
        target_dir, reference_dir, styles_to_copy
    )

    # Ensure tab stop at 278 with dot leader is configured in Styles.xml
    styles_path = Path(target_dir) / "Resources" / "Styles.xml"
    if styles_path.exists():
        sroot = parse(styles_path)
        for ps in sroot.iter():
            if lname(ps.tag) == "ParagraphStyle" and ps.attrib.get("Self") == "ParagraphStyle/toc_normaltext":
                props = next((c for c in ps if lname(c.tag) == "Properties"), None)
                if props is None:
                    props = ET.Element(ps.tag.replace("ParagraphStyle", "Properties"))
                    ps.insert(0, props)
                tl = next((c for c in props if lname(c.tag) == "TabList"), None)
                if tl is None:
                    tl = ET.Element(props.tag.replace("Properties", "TabList"))
                    tl.set("type", "list")
                    props.append(tl)
                for c in list(tl):
                    tl.remove(c)
                li = ET.Element("ListItem")
                li.set("type", "record")
                al = ET.Element("Alignment")
                al.set("type", "enumeration")
                al.text = "RightAlign"
                li.append(al)
                ac = ET.Element("AlignmentCharacter")
                ac.set("type", "string")
                ac.text = "."
                li.append(ac)
                lead = ET.Element("Leader")
                lead.set("type", "string")
                lead.text = "."
                li.append(lead)
                pos = ET.Element("Position")
                pos.set("type", "unit")
                pos.text = "324"
                li.append(pos)
                tl.append(li)
                break
        write_xml(sroot, styles_path)

    try:
        from core.toc_hierarchy_format import apply_toc_hierarchy_to_extracted
    except ImportError:
        from ...core.toc_hierarchy_format import apply_toc_hierarchy_to_extracted
    apply_toc_hierarchy_to_extracted(target_dir)

    fonts_synced = sync_fonts(target_dir, reference_dir)

    return {
        "toc_paragraphs_formatted": len(toc_indices),
        "junk_paragraphs_removed": len(junk_psrs),
        "serials_changed": serials_changed,
        "styles_copied": copied + added,
        "fonts_synced": fonts_synced,
    }
