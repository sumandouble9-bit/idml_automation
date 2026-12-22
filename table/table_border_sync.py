"""EPUB-driven table border synchronization for InDesign tables (top-level and nested)."""

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from book_workflow.env_loader import find_epub_file, load_repo_env

try:
    import table_scripts as _ts
    from epub_border_parser import EpubTableBorderAnalyzer, EpubTableSpec, norm_tokens
except ImportError:
    from . import table_scripts as _ts
    from .epub_border_parser import EpubTableBorderAnalyzer, EpubTableSpec, norm_tokens


DEFAULT_STROKE_PT = 0.5


class TableBorderSynchronizer:
    """Applies EPUB-faithful table borders (0.5 pt solid or 0 pt borderless) in InDesign."""

    def __init__(self, stroke_pt: float = DEFAULT_STROKE_PT):
        self.stroke_pt = float(stroke_pt)

    @staticmethod
    def resolve_epub_for_doc(app, epub_path: Optional[Path] = None) -> Optional[Path]:
        """Locate the source EPUB corresponding to the active InDesign document."""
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
        """Collect all top-level and nested tables in the active document with structural paths."""
        js = _ts._fast_js(r"""
        var doc = app.activeDocument;
        var out = [];

        function tableTextAndImg(tb) {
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
                    var lim = Math.min(conts.length, 120);
                    for (var c = 0; c < lim; c++) {
                        if (conts[c]) parts.push(String(conts[c]));
                    }
                } catch (eC) {}
                if (parts.length === 0) {
                    var limFb = Math.min(tb.cells.length, 120);
                    for (var cf = 0; cf < limFb; cf++) {
                        try {
                            var cv = tb.cells[cf].contents;
                            if (!cv && tb.cells[cf].texts.length > 0) cv = tb.cells[cf].texts[0].contents;
                            if (cv) parts.push(String(cv));
                        } catch (eCF) {}
                    }
                }
            }
            var rowTxts = [];
            if (!hasImg) {
                var rLim = Math.min(tb.rows.length, 160);
                for (var r = 0; r < rLim; r++) {
                    var rParts = [];
                    try {
                        var rc = tb.rows[r].cells;
                        var cLim = Math.min(rc.length, 6);
                        for (var k = 0; k < cLim; k++) {
                            var cv = rc[k].contents;
                            if (cv) rParts.push(String(cv));
                        }
                    } catch (eRT) {}
                    rowTxts.push(rParts.join(" ").replace(/[\r\n\t\u2028\u2029\x1f]+/g, " ").replace(/\u00ad/g, "").substring(0, 60));
                }
            }
            return {
                img: hasImg,
                txt: parts.join(" ").replace(/[\r\n\t\u2028\u2029]+/g, " ").replace(/\u00ad/g, ""),
                rtxt: rowTxts.join("\x1f")
            };
        }

        function walkTable(sIdx, pathArr, tb, parentIdx) {
            var info = tableTextAndImg(tb);
            var myIdx = out.length;
            out.push({
                s: sIdx,
                path: pathArr.join(","),
                nested: pathArr.length > 1 ? 1 : 0,
                parent: parentIdx,
                img: info.img ? 1 : 0,
                rows: tb.rows.length,
                cols: tb.columns.length,
                txt: info.txt.substring(0, 1200),
                rtxt: info.rtxt
            });
            try {
                for (var c = 0; c < tb.cells.length; c++) {
                    var cl = tb.cells[c];
                    var subTbls = cl.tables;
                    if (subTbls && subTbls.length > 0) {
                        for (var stIdx = 0; stIdx < subTbls.length; stIdx++) {
                            walkTable(sIdx, pathArr.concat([c, stIdx]), subTbls[stIdx], myIdx);
                        }
                    }
                }
            } catch (eSub) {}
        }

        for (var s = 0; s < doc.stories.length; s++) {
            var st = doc.stories[s];
            for (var t = 0; t < st.tables.length; t++) {
                walkTable(s, [t], st.tables[t], -1);
            }
        }
        var lines = [];
        for (var i = 0; i < out.length; i++) {
            var o = out[i];
            lines.push(o.s + "\t" + o.path + "\t" + o.nested + "\t" + o.parent + "\t" + o.img + "\t" + o.rows + "\t" + o.cols + "\t" + o.rtxt + "\t" + o.txt);
        }
        __res = lines.join("\n");
        """)
        raw = str(app.DoScript(js, 1246973031) or "")
        tables: List[dict] = []
        for line in raw.splitlines():
            cols = line.split("\t", 8)
            if len(cols) < 9:
                continue
            tables.append({
                "s": int(cols[0]),
                "path": [int(x) for x in cols[1].split(",") if x != ""],
                "nested": cols[2] == "1",
                "parent": int(cols[3]),
                "img": cols[4] == "1",
                "rows": int(cols[5]),
                "cols": int(cols[6]),
                "row_txts": cols[7].split("\x1f") if cols[7] else [],
                "txt": cols[8],
            })
        return tables

    @staticmethod
    def _align_idml_rows_to_epub(
        idml_rows: int,
        idml_row_txts: Optional[List[str]],
        epub_row_texts: List[str],
        epub_rows: int,
    ) -> List[int]:
        """Map each IDML row index monotonically to its matching EPUB row index."""
        if idml_rows <= 0 or epub_rows <= 0:
            return []
        if idml_rows == epub_rows:
            return list(range(idml_rows))
        row_txts = idml_row_txts or []
        epub_toks = [norm_tokens(t) for t in epub_row_texts]
        mapped: List[int] = []
        cursor = 0
        for ir in range(idml_rows):
            itok = norm_tokens(row_txts[ir]) if ir < len(row_txts) else frozenset()
            best_er = min(cursor, epub_rows - 1)
            if itok and epub_toks:
                best_sc = -1.0
                search_end = min(epub_rows, cursor + max(6, epub_rows - idml_rows + 3))
                for er in range(cursor, search_end):
                    etok = epub_toks[er] if er < len(epub_toks) else frozenset()
                    if not etok:
                        continue
                    inter = len(itok & etok)
                    if inter == 0:
                        continue
                    sc = inter / max(1, min(len(itok), len(etok)))
                    if sc > best_sc:
                        best_sc = sc
                        best_er = er
                if best_sc < 0.35:
                    best_er = min(epub_rows - 1, cursor)
            else:
                if ir == idml_rows - 1:
                    best_er = epub_rows - 1
                else:
                    best_er = min(epub_rows - 1, cursor)
            mapped.append(best_er)
            cursor = min(epub_rows - 1, best_er + 1)
        return mapped

    @staticmethod
    def _build_table_border_spec(
        epub_spec: EpubTableSpec,
        idml_rows: int,
        stroke_pt: float,
        idml_row_txts: Optional[List[str]] = None,
    ) -> dict:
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
        slot_rows = epub_spec.slot_grid or grid
        if not slot_rows:
            return {"mode": "uniform", "edges": [stroke_pt, stroke_pt, stroke_pt, stroke_pt]}

        def _row_signature(row: List[Tuple[bool, bool, bool, bool]]) -> Tuple[float, float, float, float]:
            n = max(1, len(row))
            return tuple(
                stroke_pt if sum(1 for cell in row if cell[idx]) * 2 >= n else 0
                for idx in range(4)
            )

        row_map = TableBorderSynchronizer._align_idml_rows_to_epub(
            idml_rows, idml_row_txts, epub_spec.row_texts, len(slot_rows)
        )
        mapped_slot_rows = [slot_rows[er] for er in row_map] if row_map else slot_rows
        mapped_sigs = [_row_signature(r) for r in mapped_slot_rows]
        mid_sigs = mapped_sigs[1:-1] if len(mapped_sigs) > 2 else mapped_sigs
        base_sig = max(set(mid_sigs), key=mid_sigs.count)
        overrides: Dict[str, List[float]] = {
            str(r_idx): list(sig)
            for r_idx, sig in enumerate(mapped_sigs)
            if sig != base_sig
        }

        # Outer perimeter borders come strictly from the actual edge columns/rows (never interior verticals).
        max_cols = max((len(r) for r in mapped_slot_rows), default=0)
        active_cols = max_cols
        while active_cols > 1 and all(
            (active_cols - 1 >= len(r) or r[active_cols - 1] == (False, False, False, False))
            for r in mapped_slot_rows
        ):
            active_cols -= 1

        top_outer = stroke_pt if any(c[0] for c in mapped_slot_rows[0]) else 0
        bottom_outer = stroke_pt if any(c[2] for c in mapped_slot_rows[-1]) else 0
        left_outer = stroke_pt if any(r and r[0][3] for r in mapped_slot_rows) else 0
        right_outer = stroke_pt if any(
            (active_cols - 1 < len(r) and r[active_cols - 1][1]) for r in mapped_slot_rows
        ) else 0

        encoded_grid: List[str] = []
        diff_rows: List[int] = []
        for r_idx, srow in enumerate(mapped_slot_rows):
            encoded_grid.append("".join(
                "".join("1" if edge else "0" for edge in cell) for cell in srow
            ))
            if any(
                tuple(stroke_pt if edge else 0 for edge in cell) != base_sig
                for cell in srow
            ):
                diff_rows.append(r_idx)
        return {
            "mode": "banded",
            "base": list(base_sig),
            "rows": overrides,
            "outer": [top_outer, right_outer, bottom_outer, left_outer],
            "g": encoded_grid if diff_rows else [],
            "diff": diff_rows,
            "acols": active_cols if active_cols < max_cols else 0,
        }

    def sync(self, app, epub_path: Optional[Path] = None) -> str:
        """Apply EPUB-matching table borders across top-level and nested tables in the active document."""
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
        top_idx = 0
        nested_idx = 0
        bordered_count = 0
        borderless_count = 0
        all_epub_bordered = all(t.bordered for t in analyzer.tables)

        for idx, itbl in enumerate(idml_tables):
            if itbl["img"]:
                spec_cmd = {"mode": "none"}
                borderless_count += 1
            elif itbl["nested"]:
                parent_idx = itbl["parent"]
                parent_cmd = commands[parent_idx] if 0 <= parent_idx < len(commands) else None
                if parent_cmd is not None and parent_cmd.get("mode") == "none":
                    # Nested layout mini-tables inside a borderless table must stay explicitly borderless (0pt).
                    spec_cmd = {"mode": "none"}
                    borderless_count += 1
                else:
                    matched = analyzer.match_idml_table(
                        itbl["txt"], preferred_idx=nested_idx, is_nested=True, idml_rows=itbl["rows"]
                    )
                    nested_idx += 1
                    if matched is not None and matched.bordered:
                        spec_cmd = self._build_table_border_spec(
                            matched, itbl["rows"], self.stroke_pt, itbl.get("row_txts")
                        )
                        bordered_count += 1
                    else:
                        spec_cmd = {"mode": "none"}
                        borderless_count += 1
            else:
                matched = analyzer.match_idml_table(
                    itbl["txt"], preferred_idx=top_idx, is_nested=False, idml_rows=itbl["rows"]
                )
                if matched is None and all_epub_bordered:
                    matched = analyzer.tables[min(top_idx, len(analyzer.tables) - 1)]
                top_idx += 1
                if matched is not None and matched.bordered:
                    spec_cmd = self._build_table_border_spec(
                        matched, itbl["rows"], self.stroke_pt, itbl.get("row_txts")
                    )
                    bordered_count += 1
                else:
                    spec_cmd = {"mode": "none"}
                    borderless_count += 1
            spec_cmd["s"] = itbl["s"]
            spec_cmd["path"] = itbl["path"]
            spec_cmd["nested"] = 1 if itbl["nested"] else 0
            spec_cmd["c"] = 1 if (matched is None or matched.bordered or matched.css_centered) else 0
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

        function isStaggeredVerseTable(tb) {{
            try {{
                if (tb.columns.length !== 2 || tb.rows.length < 2 || tb.rows.length > 4) return false;
                var r0Cells = tb.rows[0].cells;
                var r0c0 = String(r0Cells[0].contents || "").replace(/[\\s\\u00a0\\r\\n\\u2028]+/g, "");
                var r0c1 = (r0Cells.length > 1) ? String(r0Cells[1].contents || "").replace(/[\\s\\u00a0\\r\\n\\u2028]+/g, "") : "";
                var r0Spanned = (r0Cells.length === 1 && r0Cells[0].columnSpan === 2);
                var lastCells = tb.rows[tb.rows.length - 1].cells;
                if (lastCells.length < 2) return false;
                var rLc0 = String(lastCells[0].contents || "").replace(/[\\s\\u00a0\\r\\n\\u2028]+/g, "");
                var rLc1 = String(lastCells[1].contents || "").replace(/[\\s\\u00a0\\r\\n\\u2028]+/g, "");
                if (!(r0c0.length > 0 && (r0c1.length === 0 || r0Spanned) && rLc0.length === 0 && rLc1.length > 0)) return false;
                return (r0c0.length <= 80 && rLc1.length <= 80);
            }} catch (eSV) {{ return false; }}
        }}

        function surroundingBlockLeftIndent(tb) {{
            try {{
                var st = tb.storyOffset.parentStory;
                var tp = tb.storyOffset.paragraphs[0];
                var tpIdx = tp.index;
                var paras = st.paragraphs;
                var pos = -1;
                for (var pi = 0; pi < paras.length; pi++) {{
                    if (paras[pi].index === tpIdx) {{ pos = pi; break; }}
                }}
                if (pos <= 0) return 0;
                function findAdj(dir) {{
                    var idx = pos + dir;
                    while (idx >= 0 && idx < paras.length) {{
                        var pr = paras[idx];
                        var txt = "";
                        try {{ txt = String(pr.contents).replace(/[\\s\\u00a0\\r\\n\\u2028\\ufeff]+/g, ""); }} catch (eT) {{}}
                        if (txt.length > 0) return pr;
                        idx += dir;
                    }}
                    return null;
                }}
                function isHead(pr) {{
                    try {{
                        var sn = String(pr.appliedParagraphStyle.name).toLowerCase();
                        return (sn.indexOf("chap") >= 0 || sn.indexOf("head") >= 0 || sn.indexOf("title") >= 0 || sn.indexOf("toc") >= 0);
                    }} catch (e) {{ return false; }}
                }}
                function isBlkSty(pr) {{
                    try {{
                        var sn = String(pr.appliedParagraphStyle.name).toLowerCase();
                        if (/^block_\\d+$/.test(sn)) return false;
                        return (sn.indexOf("quote") >= 0 || sn.indexOf("block") >= 0 || sn.indexOf("extract") >= 0 ||
                                sn.indexOf("footnote") >= 0 || sn.indexOf("verse") >= 0 || sn.indexOf("poem") >= 0 ||
                                sn.indexOf("indent") >= 0);
                    }} catch (e) {{ return false; }}
                }}
                var prevP = findAdj(-1);
                if (!prevP || isHead(prevP)) return 0;
                var prevLI = 0;
                try {{ prevLI = prevP.leftIndent || 0; }} catch (e1) {{}}
                if (prevLI < 12) return 0;
                var nextP = findAdj(1);
                var nextLI = 0;
                if (nextP && !isHead(nextP)) {{
                    try {{ nextLI = nextP.leftIndent || 0; }} catch (e2) {{}}
                }}
                if (!(nextLI >= 12 || isBlkSty(prevP))) return 0;
                var bLI = (nextLI >= 12) ? Math.min(prevLI, nextLI) : prevLI;
                if (bLI > 130) bLI = 130;
                return (bLI >= 12) ? bLI : 0;
            }} catch (eBL) {{ return 0; }}
        }}

        function padBorderedTableCells(tb, stObj) {{
            try {{
                var os0 = 0;
                for (var ci0 = 0; ci0 < tb.cells.length; ci0++) {{
                    try {{ if (tb.cells[ci0].overflows) os0++; }} catch (e0) {{}}
                }}
                if (os0 > 0) return;
                var snaps = [];
                var changed = false;
                for (var ci = 0; ci < tb.cells.length; ci++) {{
                    var cl = tb.cells[ci];
                    try {{ if (cl.allGraphics.length > 0) continue; }} catch (eG) {{}}
                    var ot = 2, ob = 2, ol = 2, orr = 2, lns = 0;
                    try {{ ot = cl.topInset; }} catch (e1) {{}}
                    try {{ ob = cl.bottomInset; }} catch (e2) {{}}
                    try {{ ol = cl.leftInset; }} catch (e3) {{}}
                    try {{ orr = cl.rightInset; }} catch (e4) {{}}
                    try {{ lns = cl.lines.length; }} catch (e5) {{}}
                    snaps.push({{ cl: cl, ot: ot, ob: ob, ol: ol, orr: orr, lns: lns }});
                    if (ot < 3.0) {{ try {{ cl.topInset = 3.0; changed = true; }} catch (eST1) {{}} }}
                    if (ob < 3.0) {{ try {{ cl.bottomInset = 3.0; changed = true; }} catch (eST2) {{}} }}
                    if (ol < 3.5) {{ try {{ cl.leftInset = 3.5; changed = true; }} catch (eST3) {{}} }}
                    if (orr < 3.5) {{ try {{ cl.rightInset = 3.5; changed = true; }} catch (eST4) {{}} }}
                }}
                if (!changed) return;
                try {{ if (stObj) stObj.recompose(); }} catch (eRecP) {{}}
                var reverted = false;
                for (var si = 0; si < snaps.length; si++) {{
                    var rec = snaps[si];
                    var bad = false;
                    try {{
                        if (rec.cl.overflows) bad = true;
                        else if (rec.lns > 0 && rec.cl.lines.length > rec.lns) bad = true;
                    }} catch (eChk) {{ bad = true; }}
                    if (bad) {{
                        try {{ rec.cl.leftInset = rec.ol; rec.cl.rightInset = rec.orr; }} catch (eRLR) {{}}
                        reverted = true;
                    }}
                }}
                if (reverted) {{
                    try {{ if (stObj) stObj.recompose(); }} catch (eRecP2) {{}}
                    for (var si2 = 0; si2 < snaps.length; si2++) {{
                        var rec2 = snaps[si2];
                        var stillOs = false;
                        try {{ if (rec2.cl.overflows) stillOs = true; }} catch (eChk2) {{}}
                        if (stillOs) {{
                            try {{ rec2.cl.topInset = rec2.ot; rec2.cl.bottomInset = rec2.ob; }} catch (eRTB) {{}}
                        }}
                    }}
                    try {{ if (stObj) stObj.recompose(); }} catch (eRecP3) {{}}
                }}
            }} catch (ePad) {{}}
        }}

        function resolveTable(stObj, pathArr) {{
            if (!pathArr || pathArr.length === 0) return null;
            var cur = stObj.tables[pathArr[0]];
            for (var p = 1; p + 1 < pathArr.length && cur; p += 2) {{
                cur = cur.cells[pathArr[p]].tables[pathArr[p + 1]];
            }}
            return cur;
        }}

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

        function setRowSingleEdge(row, edge, w, maxActiveCols) {{
            if (!maxActiveCols || maxActiveCols <= 0) {{
                try {{
                    setCellSingleEdge(row.cells.everyItem(), edge, w);
                    return;
                }} catch (eAll) {{}}
            }}
            for (var c = 0; c < row.cells.length; c++) {{
                try {{
                    var ce = row.cells[c];
                    if (maxActiveCols && maxActiveCols > 0) {{
                        var c0 = parseInt(String(ce.name || "0").split(":")[0], 10);
                        if (!isNaN(c0) && c0 >= maxActiveCols) continue;
                    }}
                    setCellSingleEdge(ce, edge, w);
                }} catch (eOne) {{}}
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

        function gridEdgeBit(rowStr, cIdx, eIdx) {{
            var nCols = Math.floor(rowStr.length / 4);
            if (nCols <= 0) return false;
            var cc = Math.min(nCols - 1, Math.max(0, cIdx));
            return rowStr.charAt(cc * 4 + eIdx) === "1";
        }}

        function mapGridRow(r, idmlRows, gLen) {{
            if (gLen <= 0) return 0;
            if (idmlRows === gLen) return Math.min(gLen - 1, Math.max(0, r));
            if (r === idmlRows - 1) return gLen - 1;
            if (r < Math.min(4, gLen)) return Math.max(0, r);
            return Math.min(gLen - 1, Math.max(0, r));
        }}

        function applyBandedEdges(tb, cmd) {{
            var b = cmd.base;
            try {{
                applyEdges(tb.cells.everyItem(), b[0], b[1], b[2], b[3]);
            }} catch (eB) {{
                for (var c = 0; c < tb.cells.length; c++) {{
                    try {{ applyEdges(tb.cells[c], b[0], b[1], b[2], b[3]); }} catch (eCB) {{}}
                }}
            }}
            var g = cmd.g || [];
            var diffArr = cmd.diff || [];
            if (g.length > 0 && diffArr.length > 0) {{
                var diffSet = {{}};
                for (var di = 0; di < diffArr.length; di++) diffSet[diffArr[di]] = true;
                var tbRows = tb.rows.length;
                for (var ci = 0; ci < tb.cells.length; ci++) {{
                    var ce = tb.cells[ci];
                    var nm = String(ce.name || "").split(":");
                    if (nm.length < 2) continue;
                    var c0 = parseInt(nm[0], 10);
                    var r0 = parseInt(nm[1], 10);
                    if (isNaN(c0) || isNaN(r0)) continue;
                    var rs = 1, cs = 1;
                    try {{ rs = ce.rowSpan || 1; }} catch (eRS) {{}}
                    try {{ cs = ce.columnSpan || 1; }} catch (eCS) {{}}
                    var rTop = mapGridRow(r0, tbRows, g.length);
                    var rBot = mapGridRow(r0 + rs - 1, tbRows, g.length);
                    var hitDiff = false;
                    for (var rk = rTop; rk <= rBot; rk++) {{
                        if (diffSet[rk]) {{ hitDiff = true; break; }}
                    }}
                    if (!hitDiff && rs <= 1 && cs <= 1) continue;
                    var eT = false, eR = false, eB = false, eL = false;
                    for (var cc = c0; cc < c0 + cs; cc++) {{
                        if (gridEdgeBit(g[rTop], cc, 0)) eT = true;
                        if (gridEdgeBit(g[rBot], cc, 2)) eB = true;
                    }}
                    for (var rr = rTop; rr <= rBot; rr++) {{
                        if (gridEdgeBit(g[rr], c0 + cs - 1, 1)) eR = true;
                        if (gridEdgeBit(g[rr], c0, 3)) eL = true;
                    }}
                    try {{
                        applyEdges(
                            ce,
                            eT ? splitStrokePt : 0,
                            eR ? splitStrokePt : 0,
                            eB ? splitStrokePt : 0,
                            eL ? splitStrokePt : 0
                        );
                    }} catch (eCell) {{}}
                }}
            }} else {{
                for (var rKey in cmd.rows) {{
                    if (!cmd.rows.hasOwnProperty(rKey)) continue;
                    var rIdx = parseInt(rKey, 10);
                    if (rIdx >= 0 && rIdx < tb.rows.length) {{
                        var re = cmd.rows[rKey];
                        try {{ applyEdges(tb.rows[rIdx].cells.everyItem(), re[0], re[1], re[2], re[3]); }} catch (eR) {{}}
                    }}
                }}
            }}
            var oe = cmd.outer || b;
            if (g.length === 0 || diffArr.length === 0) {{
                if (tb.rows.length > 0 && oe[0] > 0) {{ setRowSingleEdge(tb.rows[0], "top", oe[0], cmd.acols); }}
                if (tb.rows.length > 0 && oe[2] > 0) {{ setRowSingleEdge(tb.rows[tb.rows.length - 1], "bottom", oe[2], cmd.acols); }}
            }}
            applyOuterBorders(tb, oe[0], oe[1], oe[2], oe[3]);
        }}

        function applySplitPageBorders(tb, w, st, restoreFn, maxActiveCols) {{
            if (!w || w <= 0 || tb.rows.length < 2) return;
            var prevSignature = "";
            for (var pass = 0; pass < 3; pass++) {{
                if (pass > 0 && restoreFn) {{
                    restoreFn();
                }}
                try {{ if (st) st.recompose(); }} catch (eRec) {{}}
                var prevKey = "";
                var splits = [];
                for (var r = 0; r < tb.rows.length; r++) {{
                    var curKey = rowFrameKey(tb.rows[r]);
                    if (r > 0 && prevKey !== "" && curKey !== "" && curKey !== prevKey) splits.push(r);
                    if (curKey !== "") prevKey = curKey;
                }}
                var sig = splits.join(",");
                if (splits.length === 0 || (pass > 0 && sig === prevSignature)) break;
                prevSignature = sig;
                for (var si = 0; si < splits.length; si++) {{
                    var sr = splits[si];
                    setRowSingleEdge(tb.rows[sr - 1], "bottom", w, maxActiveCols);
                    setRowSingleEdge(tb.rows[sr], "top", w, maxActiveCols);
                }}
                try {{ if (st) st.recompose(); }} catch (eRec2) {{}}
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
                var tb = resolveTable(stObj, cmd.path);
                if (!tb) continue;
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
                    if (!cmd.nested && cmd.c === 0 && !isStaggeredVerseTable(tb)) {{
                        try {{
                            var tp0 = tb.storyOffset.paragraphs[0];
                            if (tp0 && tp0.isValid) tp0.leftIndent = surroundingBlockLeftIndent(tb);
                        }} catch (eLI0) {{}}
                    }}
                }} else if (cmd.mode === "uniform") {{
                    var e = cmd.edges;
                    var applyU = function() {{
                        try {{
                            applyEdges(tb.cells.everyItem(), e[0], e[1], e[2], e[3]);
                        }} catch (eU) {{
                            for (var c = 0; c < tb.cells.length; c++) {{
                                try {{ applyEdges(tb.cells[c], e[0], e[1], e[2], e[3]); }} catch (eCU) {{}}
                            }}
                        }}
                        applyOuterBorders(tb, e[0], e[1], e[2], e[3]);
                    }};
                    applyU();
                    padBorderedTableCells(tb, stObj);
                    applied += tb.cells.length;
                    if (!cmd.nested) applySplitPageBorders(tb, splitStrokePt, stObj, applyU, cmd.acols);
                }} else if (cmd.mode === "banded") {{
                    applyBandedEdges(tb, cmd);
                    padBorderedTableCells(tb, stObj);
                    if (!cmd.nested) applySplitPageBorders(tb, splitStrokePt, stObj, function() {{ applyBandedEdges(tb, cmd); }}, cmd.acols);
                    applied += tb.cells.length;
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
