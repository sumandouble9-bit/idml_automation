"""ExtendScript builder for stacked narrow-table alignment and symmetric page centering."""

try:
    from table_script_base import BaseTableScript
except ImportError:
    from .table_script_base import BaseTableScript


class TableStackAlignScript(BaseTableScript):
    """Groups compatible stacked tables and aligns columns and left/right margins uniformly."""

    @staticmethod
    def stack_align_js_body() -> str:
        """Shared ExtendScript helper body for grouping and aligning stacked tables."""
        return r'''
    function hasAnyImg(tb){
        try {
            var gArr = tb.cells.everyItem().allGraphics;
            if (gArr && gArr.length){
                for (var i = 0; i < gArr.length; i++){ if (gArr[i] && gArr[i].length > 0) return true; }
                return false;
            }
        } catch (eGA) {}
        for (var c0 = 0; c0 < tb.cells.length; c0++){
            try { if (tb.cells[c0].allGraphics.length > 0) return true; } catch (eH) {}
        }
        return false;
    }
    function isStaggeredVerseTable(tb){
        try {
            if (tb.columns.length !== 2 || tb.rows.length < 2 || tb.rows.length > 4) return false;
            var r0Cells = tb.rows[0].cells;
            var r0c0 = String(r0Cells[0].contents || "").replace(/[\s\u00a0\r\n\u2028]+/g, "");
            var r0c1 = (r0Cells.length > 1) ? String(r0Cells[1].contents || "").replace(/[\s\u00a0\r\n\u2028]+/g, "") : "";
            var r0Spanned = (r0Cells.length === 1 && r0Cells[0].columnSpan === 2);
            var lastCells = tb.rows[tb.rows.length - 1].cells;
            if (lastCells.length < 2) return false;
            var rLc0 = String(lastCells[0].contents || "").replace(/[\s\u00a0\r\n\u2028]+/g, "");
            var rLc1 = String(lastCells[1].contents || "").replace(/[\s\u00a0\r\n\u2028]+/g, "");
            if (!(r0c0.length > 0 && (r0c1.length === 0 || r0Spanned) && rLc0.length === 0 && rLc1.length > 0)) return false;
            return (r0c0.length <= 80 && rLc1.length <= 80);
        } catch (eSV) { return false; }
    }
    function surroundingVerseIndent(tb){
        try {
            var st = tb.storyOffset.parentStory;
            var pIdx = tb.storyOffset.paragraphs[0].index;
            var paras = st.paragraphs;
            for (var pi = 0; pi < paras.length; pi++){
                if (paras[pi].index === pIdx && pi > 0){
                    var prevLI = paras[pi - 1].leftIndent;
                    return (typeof prevLI === "number" && prevLI >= 0) ? prevLI : 0;
                }
            }
        } catch (eVI) {}
        return 0;
    }
    function fastOsCount(tb){
        try {
            var ov = tb.cells.everyItem().overflows;
            if (ov && ov.length){
                var n = 0;
                for (var i = 0; i < ov.length; i++){ if (ov[i]) n++; }
                return n;
            }
        } catch (eOV) {}
        return osCount(tb);
    }
    function runStackAlignment(st, stGroupList){
        if (stGroupList.length < 2) return;
        var groupPlans = [];
        var idxStart = 0;
        while (idxStart < stGroupList.length){
            var grp = [stGroupList[idxStart]];
            var grpMaxTw = stGroupList[idxStart].tw;
            var grpMinTw = stGroupList[idxStart].tw;
            var grpMinUsable = stGroupList[idxStart].usable;
            var grpMinCols = stGroupList[idxStart].nCols;
            var grpMaxCols = stGroupList[idxStart].nCols;
            var idxNext = idxStart + 1;
            while (idxNext < stGroupList.length){
                var prev = grp[grp.length - 1];
                var cand = stGroupList[idxNext];
                var canMixCols = (cand.nCols >= 2 && cand.nCols <= 3 && grpMinCols >= 2 && grpMaxCols <= 3);
                if (cand.nCols !== prev.nCols && !canMixCols) break;
                var samePage = (prev.pageName !== "" && prev.pageName === cand.pageName);
                var directlyAdjacent = (cand.pStart - prev.pEnd <= 4);
                var pnP = parseInt(prev.pageName, 10);
                var pnC = parseInt(cand.pageName, 10);
                var nextPage = (!isNaN(pnP) && !isNaN(pnC) && pnC >= pnP && (pnC - pnP) <= 1);
                var adjPageShortGap = (nextPage && (cand.pStart - prev.pEnd) <= 850);
                if (!samePage && !directlyAdjacent && !adjPageShortGap) break;
                var candMaxTw = Math.max(grpMaxTw, cand.tw);
                var candMinTw = Math.min(grpMinTw, cand.tw);
                var candMinUs = Math.min(grpMinUsable, cand.usable);
                var maxDiff = (samePage || directlyAdjacent) ? 28 : 20;
                if (candMaxTw > candMinUs * 0.94 || (candMaxTw - candMinTw) > maxDiff) break;
                grp.push(cand);
                grpMaxTw = candMaxTw;
                grpMinTw = candMinTw;
                grpMinUsable = candMinUs;
                if (cand.nCols < grpMinCols) grpMinCols = cand.nCols;
                if (cand.nCols > grpMaxCols) grpMaxCols = cand.nCols;
                idxNext++;
            }
            idxStart = idxNext;
            if (grp.length < 2) continue;

            var maxCols = grpMaxCols;
            var minC = [], maxC = [], innerCnt = [];
            for (var c6 = 0; c6 < maxCols; c6++){ minC.push(99999); maxC.push(0); innerCnt.push(0); }
            var snapW = [], snapLI = [];
            var snapFailed = false;
            for (var g = 0; g < grp.length; g++){
                var ws = [];
                try {
                    var gCols = grp[g].tb.columns.length;
                    for (var c7 = 0; c7 < gCols; c7++){
                        var w1 = grp[g].tb.columns[c7].width;
                        ws.push(w1);
                        // Track inner columns (strictly < gCols - 1) separately from trailing padding column.
                        if (c7 < gCols - 1){
                            if (w1 < minC[c7]) minC[c7] = w1;
                            if (w1 > maxC[c7]) maxC[c7] = w1;
                            innerCnt[c7]++;
                        }
                    }
                } catch (eCW) { snapFailed = true; break; }
                snapW.push(ws);
                var oldLI = 0;
                try { oldLI = grp[g].tpara.leftIndent; } catch (eLI) {}
                snapLI.push(oldLI);
            }
            if (snapFailed) continue;

            var alignCols = [];
            alignCols.push(innerCnt[0] > 0 && maxC[0] <= 42 && (maxC[0] - minC[0]) <= 22);
            for (var c8 = 1; c8 < maxCols - 1; c8++){
                alignCols.push(innerCnt[c8] > 1 && (maxC[c8] - minC[c8]) <= 45);
            }
            alignCols.push(false);

            function buildPlanWidths(useInnerAlign){
                var rowsOut = [], twMax = 0;
                for (var g2 = 0; g2 < grp.length; g2++){
                    var rowW = [], rowTw = 0, nc = snapW[g2].length;
                    for (var c9 = 0; c9 < nc; c9++){
                        var useAl = (c9 < nc - 1) && ((c9 === 0) ? alignCols[0] : (useInnerAlign && alignCols[c9]));
                        var cwTarget = useAl ? maxC[c9] : snapW[g2][c9];
                        rowW.push(cwTarget);
                        rowTw += cwTarget;
                    }
                    rowsOut.push(rowW);
                    if (rowTw > twMax) twMax = rowTw;
                }
                return { rowsOut: rowsOut, twMax: twMax };
            }

            var built = buildPlanWidths(true);
            if (built.twMax > grpMinUsable * 0.86 || built.twMax > grpMinUsable - 12){
                built = buildPlanWidths(false);
            }
            var targetRows = built.rowsOut;
            var groupTargetTw = built.twMax;
            if (groupTargetTw <= grpMinUsable * 0.94 && groupTargetTw <= grpMinUsable - 12 && (built.twMax - grpMinTw) <= 20){
                for (var g2b = 0; g2b < grp.length; g2b++){
                    var nc2 = snapW[g2b].length;
                    var sumRow = 0;
                    for (var c9b = 0; c9b < nc2; c9b++) sumRow += targetRows[g2b][c9b];
                    var padLast = groupTargetTw - sumRow;
                    if (padLast > 0.1 && padLast <= 14) targetRows[g2b][nc2 - 1] += padLast;
                    for (var c10 = 0; c10 < nc2; c10++){
                        if (Math.abs(grp[g2b].tb.columns[c10].width - targetRows[g2b][c10]) > 0.2){
                            try { grp[g2b].tb.columns[c10].width = targetRows[g2b][c10]; } catch (eAW) {}
                        }
                    }
                }
            }
            groupPlans.push({ grp: grp, snapW: snapW, snapLI: snapLI, minUs: grpMinUsable });
        }

        if (groupPlans.length > 0){
            st.recompose();
            var anyGrpRestored = false;
            for (var gp = 0; gp < groupPlans.length; gp++){
                var plan = groupPlans[gp];
                var groupOk = true;
                for (var g3 = 0; g3 < plan.grp.length; g3++){
                    var twNow = tblWidth(plan.grp[g3].tb);
                    if (twNow <= 0 || fastOsCount(plan.grp[g3].tb) > 0 || twNow > plan.grp[g3].usable - 8){ groupOk = false; break; }
                }
                if (groupOk){
                    for (var g4 = 0; g4 < plan.grp.length; g4++){
                        var twOwn = tblWidth(plan.grp[g4].tb);
                        var usOwn = plan.grp[g4].usable;
                        var ownLI = (usOwn - twOwn >= 12 && twOwn <= usOwn * 0.94) ? ((usOwn - twOwn) / 2) : 0;
                        try { plan.grp[g4].tb.storyOffset.paragraphs[0].leftIndent = ownLI; } catch (eSLI) {}
                    }
                } else {
                    for (var g5 = 0; g5 < plan.grp.length; g5++){
                        for (var c11 = 0; c11 < plan.snapW[g5].length; c11++){
                            try { plan.grp[g5].tb.columns[c11].width = plan.snapW[g5][c11]; } catch (eRW) {}
                        }
                        try { plan.grp[g5].tb.storyOffset.paragraphs[0].leftIndent = plan.snapLI[g5]; } catch (eRLI) {}
                    }
                    anyGrpRestored = true;
                }
            }
            if (anyGrpRestored) st.recompose();
        }
    }
    '''

    def build(self) -> str:
        """Fast ExtendScript pass to align stacked tables on their final paginated pages."""
        return self.fast_wrap(r'''
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;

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
    ''' + self.stack_align_js_body() + r'''
    var aligned = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        if (st.tables.length < 1) continue;
        var stGroupList = [];
        for (var t0 = 0; t0 < st.tables.length; t0++){
            var tb = st.tables[t0];
            try {
                if (tb.storyOffset.parentTextFrames.length === 0) continue;
                if (hasAnyImg(tb)) continue;
                var usable = usableWidthFor(tb);
                var pgName = "";
                try {
                    var _pg = tb.storyOffset.parentTextFrames[0].parentPage;
                    if (_pg && _pg.isValid){
                        pgName = String(_pg.name);
                        var _mw = marginWidth(_pg);
                        if (_mw > 0 && usable > _mw) usable = _mw;
                    }
                } catch (ePg) {}
                var tw = tblWidth(tb);
                var leftover = usable - tw;
                var tpara = tb.storyOffset.paragraphs[0];
                if (isStaggeredVerseTable(tb)){
                    try { tpara.leftIndent = surroundingVerseIndent(tb); } catch (eVI) {}
                    continue;
                }
                var blkS = surroundingBlockIndent(tb, usable);
                if (blkS.li > 0){
                    if (tw + blkS.li > usable + 0.5){
                        try { tpara.leftIndent = Math.max(0, usable - tw); } catch (eBLIFit) {}
                        continue;
                    }
                    var uBlk = Math.max(80, usable - blkS.li - (blkS.ri || 0));
                    var loBlk = uBlk - tw;
                    if (loBlk >= 12 && tw <= uBlk * 0.88 && fastOsCount(tb) === 0){
                        try { tpara.leftIndent = blkS.li + (loBlk / 2); aligned++; } catch (eBLIC) {}
                    } else {
                        try { tpara.leftIndent = blkS.li; } catch (eBLIS) {}
                    }
                    continue;
                }
                if (leftover >= 12 && tw <= usable * 0.94 && fastOsCount(tb) === 0){
                    try { tpara.leftIndent = leftover / 2; aligned++; } catch (eLI) {}
                } else {
                    try { tpara.leftIndent = 0; } catch (eLI0) {}
                }
                if (leftover >= 12 && tw <= usable * 0.94 && fastOsCount(tb) === 0 && tb.columns.length >= 2 && tb.columns.length <= 4){
                    stGroupList.push({
                        tb: tb, tpara: tpara, usable: usable, pageName: pgName,
                        nCols: tb.columns.length, tw: tw,
                        pStart: tpara.insertionPoints[0].index,
                        pEnd: tpara.insertionPoints[tpara.insertionPoints.length - 1].index
                    });
                }
            } catch (eT) {}
        }
        runStackAlignment(st, stGroupList);
    }
    doc.viewPreferences.rulerOrigin = oldRuler;
    __res = "STACK_ALIGNED=" + aligned;
    ''')
