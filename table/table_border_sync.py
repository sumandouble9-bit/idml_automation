"""EPUB-driven table border synchronization for InDesign tables."""

import html
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple


_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from book_workflow.env_loader import find_epub_file, load_repo_env

try:
    import table_scripts as _ts
except ImportError:
    from . import table_scripts as _ts


DEFAULT_STROKE_PT = 0.5
_INVISIBLE_VALUES = frozenset({"none", "hidden", "0", "0px", "0pt", "0em", "0rem", "transparent"})
_WHITE_COLORS = frozenset({"#fff", "#ffffff", "white", "rgb(255,255,255)", "rgb(255, 255, 255)"})
_EDGE_NAMES = ("top", "right", "bottom", "left")


def _norm_tokens(text: str) -> FrozenSet[str]:
    return frozenset(re.findall(r"[a-z0-9]+", html.unescape(text or "").lower()))


def _parse_border_decl(val: str) -> Optional[bool]:
    """Interpret a CSS border declaration value -> True (visible), False (none/hidden/0/white), or None."""
    if val is None:
        return None
    low = re.sub(r"\s+", " ", val).strip().lower()
    if not low:
        return None
    parts = [p.strip(";") for p in low.split()]
    if any(p in ("none", "hidden", "transparent") for p in parts):
        return False
    if any(c in low.replace(" ", "") for c in ("#ffffff", "#fff", "white", "rgb(255,255,255)")):
        return False
    if re.match(r"^0(?:\.0+)?(?:px|pt|em|rem|%)?(?:\s|$)", low) or " 0px " in f" {low} " or " 0pt " in f" {low} ":
        return False
    if any(kw in parts for kw in ("solid", "double", "dashed", "dotted", "groove", "ridge", "inset", "outset")):
        return True
    if re.search(r"(?:^|\s)(?:0*[1-9]\d*(?:\.\d+)?|0?\.\d*[1-9]\d*)(?:px|pt|em|rem)\b", low):
        return True
    return None


def _extract_edges_from_decl(decl_map: Dict[str, str]) -> Dict[str, Optional[bool]]:
    """Convert CSS property->value map into per-edge visibility overrides."""
    out: Dict[str, Optional[bool]] = {k: None for k in _EDGE_NAMES}
    if "border" in decl_map:
        b = _parse_border_decl(decl_map["border"])
        if b is not None:
            for k in _EDGE_NAMES:
                out[k] = b
    if "border-style" in decl_map:
        vals = decl_map["border-style"].split()
        if len(vals) == 1:
            b = _parse_border_decl(vals[0])
            if b is not None:
                for k in _EDGE_NAMES:
                    out[k] = b
    if "border-width" in decl_map:
        b = _parse_border_decl(decl_map["border-width"])
        if b is False:
            for k in _EDGE_NAMES:
                out[k] = False
    for edge in _EDGE_NAMES:
        for prop in (f"border-{edge}", f"border-{edge}-style", f"border-{edge}-width"):
            if prop in decl_map:
                b = _parse_border_decl(decl_map[prop])
                if b is not None:
                    out[edge] = b
    return out


def _parse_css_decls(css_body: str) -> Dict[str, str]:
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


def _parse_css_rules(css_text: str) -> Dict[str, Dict[str, Optional[bool]]]:
    """Extract normalized selector -> edge visibility dict from EPUB CSS."""
    clean_css = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    rules: Dict[str, Dict[str, Optional[bool]]] = {}
    for m in re.finditer(r"([^{}]+)\{([^}]*)\}", clean_css, re.S):
        selectors = [re.sub(r"\s+", " ", s.strip().lower()) for s in m.group(1).split(",") if s.strip()]
        decls = _parse_css_decls(m.group(2))
        if not any("border" in k for k in decls):
            continue
        edges = _extract_edges_from_decl(decls)
        if not any(v is not None for v in edges.values()):
            continue
        for sel in selectors:
            cur = rules.setdefault(sel, {k: None for k in _EDGE_NAMES})
            for k, v in edges.items():
                if v is not None:
                    cur[k] = v
    return rules


def _collapse_table_edges(
    table_edges: Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]],
    cell_grid: List[List[Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]]],
) -> List[List[Tuple[bool, bool, bool, bool]]]:
    """Resolve CSS border-collapse cell edges (top, right, bottom, left) -> final booleans."""
    rows = len(cell_grid)
    if rows == 0:
        return []
    cols = max((len(r) for r in cell_grid), default=0)
    if cols == 0:
        return []

    t_top, t_right, t_bottom, t_left = table_edges

    def _cell(r: int, c: int) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
        if c < len(cell_grid[r]):
            return cell_grid[r][c]
        return (None, None, None, None)

    def _resolve_pair(a: Optional[bool], b: Optional[bool]) -> bool:
        if a is False or b is False:
            return False
        return bool(a is True or b is True)

    collapsed: List[List[Tuple[bool, bool, bool, bool]]] = []
    for r in range(rows):
        row_out: List[Tuple[bool, bool, bool, bool]] = []
        for c in range(cols):
            ct, cr, cb, cl = _cell(r, c)
            top = _resolve_pair(t_top if r == 0 else _cell(r - 1, c)[2], ct)
            bottom = _resolve_pair(cb, t_bottom if r == rows - 1 else _cell(r + 1, c)[0])
            left = _resolve_pair(t_left if c == 0 else _cell(r, c - 1)[1], cl)
            right = _resolve_pair(cr, t_right if c == cols - 1 else _cell(r, c + 1)[3])
            row_out.append((top, right, bottom, left))
        collapsed.append(row_out)
    return collapsed


@dataclass
class EpubTableSpec:
    """Border and text fingerprint metadata for one EPUB ``<table>``."""

    source_file: str
    classes: Tuple[str, ...]
    bordered: bool
    uniform_edges: Optional[Tuple[bool, bool, bool, bool]]
    collapsed_grid: List[List[Tuple[bool, bool, bool, bool]]]
    tokens: FrozenSet[str]
    norm_text: str


class _TableDOMParser(HTMLParser):
    """Lightweight HTML parser extracting nested tables, rows, cells, and raw text."""

    def __init__(self, css_rules: Dict[str, Dict[str, Optional[bool]]], source_file: str):
        super().__init__(convert_charrefs=True)
        self.css_rules = css_rules
        self.source_file = source_file
        self.tables: List[EpubTableSpec] = []
        self._stack: List[dict] = []

    def _lookup_table_edges(
        self,
        t_classes: Tuple[str, ...],
        style_attr: str,
        border_attr: str,
    ) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
        edges: Dict[str, Optional[bool]] = {k: None for k in _EDGE_NAMES}
        # Base 'table' rule
        for k, v in self.css_rules.get("table", {}).items():
            if v is not None:
                edges[k] = v
        for cls in t_classes:
            for sel in (f".{cls}", f"table.{cls}"):
                for k, v in self.css_rules.get(sel, {}).items():
                    if v is not None:
                        edges[k] = v
        # HTML border attribute on <table>
        if border_attr:
            try:
                bval = int(re.sub(r"[^\d]", "", border_attr) or "0")
                for k in _EDGE_NAMES:
                    edges[k] = bval > 0
            except ValueError:
                pass
        # Inline style on <table>
        if style_attr:
            for k, v in _extract_edges_from_decl(_parse_css_decls(style_attr)).items():
                if v is not None:
                    edges[k] = v
        # Fallback class heuristic when CSS didn't specify rules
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

    def _lookup_cell_edges(
        self,
        tag: str,
        t_classes: Tuple[str, ...],
        c_classes: Tuple[str, ...],
        style_attr: str,
    ) -> Tuple[Optional[bool], Optional[bool], Optional[bool], Optional[bool]]:
        edges: Dict[str, Optional[bool]] = {k: None for k in _EDGE_NAMES}
        has_noborder_table = any("noborder" in cls for cls in t_classes)
        # Base 'td' / 'th' rules (ignore implicit 'th' border inside explicit 'noborder' tables unless cell overrides)
        if not (tag == "th" and has_noborder_table):
            for k, v in self.css_rules.get(tag, {}).items():
                if v is not None:
                    edges[k] = v
        for tcls in t_classes:
            for sel in (f"table.{tcls} {tag}", f".{tcls} {tag}"):
                for k, v in self.css_rules.get(sel, {}).items():
                    if v is not None:
                        edges[k] = v
        for ccls in c_classes:
            for sel in (f".{ccls}", f"{tag}.{ccls}"):
                for k, v in self.css_rules.get(sel, {}).items():
                    if v is not None:
                        edges[k] = v
        if style_attr:
            for k, v in _extract_edges_from_decl(_parse_css_decls(style_attr)).items():
                if v is not None:
                    edges[k] = v
        return (edges["top"], edges["right"], edges["bottom"], edges["left"])

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        if t == "table":
            classes = tuple(c.lower() for c in ad.get("class", "").split() if c.strip())
            t_edges = self._lookup_table_edges(classes, ad.get("style", ""), ad.get("border", ""))
            self._stack.append({
                "classes": classes,
                "table_edges": t_edges,
                "rows": [],
                "cur_row": None,
                "in_cell": False,
                "chunks": [],
            })
        elif self._stack:
            cur = self._stack[-1]
            if t == "tr":
                cur["cur_row"] = []
            elif t in ("td", "th"):
                if cur["cur_row"] is None:
                    cur["cur_row"] = []
                c_classes = tuple(c.lower() for c in ad.get("class", "").split() if c.strip())
                c_edges = self._lookup_cell_edges(t, cur["classes"], c_classes, ad.get("style", ""))
                cur["cur_row"].append(c_edges)
                cur["in_cell"] = True

    def handle_data(self, data):
        if self._stack and self._stack[-1]["in_cell"] and data:
            self._stack[-1]["chunks"].append(data)

    def handle_endtag(self, tag):
        t = tag.lower()
        if not self._stack:
            return
        cur = self._stack[-1]
        if t in ("td", "th"):
            cur["in_cell"] = False
            cur["chunks"].append(" ")
        elif t == "tr":
            if cur["cur_row"]:
                cur["rows"].append(cur["cur_row"])
            cur["cur_row"] = None
        elif t == "table":
            if cur["cur_row"]:
                cur["rows"].append(cur["cur_row"])
            spec = self._finalize_table(self._stack.pop())
            self.tables.append(spec)

    def _finalize_table(self, tbl: dict) -> EpubTableSpec:
        collapsed = _collapse_table_edges(tbl["table_edges"], tbl["rows"])
        flat_edges = [edge for row in collapsed for edge in row]
        bordered = any(any(edge) for edge in flat_edges)
        uniform: Optional[Tuple[bool, bool, bool, bool]] = None
        if flat_edges:
            first = flat_edges[0]
            if all(edge == first for edge in flat_edges):
                uniform = first
        raw_text = " ".join(tbl["chunks"])
        norm_text = re.sub(r"\s+", " ", html.unescape(raw_text)).strip().lower()[:240]
        return EpubTableSpec(
            source_file=self.source_file,
            classes=tbl["classes"],
            bordered=bordered,
            uniform_edges=uniform,
            collapsed_grid=collapsed,
            tokens=_norm_tokens(raw_text),
            norm_text=norm_text,
        )


class EpubTableBorderAnalyzer:
    """Extracts ordered table border specifications from an EPUB package."""

    def __init__(self, epub_path: Path):
        self.epub_path = Path(epub_path)
        self.tables: List[EpubTableSpec] = []
        self._load()

    def _spine_html_paths(self, z: zipfile.ZipFile) -> List[str]:
        """Resolve HTML/XHTML files in OPF spine order with sorted fallback."""
        names = set(z.namelist())
        opf_files = sorted(n for n in names if n.lower().endswith(".opf"))
        for opf in opf_files:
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
            css_rules = _parse_css_rules("\n".join(css_chunks))
            for html_name in self._spine_html_paths(z):
                raw_html = z.read(html_name).decode("utf-8", errors="replace")
                if "<table" not in raw_html.lower():
                    continue
                parser = _TableDOMParser(css_rules, html_name)
                try:
                    parser.feed(raw_html)
                    parser.close()
                except Exception:
                    continue
                self.tables.extend(parser.tables)

    def has_any_bordered_table(self) -> bool:
        return any(t.bordered for t in self.tables)

    def match_idml_table(self, idml_text: str, preferred_idx: Optional[int] = None) -> Optional[EpubTableSpec]:
        """Match an InDesign table to its EPUB counterpart using content tokens and reading order."""
        if not self.tables:
            return None
        itok = _norm_tokens(idml_text)
        best_spec: Optional[EpubTableSpec] = None
        best_score = -1.0
        for idx, spec in enumerate(self.tables):
            if not itok or not spec.tokens:
                score = 0.0
            else:
                inter = len(itok & spec.tokens)
                jaccard = inter / max(1, len(itok | spec.tokens))
                contain = inter / max(1, min(len(itok), len(spec.tokens)))
                score = 0.65 * jaccard + 0.35 * contain
            if preferred_idx is not None and idx == preferred_idx:
                score += 0.03
            if score > best_score:
                best_score = score
                best_spec = spec
        return best_spec if best_score >= 0.25 else None


class TableBorderSynchronizer:
    """Applies EPUB-faithful table borders (0.5 pt solid or 0 pt borderless) in InDesign."""

    def __init__(self, stroke_pt: float = DEFAULT_STROKE_PT):
        self.stroke_pt = float(stroke_pt)

    @staticmethod
    def resolve_epub_for_doc(app, epub_path: Optional[Path] = None) -> Optional[Path]:
        if epub_path:
            p = Path(epub_path)
            if p.is_file():
                return p
        try:
            doc_name = str(app.DoScript("app.activeDocument.name;", 1246973031))
        except Exception:
            return None
        stem = re.sub(r"(_normalized|_formatted|_injected|_FINAL|\.idml|\.indd)$", "", doc_name, flags=re.I).strip()
        load_repo_env(_REPO_ROOT / ".env")
        return find_epub_file(stem, repo_dir=_REPO_ROOT)

    @staticmethod
    def _collect_idml_tables(app) -> List[dict]:
        js = _ts._fast_js(r"""
        var doc = app.activeDocument;
        var out = [];
        for (var s = 0; s < doc.stories.length; s++) {
            var st = doc.stories[s];
            for (var t = 0; t < st.tables.length; t++) {
                var tb = st.tables[t];
                var hasImg = false;
                try {
                    var gArr = tb.cells.everyItem().allGraphics;
                    for (var g = 0; g < gArr.length; g++) {
                        if (gArr[g] && gArr[g].length > 0) { hasImg = true; break; }
                    }
                } catch (eG) {}
                var parts = [];
                if (!hasImg) {
                    try {
                        var conts = tb.cells.everyItem().contents;
                        var lim = Math.min(conts.length, 60);
                        for (var c = 0; c < lim; c++) {
                            if (conts[c]) parts.push(String(conts[c]));
                        }
                    } catch (eC) {}
                    if (parts.length === 0) {
                        var limFb = Math.min(tb.cells.length, 60);
                        for (var cf = 0; cf < limFb; cf++) {
                            try {
                                var cv = tb.cells[cf].contents;
                                if (!cv && tb.cells[cf].texts.length > 0) cv = tb.cells[cf].texts[0].contents;
                                if (cv) parts.push(String(cv));
                            } catch (eCF) {}
                        }
                    }
                }
                var joinedTxt = parts.join(" ").replace(/[\r\n\t\u2028\u2029]+/g, " ").replace(/\u00ad/g, "");
                out.push({
                    s: s,
                    t: t,
                    img: hasImg,
                    rows: tb.rows.length,
                    cols: tb.columns.length,
                    txt: joinedTxt
                });
            }
        }
        var lines = [];
        for (var i = 0; i < out.length; i++) {
            var o = out[i];
            lines.push(o.s + "\t" + o.t + "\t" + (o.img ? 1 : 0) + "\t" + o.rows + "\t" + o.cols + "\t" + o.txt.substring(0, 600));
        }
        __res = lines.join("\n");
        """)
        raw = str(app.DoScript(js, 1246973031) or "")
        tables: List[dict] = []
        for line in raw.splitlines():
            cols = line.split("\t", 5)
            if len(cols) < 6:
                continue
            tables.append({
                "s": int(cols[0]),
                "t": int(cols[1]),
                "img": cols[2] == "1",
                "rows": int(cols[3]),
                "cols": int(cols[4]),
                "txt": cols[5],
            })
        return tables

    @staticmethod
    def _build_table_border_spec(epub_spec: EpubTableSpec, idml_rows: int, stroke_pt: float) -> dict:
        """Compress an EpubTableSpec into compact row-band border instructions for ExtendScript."""
        if not epub_spec.bordered:
            return {"mode": "none"}

        if epub_spec.uniform_edges is not None:
            t, r, b, l = epub_spec.uniform_edges
            return {
                "mode": "uniform",
                "edges": [stroke_pt if t else 0, stroke_pt if r else 0, stroke_pt if b else 0, stroke_pt if l else 0],
            }

        grid = epub_spec.collapsed_grid
        if not grid:
            return {"mode": "uniform", "edges": [stroke_pt, stroke_pt, stroke_pt, stroke_pt]}

        def _row_signature(row: List[Tuple[bool, bool, bool, bool]]) -> Tuple[float, float, float, float]:
            # Most EPUB rows have uniform edges across columns; summarize majority edges per row.
            n = max(1, len(row))
            return tuple(
                stroke_pt if sum(1 for cell in row if cell[idx]) * 2 >= n else 0
                for idx in range(4)
            )  # (top, right, bottom, left)

        row_sigs = [_row_signature(row) for row in grid]
        # Base edges = most common body-row signature
        mid_sigs = row_sigs[1:-1] if len(row_sigs) > 2 else row_sigs
        base_sig = max(set(mid_sigs), key=mid_sigs.count)
        overrides: Dict[str, List[float]] = {}
        if idml_rows == len(row_sigs):
            for r_idx, sig in enumerate(row_sigs):
                if sig != base_sig:
                    overrides[str(r_idx)] = list(sig)
        else:
            for r_idx in (0, 1):
                if r_idx < len(row_sigs) and r_idx < idml_rows and row_sigs[r_idx] != base_sig:
                    overrides[str(r_idx)] = list(row_sigs[r_idx])
            if idml_rows > 1 and row_sigs[-1] != base_sig:
                overrides[str(idml_rows - 1)] = list(row_sigs[-1])

        top_outer = row_sigs[0][0]
        right_outer = base_sig[1] or row_sigs[0][1]
        bottom_outer = row_sigs[-1][2]
        left_outer = base_sig[3] or row_sigs[0][3]
        return {
            "mode": "banded",
            "base": list(base_sig),
            "rows": overrides,
            "outer": [top_outer, right_outer, bottom_outer, left_outer],
        }

    def sync(self, app, epub_path: Optional[Path] = None) -> str:
        """Apply EPUB-matching table borders across the open document and return a summary string."""
        resolved_epub = self.resolve_epub_for_doc(app, epub_path=epub_path)
        if resolved_epub is None:
            return str(app.DoScript(_ts._remove_all_table_borders_js(), 1246973031))

        analyzer = EpubTableBorderAnalyzer(resolved_epub)
        if not analyzer.tables or not analyzer.has_any_bordered_table():
            return str(app.DoScript(_ts._remove_all_table_borders_js(), 1246973031))

        idml_tables = self._collect_idml_tables(app)
        if not idml_tables:
            return "TABLE_BORDERS_REMOVED=0 | TABLE_BORDERS_KEPT=0"

        commands: List[dict] = []
        non_img_idx = 0
        bordered_count = 0
        borderless_count = 0
        all_epub_bordered = all(t.bordered for t in analyzer.tables)

        for itbl in idml_tables:
            if itbl["img"]:
                spec_cmd = {"mode": "none"}
                borderless_count += 1
            else:
                matched = analyzer.match_idml_table(itbl["txt"], preferred_idx=non_img_idx)
                if matched is None and all_epub_bordered:
                    matched = analyzer.tables[min(non_img_idx, len(analyzer.tables) - 1)]
                non_img_idx += 1
                if matched is not None and matched.bordered:
                    spec_cmd = self._build_table_border_spec(matched, itbl["rows"], self.stroke_pt)
                    bordered_count += 1
                else:
                    spec_cmd = {"mode": "none"}
                    borderless_count += 1
            spec_cmd["s"] = itbl["s"]
            spec_cmd["t"] = itbl["t"]
            commands.append(spec_cmd)

        payload_json = json.dumps(commands, separators=(",", ":"))
        split_stroke_pt = self.stroke_pt
        js = _ts._fast_js(f"""
        var doc = app.activeDocument;
        var cmds = {payload_json};
        var splitStrokePt = {split_stroke_pt};
        var blackSwatch = null;
        try {{ blackSwatch = doc.colors.itemByName("Black"); if (!blackSwatch.isValid) blackSwatch = null; }} catch (eK) {{ blackSwatch = null; }}
        if (!blackSwatch) {{ try {{ blackSwatch = doc.swatches.itemByName("Black"); if (!blackSwatch.isValid) blackSwatch = null; }} catch (eK2) {{}} }}
        var solidStroke = null;
        try {{ solidStroke = doc.strokeStyles.itemByName("Solid"); if (!solidStroke.isValid) solidStroke = null; }} catch (eSS) {{}}

        function applyEdges(ce, tW, rW, bW, lW) {{
            ce.topEdgeStrokeWeight = tW;
            ce.rightEdgeStrokeWeight = rW;
            ce.bottomEdgeStrokeWeight = bW;
            ce.leftEdgeStrokeWeight = lW;
            if (tW > 0 || rW > 0 || bW > 0 || lW > 0) {{
                try {{ ce.topEdgeStrokeTint = 100; ce.rightEdgeStrokeTint = 100; ce.bottomEdgeStrokeTint = 100; ce.leftEdgeStrokeTint = 100; }} catch (eT) {{}}
                if (blackSwatch) {{
                    try {{
                        if (tW > 0) ce.topEdgeStrokeColor = blackSwatch;
                        if (rW > 0) ce.rightEdgeStrokeColor = blackSwatch;
                        if (bW > 0) ce.bottomEdgeStrokeColor = blackSwatch;
                        if (lW > 0) ce.leftEdgeStrokeColor = blackSwatch;
                    }} catch (eSC) {{}}
                }}
                if (solidStroke) {{
                    try {{
                        if (tW > 0) ce.topEdgeStrokeType = solidStroke;
                        if (rW > 0) ce.rightEdgeStrokeType = solidStroke;
                        if (bW > 0) ce.bottomEdgeStrokeType = solidStroke;
                        if (lW > 0) ce.leftEdgeStrokeType = solidStroke;
                    }} catch (eST) {{}}
                }}
            }}
        }}

        function applyOuterBorders(tb, tW, rW, bW, lW) {{
            try {{
                tb.topBorderStrokeWeight = tW;
                tb.rightBorderStrokeWeight = rW;
                tb.bottomBorderStrokeWeight = bW;
                tb.leftBorderStrokeWeight = lW;
                if (tW > 0 || rW > 0 || bW > 0 || lW > 0) {{
                    try {{ tb.topBorderStrokeTint = 100; tb.rightBorderStrokeTint = 100; tb.bottomBorderStrokeTint = 100; tb.leftBorderStrokeTint = 100; }} catch (eOT) {{}}
                    if (blackSwatch) {{
                        try {{
                            if (tW > 0) tb.topBorderStrokeColor = blackSwatch;
                            if (rW > 0) tb.rightBorderStrokeColor = blackSwatch;
                            if (bW > 0) tb.bottomBorderStrokeColor = blackSwatch;
                            if (lW > 0) tb.leftBorderStrokeColor = blackSwatch;
                        }} catch (eOC) {{}}
                    }}
                    if (solidStroke) {{
                        try {{
                            if (tW > 0) tb.topBorderStrokeType = solidStroke;
                            if (rW > 0) tb.rightBorderStrokeType = solidStroke;
                            if (bW > 0) tb.bottomBorderStrokeType = solidStroke;
                            if (lW > 0) tb.leftBorderStrokeType = solidStroke;
                        }} catch (eOS) {{}}
                    }}
                }}
            }} catch (eOB) {{}}
        }}

        function setCellSingleEdge(ce, edge, w) {{
            if (edge === "top") {{
                ce.topEdgeStrokeWeight = w;
                if (w > 0) {{
                    try {{ ce.topEdgeStrokeTint = 100; }} catch (e1) {{}}
                    if (blackSwatch) {{ try {{ ce.topEdgeStrokeColor = blackSwatch; }} catch (e2) {{}} }}
                    if (solidStroke) {{ try {{ ce.topEdgeStrokeType = solidStroke; }} catch (e3) {{}} }}
                }}
            }} else if (edge === "bottom") {{
                ce.bottomEdgeStrokeWeight = w;
                if (w > 0) {{
                    try {{ ce.bottomEdgeStrokeTint = 100; }} catch (e1) {{}}
                    if (blackSwatch) {{ try {{ ce.bottomEdgeStrokeColor = blackSwatch; }} catch (e2) {{}} }}
                    if (solidStroke) {{ try {{ ce.bottomEdgeStrokeType = solidStroke; }} catch (e3) {{}} }}
                }}
            }}
        }}

        function setRowSingleEdge(row, edge, w) {{
            try {{
                setCellSingleEdge(row.cells.everyItem(), edge, w);
            }} catch (eAll) {{
                for (var c = 0; c < row.cells.length; c++) {{
                    try {{ setCellSingleEdge(row.cells[c], edge, w); }} catch (eOne) {{}}
                }}
            }}
        }}

        function rowFrameKey(row) {{
            try {{
                for (var ci = 0; ci < row.cells.length; ci++) {{
                    var c0 = row.cells[ci];
                    var tfs = null;
                    try {{ tfs = c0.insertionPoints[0].parentTextFrames; }} catch (e1) {{}}
                    if (!tfs || tfs.length === 0) {{
                        try {{ tfs = c0.texts[0].parentTextFrames; }} catch (e2) {{}}
                    }}
                    if (tfs && tfs.length > 0) {{
                        var tf = tfs[0];
                        try {{ if (tf.parentPage && tf.parentPage.isValid) return "P:" + tf.parentPage.id; }} catch (e3) {{}}
                        try {{ return "F:" + tf.id; }} catch (e4) {{}}
                    }}
                }}
            }} catch (eRF) {{}}
            return "";
        }}

        function applySplitPageBorders(tb, w, st, baseTop, baseBot, outerTop, row1Top, outerBot) {{
            if (!w || w <= 0 || tb.rows.length < 2) return;
            var prevSignature = "";
            for (var pass = 0; pass < 3; pass++) {{
                if (pass > 0) {{
                    for (var rr = 1; rr < tb.rows.length - 1; rr++) {{
                        var rTop = (rr === 1 && row1Top !== null) ? row1Top : baseTop;
                        setRowSingleEdge(tb.rows[rr], "top", rTop);
                        setRowSingleEdge(tb.rows[rr], "bottom", baseBot);
                    }}
                    if (outerTop > 0) setRowSingleEdge(tb.rows[0], "top", outerTop);
                    setRowSingleEdge(tb.rows[0], "bottom", baseBot);
                    if (tb.rows.length > 1) {{
                        var r0Bot = (row1Top !== null) ? row1Top : baseBot;
                        setRowSingleEdge(tb.rows[0], "bottom", r0Bot);
                    }}
                    if (outerBot > 0) setRowSingleEdge(tb.rows[tb.rows.length - 1], "bottom", outerBot);
                }}
                try {{ if (st) st.recompose(); }} catch (eRec) {{}}
                var prevKey = "";
                var splits = [];
                for (var r = 0; r < tb.rows.length; r++) {{
                    var curKey = rowFrameKey(tb.rows[r]);
                    if (r > 0 && prevKey !== "" && curKey !== "" && curKey !== prevKey) {{
                        splits.push(r);
                    }}
                    if (curKey !== "") prevKey = curKey;
                }}
                var sig = splits.join(",");
                if (splits.length === 0 || (pass > 0 && sig === prevSignature)) break;
                prevSignature = sig;
                for (var si = 0; si < splits.length; si++) {{
                    var sr = splits[si];
                    setRowSingleEdge(tb.rows[sr - 1], "bottom", w);
                    setRowSingleEdge(tb.rows[sr], "top", w);
                }}
                try {{ if (st) st.recompose(); }} catch (eRec2) {{}}
                // Verify whether applying 0.5pt border nudged any row across a boundary
                var verifyKey = "", verifySplits = [];
                for (var rv = 0; rv < tb.rows.length; rv++) {{
                    var ck = rowFrameKey(tb.rows[rv]);
                    if (rv > 0 && verifyKey !== "" && ck !== "" && ck !== verifyKey) verifySplits.push(rv);
                    if (ck !== "") verifyKey = ck;
                }}
                if (verifySplits.join(",") === sig) break;
            }}
        }}

        try {{ doc.recompose(); }} catch (eDocRec0) {{}}
        var applied = 0, removed = 0;
        for (var i = 0; i < cmds.length; i++) {{
            var cmd = cmds[i];
            try {{
                var stObj = doc.stories[cmd.s];
                var tb = stObj.tables[cmd.t];
                if (cmd.mode === "none") {{
                    try {{
                        applyEdges(tb.cells.everyItem(), 0, 0, 0, 0);
                        removed += tb.cells.length;
                    }} catch (eN) {{
                        for (var c = 0; c < tb.cells.length; c++) {{
                            try {{ applyEdges(tb.cells[c], 0, 0, 0, 0); removed++; }} catch (eC) {{}}
                        }}
                    }}
                    applyOuterBorders(tb, 0, 0, 0, 0);
                }} else if (cmd.mode === "uniform") {{
                    var e = cmd.edges;
                    try {{
                        applyEdges(tb.cells.everyItem(), e[0], e[1], e[2], e[3]);
                        applied += tb.cells.length;
                    }} catch (eU) {{
                        for (var c = 0; c < tb.cells.length; c++) {{
                            try {{ applyEdges(tb.cells[c], e[0], e[1], e[2], e[3]); applied++; }} catch (eCU) {{}}
                        }}
                    }}
                    applyOuterBorders(tb, e[0], e[1], e[2], e[3]);
                }} else if (cmd.mode === "banded") {{
                    var b = cmd.base;
                    try {{
                        applyEdges(tb.cells.everyItem(), b[0], b[1], b[2], b[3]);
                    }} catch (eB) {{
                        for (var c = 0; c < tb.cells.length; c++) {{
                            try {{ applyEdges(tb.cells[c], b[0], b[1], b[2], b[3]); }} catch (eCB) {{}}
                        }}
                    }}
                    for (var rKey in cmd.rows) {{
                        if (!cmd.rows.hasOwnProperty(rKey)) continue;
                        var rIdx = parseInt(rKey, 10);
                        if (rIdx >= 0 && rIdx < tb.rows.length) {{
                            var re = cmd.rows[rKey];
                            try {{ applyEdges(tb.rows[rIdx].cells.everyItem(), re[0], re[1], re[2], re[3]); }} catch (eR) {{}}
                        }}
                    }}
                    var oe = cmd.outer || b;
                    if (tb.rows.length > 0 && oe[0] > 0) {{ setRowSingleEdge(tb.rows[0], "top", oe[0]); }}
                    if (tb.rows.length > 0 && oe[2] > 0) {{ setRowSingleEdge(tb.rows[tb.rows.length - 1], "bottom", oe[2]); }}
                    applyOuterBorders(tb, oe[0], oe[1], oe[2], oe[3]);
                    var r1Top = (cmd.rows && cmd.rows["1"]) ? cmd.rows["1"][0] : null;
                    applySplitPageBorders(tb, splitStrokePt, stObj, b[0], b[2], oe[0], r1Top, oe[2]);
                    applied += tb.cells.length;
                }}
                if (cmd.mode === "uniform") {{
                    var ue = cmd.edges;
                    applySplitPageBorders(tb, splitStrokePt, stObj, ue[0], ue[2], ue[0], null, ue[2]);
                }}
            }} catch (eTbl) {{}}
        }}
        __res = "TABLE_BORDERS_KEPT=" + applied + " | TABLE_BORDERS_REMOVED=" + removed;
        """)
        res = str(app.DoScript(js, 1246973031) or "")
        return f"{res} (bordered_tables={bordered_count}, borderless_tables={borderless_count})"


def sync_table_borders_from_epub(app, epub_path: Optional[Path] = None) -> str:
    """Sync table borders in the active InDesign document to match the EPUB."""
    return TableBorderSynchronizer().sync(app, epub_path=epub_path)
