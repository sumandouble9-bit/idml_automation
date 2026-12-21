"""ExtendScript builder for cell overset repair via width rebalancing and 3-4 char hyphenation."""

try:
    from table_script_base import BaseTableScript
except ImportError:
    from .table_script_base import BaseTableScript


class TableHyphenationScript(BaseTableScript):
    """Redistributes table column widths and injects 3-4 char soft hyphens on overset cells."""

    def build(self) -> str:
        """ExtendScript for _hyphenate_overset_cells()."""
        return r'''
    var doc = app.activeDocument;
    var prevRedraw = app.scriptPreferences.enableRedraw;
    app.scriptPreferences.enableRedraw = false;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;

    var COL_FLOOR = 14;
    var EMPTY_FLOOR = 6;

    function marginWidth(pg){
        var pb = pg.bounds, mp = pg.marginPreferences, l, r;
        if (facing && pg.side == PageSideOptions.LEFT_HAND){ l = pb[1]+mp.right; r = pb[3]-mp.left; }
        else { l = pb[1]+mp.left; r = pb[3]-mp.right; }
        return r - l;
    }
    function usableWidthFor(tb){
        var w = 0;
        try {
            var tf = tb.storyOffset.parentTextFrames[0];
            var gb = tf.geometricBounds;
            var cols = 1, gut = 0;
            try { cols = tf.textFramePreferences.textColumnCount; } catch (e1) {}
            try { gut  = tf.textFramePreferences.textColumnGutter; } catch (e2) {}
            w = ((gb[3]-gb[1]) - (cols-1)*gut) / cols;
            try {
                var mw = marginWidth(tf.parentPage);
                if (mw > 0 && w > mw) w = mw;
            } catch (eMW) {}
        } catch (eT) {}
        if (!w || w <= 0) w = 324;
        return w;
    }
    function isTablePlaced(tb){
        try { return (tb.storyOffset.parentTextFrames.length > 0); } catch (e) { return false; }
    }
    function tblWidth(tb){
        var w = 0;
        for (var c = 0; c < tb.columns.length; c++) w += tb.columns[c].width;
        return w;
    }
    function osCount(tb){
        var n = 0;
        for (var c = 0; c < tb.cells.length; c++){
            try { if (tb.cells[c].overflows) n++; } catch (e) {}
        }
        return n;
    }
    function colIsOverset(col){
        try {
            var cs = col.cells;
            for (var k = 0; k < cs.length; k++){
                try { if (cs[k].overflows) return true; } catch (e) {}
            }
        } catch (e2) {}
        return false;
    }
    function colHasContent(col){
        try {
            var cs = col.cells;
            for (var k = 0; k < cs.length; k++){
                try { if (cs[k].allGraphics.length > 0) return true; } catch (eG) {}
                var raw = "";
                try { raw = cs[k].texts[0].contents; } catch (eT) { try { raw = cs[k].contents; } catch (eT2) {} }
                if (raw && raw.constructor === Array) raw = raw.join("");
                if (String(raw).replace(/[\s\u00a0\u2028\r\n]/g, "").length > 0) return true;
            }
        } catch (e) {}
        return false;
    }
    function needyCols(tb){
        var a = [];
        for (var ci = 0; ci < tb.columns.length; ci++){
            if (colIsOverset(tb.columns[ci])) a.push(ci);
        }
        return a;
    }
    function isInArr(arr, idx){
        for (var i = 0; i < arr.length; i++) if (arr[i] === idx) return true;
        return false;
    }
    function snapWidths(tb){
        var a = [];
        for (var c = 0; c < tb.columns.length; c++) a.push(tb.columns[c].width);
        return a;
    }
    function restoreWidths(tb, a){
        for (var c = 0; c < tb.columns.length && c < a.length; c++){
            try { tb.columns[c].width = a[c]; } catch (e) {}
        }
    }
    function countPlacedOverset(d){
        var n = 0;
        for (var s = 0; s < d.stories.length; s++){
            var st = d.stories[s];
            for (var t = 0; t < st.tables.length; t++){
                var tb = st.tables[t];
                if (!isTablePlaced(tb)) continue;
                n += osCount(tb);
            }
        }
        return n;
    }

    function fitTableWithinUsable(tb, st){
        var usable = usableWidthFor(tb);
        var guard = 0;
        while (tblWidth(tb) > usable + 0.5 && guard < 200){
            guard++;
            var needF = needyCols(tb);
            var wc = -1, wcW = COL_FLOOR;
            for (var c = 0; c < tb.columns.length; c++){
                if (isInArr(needF, c)) continue;
                if (tb.columns[c].width > wcW){ wcW = tb.columns[c].width; wc = c; }
            }
            if (wc < 0){
                for (var c2 = 0; c2 < tb.columns.length; c2++){
                    if (tb.columns[c2].width > wcW){ wcW = tb.columns[c2].width; wc = c2; }
                }
            }
            if (wc < 0) break;
            var over = tblWidth(tb) - usable;
            var cut = Math.min(over, Math.min(6, tb.columns[wc].width - COL_FLOOR));
            if (cut <= 0.25) break;
            try { tb.columns[wc].width -= cut; } catch (e) { break; }
            try { st.recompose(); } catch (eR) {}
        }
    }

    function normalizeTableMarginIndent(tb){
        try {
            var usable = usableWidthFor(tb);
            var tw = tblWidth(tb);
            var tpara = tb.storyOffset.paragraphs[0];
            try { tpara.firstLineIndent = 0; } catch (eF) {}
            try { tpara.rightIndent = 0; } catch (eR) {}
            try { tpara.justification = Justification.LEFT_ALIGN; } catch (eJ) {}
            var leftover = usable - tw;
            if (leftover > 4 && tw <= usable * 0.68){
                var curLI = 0;
                try { curLI = tpara.leftIndent; } catch (eC) {}
                if (curLI <= 0.1 || curLI + tw > usable + 0.25){
                    try { tpara.leftIndent = leftover / 2; } catch (eL) {}
                }
            } else {
                try { tpara.leftIndent = 0; } catch (eL0) {}
            }
        } catch (eP) {}
    }

    function colLineCountH(col){
        var ln = 0;
        try {
            var cs = col.cells;
            for (var k = 0; k < cs.length; k++){
                try { ln += cs[k].lines.length; } catch (e) {}
            }
        } catch (e2) {}
        return ln;
    }

    function tryStealFromDonor(tb, st, donorIdx, need, amount){
        var beforeOs = osCount(tb);
        var snap = snapWidths(tb);
        var share = amount / need.length;
        try {
            tb.columns[donorIdx].width -= amount;
            for (var j = 0; j < need.length; j++){
                tb.columns[need[j]].width += share;
            }
        } catch (eMv) {
            restoreWidths(tb, snap);
            return false;
        }
        try { st.recompose(); } catch (eRM) {}
        var afterOs = osCount(tb);
        if (afterOs > beforeOs || colIsOverset(tb.columns[donorIdx])){
            restoreWidths(tb, snap);
            try { st.recompose(); } catch (eRB) {}
            return false;
        }
        return true;
    }

    function rebalanceTableCols(tb, st, maxPasses){
        fitTableWithinUsable(tb, st);
        var usable = usableWidthFor(tb);
        var exhausted = {};
        var wrapped = {};
        for (var pass = 0; pass < maxPasses; pass++){
            var need = needyCols(tb);
            if (need.length === 0) break;

            var slack = usable - tblWidth(tb);
            if (slack > 0.5 && tb.columns.length > 1){
                var giveSlack = Math.min(6, slack);
                var shareS = giveSlack / need.length;
                for (var i = 0; i < need.length; i++){
                    try { tb.columns[need[i]].width += shareS; } catch (eS) {}
                }
                try { st.recompose(); } catch (eRS) {}
                continue;
            }

            // Pick best non-needy donor column: prefer empty spacer columns first,
            // then widest non-wrapped donor, falling back to wrapped donors only if needed.
            var donorIdx = -1, donorFloor = COL_FLOOR, bestW = 0;
            var wrapIdx = -1, wrapFloor = COL_FLOOR, bestWrapW = 0;
            for (var ci = 0; ci < tb.columns.length; ci++){
                if (isInArr(need, ci) || exhausted[ci]) continue;
                var emptyCol = !colHasContent(tb.columns[ci]);
                var fl = emptyCol ? EMPTY_FLOOR : COL_FLOOR;
                var w = tb.columns[ci].width;
                if (w - fl <= 0.5) continue;
                var score = emptyCol ? (w + 1000) : w;
                if (!wrapped[ci]){
                    if (score > bestW){ bestW = score; donorIdx = ci; donorFloor = fl; }
                } else {
                    if (score > bestWrapW){ bestWrapW = score; wrapIdx = ci; wrapFloor = fl; }
                }
            }
            if (donorIdx < 0){ donorIdx = wrapIdx; donorFloor = wrapFloor; }
            if (donorIdx < 0) break;

            var dLinesBefore = colLineCountH(tb.columns[donorIdx]);
            var room = tb.columns[donorIdx].width - donorFloor;
            var steal6 = Math.min(6, room);
            var ok = tryStealFromDonor(tb, st, donorIdx, need, steal6);
            if (!ok && room >= 1.5 && steal6 > 2){
                ok = tryStealFromDonor(tb, st, donorIdx, need, Math.min(2, room));
            }
            if (!ok && room >= 1 && steal6 > 1){
                ok = tryStealFromDonor(tb, st, donorIdx, need, 1);
            }
            if (!ok && room >= 0.5 && steal6 > 0.5){
                ok = tryStealFromDonor(tb, st, donorIdx, need, 0.5);
            }
            if (!ok){
                exhausted[donorIdx] = true;
            } else if (!wrapped[donorIdx] && colLineCountH(tb.columns[donorIdx]) > dLinesBefore){
                wrapped[donorIdx] = true;
            }
        }
    }

    var SHY = String.fromCharCode(173);
    var reLetter = /[A-Za-z\u00C0-\u024F]/;

    function chunkAlpha34(core){
        var n = core.length;
        if (n < 6) return core;
        var out = "", i = 0;
        while (i < n){
            var rem = n - i;
            if (rem <= 4){
                out += core.slice(i);
                break;
            }
            var step = (rem === 8) ? 4 : 3;
            if (rem - step < 3) step = rem - 3;
            out += core.slice(i, i + step) + SHY;
            i += step;
        }
        return out;
    }

    function addSoftHyphens34(txt){
        var clean = txt.split(SHY).join("");
        return clean.replace(/[A-Za-z\u00C0-\u024F]+/g, function(m){ return chunkAlpha34(m); });
    }

    function applyCellHyphenAttrs(cell, touchedStyles){
        var ps = cell.paragraphs;
        for (var p = 0; p < ps.length; p++){
            var pp = ps[p];
            try {
                var apStyle = pp.appliedParagraphStyle;
                if (apStyle && apStyle.isValid) touchedStyles[apStyle.id] = apStyle;
            } catch (eSty) {}
            try { pp.hyphenation = true; } catch (e1) {}
            try { pp.hyphenateCapitalizedWords = true; } catch (e2) {}
            try { pp.hyphenateAfterFirst = 3; } catch (e3) {}
            try { pp.hyphenateBeforeLast = 3; } catch (e4) {}
            try { pp.minimumHyphenatedWordLength = 6; } catch (e5) {}
            try { pp.hyphenationZone = 0; } catch (e6) {}
            try { pp.hyphenateLadderLimit = 0; } catch (e6b) {}
            try { pp.hyphenateLastWord = true; } catch (e7) {}
            try { pp.keepLinesTogether = false; } catch (e8) {}
            try { pp.keepAllLinesTogether = false; } catch (e9) {}
            try { pp.keepFirstAndLastLines = false; } catch (e9b) {}
            try { pp.firstLineIndent = 0; } catch (e10) {}
            try { pp.leftIndent = 0; } catch (e11) {}
            try { pp.rightIndent = 0; } catch (e12) {}
            try { if (p === 0) pp.spaceBefore = 0; } catch (e13) {}
            try { if (p === ps.length - 1) pp.spaceAfter = 0; } catch (e14) {}
        }
        try { cell.texts[0].noBreak = false; } catch (eNB) {}
        try { cell.clipContentToCell = false; } catch (eCL) {}
        // Convert NBSP (\u00A0) inside overset cells to normal spaces so multi-word
        // cells can break naturally between 1st / 2nd / 3rd words.
        try {
            var chs = cell.characters;
            for (var ci = chs.length - 1; ci >= 0; ci--){
                try {
                    if (chs[ci].contents === "\u00a0") chs[ci].contents = " ";
                } catch (eNBSP) {}
            }
        } catch (eChNB) {}
    }

    var before = countPlacedOverset(doc);
    var touchedStories = {};
    var touchedTables = [];
    var touchedStyles = {};

    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var storyChanged = false;
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            if (!isTablePlaced(tb)) continue;
            var hasImg = false;
            try {
                for (var g0 = 0; g0 < tb.cells.length && !hasImg; g0++){
                    if (tb.cells[g0].allGraphics.length > 0) hasImg = true;
                }
            } catch (eHG) {}
            if (hasImg) continue;

            // Normalize row height rules and clear stray cell indents (e.g. RightIndent=39.685)
            // across placed tables so rows never stay stretched and cells use full column width.
            try {
                for (var r = 0; r < tb.rows.length; r++){
                    var row = tb.rows[r];
                    try { row.autoGrow = true; } catch (eA) {}
                    try { row.heightType = RowHeightType.AT_LEAST; } catch (eRT) {}
                    try { if (row.minimumHeight > 6) { row.minimumHeight = 6; storyChanged = true; } } catch (eMH) {}
                }
            } catch (eRows) {}

            var hasOver = false;
            try {
                for (var c = 0; c < tb.cells.length; c++){
                    var cell = tb.cells[c];
                    try {
                        // Always clear negative-width-causing paragraph indents inside table cells.
                        var cps = cell.paragraphs;
                        for (var cp = 0; cp < cps.length; cp++){
                            try { if (cps[cp].rightIndent > 0) { cps[cp].rightIndent = 0; storyChanged = true; } } catch (eRI0) {}
                            try { if (cps[cp].leftIndent > 0) { cps[cp].leftIndent = 0; storyChanged = true; } } catch (eLI0) {}
                            try { if (cps[cp].firstLineIndent !== 0) { cps[cp].firstLineIndent = 0; storyChanged = true; } } catch (eFI0) {}
                        }
                        if (!cell.overflows) continue;
                        hasOver = true;
                        applyCellHyphenAttrs(cell, touchedStyles);
                        var ins = 1;
                        try { if (cell.columns[0].width < 18) ins = 0.5; } catch (eIW) {}
                        try { if (cell.topInset > ins) cell.topInset = ins; } catch (eI1) {}
                        try { if (cell.bottomInset > ins) cell.bottomInset = ins; } catch (eI2) {}
                        try { if (cell.leftInset > ins) cell.leftInset = ins; } catch (eI3) {}
                        try { if (cell.rightInset > ins) cell.rightInset = ins; } catch (eI4) {}
                        try { cell.rows[0].keepWithNextRow = false; } catch (eKW) {}
                        storyChanged = true;
                    } catch (eC) {}
                }
            } catch (eT) {}
            if (hasOver) touchedTables.push({ table: tb, story: st });
        }
        if (storyChanged){
            try { st.recompose(); } catch (eR) {}
            touchedStories[s] = st;
        }
    }

    // Persist hyphenation & breakability on body/table paragraph styles,
    // without enabling hyphenation on centered/heading styles used outside tables.
    for (var tsk in touchedStyles){
        try {
            var sty = touchedStyles[tsk];
            var sn = "";
            try { sn = String(sty.name).toLowerCase(); } catch (eSN) {}
            if (sn.indexOf("centre") >= 0 || sn.indexOf("center") >= 0 || sn.indexOf("head") >= 0 || sn.indexOf("title") >= 0) continue;
            try { sty.keepLinesTogether = false; } catch (eS1) {}
            try { sty.keepAllLinesTogether = false; } catch (eS2) {}
            try { sty.hyphenation = true; } catch (eS3) {}
            try { sty.hyphenateCapitalizedWords = true; } catch (eS4) {}
            try { sty.hyphenateAfterFirst = 3; } catch (eS5) {}
            try { sty.hyphenateBeforeLast = 3; } catch (eS6) {}
            try { sty.hyphenateLastWord = true; } catch (eS7) {}
            try { sty.minimumHyphenatedWordLength = 6; } catch (eS8) {}
            try { sty.hyphenationZone = 0; } catch (eS8b) {}
            try { sty.noBreak = false; } catch (eS9) {}
        } catch (eStB) {}
    }
    for (var skSt in touchedStories){ try { touchedStories[skSt].recompose(); } catch (eRS) {} }

    function hyphenateCellWords(cell, minWordLen){
        var chg = false;
        try {
            var words = cell.words;
            for (var w = words.length - 1; w >= 0; w--){
                try {
                    var word = words[w];
                    var txt = word.contents;
                    if (typeof txt != "string" || !reLetter.test(txt)) continue;
                    var clean = txt.split(SHY).join("");
                    if (clean.length < minWordLen) continue;
                    var out = addSoftHyphens34(clean);
                    if (out !== txt){ word.contents = out; chg = true; }
                } catch (eW) {}
            }
        } catch (eWs) {}
        // Allow wrapping right after an explicit ASCII hyphen '-' when the prefix
        // before '-' is short (<= 4 letters, e.g. "Dia-meter", "co-efficient"),
        // without adding a duplicate hyphen or blocking dictionary hyphenation on
        // longer prefixes like "Manga-nese".
        try {
            var chsD = cell.texts[0].characters;
            for (var di = chsD.length - 2; di >= 1; di--){
                if (chsD[di].contents !== "-") continue;
                var cPrev = chsD[di - 1].contents;
                var cNext = chsD[di + 1].contents;
                if (typeof cPrev === "string" && typeof cNext === "string" && reLetter.test(cPrev) && reLetter.test(cNext)){
                    var preLen = 0;
                    for (var pi = di - 1; pi >= 0; pi--){
                        var pc = chsD[pi].contents;
                        if (typeof pc === "string" && reLetter.test(pc)) preLen++;
                        else break;
                    }
                    if (preLen >= 1 && preLen <= 4){
                        cell.texts[0].insertionPoints[di + 1].contents = SpecialCharacters.DISCRETIONARY_LINE_BREAK;
                        chg = true;
                    }
                }
            }
        } catch (eDLB) {}
        return chg;
    }

    // Pass 1: Redistribute column widths (using slack + wider sibling/previous columns)
    // BEFORE breaking words, so short numbers/headers don't get unnecessarily hyphenated.
    for (var tt = 0; tt < touchedTables.length; tt++){
        rebalanceTableCols(touchedTables[tt].table, touchedTables[tt].story, 80);
    }

    // Pass 2: Soft-hyphen injection (3-4 char chunks, never 2) for ALL currently
    // overset placed cells (plus normalize any existing 2-char SHY in placed cells).
    for (var s2 = 0; s2 < doc.stories.length; s2++){
        var st2 = doc.stories[s2];
        var st2Changed = false;
        for (var t2 = 0; t2 < st2.tables.length; t2++){
            var tb2 = st2.tables[t2];
            if (!isTablePlaced(tb2)) continue;
            var hasImg2 = false;
            try {
                for (var g2 = 0; g2 < tb2.cells.length && !hasImg2; g2++){
                    if (tb2.cells[g2].allGraphics.length > 0) hasImg2 = true;
                }
            } catch (eHG2) {}
            if (hasImg2) continue;
            for (var c2 = 0; c2 < tb2.cells.length; c2++){
                var cell2 = tb2.cells[c2];
                try {
                    var isOv2 = cell2.overflows;
                    var raw2 = "";
                    try { raw2 = String(cell2.texts[0].contents); } catch (eT2) {}
                    var hadShy2 = (raw2.indexOf(SHY) >= 0);
                    if (!isOv2 && !hadShy2) continue;
                    if (hadShy2){
                        var chs2 = cell2.characters;
                        for (var c2i = chs2.length - 1; c2i >= 0; c2i--){
                            try { if (chs2[c2i].contents === SHY) chs2[c2i].remove(); } catch (eRmS) {}
                        }
                        st2Changed = true;
                    }
                    if (isOv2) applyCellHyphenAttrs(cell2, touchedStyles);
                    if (hyphenateCellWords(cell2, 5)) st2Changed = true;
                } catch (eC2) {}
            }
        }
        if (st2Changed){
            try { st2.recompose(); } catch (eRSH2) {}
            touchedStories[s2] = st2;
        }
    }

    // Pass 3: Rescue any still-overset tables by allowing donor words to hyphenate
    // cleanly too, dropping side insets to 0 on overset cells, and rebalancing widths.
    for (var s3 = 0; s3 < doc.stories.length; s3++){
        var stR = doc.stories[s3];
        for (var t3 = 0; t3 < stR.tables.length; t3++){
            var tbR = stR.tables[t3];
            if (!isTablePlaced(tbR)) continue;
            var hasImg3 = false;
            try {
                for (var g3 = 0; g3 < tbR.cells.length && !hasImg3; g3++){
                    if (tbR.cells[g3].allGraphics.length > 0) hasImg3 = true;
                }
            } catch (eHG3) {}
            if (hasImg3 || osCount(tbR) === 0) continue;
            var zeroed = false;
            for (var ciR = 0; ciR < tbR.cells.length; ciR++){
                var rc = tbR.cells[ciR];
                try {
                    // Pre-hyphenate long words across ALL cells of a still-overset table so
                    // wider donor columns (like 'Period') can wrap cleanly and donate width.
                    applyCellHyphenAttrs(rc, touchedStyles);
                    if (hyphenateCellWords(rc, 6)) zeroed = true;
                    if (!rc.overflows) continue;
                    try { rc.rows[0].autoGrow = true; rc.rows[0].heightType = RowHeightType.AT_LEAST; if (rc.rows[0].minimumHeight > 3) rc.rows[0].minimumHeight = 3; } catch (eRowA) {}
                    if (rc.leftInset > 0) { rc.leftInset = 0; zeroed = true; }
                    if (rc.rightInset > 0) { rc.rightInset = 0; zeroed = true; }
                    if (rc.topInset > 0.5) { rc.topInset = 0.5; zeroed = true; }
                    if (rc.bottomInset > 0.5) { rc.bottomInset = 0.5; zeroed = true; }
                } catch (eRI) {}
            }
            if (zeroed){ try { stR.recompose(); } catch (eRZ) {} }
            if (osCount(tbR) > 0){
                rebalanceTableCols(tbR, stR, 80);
            }
            // Pass 4: For multi-column tables still overset by <= ~1-2pt (e.g. 9-col tables
            // inheriting Tracking=5 from body_text), clear tracking to 0 (then -15 if still
            // needed) without shrinking font size, then rebalance once more.
            var trSteps = [0, -15];
            for (var tsI = 0; tsI < trSteps.length && osCount(tbR) > 0; tsI++){
                var trVal = trSteps[tsI];
                var trSet = false;
                for (var ciT = 0; ciT < tbR.cells.length; ciT++){
                    try {
                        var tc = tbR.cells[ciT];
                        if (tc.allGraphics.length > 0) continue;
                        tc.texts[0].tracking = trVal;
                        trSet = true;
                    } catch (eTr) {}
                }
                if (trSet){
                    try { stR.recompose(); } catch (eRT) {}
                    if (osCount(tbR) > 0) rebalanceTableCols(tbR, stR, 80);
                }
            }
            // Pass 5 (last-resort safety net): zero vertical insets and nudge leading/size
            // only on still-overset cells so zero table cell overset survives.
            if (osCount(tbR) > 0){
                var lastChanged = false;
                for (var ciL = 0; ciL < tbR.cells.length; ciL++){
                    try {
                        var lc = tbR.cells[ciL];
                        if (!lc.overflows) continue;
                        try { lc.topInset = 0; lc.bottomInset = 0; lc.leftInset = 0; lc.rightInset = 0; } catch (eLI) {}
                        try {
                            var lps = lc.paragraphs;
                            for (var lp = 0; lp < lps.length; lp++){
                                lps[lp].spaceBefore = 0;
                                lps[lp].spaceAfter = 0;
                            }
                        } catch (eLP) {}
                        try { lc.texts[0].leading = 10.8; } catch (eLL) {}
                        lastChanged = true;
                    } catch (eLC) {}
                }
                if (lastChanged){
                    try { stR.recompose(); } catch (eRL) {}
                    if (osCount(tbR) > 0) rebalanceTableCols(tbR, stR, 80);
                }
                if (osCount(tbR) > 0){
                    var szSteps = [9.0, 8.5, 8.0];
                    for (var szi = 0; szi < szSteps.length && osCount(tbR) > 0; szi++){
                        var sz = szSteps[szi];
                        for (var ciS = 0; ciS < tbR.cells.length; ciS++){
                            try {
                                var sc = tbR.cells[ciS];
                                if (!sc.overflows) continue;
                                sc.texts[0].pointSize = sz;
                                sc.texts[0].leading = sz + 1.5;
                            } catch (eSz) {}
                        }
                        try { stR.recompose(); } catch (eRSz) {}
                    }
                }
            }
        }
    }

    // Final margin safety pass: ensure no placed text table exceeds usableWidth or
    // carries a stale leftIndent (e.g. from pre-resize centering) past the right margin.
    for (var s4 = 0; s4 < doc.stories.length; s4++){
        var st4 = doc.stories[s4];
        var st4Changed = false;
        for (var t4 = 0; t4 < st4.tables.length; t4++){
            var tb4 = st4.tables[t4];
            if (!isTablePlaced(tb4)) continue;
            var hasImg4 = false;
            try {
                for (var g4 = 0; g4 < tb4.cells.length && !hasImg4; g4++){
                    if (tb4.cells[g4].allGraphics.length > 0) hasImg4 = true;
                }
            } catch (eHG4) {}
            if (hasImg4) continue;
            if (tblWidth(tb4) > usableWidthFor(tb4) + 0.5){
                fitTableWithinUsable(tb4, st4);
                st4Changed = true;
            }
            normalizeTableMarginIndent(tb4);
        }
        if (st4Changed){ try { st4.recompose(); } catch (eR4) {} }
    }

    var after = countPlacedOverset(doc);
    doc.viewPreferences.rulerOrigin = oldRuler;
    app.scriptPreferences.enableRedraw = prevRedraw;

    "OVERSET_BEFORE=" + before + " OVERSET_AFTER=" + after + " OVERSET_FIXED=" + (before - after);
    '''
