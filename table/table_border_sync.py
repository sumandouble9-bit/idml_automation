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
    from epub_border_parser import EpubTableBorderAnalyzer, EpubTableSpec
except ImportError:
    from . import table_scripts as _ts
    from .epub_border_parser import EpubTableBorderAnalyzer, EpubTableSpec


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
            return {
                img: hasImg,
                txt: parts.join(" ").replace(/[\r\n\t\u2028\u2029]+/g, " ").replace(/\u00ad/g, "")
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
                txt: info.txt.substring(0, 600)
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
            lines.push(o.s + "\t" + o.path + "\t" + o.nested + "\t" + o.parent + "\t" + o.img + "\t" + o.rows + "\t" + o.cols + "\t" + o.txt);
        }
        __res = lines.join("\n");
        """)
        raw = str(app.DoScript(js, 1246973031) or "")
        tables: List[dict] = []
        for line in raw.splitlines():
            cols = line.split("\t", 7)
            if len(cols) < 8:
                continue
            tables.append({
                "s": int(cols[0]),
                "path": [int(x) for x in cols[1].split(",") if x != ""],
                "nested": cols[2] == "1",
                "parent": int(cols[3]),
                "img": cols[4] == "1",
                "rows": int(cols[5]),
                "cols": int(cols[6]),
                "txt": cols[7],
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
            n = max(1, len(row))
            return tuple(
                stroke_pt if sum(1 for cell in row if cell[idx]) * 2 >= n else 0
                for idx in range(4)
            )

        row_sigs = [_row_signature(row) for row in grid]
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
                    matched = analyzer.match_idml_table(itbl["txt"], preferred_idx=nested_idx, is_nested=True)
                    nested_idx += 1
                    if matched is not None and matched.bordered:
                        spec_cmd = self._build_table_border_spec(matched, itbl["rows"], self.stroke_pt)
                        bordered_count += 1
                    else:
                        spec_cmd = {"mode": "none"}
                        borderless_count += 1
            else:
                matched = analyzer.match_idml_table(itbl["txt"], preferred_idx=top_idx, is_nested=False)
                if matched is None and all_epub_bordered:
                    matched = analyzer.tables[min(top_idx, len(analyzer.tables) - 1)]
                top_idx += 1
                if matched is not None and matched.bordered:
                    spec_cmd = self._build_table_border_spec(matched, itbl["rows"], self.stroke_pt)
                    bordered_count += 1
                else:
                    spec_cmd = {"mode": "none"}
                    borderless_count += 1
            spec_cmd["s"] = itbl["s"]
            spec_cmd["path"] = itbl["path"]
            spec_cmd["nested"] = 1 if itbl["nested"] else 0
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
                    if (r > 0 && prevKey !== "" && curKey !== "" && curKey !== prevKey) splits.push(r);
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
                    if (!cmd.nested) applySplitPageBorders(tb, splitStrokePt, stObj, e[0], e[2], e[0], null, e[2]);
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
                    if (!cmd.nested) applySplitPageBorders(tb, splitStrokePt, stObj, b[0], b[2], oe[0], r1Top, oe[2]);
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
