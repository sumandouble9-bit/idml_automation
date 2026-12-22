"""ExtendScript (InDesign JS) builders for table fitting (part 2); each returns the script text for app.DoScript."""


def _fast_js(body_js):
    """Wrap an ExtendScript body with redraw disabled and UndoModes.FAST_ENTIRE_SCRIPT."""
    return (
        "var __res = '';\n"
        "var __prevRedraw = app.scriptPreferences.enableRedraw;\n"
        "app.scriptPreferences.enableRedraw = false;\n"
        "try {\n"
        "  app.doScript(function(){\n"
        + body_js +
        "\n  }, ScriptLanguage.JAVASCRIPT, undefined, UndoModes.FAST_ENTIRE_SCRIPT);\n"
        "} finally {\n"
        "  try { app.scriptPreferences.enableRedraw = __prevRedraw; } catch (eRD) {}\n"
        "}\n"
        "__res;\n"
    )


_COLLECT_TABLES_HELPER_JS = r"""
    function collectTablesBottomUp(tb, out){
        try {
            for (var c = 0; c < tb.cells.length; c++){
                var sub = tb.cells[c].tables;
                if (sub && sub.length > 0){
                    for (var k = 0; k < sub.length; k++) collectTablesBottomUp(sub[k], out);
                }
            }
        } catch (eSub) {}
        out.push(tb);
    }
    function allStoryTables(st){
        var out = [];
        try { for (var t = 0; t < st.tables.length; t++) collectTablesBottomUp(st.tables[t], out); } catch (eSt) {}
        return out;
    }
"""


def enforce_text_size_js(size=9.65):
    """Preserve original table font sizes; never shrink, and raise any sub-standard table font up to the document's standard table size."""
    return _fast_js(_COLLECT_TABLES_HELPER_JS + r'''
    var doc = app.activeDocument;
    var MIN_STD = %SZ%;
    function isImgTbl(tb){
        try {
            var gArr = tb.cells.everyItem().allGraphics;
            if (gArr && gArr.length){
                for (var c0 = 0; c0 < gArr.length; c0++){
                    if (gArr[c0] && gArr[c0].length > 0) return true;
                }
                return false;
            }
        } catch (eGA) {}
        for (var c1 = 0; c1 < tb.cells.length; c1++){
            try { if (tb.cells[c1].allGraphics.length > 0) return true; } catch (eH) {}
        }
        return false;
    }

    // Detect the dominant standard font size across other text tables in the document.
    var sizeBuckets = {};
    var bestSz = MIN_STD, bestCount = 0;
    for (var s0 = 0; s0 < doc.stories.length; s0++){
        var st0 = doc.stories[s0];
        var stList0 = allStoryTables(st0);
        for (var t0 = 0; t0 < stList0.length; t0++){
            var tb0 = stList0[t0];
            try {
                if (isImgTbl(tb0)) continue;
                for (var ci0 = 0; ci0 < tb0.cells.length && ci0 < 12; ci0++){
                    var cell0 = tb0.cells[ci0];
                    if (!cell0.texts || cell0.texts.length === 0) continue;
                    var raw0 = "";
                    try { raw0 = String(cell0.contents).replace(/[\s\u00a0\r\n\u2028]+/g, ""); } catch (eR0) {}
                    if (!raw0) continue;
                    var pt0 = cell0.texts[0].pointSize;
                    if (typeof pt0 === "number" && pt0 >= MIN_STD - 0.05){
                        var key0 = pt0.toFixed(2);
                        sizeBuckets[key0] = (sizeBuckets[key0] || 0) + 1;
                        if (sizeBuckets[key0] > bestCount){
                            bestCount = sizeBuckets[key0];
                            bestSz = pt0;
                        }
                    }
                }
            } catch (eTB0) {}
        }
    }
    var targetSz = Math.max(MIN_STD, bestSz);
    var targetLead = Math.max(12, Math.round((targetSz + 2.35) * 100) / 100);

    var n = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stListE = allStoryTables(st);
        for (var t = 0; t < stListE.length; t++){
            var tb = stListE[t];
            try {
                if (isImgTbl(tb)) continue;
                // Preserve original font size if already >= targetSz; only raise tables/cells whose original size is smaller.
                for (var c = 0; c < tb.cells.length; c++){
                    try {
                        var cps = tb.cells[c].paragraphs;
                        for (var p = 0; p < cps.length; p++){
                            var pp = cps[p];
                            var curPt = null;
                            try { curPt = pp.pointSize; } catch (ePt) {}
                            if (typeof curPt === "number" && curPt > 0 && curPt < targetSz - 0.05){
                                try { pp.pointSize = targetSz; } catch (eP) {}
                                try {
                                    var curLd = pp.leading;
                                    if (typeof curLd !== "number" || curLd < targetLead - 0.05){
                                        pp.leading = targetLead;
                                    }
                                } catch (eL) {}
                                n++;
                            }
                        }
                    } catch (eC) {}
                }
            } catch (eT) {}
        }
    }
    __res = "SIZE_NORMALIZED_SMALL_CELLS=" + n + "|TARGET_PT=" + targetSz.toFixed(2);
    '''.replace("%SZ%", str(size)))


def _collapse_empty_rows_js():
    """ExtendScript for _collapse_empty_rows()."""
    return _fast_js(r"""
    var doc = app.activeDocument;
    var n = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            if (tb.rows.length === 1 && tb.columns.length === 1) continue;
            for (var r = tb.rows.length - 1; r >= 0; r--){
                try {
                    var row = tb.rows[r];
                    var cells = row.cells;
                    var empty = true;
                    for (var c = 0; c < cells.length; c++){
                        var cc = cells[c];
                        try { if (cc.allGraphics.length > 0){ empty = false; break; } } catch (eG0) {}
                        try { if (cc.overflows){ empty = false; break; } } catch (eOv0) {}
                        var raw = "";
                        try { raw = cc.texts[0].contents; } catch (eT0) {
                            try { raw = cc.contents; } catch (eT1) { raw = ""; }
                        }
                        if (raw && raw.constructor === Array) raw = raw.join("");
                        if (String(raw).replace(/[\s\u00a0\u2028\r\n]/g, "").length > 0){ empty = false; break; }
                    }
                    if (empty && tb.rows.length > 1){ row.remove(); n++; }
                } catch (eR) {}
            }
        }
    }
    __res = "EMPTY_ROWS_REMOVED=" + n;
    """)


def _remove_all_table_borders_js():
    """ExtendScript for _remove_all_table_borders()."""
    return _fast_js(r"""
    var doc = app.activeDocument;
    var n = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        function clearOne(tbl){
            var batched = false;
            try {
                var ce = tbl.cells.everyItem();
                ce.topEdgeStrokeWeight = 0;
                ce.bottomEdgeStrokeWeight = 0;
                ce.leftEdgeStrokeWeight = 0;
                ce.rightEdgeStrokeWeight = 0;
                n += tbl.cells.length;
                batched = true;
            } catch (eBat) {}
            if (!batched){
                for (var c = 0; c < tbl.cells.length; c++){
                    try {
                        var cell = tbl.cells[c];
                        cell.topEdgeStrokeWeight = 0;
                        cell.bottomEdgeStrokeWeight = 0;
                        cell.leftEdgeStrokeWeight = 0;
                        cell.rightEdgeStrokeWeight = 0;
                        n++;
                    } catch (eC) {}
                }
            }
            try {
                tbl.topBorderStrokeWeight = 0;
                tbl.rightBorderStrokeWeight = 0;
                tbl.bottomBorderStrokeWeight = 0;
                tbl.leftBorderStrokeWeight = 0;
            } catch (eOB) {}
            try {
                for (var c2 = 0; c2 < tbl.cells.length; c2++){
                    var subs = tbl.cells[c2].tables;
                    for (var j = 0; j < subs.length; j++) clearOne(subs[j]);
                }
            } catch (eS) {}
        }
        for (var t = 0; t < st.tables.length; t++){
            clearOne(st.tables[t]);
        }
    }
    __res = "TABLE_BORDERS_REMOVED=" + n;
    """)


def _left_align_table_cells_js():
    """ExtendScript for _left_align_table_cells(): convert justified text and enforce one consistent alignment direction per column."""
    return _fast_js(_COLLECT_TABLES_HELPER_JS + r"""
    var doc = app.activeDocument;
    var J = Justification;
    var n = 0;
    function normJust(pj){
        if (pj == J.RIGHT_ALIGN || pj == J.RIGHT_JUSTIFIED) return "R";
        if (pj == J.CENTER_ALIGN || pj == J.CENTER_JUSTIFIED) return "C";
        return "L";
    }
    function toJustEnum(code){
        if (code === "R") return J.RIGHT_ALIGN;
        if (code === "C") return J.CENTER_ALIGN;
        return J.LEFT_ALIGN;
    }
    function cellTxt(cell){
        try { return String(cell.contents).replace(/^\s+|\s+$/g, ""); } catch (e) { return ""; }
    }
    function looksNumericCell(s){
        if (!s) return false;
        if (s.length > 18) return false;
        return /^[\s\$£¥€+\-\u2013\u2014]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[\u00bc-\u00be\u2150-\u215e%])?(?:\s*[\/\-\u2013\u2014]\s*\d+)?[\s.,:;*†‡\[\]()]*$/.test(s) || /^[\.\u2026]{2,}$/.test(s);
    }
    function cellColIndex(cell){
        try {
            var nm = String(cell.name || "").split(":");
            if (nm.length === 2){
                var ci = parseInt(nm[0], 10);
                if (!isNaN(ci)) return ci;
            }
        } catch (eN) {}
        try { return cell.parentColumn.index; } catch (eP) {}
        return -1;
    }
    function cellRowIndex(cell){
        try {
            var nm = String(cell.name || "").split(":");
            if (nm.length === 2){
                var ri = parseInt(nm[1], 10);
                if (!isNaN(ri)) return ri;
            }
        } catch (eN) {}
        try { return cell.parentRow.index; } catch (eP) {}
        return -1;
    }
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stListL = allStoryTables(st);
        for (var t = 0; t < stListL.length; t++){
            var tb = stListL[t];
            var hasImg = false;
            try {
                var gArr = tb.cells.everyItem().allGraphics;
                if (gArr && gArr.length){
                    for (var g0 = 0; g0 < gArr.length; g0++){
                        if (gArr[g0] && gArr[g0].length > 0){ hasImg = true; break; }
                    }
                }
            } catch (eGA) {
                for (var g1 = 0; g1 < tb.cells.length; g1++){
                    try { if (tb.cells[g1].allGraphics.length > 0){ hasImg = true; break; } } catch (eG) {}
                }
            }
            if (hasImg) continue;

            // Step 1: Clear indents and convert any justified text inside cells to clean edge alignment.
            for (var c = 0; c < tb.cells.length; c++){
                try {
                    var cell = tb.cells[c];
                    var paras = cell.paragraphs;
                    for (var p = 0; p < paras.length; p++){
                        var pj = null;
                        try { pj = paras[p].justification; } catch (eJ) {}
                        if (pj == J.RIGHT_JUSTIFIED) { try { paras[p].justification = J.RIGHT_ALIGN; } catch (e1) {} }
                        else if (pj == J.CENTER_JUSTIFIED) { try { paras[p].justification = J.CENTER_ALIGN; } catch (e2) {} }
                        else if (pj !== J.CENTER_ALIGN && pj !== J.RIGHT_ALIGN) {
                            try { paras[p].justification = J.LEFT_ALIGN; } catch (e3) {}
                        }
                        try { paras[p].firstLineIndent = 0; } catch (eFi) {}
                        try { paras[p].leftIndent = 0; } catch (eLi) {}
                        try { paras[p].rightIndent = 0; } catch (eRi) {}
                    }
                    n++;
                } catch (eC) {}
            }

            // Step 2: Detect if row 0 is a uniform centered header row distinct from body rows.
            var nCols = tb.columns.length;
            var nRows = tb.rows.length;
            if (nCols < 1 || nRows < 2) continue;

            var bodyStart = 0;
            try {
                if (nCols >= 2){
                    var r0NonEmpty = 0, r0AllCenter = true;
                    var r0Cells = tb.rows[0].cells;
                    for (var rc = 0; rc < r0Cells.length; rc++){
                        var rt = cellTxt(r0Cells[rc]);
                        if (!rt) continue;
                        r0NonEmpty++;
                        var rj = null;
                        try { rj = r0Cells[rc].paragraphs[0].justification; } catch (eRJ) {}
                        if (rj != J.CENTER_ALIGN) { r0AllCenter = false; break; }
                    }
                    if (r0NonEmpty >= 2 && r0AllCenter){
                        // Check if any lower row has Left or Right alignment (not all-center table)
                        var hasLowerNonCenter = false;
                        for (var rchk = 1; rchk < nRows && !hasLowerNonCenter; rchk++){
                            var rcs = tb.rows[rchk].cells;
                            for (var cc = 0; cc < rcs.length; cc++){
                                if (!cellTxt(rcs[cc])) continue;
                                try {
                                    var lj = rcs[cc].paragraphs[0].justification;
                                    if (lj != J.CENTER_ALIGN){ hasLowerNonCenter = true; break; }
                                } catch (eLJ) {}
                            }
                        }
                        if (hasLowerNonCenter) bodyStart = 1;
                    }
                }
            } catch (eHDR) {}

            // Step 3: Tally alignment direction per column across single-span body cells and unify to ONE direction.
            var colStats = [];
            for (var ci0 = 0; ci0 < nCols; ci0++){
                colStats.push({ L: 0, R: 0, C: 0, num: 0, tot: 0, cells: [] });
            }
            for (var c2 = 0; c2 < tb.cells.length; c2++){
                var cl2 = tb.cells[c2];
                try {
                    if ((cl2.columnSpan || 1) > 1) continue;
                } catch (eCS) {}
                var colI = cellColIndex(cl2);
                var rowI = cellRowIndex(cl2);
                if (colI < 0 || colI >= nCols || rowI < bodyStart) continue;
                var txt2 = cellTxt(cl2);
                if (!txt2) continue;
                var stEntry = colStats[colI];
                stEntry.cells.push(cl2);
                stEntry.tot++;
                if (looksNumericCell(txt2)) stEntry.num++;
                var code = "L";
                try { code = normJust(cl2.paragraphs[0].justification); } catch (eNJ) {}
                stEntry[code]++;
            }

            for (var ci1 = 0; ci1 < nCols; ci1++){
                var cs1 = colStats[ci1];
                if (cs1.tot < 2) continue;
                var chosen = "L";
                var isNumCol = (cs1.num * 10 >= cs1.tot * 6);
                if (cs1.R > 0 && (cs1.R >= cs1.L + cs1.C || (isNumCol && cs1.R >= cs1.L && cs1.R >= cs1.C) || (isNumCol && cs1.R * 2 >= cs1.tot))){
                    chosen = "R";
                } else if (cs1.C > cs1.L && cs1.C >= cs1.R){
                    chosen = "C";
                } else {
                    chosen = "L";
                }
                var jEnum = toJustEnum(chosen);
                for (var k = 0; k < cs1.cells.length; k++){
                    try {
                        var cps = cs1.cells[k].paragraphs;
                        for (var pk = 0; pk < cps.length; pk++){
                            try { if (cps[pk].justification != jEnum) cps[pk].justification = jEnum; } catch (ePJ) {}
                        }
                    } catch (eCK) {}
                }
            }
        }
    }
    __res = "CELLS_COLUMN_UNIFIED=" + n;
    """)


def _split_multiline_list_cells_js():
    """ExtendScript for _split_multiline_list_cells()."""
    return r"""
    var doc = app.activeDocument;
    var rebuilt = 0;
    var SR = String.fromCharCode(8232);      // \u2028 soft return
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                if (tb.columns.length !== 1) continue;        // single-column only
                // no images anywhere in the table
                var hasImg = false;
                for (var g = 0; g < tb.cells.length && !hasImg; g++){
                    try { if (tb.cells[g].allGraphics.length > 0) hasImg = true; } catch (eG) {}
                }
                if (hasImg) continue;
                // Collect every line across the existing rows.
                var lines = [];
                for (var r = 0; r < tb.rows.length; r++){
                    var raw = String(tb.rows[r].cells[0].contents);
                    var parts = raw.split(/[\r\n\u2028]/);
                    for (var p = 0; p < parts.length; p++){
                        var ln = parts[p];
                        if (ln.replace(/\s/g, "").length > 0) lines.push(ln);
                    }
                }
                // Only act when lines were packed into fewer rows (internal breaks).
                if (lines.length <= tb.rows.length) continue;
                if (lines.length < 2) continue;
                // Rebuild: shrink to one row, then add one row per line.
                while (tb.rows.length > 1){
                    try { tb.rows[tb.rows.length - 1].remove(); } catch (eR) {}
                }
                tb.rows[0].cells[0].contents = lines[0];
                for (var k = 1; k < lines.length; k++){
                    tb.rows.add(LocationOptions.AT_END);
                    tb.rows[tb.rows.length - 1].cells[0].contents = lines[k];
                }
                // Let every row keep its own height and break across pages.
                for (var r2 = 0; r2 < tb.rows.length; r2++){
                    try { tb.rows[r2].autoGrow = true; } catch (eAg) {}
                    try { tb.rows[r2].keepWithNextRow = false; } catch (eKw) {}
                }
                rebuilt++;
            } catch (eT) {}
        }
    }
    "LIST_TABLES_SPLIT=" + rebuilt;
    """


def _compact_cell_content_js():
    """ExtendScript for _compact_cell_content()."""
    return _fast_js(_COLLECT_TABLES_HELPER_JS + r"""
    var doc = app.activeDocument;
    var n = 0;
    function isTrimWs(v){
        try { if (v === SpecialCharacters.FORCED_LINE_BREAK) return true; } catch (eSp) {}
        if (typeof v !== "string" || v.length !== 1) return false;
        var cc = v.charCodeAt(0);
        return (cc === 32 || cc === 9 || cc === 10 || cc === 13 || cc === 160 || cc === 8232 || cc === 8233);
    }
    function isTrimCode(cc){
        return (cc === 32 || cc === 9 || cc === 10 || cc === 13 || cc === 160 || cc === 8232 || cc === 8233);
    }
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stListK = allStoryTables(st);
        for (var t = 0; t < stListK.length; t++){
            var tb = stListK[t];
            var gArr = null, hasImg = false;
            try { gArr = tb.cells.everyItem().allGraphics; } catch (eGA) {}
            if (gArr && gArr.length){
                for (var g0 = 0; g0 < gArr.length; g0++){
                    if (gArr[g0] && gArr[g0].length > 0){ hasImg = true; break; }
                }
            }
            if (!hasImg){
                try { tb.cells.everyItem().verticalJustification = VerticalJustification.TOP_ALIGN; } catch (eVJ) {}
            }
            var rawArr = null, ovArr = null;
            try { rawArr = tb.cells.everyItem().contents; } catch (eRA) {}
            try { ovArr = tb.cells.everyItem().overflows; } catch (eOA) {}
            for (var c = 0; c < tb.cells.length; c++){
                try {
                    if (gArr && gArr[c] && gArr[c].length > 0) continue;
                    var ov = ovArr ? !!ovArr[c] : false;
                    if (!ov && rawArr && typeof rawArr[c] === "string"){
                        var rs = rawArr[c];
                        if (rs.length === 0) continue;
                        if (!isTrimCode(rs.charCodeAt(0)) && !isTrimCode(rs.charCodeAt(rs.length - 1))) continue;
                    }
                    var cell = tb.cells[c];
                    if (cell.allGraphics.length > 0) continue;
                    try { cell.verticalJustification = VerticalJustification.TOP_ALIGN; } catch (eV) {}
                    if (!cell.texts || cell.texts.length === 0) continue;
                    var chs = cell.texts[0].characters;
                    var changed = false;
                    for (var i = chs.length - 1; i >= 0; i--){
                        var vEnd = chs[i].contents;
                        if (!isTrimWs(vEnd)) break;
                        try { chs[i].remove(); changed = true; } catch (eRmE) { break; }
                    }
                    chs = cell.texts[0].characters;
                    var leadEnd = 0;
                    for (var j = 0; j < chs.length; j++){
                        if (!isTrimWs(chs[j].contents)) break;
                        leadEnd++;
                    }
                    for (var k = leadEnd - 1; k >= 0; k--){
                        try { chs[k].remove(); changed = true; } catch (eRmS) {}
                    }
                    if (changed) n++;
                } catch (eC) {}
            }
            try { tb.rows.everyItem().autoGrow = true; } catch (eAG) {
                for (var r0 = 0; r0 < tb.rows.length; r0++){
                    try { tb.rows[r0].autoGrow = true; } catch (eR0) {}
                }
            }
            var mhArr = null;
            try { mhArr = tb.rows.everyItem().minimumHeight; } catch (eMH) {}
            for (var r = 0; r < tb.rows.length; r++){
                try {
                    if (!mhArr || mhArr[r] > 6){
                        if (tb.rows[r].minimumHeight > 6) tb.rows[r].minimumHeight = 6;
                    }
                } catch (eR) {}
            }
        }
    }
    __res = "CELLS_COMPACTED=" + n;
    """)


def _flow_overset_tail_js():
    """ExtendScript for _flow_overset_tail()."""
    return r"""
    var doc = app.activeDocument;
    var pageW = doc.documentPreferences.pageWidth;
    var pageH = doc.documentPreferences.pageHeight;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN;

    function frameGeom(page) {
        var top = page.marginPreferences.top;
        var bottom = pageH - page.marginPreferences.bottom;
        var left, right;
        if (doc.documentPreferences.facingPages && page.side == PageSideOptions.LEFT_HAND) {
            left  = page.marginPreferences.right;
            right = pageW - page.marginPreferences.left;
        } else {
            left  = page.marginPreferences.left;
            right = pageW - page.marginPreferences.right;
        }
        return [top, left, bottom, right];
    }

    var pagesAdded = 0;
    for (var i = 0; i < doc.stories.length; i++) {
        var s = doc.stories[i];
        try { s.recompose(); } catch (eR) {}
        if (s.textContainers.length === 0) continue;
        var lastFrame = s.textContainers[s.textContainers.length - 1];
        if (lastFrame.constructor.name !== "TextFrame") continue;
        var guard = 0;
        while (lastFrame.overflows) {
            guard++;
            if (guard > 200) break;                 // safety (cap runaway overset loop)
            var newPage = doc.pages.add();
            var newFrame = newPage.textFrames.add();
            newFrame.geometricBounds = frameGeom(newPage);
            lastFrame.nextTextFrame = newFrame;
            lastFrame = newFrame;
            pagesAdded++;
            try { s.recompose(); } catch (eR2) {}
            // If a fresh full-size frame still accepts nothing, it is an
            // unbreakable unit (not our poem/list case) -- stop to avoid a loop.
            if (lastFrame.characters.length === 0 && lastFrame.tables.length === 0 && lastFrame.overflows) break;
        }
    }
    doc.viewPreferences.rulerOrigin = oldRuler;
    "TAIL_PAGES_ADDED=" + pagesAdded;
    """


def convert_single_cell_tables_js():
    """ExtendScript for convert_single_cell_tables()."""
    return r"""
    var doc = app.activeDocument;
    var victims = [];
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                if (tb.rows.length !== 1 || tb.columns.length !== 1) continue;
                var hasImg = false;
                try { hasImg = (tb.cells[0].allGraphics.length > 0); } catch (eG) {}
                if (hasImg) continue;
                victims.push(tb);
            } catch (eT) {}
        }
    }
    var n = 0;
    for (var v = 0; v < victims.length; v++){
        var txt = null;
        try { txt = victims[v].convertToText("\t", "\r"); n++; }
        catch (eC) { try { txt = victims[v].convertToText(); n++; } catch (eC2) {} }
        // Ensure a trailing paragraph break so the converted text does NOT merge
        // onto the same line as the paragraph that follows it.
        if (txt !== null) {
            try {
                var lastCh = txt.characters[-1].contents;
                if (lastCh !== "\r" && lastCh !== "\n") {
                    txt.insertionPoints[-1].contents = "\r";
                }
            } catch (eB) {}
        }
    }
    "SINGLE_CELL_TABLES_CONVERTED=" + n;
    """


def _fit_image_tables_to_margin_js():
    """ExtendScript for _fit_image_tables_to_margin()."""
    return r"""
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;
    function marginWidth(pg){
        var pb = pg.bounds, mp = pg.marginPreferences, l, r;
        if (facing && pg.side == PageSideOptions.LEFT_HAND){ l = pb[1]+mp.right; r = pb[3]-mp.left; }
        else { l = pb[1]+mp.left; r = pb[3]-mp.right; }
        return r - l;
    }
    var n = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                var hasImg = false;
                for (var c0 = 0; c0 < tb.cells.length && !hasImg; c0++){
                    try { if (tb.cells[c0].allGraphics.length > 0) hasImg = true; } catch (eH) {}
                }
                if (!hasImg) continue;
                var pg = tb.storyOffset.parentTextFrames[0].parentPage;
                var mw = marginWidth(pg);
                var li = 0, ri = 0;
                try { li = tb.storyOffset.paragraphs[0].leftIndent;  } catch (eLi) {}
                try { ri = tb.storyOffset.paragraphs[0].rightIndent; } catch (eRi) {}
                // Fit within the paragraph's indented text column (BOTH indents) so a
                // figure in a block quote lines up with the quoted text column.
                var avail = mw - li - ri - 2;            // small safety gap
                var tw = 0;
                for (var c = 0; c < tb.columns.length; c++) tw += tb.columns[c].width;
                if (tw > avail && avail > 0){
                    var scale = avail / tw;
                    for (var c2 = 0; c2 < tb.columns.length; c2++){
                        try { tb.columns[c2].width = tb.columns[c2].width * scale; } catch (eC) {}
                    }
                    n++;
                }
            } catch (eT) {}
        }
    }
    doc.viewPreferences.rulerOrigin = oldRuler;
    "IMAGE_TABLES_FITTED=" + n;
    """


def _normalize_post_table_gap_js():
    """ExtendScript for normalize_post_table_gap().

    Removes redundant empty/whitespace paragraphs created immediately after text
    tables (e.g. from repeated table-splitting or source blank breaks) and sets
    each table's SpaceAfter so the gap below the table matches normal body
    paragraph spacing (SpaceBefore + SpaceAfter).
    """
    return r"""
    var doc = app.activeDocument;
    var normBefore = 1.5, normAfter = 3.0;
    try {
        var bs = doc.paragraphStyles.itemByName("body_text");
        if (bs && bs.isValid){
            if (typeof bs.spaceBefore === "number") normBefore = bs.spaceBefore;
            if (typeof bs.spaceAfter === "number") normAfter = bs.spaceAfter;
        }
    } catch (eBS) {}
    if (normBefore < 0 || normAfter < 0 || (normBefore + normAfter) <= 0){
        normBefore = 1.5; normAfter = 3.0;
    }
    var normGap = normBefore + normAfter;

    function isProtectedEmptyPara(np){
        try { if (np.tables.length > 0 || np.allGraphics.length > 0 || np.allPageItems.length > 0) return true; } catch (eO) {}
        try {
            var sp = np.startParagraph;
            if (sp !== StartParagraph.ANYWHERE && sp !== StartParagraph.anywhere) return true;
        } catch (eSP) {}
        try {
            var sn = String(np.appliedParagraphStyle.name).toLowerCase();
            if (sn.indexOf("chapter") >= 0 || sn.indexOf("chap") >= 0 || sn.indexOf("head") >= 0 ||
                sn.indexOf("title") >= 0 || sn.indexOf("toc") >= 0 || sn.indexOf("spacer") >= 0 ||
                sn.indexOf("blank") >= 0 || sn.indexOf("copyright") >= 0) return true;
        } catch (eSN) {}
        return false;
    }

    function isBodySpacingStyle(np){
        try {
            var sn = String(np.appliedParagraphStyle.name).toLowerCase();
            if (sn.indexOf("head") >= 0 || sn.indexOf("chap") >= 0 || sn.indexOf("title") >= 0) return false;
            return (sn.indexOf("body") >= 0 || sn.indexOf("normal") >= 0 || sn.indexOf("noindent") >= 0 ||
                    sn.indexOf("block") >= 0 || sn.indexOf("quote") >= 0 || sn.indexOf("extract") >= 0);
        } catch (eBS2) {}
        return false;
    }

    var fixed = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stChanged = false;
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                var hasImg = false;
                for (var g = 0; g < tb.cells.length && !hasImg; g++){
                    try { if (tb.cells[g].allGraphics.length > 0) hasImg = true; } catch (eG) {}
                }
                if (hasImg) continue;

                // Ensure the table paragraph itself does not hold extra blank lines
                // between the table anchor and its closing paragraph break.
                var tpara = tb.storyOffset.paragraphs[0];
                var stOff = tb.storyOffset.index;
                try {
                    var pLast = tpara.characters[-1].index;
                    for (var ci = pLast - 1; ci > stOff; ci--){
                        var chv = st.characters[ci].contents;
                        if (typeof chv === "string" && /^[\s\u00a0\u2028\r\n]$/.test(chv)){
                            st.characters[ci].remove();
                            stChanged = true;
                        } else {
                            break;
                        }
                    }
                } catch (eTrimT) {}

                // Remove any empty/whitespace-only paragraphs immediately following the table.
                for (var guard = 0; guard < 6; guard++){
                    tpara = tb.storyOffset.paragraphs[0];
                    var afterIdx = tpara.characters[-1].index + 1;
                    if (afterIdx >= st.characters.length) break;
                    var np = st.characters[afterIdx].paragraphs[0];
                    if (!np || !np.isValid || np === tpara) break;
                    if (isProtectedEmptyPara(np)) break;
                    var npTxt = "";
                    try { npTxt = String(np.contents); } catch (eNC) { break; }
                    if (npTxt.replace(/[\s\u00a0\u2028\r\n\ufeff]/g, "").length > 0) break;
                    try {
                        np.remove();
                        fixed++;
                        stChanged = true;
                    } catch (eRm) {
                        break;
                    }
                }

                // Match the gap below the table to the normal paragraph gap.
                tpara = tb.storyOffset.paragraphs[0];
                try { tpara.spaceAfter = 0; } catch (eSA0) {}
                var afterIdx2 = tpara.characters[-1].index + 1;
                var targetGap = normGap;
                if (afterIdx2 < st.characters.length){
                    try {
                        var np2 = st.characters[afterIdx2].paragraphs[0];
                        if (np2 && np2.isValid && isBodySpacingStyle(np2)){
                            targetGap = normAfter;
                        }
                    } catch (eNP2) {}
                }
                try {
                    if (Math.abs(tb.spaceAfter - targetGap) > 0.05){
                        tb.spaceAfter = targetGap;
                        stChanged = true;
                    }
                } catch (eTSA) {}
            } catch (eT) {}
        }
        if (stChanged){
            try { st.recompose(); } catch (eRec) {}
        }
    }
    "POST_TABLE_GAPS_FIXED=" + fixed;
    """


__all__ = [
    '_fast_js',
    'enforce_text_size_js',
    '_collapse_empty_rows_js',
    '_remove_all_table_borders_js',
    '_left_align_table_cells_js',
    '_split_multiline_list_cells_js',
    '_compact_cell_content_js',
    '_flow_overset_tail_js',
    'convert_single_cell_tables_js',
    '_fit_image_tables_to_margin_js',
    '_normalize_post_table_gap_js',
]
