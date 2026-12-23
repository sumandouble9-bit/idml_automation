"""Convert runs of manual spaced dot-leader lines into right-aligned tab-leader paragraphs."""

import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Dict, List, Tuple


_DOT_LEADER_RE = re.compile(r"^(.+?[^\s.])\s*(?:\.\s*){4,}\s*([\d,]+)$")
_SKIP_STYLES = ("toc", "content_ch", "master", "folio", "running")


def _lname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _usable_width(zin: zipfile.ZipFile) -> float:
    try:
        prefs = ET.fromstring(zin.read("Resources/Preferences.xml"))
        pw, ml, mr = 396.0, 36.0, 36.0
        for el in prefs.iter():
            t = _lname(el.tag)
            if t == "DocumentPreference" and "PageWidth" in el.attrib:
                pw = float(el.attrib["PageWidth"])
            elif t == "MarginPreference":
                ml = float(el.attrib.get("Left", ml))
                mr = float(el.attrib.get("Right", mr))
        return max(120.0, pw - ml - mr)
    except Exception:
        return 324.0


def _style_indents(zin: zipfile.ZipFile) -> Dict[str, Tuple[float, float]]:
    out: Dict[str, Tuple[float, float]] = {}
    try:
        root = ET.fromstring(zin.read("Resources/Styles.xml"))
        for el in root.iter():
            if _lname(el.tag) != "ParagraphStyle":
                continue
            sid = el.attrib.get("Self", "")
            if not sid:
                continue
            try:
                li = float(el.attrib.get("LeftIndent", 0.0))
                ri = float(el.attrib.get("RightIndent", 0.0))
                out[sid] = (li, ri)
            except ValueError:
                pass
    except Exception:
        pass
    return out


def _matching_contents(psr: ET.Element) -> List[ET.Element]:
    st_low = psr.attrib.get("AppliedParagraphStyle", "").lower()
    if any(k in st_low for k in _SKIP_STYLES):
        return []
    hits: List[ET.Element] = []
    for ch in psr.iter():
        if _lname(ch.tag) == "Table":
            return []
        if _lname(ch.tag) == "Content":
            txt = (ch.text or "").replace("\xa0", " ").strip()
            if txt and _DOT_LEADER_RE.match(txt):
                hits.append(ch)
            elif txt:
                return []
    return hits


def _apply_tab_list(psr: ET.Element, tab_pos: float) -> None:
    psr.set("Justification", "LeftAlign")
    psr.set("FirstLineIndent", "0")
    props = next((c for c in psr if _lname(c.tag) == "Properties"), None)
    if props is None:
        props = ET.Element("Properties")
        psr.insert(0, props)
    tl = next((c for c in props if _lname(c.tag) == "TabList"), None)
    if tl is None:
        tl = ET.SubElement(props, "TabList")
    tl.clear()
    tl.set("type", "list")
    li = ET.SubElement(tl, "ListItem", {"type": "record"})
    ET.SubElement(li, "Alignment", {"type": "enumeration"}).text = "RightAlign"
    ET.SubElement(li, "AlignmentCharacter", {"type": "string"}).text = "."
    ET.SubElement(li, "Leader", {"type": "string"}).text = "."
    ET.SubElement(li, "Position", {"type": "unit"}).text = f"{tab_pos:.2f}".rstrip("0").rstrip(".")


def _is_blank_psr(psr: ET.Element) -> bool:
    for ch in psr.iter():
        if _lname(ch.tag) in ("Table", "Rectangle", "Image"):
            return False
        if _lname(ch.tag) == "Content" and (ch.text or "").replace("\xa0", " ").strip():
            return False
    return True


def align_dot_leader_runs_in_story(
    story_root: ET.Element,
    usable_w: float,
    style_indents: Dict[str, Tuple[float, float]],
) -> int:
    """Convert consecutive runs (>=3 lines) of dot-leader Content lines to RightAlign tab stops."""
    converted = 0
    for parent in [el for el in story_root.iter() if any(_lname(c.tag) == "ParagraphStyleRange" for c in list(el))]:
        if _lname(parent.tag) == "Cell":
            continue
        children = list(parent)
        i, n = 0, len(children)
        while i < n:
            run_psrs: List[Tuple[ET.Element, List[ET.Element]]] = []
            while i < n and _lname(children[i].tag) == "ParagraphStyleRange":
                hits = _matching_contents(children[i])
                if hits:
                    run_psrs.append((children[i], hits))
                    i += 1
                elif run_psrs and _is_blank_psr(children[i]):
                    i += 1
                else:
                    break
            total_lines = sum(len(h) for _, h in run_psrs)
            if total_lines >= 3:
                head_psr = run_psrs[0][0]
                head_st = head_psr.attrib.get("AppliedParagraphStyle", "")
                def_li, def_ri = style_indents.get(head_st, (0.0, 0.0))
                common_li = float(head_psr.attrib.get("LeftIndent", def_li))
                common_ri = float(head_psr.attrib.get("RightIndent", def_ri))
                tab_pos = min(usable_w, max(common_li + 80.0, usable_w - max(0.0, common_ri)))
                for psr, hits in run_psrs:
                    psr.set("LeftIndent", f"{common_li:g}")
                    psr.set("RightIndent", f"{common_ri:g}")
                    for cnt in hits:
                        txt = (cnt.text or "").replace("\xa0", " ").strip()
                        m = _DOT_LEADER_RE.match(txt)
                        if m:
                            cnt.text = f"{m.group(1).strip()}\t{m.group(2).strip()}"
                            converted += 1
                    _apply_tab_list(psr, tab_pos)
            i += 1
    return converted


def align_dot_leader_lists_in_idml(idml_path: Path) -> int:
    """Align consecutive manual dot-leader paragraphs in an IDML archive using right tab stops."""
    idml_path = Path(idml_path)
    total = 0
    with zipfile.ZipFile(str(idml_path), "r") as zin:
        names = zin.namelist()
        usable_w = _usable_width(zin)
        style_indents = _style_indents(zin)
        data = {n: zin.read(n) for n in names}

    for n in names:
        if not (n.startswith("Stories/") and n.endswith(".xml")):
            continue
        try:
            root = ET.fromstring(data[n])
        except Exception:
            continue
        cnt = align_dot_leader_runs_in_story(root, usable_w, style_indents)
        if cnt > 0:
            data[n] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            total += cnt

    if total > 0:
        tmp = idml_path.with_suffix(".dottab.tmp")
        with zipfile.ZipFile(str(tmp), "w", zipfile.ZIP_DEFLATED) as zout:
            for n in names:
                zout.writestr(n, data[n])
        shutil.move(str(tmp), str(idml_path))
    return total
