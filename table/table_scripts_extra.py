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


def enforce_text_size_js(size=9.65):
    """ExtendScript for enforce_text_size()."""
    return _fast_js(r'''
    var doc = app.activeDocument;
    var SZ = %SZ%;
    var n = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                var gArr = null, hasImg = false;
                try { gArr = tb.cells.everyItem().allGraphics; } catch (eGA) {}
                if (gArr && gArr.length){
                    for (var c0 = 0; c0 < gArr.length; c0++){
                        if (gArr[c0] && gArr[c0].length > 0){ hasImg = true; break; }
                    }
                } else {
                    for (var c1 = 0; c1 < tb.cells.length && !hasImg; c1++){
                        try { if (tb.cells[c1].allGraphics.length > 0) hasImg = true; } catch (eH) {}
                    }
                }
                if (hasImg) continue;
                var batched = false;
                try {
                    var txAll = tb.cells.everyItem().texts.everyItem();
                    txAll.clearOverrides(OverrideType.CHARACTER_ONLY);
                    txAll.pointSize = SZ;
                    txAll.leading = 12;
                    n += tb.cells.length;
                    batched = true;
                } catch (eBat) {}
                if (!batched){
                    for (var c = 0; c < tb.cells.length; c++){
                        try {
                            var cps = tb.cells[c].paragraphs;
                            for (var p = 0; p < cps.length; p++){
                                try { cps[p].clearOverrides(OverrideType.CHARACTER_ONLY); } catch (eCO) {}
                                try { cps[p].pointSize = SZ; } catch (eP) {}
                                try { cps[p].leading = 12; } catch (eL) {}
                            }
                            n++;
                        } catch (eC) {}
                    }
                }
            } catch (eT) {}
        }
    }
    __res = "SIZE_ENFORCED_CELLS=" + n;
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
    """ExtendScript for _left_align_table_cells()."""
    return _fast_js(r"""
    var doc = app.activeDocument;
    var n = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            var gArr = null, hasImg = false;
            try { gArr = tb.cells.everyItem().allGraphics; } catch (eGA) {}
            if (gArr && gArr.length){
                for (var g0 = 0; g0 < gArr.length; g0++){
                    if (gArr[g0] && gArr[g0].length > 0){ hasImg = true; break; }
                }
            } else {
                for (var g1 = 0; g1 < tb.cells.length; g1++){
                    try { if (tb.cells[g1].allGraphics.length > 0){ hasImg = true; break; } } catch (eG) {}
                }
            }
            if (!hasImg){
                var batched = false;
                try {
                    var pe = tb.cells.everyItem().paragraphs.everyItem();
                    var jArr = pe.justification;
                    var hasAlign = false;
                    if (jArr && jArr.length){
                        for (var ji = 0; ji < jArr.length; ji++){
                            if (jArr[ji] == Justification.CENTER_ALIGN || jArr[ji] == Justification.RIGHT_ALIGN){
                                hasAlign = true;
                                break;
                            }
                        }
                    }
                    if (!hasAlign){
                        pe.justification = Justification.LEFT_ALIGN;
                        pe.firstLineIndent = 0;
                        pe.leftIndent = 0;
                        pe.rightIndent = 0;
                        n += tb.cells.length;
                        batched = true;
                    }
                } catch (eBat) {}
                if (batched) continue;
            }
            for (var c = 0; c < tb.cells.length; c++){
                try {
                    var cell = tb.cells[c];
                    if (cell.allGraphics.length > 0) continue;   // leave image cells
                    var paras = cell.paragraphs;
                    for (var p = 0; p < paras.length; p++){
                        var pj = null;
                        try { pj = paras[p].justification; } catch (eJ) {}
                        // Preserve intentional EPUB center/right alignment (e.g. <p class="center"> in cells)
                        if (pj !== Justification.CENTER_ALIGN && pj !== Justification.RIGHT_ALIGN){
                            try { paras[p].justification = Justification.LEFT_ALIGN; } catch (eP) {}
                        }
                        try { paras[p].firstLineIndent = 0; } catch (eFi) {}
                        try { paras[p].leftIndent = 0; } catch (eLi) {}
                        try { paras[p].rightIndent = 0; } catch (eRi) {}
                    }
                    n++;
                } catch (eC) {}
            }
        }
    }
    __res = "CELLS_LEFT_ALIGNED=" + n;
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
    return _fast_js(r"""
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
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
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
