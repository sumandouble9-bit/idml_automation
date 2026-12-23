"""Split 1-row borderless multi-column list tables in IDML story XML into per-item rows."""

import copy
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import List, Optional


def _lname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _non_ws(text: Optional[str]) -> str:
    return re.sub(r"[\s\r\n\u00a0\ufeff\u2028]+", "", text or "")


def _elem_non_ws(elem: ET.Element) -> str:
    return _non_ws("".join(c.text or "" for c in elem.iter() if _lname(c.tag) == "Content"))


def _clone_empty_psr(psr: ET.Element) -> ET.Element:
    out = ET.Element(psr.tag, dict(psr.attrib))
    for k in psr:
        if _lname(k.tag) == "Properties":
            out.append(copy.deepcopy(k))
    return out


def _clone_empty_csr(csr: ET.Element) -> ET.Element:
    out = ET.Element(csr.tag, dict(csr.attrib))
    for k in csr:
        if _lname(k.tag) == "Properties":
            out.append(copy.deepcopy(k))
    return out


def _split_psr_by_br(psr: ET.Element) -> List[ET.Element]:
    """Split a ParagraphStyleRange on <Br /> elements while preserving CharacterStyleRanges."""
    items: List[ET.Element] = []
    cur_psr = _clone_empty_psr(psr)

    for child in list(psr):
        ct = _lname(child.tag)
        if ct == "Properties":
            continue
        if ct != "CharacterStyleRange":
            cur_psr.append(copy.deepcopy(child))
            continue

        cur_csr = _clone_empty_csr(child)
        for k in list(child):
            kt = _lname(k.tag)
            if kt == "Properties":
                continue
            if kt == "Br":
                if len(cur_csr) > (1 if any(_lname(x.tag) == "Properties" for x in cur_csr) else 0):
                    cur_psr.append(cur_csr)
                if _elem_non_ws(cur_psr):
                    items.append(cur_psr)
                cur_psr = _clone_empty_psr(psr)
                cur_csr = _clone_empty_csr(child)
            else:
                cur_csr.append(copy.deepcopy(k))
        if len(cur_csr) > (1 if any(_lname(x.tag) == "Properties" for x in cur_csr) else 0):
            cur_psr.append(cur_csr)

    if _elem_non_ws(cur_psr):
        items.append(cur_psr)
    return items


def _cell_paragraphs(cell: ET.Element) -> List[ET.Element]:
    paras: List[ET.Element] = []
    for child in list(cell):
        if _lname(child.tag) == "ParagraphStyleRange":
            paras.extend(_split_psr_by_br(child))
    return paras


def _can_split_table(tbl: ET.Element) -> bool:
    if tbl.attrib.get("BodyRowCount") != "1":
        return False
    if tbl.attrib.get("HeaderRowCount", "0") != "0" or tbl.attrib.get("FooterRowCount", "0") != "0":
        return False
    try:
        n_cols = int(tbl.attrib.get("ColumnCount", "0"))
    except ValueError:
        return False
    if not (2 <= n_cols <= 4):
        return False
    for el in tbl.iter():
        if el is not tbl and _lname(el.tag) in ("Table", "Rectangle", "Image", "Polygon", "GraphicLine"):
            return False
    cells = [c for c in tbl if _lname(c.tag) == "Cell"]
    rows = [r for r in tbl if _lname(r.tag) == "Row"]
    if len(rows) != 1 or len(cells) != n_cols:
        return False
    for c in cells:
        if c.attrib.get("RowSpan", "1") != "1" or c.attrib.get("ColumnSpan", "1") != "1":
            return False
    return True


def _split_table_element(tbl: ET.Element) -> Optional[int]:
    if not _can_split_table(tbl):
        return None
    cells = [c for c in tbl if _lname(c.tag) == "Cell"]
    orig_row = next(r for r in tbl if _lname(r.tag) == "Row")
    cols = [c for c in tbl if _lname(c.tag) == "Column"]
    n_cols = len(cells)

    col_paras = [_cell_paragraphs(c) for c in cells]
    non_empty_cols = sum(1 for cp in col_paras if cp)
    max_rows = max((len(cp) for cp in col_paras), default=0)
    if non_empty_cols < 2 or max_rows < 5:
        return None

    for ci, orig_c in enumerate(cells):
        if _elem_non_ws(orig_c) != "".join(_elem_non_ws(p) for p in col_paras[ci]):
            return None

    tbl_self = tbl.attrib.get("Self", "t")
    tbl.set("BodyRowCount", str(max_rows))
    fallback_style = "ParagraphStyle/body_text"
    for cp in col_paras:
        if cp:
            fallback_style = cp[0].attrib.get("AppliedParagraphStyle", fallback_style)
            break

    new_rows: List[ET.Element] = []
    for r_idx in range(max_rows):
        r_attr = dict(orig_row.attrib)
        r_attr["Self"] = f"{tbl_self}Row{r_idx}"
        r_attr["Name"] = str(r_idx)
        r_attr["AutoGrow"] = "true"
        r_attr["KeepWithNextRow"] = "false"
        r_attr["MinimumHeight"] = "3"
        r_attr["SingleRowHeight"] = "12"
        nr = ET.Element(orig_row.tag, r_attr)
        for p in orig_row:
            if _lname(p.tag) == "Properties":
                nr.append(copy.deepcopy(p))
        new_rows.append(nr)

    new_cells: List[ET.Element] = []
    cell_idx = 0
    for r_idx in range(max_rows):
        for col_idx in range(n_cols):
            templ = cells[col_idx]
            c_attr = dict(templ.attrib)
            c_attr["Self"] = f"{tbl_self}i{cell_idx}"
            c_attr["Name"] = f"{col_idx}:{r_idx}"
            nc = ET.Element(templ.tag, c_attr)
            for p in templ:
                if _lname(p.tag) == "Properties":
                    nc.append(copy.deepcopy(p))
            if r_idx < len(col_paras[col_idx]):
                para_el = copy.deepcopy(col_paras[col_idx][r_idx])
                para_el.set("FirstLineIndent", "0")
                nc.append(para_el)
            else:
                ep = ET.Element("ParagraphStyleRange", {"AppliedParagraphStyle": fallback_style, "FirstLineIndent": "0"})
                ET.SubElement(ep, "CharacterStyleRange", {"AppliedCharacterStyle": "CharacterStyle/$ID/[No character style]"})
                nc.append(ep)
            new_cells.append(nc)
            cell_idx += 1

    # Preserve non-row/col/cell children (e.g. table Properties) in order, then rows, columns, cells.
    other_head = [ch for ch in list(tbl) if _lname(ch.tag) not in ("Row", "Column", "Cell")]
    for ch in list(tbl):
        tbl.remove(ch)
    for ch in other_head:
        tbl.append(ch)
    for nr in new_rows:
        tbl.append(nr)
    for cl in cols:
        tbl.append(cl)
    for nc in new_cells:
        tbl.append(nc)
    return max_rows - 1


def split_1row_list_tables_in_story(story_root: ET.Element) -> int:
    """Split qualifying 1-row multi-column list tables inside a story XML tree."""
    split_count = 0
    for tbl in story_root.iter():
        if _lname(tbl.tag) == "Table":
            if _split_table_element(tbl) is not None:
                split_count += 1
    return split_count


def split_1row_list_tables_in_idml(idml_path: Path) -> int:
    """Split qualifying 1-row multi-column list tables across all stories in an IDML archive."""
    idml_path = Path(idml_path)
    total_split = 0
    with zipfile.ZipFile(str(idml_path), "r") as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}

    for n in names:
        if not (n.startswith("Stories/") and n.endswith(".xml")):
            continue
        try:
            root = ET.fromstring(data[n])
        except Exception:
            continue
        cnt = split_1row_list_tables_in_story(root)
        if cnt > 0:
            data[n] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            total_split += cnt

    if total_split > 0:
        tmp = idml_path.with_suffix(".listsplit.tmp")
        with zipfile.ZipFile(str(tmp), "w", zipfile.ZIP_DEFLATED) as zout:
            for n in names:
                zout.writestr(n, data[n])
        shutil.move(str(tmp), str(idml_path))
    return total_split
