"""Modular CSS + HTML table border parser for EPUB packages."""

import html
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Set, Tuple


_EDGE_NAMES = ("top", "right", "bottom", "left")
_SOLID_KEYWORDS = frozenset({"solid", "double", "dashed", "dotted", "groove", "ridge", "inset", "outset"})
_NO_BORDER_KEYWORDS = frozenset({"none", "hidden", "transparent"})


def norm_tokens(text: str) -> FrozenSet[str]:
    """Extract normalized alphanumeric tokens for table fingerprinting."""
    return frozenset(re.findall(r"[a-z0-9]+", html.unescape(text or "").lower()))


def parse_border_decl(val: str) -> Optional[bool]:
    """Interpret a CSS border declaration value -> True (visible), False (none/hidden/0/white), or None."""
    if val is None:
        return None
    low = re.sub(r"\s+", " ", val).strip().lower()
    if not low:
        return None
    parts = [p.strip(";") for p in low.split()]
    if any(p in _NO_BORDER_KEYWORDS for p in parts):
        return False
    if any(c in low.replace(" ", "") for c in ("#ffffff", "#fff", "white", "rgb(255,255,255)")):
        return False
    if re.match(r"^0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s|$)", low) or " 0px " in f" {low} " or " 0pt " in f" {low} ":
        return False
    if any(kw in parts for kw in _SOLID_KEYWORDS):
        return True
    if re.search(r"(?:^|\s)(?:0*[1-9]\d*(?:\.\d+)?|0?\.\d*[1-9]\d*)(?:px|pt|em|rem)\b", low):
        return True
    return None


def _parse_four_side_shorthand(val: str) -> Optional[List[Optional[bool]]]:
    """Parse 1..4 value CSS shorthand (top, right, bottom, left) for border-style / border-width."""
    parts = [p.strip(";") for p in re.split(r"\s+", val.strip().lower()) if p.strip(";")]
    if not parts:
        return None
    parsed = [parse_border_decl(p) for p in parts]
    if len(parsed) == 1:
        return [parsed[0], parsed[0], parsed[0], parsed[0]]
    if len(parsed) == 2:
        return [parsed[0], parsed[1], parsed[0], parsed[1]]
    if len(parsed) == 3:
        return [parsed[0], parsed[1], parsed[2], parsed[1]]
    return parsed[:4]


def extract_edges_from_decl(decl_map: Dict[str, str]) -> Dict[str, Optional[bool]]:
    """Convert CSS property->value map into per-edge visibility overrides."""
    out: Dict[str, Optional[bool]] = {k: None for k in _EDGE_NAMES}
    if "border" in decl_map:
        b = parse_border_decl(decl_map["border"])
        if b is not None:
            for k in _EDGE_NAMES:
                out[k] = b
    if "border-style" in decl_map:
        sides = _parse_four_side_shorthand(decl_map["border-style"])
        if sides:
            for idx, k in enumerate(_EDGE_NAMES):
                if sides[idx] is not None:
                    out[k] = sides[idx]
    if "border-width" in decl_map:
        sides = _parse_four_side_shorthand(decl_map["border-width"])
        if sides:
            for idx, k in enumerate(_EDGE_NAMES):
                if sides[idx] is False:
                    out[k] = False
                elif sides[idx] is True and out[k] is True:
                    out[k] = True
    for edge in _EDGE_NAMES:
        for prop in (f"border-{edge}", f"border-{edge}-style", f"border-{edge}-width"):
            if prop in decl_map:
                b = parse_border_decl(decl_map[prop])
                if b is not None:
                    out[edge] = b
    return out


def parse_css_decls(css_body: str) -> Dict[str, str]:
    """Split a CSS declaration body into lowercase property -> raw value."""
    decls: Dict[str, str] = {}
    for part in css_body.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k = k.strip().lower()
        v = v.strip()
        if k:
            decls[k] = v
    return decls


def parse_css_rules(css_text: str) -> Dict[str, Dict[str, Optional[bool]]]:
    """Extract normalized selector -> edge visibility dict from EPUB CSS."""
    clean_css = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    rules: Dict[str, Dict[str, Optional[bool]]] = {}
    for m in re.finditer(r"([^{}]+)\{([^}]*)\}", clean_css, re.S):
        selectors = [re.sub(r"\s+", " ", s.strip().lower()) for s in m.group(1).split(",") if s.strip()]
        decls = parse_css_decls(m.group(2))
        if not any("border" in k for k in decls):
            continue
        edges = extract_edges_from_decl(decls)
        if not any(v is not None for v in edges.values()):
            continue
        for sel in selectors:
            cur = rules.setdefault(sel, {k: None for k in _EDGE_NAMES})
            for k, v in edges.items():
                if v is not None:
                    cur[k] = v
    return rules


def parse_centered_table_selectors(css_text: str) -> FrozenSet[str]:
    """Return CSS selectors that explicitly center a table via auto side margins."""
    clean_css = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    centered: Set[str] = set()
    for m in re.finditer(r"([^{}]+)\{([^}]*)\}", clean_css, re.S):
        decls = parse_css_decls(m.group(2))
        ml = decls.get("margin-left", "").lower()
        mr = decls.get("margin-right", "").lower()
        mg = decls.get("margin", "").lower()
        if ("auto" in ml and "auto" in mr) or ("auto" in mg):
            for s in m.group(1).split(","):
                sn = re.sub(r"\s+", " ", s.strip().lower())
                if sn:
                    centered.add(sn)
    return frozenset(centered)


def _collapse_table_edges(
    table_edges: Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]],
    slot_grid: List[List[Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]]],
    span_groups: List[List[int]],
) -> Tuple[List[List[Tuple[bool, bool, bool, bool]]], List[List[Tuple[bool, bool, bool, bool]]]]:
    """Resolve border-collapse edges per row and return (logical_rows, physical_slot_grid)."""
    rows = len(slot_grid)
    if rows == 0:
        return [], []
    cols = max((len(r) for r in slot_grid), default=0)
    if cols == 0:
        return [], []

    t_top, t_right, t_bottom, t_left = table_edges

    def _slot(r: int, c: int) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
        if 0 <= r < rows and 0 <= c < len(slot_grid[r]):
            return slot_grid[r][c]
        return (None, None, None, None)

    def _resolve_pair(a: Optional[bool], b: Optional[bool]) -> bool:
        if a is False or b is False:
            return False
        return bool(a is True or b is True)

    def _resolve_outer(cell_edge: Optional[bool], table_edge: Optional[bool]) -> bool:
        if cell_edge is not None:
            return bool(cell_edge)
        return bool(table_edge is True)

    slot_collapsed: List[List[Tuple[bool, bool, bool, bool]]] = []
    for r in range(rows):
        row_out: List[Tuple[bool, bool, bool, bool]] = []
        for c in range(cols):
            ct, cr, cb, cl = _slot(r, c)
            top = _resolve_outer(ct, t_top) if r == 0 else _resolve_pair(_slot(r - 1, c)[2], ct)
            bottom = _resolve_outer(cb, t_bottom) if r == rows - 1 else _resolve_pair(cb, _slot(r + 1, c)[0])
            left = _resolve_outer(cl, t_left) if c == 0 else _resolve_pair(_slot(r, c - 1)[1], cl)
            right = _resolve_outer(cr, t_right) if c == cols - 1 else _resolve_pair(cr, _slot(r, c + 1)[3])
            row_out.append((top, right, bottom, left))
        slot_collapsed.append(row_out)

    # Regroup contiguous colspan slots so a colspan=N cell evaluates with its true left & right borders
    logical_rows: List[List[Tuple[bool, bool, bool, bool]]] = []
    for r in range(rows):
        groups = span_groups[r]
        if not groups:
            logical_rows.append(slot_collapsed[r])
            continue
        cells_out: List[Tuple[bool, bool, bool, bool]] = []
        prev_c = -1
        cur_edges: List[Tuple[bool, bool, bool, bool]] = []
        for c, gid in enumerate(groups):
            if c == 0 or gid == prev_c:
                cur_edges.append(slot_collapsed[r][c])
            else:
                cells_out.append((
                    any(e[0] for e in cur_edges),
                    cur_edges[-1][1],
                    any(e[2] for e in cur_edges),
                    cur_edges[0][3],
                ))
                cur_edges = [slot_collapsed[r][c]]
            prev_c = gid
        if cur_edges:
            cells_out.append((
                any(e[0] for e in cur_edges),
                cur_edges[-1][1],
                any(e[2] for e in cur_edges),
                cur_edges[0][3],
            ))
        logical_rows.append(cells_out)
    return logical_rows, slot_collapsed


def _omitted_slot_edges(
    occ: Dict[Tuple[int, int], Tuple[Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]], int]],
    r: int,
    c: int,
    max_r: int,
) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
    """Inherit column vertical borders for omitted <td> gap cells inside bordered tables."""
    col_r: Optional[bool] = None
    col_l: Optional[bool] = None
    for rr in range(max_r + 1):
        entry = occ.get((rr, c))
        if entry is None:
            continue
        _, er, _, el = entry[0]
        if col_r is None and er is not None:
            col_r = er
        if col_l is None and el is not None:
            col_l = el
        if col_r is not None and col_l is not None:
            break
    return (None, col_r, None, col_l)


@dataclass
class EpubTableSpec:
    """Border and text fingerprint metadata for one EPUB ``<table>``."""

    source_file: str
    classes: Tuple[str, ...]
    bordered: bool
    is_nested: bool
    uniform_edges: Optional[Tuple[bool, bool, bool, bool]]
    collapsed_grid: List[List[Tuple[bool, bool, bool, bool]]]
    tokens: FrozenSet[str]
    norm_text: str
    slot_grid: List[List[Tuple[bool, bool, bool, bool]]] = field(default_factory=list)
    row_texts: List[str] = field(default_factory=list)
    css_centered: bool = False


class _TableDOMParser(HTMLParser):
    """Lightweight HTML parser extracting nested/top-level tables with tr/colspan/rowspan edge inheritance."""

    def __init__(
        self,
        css_rules: Dict[str, Dict[str, Optional[bool]]],
        source_file: str,
        centered_selectors: FrozenSet[str] = frozenset(),
    ):
        super().__init__(convert_charrefs=True)
        self.css_rules = css_rules
        self.centered_selectors = centered_selectors
        self.source_file = source_file
        self.tables: List[EpubTableSpec] = []
        self.nested_tables: List[EpubTableSpec] = []
        self._stack: List[dict] = []

    def _merge_rule(self, edges: Dict[str, Optional[bool]], selector: str) -> None:
        for k, v in self.css_rules.get(selector, {}).items():
            if v is not None:
                edges[k] = v

    def _lookup_table_edges(
        self,
        t_classes: Tuple[str, ...],
        style_attr: str,
        border_attr: str,
    ) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
        edges: Dict[str, Optional[bool]] = {k: None for k in _EDGE_NAMES}
        self._merge_rule(edges, "table")
        for cls in t_classes:
            self._merge_rule(edges, f".{cls}")
            self._merge_rule(edges, f"table.{cls}")
        if border_attr:
            try:
                bval = int(re.sub(r"[^\d]", "", border_attr) or "0")
                for k in _EDGE_NAMES:
                    edges[k] = bval > 0
            except ValueError:
                pass
        if style_attr:
            for k, v in extract_edges_from_decl(parse_css_decls(style_attr)).items():
                if v is not None:
                    edges[k] = v
        if not any(v is not None for v in edges.values()):
            for cls in t_classes:
                if "noborder" in cls or cls in ("wbor", "table_", "table_1"):
                    for k in _EDGE_NAMES:
                        edges[k] = False
                elif re.match(r"^border\d*$", cls):
                    for k in _EDGE_NAMES:
                        edges[k] = True
                elif cls == "table_frame":
                    edges["top"] = True
                    edges["bottom"] = True
        return (edges["top"], edges["right"], edges["bottom"], edges["left"])

    def _lookup_row_edges(
        self,
        t_classes: Tuple[str, ...],
        r_classes: Tuple[str, ...],
        style_attr: str,
    ) -> Dict[str, Optional[bool]]:
        edges: Dict[str, Optional[bool]] = {k: None for k in _EDGE_NAMES}
        self._merge_rule(edges, "tr")
        for tcls in t_classes:
            self._merge_rule(edges, f"table.{tcls} tr")
            self._merge_rule(edges, f".{tcls} tr")
        for rcls in r_classes:
            self._merge_rule(edges, f".{rcls}")
            self._merge_rule(edges, f"tr.{rcls}")
            for tcls in t_classes:
                self._merge_rule(edges, f".{tcls} tr.{rcls}")
        if style_attr:
            for k, v in extract_edges_from_decl(parse_css_decls(style_attr)).items():
                if v is not None:
                    edges[k] = v
        return edges

    def _lookup_cell_edges(
        self,
        tag: str,
        t_classes: Tuple[str, ...],
        row_edges: Dict[str, Optional[bool]],
        c_classes: Tuple[str, ...],
        style_attr: str,
    ) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
        edges: Dict[str, Optional[bool]] = dict(row_edges)
        has_noborder_table = any("noborder" in cls for cls in t_classes)
        if not (tag == "th" and has_noborder_table):
            self._merge_rule(edges, tag)
        for tcls in t_classes:
            self._merge_rule(edges, f"table.{tcls} {tag}")
            self._merge_rule(edges, f".{tcls} {tag}")
        for ccls in c_classes:
            self._merge_rule(edges, f".{ccls}")
            self._merge_rule(edges, f"{tag}.{ccls}")
        if style_attr:
            for k, v in extract_edges_from_decl(parse_css_decls(style_attr)).items():
                if v is not None:
                    edges[k] = v
        return (edges["top"], edges["right"], edges["bottom"], edges["left"])

    @staticmethod
    def _parse_span(val: str) -> int:
        try:
            return max(1, int(re.sub(r"[^\d]", "", val or "") or "1"))
        except ValueError:
            return 1

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        if t == "table":
            classes = tuple(c.lower() for c in ad.get("class", "").split() if c.strip())
            style_s = ad.get("style", "")
            t_edges = self._lookup_table_edges(classes, style_s, ad.get("border", ""))
            decl_inline = parse_css_decls(style_s) if style_s else {}
            ml_in = decl_inline.get("margin-left", "").lower()
            mr_in = decl_inline.get("margin-right", "").lower()
            mg_in = decl_inline.get("margin", "").lower()
            is_css_ctr = (
                ad.get("align", "").strip().lower() == "center"
                or ("auto" in ml_in and "auto" in mr_in)
                or ("auto" in mg_in)
                or ("table" in self.centered_selectors)
                or any(
                    f".{cls}" in self.centered_selectors or f"table.{cls}" in self.centered_selectors
                    for cls in classes
                )
            )
            self._stack.append({
                "classes": classes,
                "table_edges": t_edges,
                "css_centered": is_css_ctr,
                "is_nested": bool(self._stack),
                "rows": [],
                "span_groups": [],
                "occupied": {},       # (row_idx, col_idx) -> (edges, span_id)
                "row_idx": -1,
                "col_cursor": 0,
                "next_gid": 1,
                "row_edges": {k: None for k in _EDGE_NAMES},
                "in_tr": False,
                "in_cell": False,
                "chunks": [],
                "row_chunks": {},
            })
        elif self._stack:
            cur = self._stack[-1]
            if t == "tr":
                cur["row_idx"] += 1
                cur["col_cursor"] = 0
                cur["in_tr"] = True
                cur["row_chunks"].setdefault(cur["row_idx"], [])
                r_classes = tuple(c.lower() for c in ad.get("class", "").split() if c.strip())
                cur["row_edges"] = self._lookup_row_edges(cur["classes"], r_classes, ad.get("style", ""))
            elif t in ("td", "th"):
                if not cur["in_tr"]:
                    cur["row_idx"] += 1
                    cur["col_cursor"] = 0
                    cur["in_tr"] = True
                c_classes = tuple(c.lower() for c in ad.get("class", "").split() if c.strip())
                c_edges = self._lookup_cell_edges(t, cur["classes"], cur["row_edges"], c_classes, ad.get("style", ""))
                cs = self._parse_span(ad.get("colspan", "1"))
                rs = self._parse_span(ad.get("rowspan", "1"))
                r0 = cur["row_idx"]
                c0 = cur["col_cursor"]
                while (r0, c0) in cur["occupied"]:
                    c0 += 1
                gid = cur["next_gid"]
                cur["next_gid"] += 1
                ct, cr, cb, cl = c_edges
                for dr in range(rs):
                    for dc in range(cs):
                        slot = (
                            ct if dr == 0 else None,
                            cr if dc == cs - 1 else None,
                            cb if dr == rs - 1 else None,
                            cl if dc == 0 else None,
                        )
                        cur["occupied"][(r0 + dr, c0 + dc)] = (slot, gid)
                cur["col_cursor"] = c0 + cs
                cur["in_cell"] = True

    def handle_data(self, data):
        if self._stack and self._stack[-1]["in_cell"] and data:
            cur = self._stack[-1]
            cur["chunks"].append(data)
            cur["row_chunks"].setdefault(cur["row_idx"], []).append(data)

    def handle_endtag(self, tag):
        t = tag.lower()
        if not self._stack:
            return
        cur = self._stack[-1]
        if t in ("td", "th"):
            cur["in_cell"] = False
            cur["chunks"].append(" ")
            cur["row_chunks"].setdefault(cur["row_idx"], []).append(" ")
        elif t == "tr":
            cur["in_tr"] = False
        elif t == "table":
            spec = self._finalize_table(self._stack.pop())
            if spec.is_nested:
                self.nested_tables.append(spec)
            else:
                self.tables.append(spec)

    def _finalize_table(self, tbl: dict) -> EpubTableSpec:
        occ = tbl["occupied"]
        max_r = max((rc[0] for rc in occ), default=-1)
        max_c = max((rc[1] for rc in occ), default=-1)
        slot_grid: List[List[Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]]] = []
        span_groups: List[List[int]] = []
        gid_fallback = 900000
        for r in range(max_r + 1):
            row_has_vert_border = any(
                (occ.get((r, cc)) is not None and (occ[(r, cc)][0][1] is True or occ[(r, cc)][0][3] is True))
                for cc in range(max_c + 1)
            )
            row_slots = []
            row_gids = []
            for c in range(max_c + 1):
                entry = occ.get((r, c))
                if entry is not None:
                    row_slots.append(entry[0])
                    row_gids.append(entry[1])
                else:
                    row_slots.append(_omitted_slot_edges(occ, r, c, max_r) if row_has_vert_border else (None, None, None, None))
                    gid_fallback += 1
                    row_gids.append(gid_fallback)
            slot_grid.append(row_slots)
            span_groups.append(row_gids)

        collapsed, slot_collapsed = _collapse_table_edges(tbl["table_edges"], slot_grid, span_groups)
        flat_edges = [edge for row in slot_collapsed for edge in row]
        bordered = any(any(edge) for edge in flat_edges)
        uniform: Optional[Tuple[bool, bool, bool, bool]] = None
        if flat_edges:
            first = flat_edges[0]
            if all(edge == first for edge in flat_edges):
                uniform = first
        raw_text = " ".join(tbl["chunks"])
        norm_text = re.sub(r"\s+", " ", html.unescape(raw_text)).strip().lower()[:240]
        row_texts = [
            re.sub(r"\s+", " ", html.unescape("".join(tbl["row_chunks"].get(r, ())))).strip().lower()[:80]
            for r in range(max_r + 1)
        ]
        return EpubTableSpec(
            source_file=self.source_file,
            classes=tbl["classes"],
            bordered=bordered,
            is_nested=tbl["is_nested"],
            uniform_edges=uniform,
            collapsed_grid=collapsed,
            tokens=norm_tokens(raw_text),
            norm_text=norm_text,
            slot_grid=slot_collapsed,
            row_texts=row_texts,
            css_centered=bool(tbl.get("css_centered", False)),
        )


class EpubTableBorderAnalyzer:
    """Extracts ordered top-level and nested table border specifications from an EPUB package."""

    def __init__(self, epub_path: Path):
        self.epub_path = Path(epub_path)
        self.tables: List[EpubTableSpec] = []
        self.nested_tables: List[EpubTableSpec] = []
        self._load()

    def _spine_html_paths(self, z: zipfile.ZipFile) -> List[str]:
        """Resolve HTML/XHTML files in OPF spine order with sorted fallback."""
        names = set(z.namelist())
        for opf in sorted(n for n in names if n.lower().endswith(".opf")):
            try:
                root = ET.fromstring(z.read(opf))
                base = Path(opf).parent.as_posix()
                if base == ".":
                    base = ""
                manifest: Dict[str, str] = {}
                for item in root.iter():
                    if item.tag.endswith("item") and "id" in item.attrib and "href" in item.attrib:
                        href = item.attrib["href"].split("#", 1)[0]
                        full = f"{base}/{href}" if base else href
                        manifest[item.attrib["id"]] = full
                spine: List[str] = []
                for ref in root.iter():
                    if ref.tag.endswith("itemref") and "idref" in ref.attrib:
                        target = manifest.get(ref.attrib["idref"], "")
                        if target in names and target.lower().endswith((".xhtml", ".html", ".htm")):
                            spine.append(target)
                if spine:
                    return spine
            except Exception:
                pass
        return sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))

    def _load(self) -> None:
        if not self.epub_path.is_file():
            return
        with zipfile.ZipFile(self.epub_path, "r") as z:
            css_chunks: List[str] = []
            for n in sorted(z.namelist()):
                if n.lower().endswith(".css"):
                    css_chunks.append(z.read(n).decode("utf-8", errors="replace"))
            css_text = "\n".join(css_chunks)
            css_rules = parse_css_rules(css_text)
            centered_selectors = parse_centered_table_selectors(css_text)
            for html_name in self._spine_html_paths(z):
                raw_html = z.read(html_name).decode("utf-8", errors="replace")
                if "<table" not in raw_html.lower():
                    continue
                parser = _TableDOMParser(css_rules, html_name, centered_selectors=centered_selectors)
                try:
                    parser.feed(raw_html)
                    parser.close()
                except Exception:
                    continue
                self.tables.extend(parser.tables)
                self.nested_tables.extend(parser.nested_tables)

    def has_any_bordered_table(self) -> bool:
        return any(t.bordered for t in self.tables) or any(t.bordered for t in self.nested_tables)

    def match_idml_table(
        self,
        idml_text: str,
        preferred_idx: Optional[int] = None,
        is_nested: bool = False,
        idml_rows: Optional[int] = None,
    ) -> Optional[EpubTableSpec]:
        """Match an InDesign table to its EPUB counterpart using content tokens, reading order, and row count."""
        pool = self.nested_tables if (is_nested and self.nested_tables) else self.tables
        if not pool:
            return None
        itok = norm_tokens(idml_text)
        best_spec: Optional[EpubTableSpec] = None
        best_score = -1.0
        for idx, spec in enumerate(pool):
            if not itok or not spec.tokens:
                score = 0.0
            else:
                inter = len(itok & spec.tokens)
                jaccard = inter / max(1, len(itok | spec.tokens))
                contain = inter / max(1, min(len(itok), len(spec.tokens)))
                score = 0.65 * jaccard + 0.35 * contain
            if preferred_idx is not None and idx == preferred_idx:
                score += 0.03
            if idml_rows is not None and len(spec.collapsed_grid) == idml_rows:
                score += 0.08
            if score > best_score:
                best_score = score
                best_spec = spec
        return best_spec if best_score >= 0.25 else None
