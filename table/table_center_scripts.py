"""ExtendScript builder for shrinking table slack, wrapping long rows, and centering narrow tables."""

try:
    from table_script_base import BaseTableScript
    from table_stack_align_scripts import TableStackAlignScript
except ImportError:
    from .table_script_base import BaseTableScript
    from .table_stack_align_scripts import TableStackAlignScript


class TableCenterScript(BaseTableScript):
    """Compacts slack/sentence widths safely and centers narrow text tables symmetrically."""

    def build(self) -> str:
        """ExtendScript for _center_narrow_tables()."""
        return self.fast_wrap(r'''
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;
    var MIN_SPACE = 12;   // only centre when at least this much empty space remains

    // Gap above and below each table, matched to the body paragraph gap
    // (spaceBefore + spaceAfter) so a table is separated like two paragraphs.
    var TABLE_GAP = 4.5;
    try { var _bs = doc.paragraphStyles.itemByName("body_text"); if (_bs.isValid) TABLE_GAP = _bs.spaceBefore + _bs.spaceAfter; } catch (eGap) {}

''' + self.MARGIN_WIDTH_JS + "\n" + self.BLOCK_INDENT_JS + r'''
    function usableWidthFor(tb){
        var w = 0;
        try {
            var tf = tb.storyOffset.parentTextFrames[0];
            var gb = tf.geometricBounds;
            var cols = 1, gut = 0;
            try { cols = tf.textFramePreferences.textColumnCount; } catch (e1) {}
            try { gut  = tf.textFramePreferences.textColumnGutter; } catch (e2) {}
            w = ((gb[3]-gb[1]) - (cols-1)*gut) / cols;
        } catch (eT) {}
        if (!w || w <= 0){ try { w = marginWidth(tb.storyOffset.parentTextFrames[0].parentPage); } catch (eP) {} }
        if (!w || w <= 0) w = 324;
        return w;
    }
    function tblWidth(tb){ var w = 0; try { for (var c=0;c<tb.columns.length;c++) w += tb.columns[c].width; } catch (eTW) { return 0; } return w; }
    function osCount(tb){ var n = 0; try { for (var c=0;c<tb.cells.length;c++){ if (tb.cells[c].overflows) n++; } } catch (eOC) { return 999; } return n; }
    ''' + TableStackAlignScript.stack_align_js_body() + r'''
    function lineRenderedWidth(ln){
        try {
            var w = ln.endHorizontalOffset - ln.horizontalOffset;
            if (w >= 0) return w;
        } catch (e1) {}
        try {
            if (ln.characters.length > 0){
                var w2 = ln.characters[-1].endHorizontalOffset - ln.characters[0].horizontalOffset;
                if (w2 >= 0) return w2;
            }
        } catch (e2) {}
        return -1;
    }
    function cellStartCol(cell){
        try {
            var p = String(cell.name).split(":");
            if (p.length === 2){
                var ci = parseInt(p[0], 10);
                if (!isNaN(ci)) return ci;
            }
        } catch (e1) {}
        try { return cell.parentColumn.index; } catch (e2) {}
        return -1;
    }
    function planShrinkSlack(tb, usable){
        try {
        if (tb.columns.length < 2) return null;
        if (isStaggeredVerseTable(tb)) return null;
        if (osCount(tb) > 0) return null;

        var nCols = tb.columns.length;
        var origW = [];
        var targetW = [];
        for (var c = 0; c < nCols; c++){
            var cw = tb.columns[c].width;
            origW.push(cw);
            targetW.push(cw);
        }

        var prevLines = [];
        var checkCells = [];
        var spanned = [];
        for (var ci = 0; ci < nCols; ci++){
            var colCells, nColCells = 0;
            try { colCells = tb.columns[ci].cells; nColCells = colCells.length; } catch (eC) { continue; }
            var lockCol = false;
            var hasNonEmpty = false;
            var maxNeed = 0;
            for (var j = 0; j < nColCells; j++){
                var cl = colCells[j];
                var cSpan = 1;
                try { cSpan = cl.columnSpan; } catch (eSp) {}
                if (cSpan > 1){
                    spanned.push(cl);
                    continue;
                }
                var txt = "";
                try { txt = String(cl.contents).replace(/[\s\u00a0\ufeff\u2028]+/g, ""); } catch (eTxt) {}
                if (!txt) continue;
                hasNonEmpty = true;
                var nLns = 0;
                try { nLns = cl.lines.length; } catch (eLn) { lockCol = true; break; }
                prevLines.push(nLns);
                checkCells.push(cl);
                if (nLns >= 1){
                    var cellMaxLW = 0;
                    for (var lnIdx = 0; lnIdx < nLns; lnIdx++){
                        var rw = lineRenderedWidth(cl.lines[lnIdx]);
                        if (rw < 0){ cellMaxLW = -1; break; }
                        if (rw > cellMaxLW) cellMaxLW = rw;
                    }
                    if (cellMaxLW < 0){ lockCol = true; break; }
                    var li = 2, ri = 2;
                    try { li = cl.leftInset; } catch (eLI) {}
                    try { ri = cl.rightInset; } catch (eRI) {}
                    var need = cellMaxLW + li + ri + 6;
                    if (need > maxNeed) maxNeed = need;
                }
            }
            if (lockCol) continue;
            if (!hasNonEmpty){
                targetW[ci] = Math.min(origW[ci], 14);
            } else if (maxNeed > 0){
                var candW = Math.max(18, Math.ceil(maxNeed));
                if (candW < origW[ci] - 2) targetW[ci] = candW;
            }
        }

        for (var si = 0; si < spanned.length; si++){
            var sc = spanned[si];
            var cs = cellStartCol(sc);
            var spanLen = 1;
            try { spanLen = sc.columnSpan; } catch (eSL) {}
            if (cs < 0 || cs + spanLen > nCols) continue;
            var sNeed = 0;
            try {
                if (sc.lines.length === 1){
                    var sw = lineRenderedWidth(sc.lines[0]);
                    if (sw > 0){
                        var sli = 2, sri = 2;
                        try { sli = sc.leftInset; } catch (e1) {}
                        try { sri = sc.rightInset; } catch (e2) {}
                        sNeed = sw + sli + sri + 10;
                    }
                } else if (sc.lines.length > 1) {
                    sNeed = 0;
                    for (var slk = 0; slk < sc.lines.length; slk++){
                        var lwk = lineRenderedWidth(sc.lines[slk]);
                        if (lwk > sNeed) sNeed = lwk;
                    }
                    if (sNeed > 0) sNeed += 14;
                }
            } catch (eSN) {}
            if (sNeed <= 0) continue;
            var curSpanSum = 0;
            for (var x = cs; x < cs + spanLen; x++) curSpanSum += targetW[x];
            if (curSpanSum < sNeed){
                var deficit = sNeed - curSpanSum;
                var oldTblSum = 0, curTblSum = 0;
                for (var xs = 0; xs < nCols; xs++){ oldTblSum += origW[xs]; curTblSum += targetW[xs]; }
                var freeBudget = Math.max(0, oldTblSum - curTblSum);
                for (var x2 = cs + spanLen - 1; x2 >= cs + 1 && deficit > 0.5; x2--){
                    var cap = origW[x2] - targetW[x2];
                    if (x2 === cs + spanLen - 1 && freeBudget > cap) cap = freeBudget;
                    if (cap > 0){
                        var add = Math.min(cap, deficit);
                        targetW[x2] += add;
                        deficit -= add;
                        freeBudget = Math.max(0, freeBudget - add);
                    }
                }
                if (deficit > 0.5){
                    var cap0 = origW[cs] - targetW[cs];
                    if (cap0 > 0){
                        var add0 = Math.min(cap0, deficit);
                        targetW[cs] += add0;
                    }
                }
            }
        }

        var newTw = 0, oldTw = 0, maxColGain = 0;
        for (var c2 = 0; c2 < nCols; c2++){
            oldTw += origW[c2];
            newTw += targetW[c2];
            if (origW[c2] - targetW[c2] > maxColGain) maxColGain = origW[c2] - targetW[c2];
        }
        if (((oldTw - newTw <= 6) && !(maxColGain >= 10 && newTw <= oldTw + 0.5)) || usable - newTw <= 4) return null;

        for (var c3 = 0; c3 < nCols; c3++){
            try { tb.columns[c3].width = targetW[c3]; } catch (eW) {}
        }
        return { tb: tb, origW: origW, prevLines: prevLines, checkCells: checkCells };
        } catch (ePSS) { return null; }
    }

    function planWrapLongSentences(tb, usable, wrapFrac){
        try {
        if (tb.columns.length < 2 || tb.columns.length > 4) return null;
        if (tb.rows.length > 15) return null;
        if (osCount(tb) > 0) return null;
        var curTw = tblWidth(tb);
        if (curTw <= usable * 0.72) return null;
        var wf = wrapFrac || 0.76;

        var nCols = tb.columns.length;
        var origW = [];
        var targetW = [];
        for (var c = 0; c < nCols; c++){
            var cw = tb.columns[c].width;
            origW.push(cw);
            targetW.push(cw);
        }

        var checkCells = [];
        var origWordBad = {};
        var origHyphs = [];
        var anyWrapped = false;
        for (var ci = 0; ci < nCols; ci++){
            var colCells, nColCells = 0;
            try { colCells = tb.columns[ci].cells; nColCells = colCells.length; } catch (eC) { continue; }
            var maxWordW = 0;
            var maxLineW = 0;
            var hasSentence = false;
            var maxLI = 2, maxRI = 2;
            var colWordCells = [];
            for (var j = 0; j < nColCells; j++){
                var cl = colCells[j];
                var cSpan = 1;
                try { cSpan = cl.columnSpan; } catch (eSp) {}
                if (cSpan > 1) continue;
                var rawTxt = "";
                try { rawTxt = String(cl.contents).replace(/^\s+|\s+$/g, ""); } catch (eT) {}
                if (rawTxt.length < 16 || rawTxt.indexOf(" ") === -1) continue;
                var parts = rawTxt.split(/\s+/);
                if (parts.length < 2) continue;
                hasSentence = true;
                colWordCells.push({ cl: cl, j: j });
                try {
                    for (var ln = 0; ln < cl.lines.length; ln++){
                        var lw = lineRenderedWidth(cl.lines[ln]);
                        if (lw > maxLineW) maxLineW = lw;
                    }
                } catch (eLn) {}
                if (maxLineW <= 88) continue;
                try {
                    var wds = cl.words;
                    for (var wi = 0; wi < wds.length; wi++){
                        var nl = wds[wi].lines.length;
                        if (nl > 1) origWordBad[ci + ":" + j + ":" + wi] = true;
                        else if (nl === 1){
                            var ww = wds[wi].endHorizontalOffset - wds[wi].horizontalOffset;
                            if (ww > maxWordW) maxWordW = ww;
                        }
                    }
                } catch (eWw) {}
                try { maxLI = Math.max(maxLI, cl.leftInset); } catch (e1) {}
                try { maxRI = Math.max(maxRI, cl.rightInset); } catch (e2) {}
            }
            if (!hasSentence || maxLineW <= 88 || maxLineW <= maxWordW + 18) continue;
            var minSafeW = Math.max(84, Math.ceil(maxWordW + maxLI + maxRI + 10));
            var candW = Math.max(minSafeW, Math.ceil(maxLineW * wf) + maxLI + maxRI + 10);
            if (candW < origW[ci] - 10){
                targetW[ci] = candW;
                anyWrapped = true;
                for (var u = 0; u < colWordCells.length; u++){
                    var wCell = colWordCells[u].cl;
                    checkCells.push({ ci: ci, j: colWordCells[u].j, cl: wCell });
                    if (maxWordW + maxLI + maxRI + 6 <= candW){
                        try {
                            var tx0 = wCell.texts[0];
                            origHyphs.push({ tx: tx0, h: tx0.hyphenation });
                            tx0.hyphenation = false;
                        } catch (eHy) {}
                    }
                }
            }
        }
        if (!anyWrapped) return null;

        var newTw = 0;
        for (var c2 = 0; c2 < nCols; c2++) newTw += targetW[c2];
        if (curTw - newTw < 14 || newTw > usable * 0.90){
            for (var hr = 0; hr < origHyphs.length; hr++){
                try { origHyphs[hr].tx.hyphenation = origHyphs[hr].h; } catch (eHr) {}
            }
            return null;
        }

        for (var c3 = 0; c3 < nCols; c3++){
            try { tb.columns[c3].width = targetW[c3]; } catch (eW) {}
        }
        return { tb: tb, origW: origW, origWordBad: origWordBad, origHyphs: origHyphs, checkCells: checkCells, usable: usable };
        } catch (ePWL) { return null; }
    }

    var centered = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        if (st.tables.length === 0) continue;

        var metaList = [];
        for (var t0 = 0; t0 < st.tables.length; t0++){
            var tb0 = st.tables[t0];
            try {
                if (tb0.storyOffset.parentTextFrames.length === 0) continue;
                var hasImg = false;
                for (var c0 = 0; c0 < tb0.cells.length && !hasImg; c0++){
                    try { if (tb0.cells[c0].allGraphics.length > 0) hasImg = true; } catch (eH) {}
                }
                if (hasImg) continue;
                var fullUsable0 = usableWidthFor(tb0);
                var pgName0 = "";
                try {
                    var _pg0 = tb0.storyOffset.parentTextFrames[0].parentPage;
                    if (_pg0 && _pg0.isValid) pgName0 = String(_pg0.name);
                    var _mw0 = marginWidth(_pg0);
                    if (_mw0 > 0 && fullUsable0 > _mw0) fullUsable0 = _mw0;
                } catch (eMW) {}
                var blk0 = surroundingBlockIndent(tb0, fullUsable0);
                var usable0 = Math.max(80, fullUsable0 - blk0.li - blk0.ri);
                metaList.push({ tb: tb0, usable: usable0, fullUsable: fullUsable0, pageName: pgName0, blockLI: blk0.li, blockRI: blk0.ri });
            } catch (eM) {}
        }
        if (metaList.length === 0) continue;

        // Phase 1: shrink slack columns across the story in one batched recomposition
        var shrunk = [];
        for (var m1 = 0; m1 < metaList.length; m1++){
            var res1 = planShrinkSlack(metaList[m1].tb, metaList[m1].usable);
            if (res1) shrunk.push(res1);
        }
        if (shrunk.length > 0){
            st.recompose();
            var anyRestored1 = false;
            for (var s1 = 0; s1 < shrunk.length; s1++){
                var rec1 = shrunk[s1];
                var bad1 = (osCount(rec1.tb) > 0);
                if (!bad1){
                    for (var k2 = 0; k2 < rec1.checkCells.length; k2++){
                        try {
                            if (rec1.checkCells[k2].lines.length > rec1.prevLines[k2]){ bad1 = true; break; }
                        } catch (eChk) { bad1 = true; break; }
                    }
                }
                if (bad1){
                    for (var c4 = 0; c4 < rec1.origW.length; c4++){
                        try { rec1.tb.columns[c4].width = rec1.origW[c4]; } catch (eRst) {}
                    }
                    anyRestored1 = true;
                }
            }
            if (anyRestored1) st.recompose();
        }

        // Phase 2: wrap long multi-word sentence columns onto 2 lines in one batched recomposition
        function runWrapPass(candList, frac){
            var wrapped = [];
            for (var m2 = 0; m2 < candList.length; m2++){
                var res2 = planWrapLongSentences(candList[m2].tb, candList[m2].usable, frac);
                if (res2) wrapped.push(res2);
            }
            if (wrapped.length === 0) return [];
            st.recompose();
            var anyRestored2 = false;
            var failed = [];
            for (var s2 = 0; s2 < wrapped.length; s2++){
                var rec2 = wrapped[s2];
                var bad2 = (osCount(rec2.tb) > 0);
                if (!bad2){
                    for (var k3 = 0; k3 < rec2.checkCells.length && !bad2; k3++){
                        try {
                            var entry2 = rec2.checkCells[k3];
                            var wds2 = entry2.cl.words;
                            for (var wi2 = 0; wi2 < wds2.length; wi2++){
                                if (rec2.origWordBad[entry2.ci + ":" + entry2.j + ":" + wi2]) continue;
                                if (wds2[wi2].lines.length > 1){
                                    var wStr = String(wds2[wi2].contents);
                                    if (wStr.length >= 4 && wStr.indexOf("-") === -1){ bad2 = true; break; }
                                }
                            }
                        } catch (eChk2) { bad2 = true; break; }
                    }
                }
                if (bad2){
                    for (var c5 = 0; c5 < rec2.origW.length; c5++){
                        try { rec2.tb.columns[c5].width = rec2.origW[c5]; } catch (eRst2) {}
                    }
                    for (var h5 = 0; h5 < rec2.origHyphs.length; h5++){
                        try { rec2.origHyphs[h5].tx.hyphenation = rec2.origHyphs[h5].h; } catch (eHR) {}
                    }
                    anyRestored2 = true;
                    failed.push({ tb: rec2.tb, usable: rec2.usable });
                }
            }
            if (anyRestored2) st.recompose();
            return failed;
        }
        var failedWrap = runWrapPass(metaList, 0.76);
        if (failedWrap.length > 0) runWrapPass(failedWrap, 0.82);

        // Phase 3: normalize paragraph spacing/indents, center individual narrow tables, and record stackable candidates
        var stGroupList = [];
        for (var m3 = 0; m3 < metaList.length; m3++){
            var tb = metaList[m3].tb;
            var usable = metaList[m3].usable;
            var fullUsable = metaList[m3].fullUsable || usable;
            var pgName = metaList[m3].pageName;
            var blockLI = metaList[m3].blockLI || 0;
            try {
                try {
                    var _pgCur = tb.storyOffset.parentTextFrames[0].parentPage;
                    if (_pgCur && _pgCur.isValid) pgName = String(_pgCur.name);
                } catch (ePg) {}
                var tw = tblWidth(tb);
                if (blockLI > 0 && tw > usable + 0.5 && tb.columns.length > 0 && osCount(tb) === 0){
                    var snapBlkW = [];
                    for (var bw = 0; bw < tb.columns.length; bw++) snapBlkW.push(tb.columns[bw].width);
                    var excess = tw - usable;
                    var maxC = 0;
                    for (var bw2 = 1; bw2 < tb.columns.length; bw2++){
                        if (tb.columns[bw2].width > tb.columns[maxC].width) maxC = bw2;
                    }
                    if (tb.columns[maxC].width - excess >= 48){
                        try { tb.columns[maxC].width -= excess; st.recompose(); } catch (eBShrink) {}
                    } else {
                        var bScale = usable / tw;
                        for (var bw3 = 0; bw3 < tb.columns.length; bw3++){
                            try { tb.columns[bw3].width = Math.max(14, tb.columns[bw3].width * bScale); } catch (eBSc) {}
                        }
                        try { st.recompose(); } catch (eBRec) {}
                    }
                    if (osCount(tb) > 0){
                        for (var bw4 = 0; bw4 < snapBlkW.length; bw4++){
                            try { tb.columns[bw4].width = snapBlkW[bw4]; } catch (eBR) {}
                        }
                        try { st.recompose(); } catch (eBRec2) {}
                    }
                    tw = tblWidth(tb);
                }
                var leftover = usable - tw;

                try { tb.spaceBefore = TABLE_GAP; } catch (eSB) {}
                try { tb.spaceAfter  = TABLE_GAP; } catch (eSA) {}

                var tpara = tb.storyOffset.paragraphs[0];
                var stOffset = tb.storyOffset.index;
                var pStart = tpara.insertionPoints[0].index;
                var pEnd = tpara.insertionPoints[tpara.insertionPoints.length - 1].index;

                if (stOffset + 1 < pEnd) {
                    try {
                        tb.storyOffset.parentStory.insertionPoints[stOffset + 1].contents = "\r";
                        tpara = tb.storyOffset.paragraphs[0];
                        var nextPara = tb.storyOffset.parentStory.insertionPoints[stOffset + 2].paragraphs[0];
                        if (nextPara && nextPara.isValid && nextPara != tpara) {
                            try { nextPara.leftIndent = 0; } catch (eI) {}
                            try { nextPara.firstLineIndent = 18; } catch (eFL) {}
                            var _bStyle = doc.paragraphStyles.itemByName("body_text");
                            if (_bStyle && _bStyle.isValid) { try { nextPara.appliedParagraphStyle = _bStyle; } catch (eS) {} }
                        }
                    } catch (eSplit) {}
                }

                if (stOffset > pStart) {
                    try {
                        tb.storyOffset.contents = "\r";
                        tpara = tb.storyOffset.paragraphs[0];
                    } catch (eSplitPre) {}
                }

                try { tpara.firstLineIndent = 0; } catch (eF) {}
                try { tpara.rightIndent = 0; } catch (eR) {}
                try { tpara.justification = Justification.LEFT_ALIGN; } catch (eJ) {}
                if (isStaggeredVerseTable(tb)) {
                    try { tpara.leftIndent = surroundingVerseIndent(tb); } catch (eSVI) {}
                    try {
                        var c0W = lineRenderedWidth(tb.rows[0].cells[0].lines[0]);
                        if (c0W > 20 && c0W + 24 < usable) {
                            tb.columns[0].width = Math.ceil(c0W + 14);
                            tb.columns[1].width = Math.max(40, usable - tb.columns[0].width);
                            try { tb.rows[0].cells[0].leftInset = 0; } catch (eLI0) {}
                        }
                    } catch (eSVW) {}
                } else if (blockLI > 0) {
                    if (tw + blockLI > fullUsable + 0.5) {
                        try { tpara.leftIndent = Math.max(0, fullUsable - tw); } catch (eBLIFit) {}
                    } else if (leftover >= MIN_SPACE && tw <= usable * 0.88 && osCount(tb) === 0) {
                        try { tpara.leftIndent = blockLI + (leftover / 2); centered++; } catch (eBLIC) {}
                    } else {
                        try { tpara.leftIndent = blockLI; } catch (eBLI) {}
                    }
                } else if (leftover >= MIN_SPACE && tw <= usable * 0.94 && osCount(tb) === 0) {
                    try { tpara.leftIndent = leftover / 2; centered++; } catch (eI) {}
                } else {
                    try { tpara.leftIndent = 0; } catch (eI0) {}
                }
                if (blockLI === 0 && !isStaggeredVerseTable(tb) && leftover >= MIN_SPACE && tw <= usable * 0.94 && osCount(tb) === 0 && tb.columns.length >= 2 && tb.columns.length <= 4) {
                    try {
                        stGroupList.push({
                            tb: tb, tpara: tpara, usable: usable, pageName: pgName,
                            nCols: tb.columns.length, tw: tw,
                            pStart: tpara.insertionPoints[0].index,
                            pEnd: tpara.insertionPoints[tpara.insertionPoints.length - 1].index
                        });
                    } catch (eGI) {}
                }
            } catch (eTbl) {}
        }

        // Phase 4: align stacked compatible groups in this story with one batched recomposition
        try { runStackAlignment(st, stGroupList); } catch (eRSA) {}
    }
    doc.viewPreferences.rulerOrigin = oldRuler;
    __res = "TABLES_CENTERED=" + centered;
    ''')
