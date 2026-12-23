"""ExtendScript builder for row breakability and column-width fitting."""

try:
    from table_script_base import BaseTableScript
except ImportError:
    from .table_script_base import BaseTableScript


class TableBreakableScript(BaseTableScript):
    """Makes table body rows breakable across pages and eliminates cell oversets via column width rebalancing."""

    def build(self) -> str:
        """ExtendScript for _fix_tables_and_breakable()."""
        return r'''
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;
    var COL_FLOOR = 12;   // never shrink a column below this (pt)

    function marginWidth(pg){
        var pb = pg.bounds, mp = pg.marginPreferences, l, r;
        if (facing && pg.side == PageSideOptions.LEFT_HAND){ l = pb[1]+mp.right; r = pb[3]-mp.left; }
        else { l = pb[1]+mp.left; r = pb[3]-mp.right; }
        return r - l;
    }
    function usableWidthFor(tb){
        var nw = nestedUsableWidth(tb);
        if (nw > 0) return nw;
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
''' + self.COLLECT_TABLES_JS + r'''
    function tblWidth(tb){ var w = 0; for (var c=0;c<tb.columns.length;c++) w += tb.columns[c].width; return w; }
    function osCount(tb){ var n = 0; for (var c=0;c<tb.cells.length;c++){ if (tb.cells[c].overflows) n++; } return n; }
    // Columns that contain at least one overset cell. We iterate the column's
    // own cells (cell.parent.index is NOT reliably the column index in this DOM,
    // so we must ask each column for its cells directly).
    function colIsOverset(col){
        try {
            var cells = col.cells;
            for (var k=0; k<cells.length; k++){ if (cells[k].overflows) return true; }
        } catch (e) {}
        return false;
    }
    function needyCols(tb){
        var a = [];
        for (var ci=0; ci<tb.columns.length; ci++){
            if (colIsOverset(tb.columns[ci])) a.push(ci);
        }
        return a;
    }
    function tryTake1(tb, st, dIdx, needArr, amt){
        var prevOs = osCount(tb);
        var sn = snapWidths(tb);
        var sh = amt / needArr.length;
        try {
            tb.columns[dIdx].width -= amt;
            for (var ii = 0; ii < needArr.length; ii++){ tb.columns[needArr[ii]].width += sh; }
        } catch (eT) { restoreWidths(tb, sn); return false; }
        st.recompose();
        var nxtOs = osCount(tb);
        if (nxtOs > prevOs || colIsOverset(tb.columns[dIdx])){
            restoreWidths(tb, sn);
            st.recompose();
            return false;
        }
        return true;
    }
    function isNeedy(need, idx){ for (var i=0;i<need.length;i++) if (need[i]===idx) return true; return false; }
    function widestDonor(tb, need){
        var best = -1, bestW = COL_FLOOR;
        for (var c=0;c<tb.columns.length;c++){
            if (isNeedy(need,c)) continue;
            var w = tb.columns[c].width;
            if (w > bestW){ bestW = w; best = c; }
        }
        return best;
    }
    function snapWidths(tb){ var a=[]; for (var c=0;c<tb.columns.length;c++) a.push(tb.columns[c].width); return a; }
    function restoreWidths(tb, a){ for (var c=0;c<tb.columns.length && c<a.length;c++){ try { tb.columns[c].width = a[c]; } catch(e){} } }
    // Remember the width layout with the fewest overset cells seen so far.
    function checkpoint(tb, best){ var n = osCount(tb); if (n < best.os){ best.os = n; best.w = snapWidths(tb); } return n; }
    function colLineCount(col){
        var ln = 0;
        try {
            var cs = col.cells;
            for (var k = 0; k < cs.length; k++){
                try { ln += cs[k].lines.length; } catch (e) {}
            }
        } catch (e2) {}
        return ln;
    }
    function isTablePlaced(tb){
        return isTablePlacedAny(tb);
    }

    var rowsBreak = 0, tablesTouched = 0, cellsFixedTotal = 0, tablesStillOverset = 0;

    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stListB = allStoryTables(st);
        for (var t = 0; t < stListB.length; t++){
            var tb = stListB[t];
            tablesTouched++;

            // --- unmerge tall vertical body rowSpans (>=4 rows) so large blocks split cleanly across pages ----
            try {
                var bigSpans = [];
                for (var uc = 0; uc < tb.cells.length; uc++){
                    var ucl = tb.cells[uc];
                    try {
                        if (ucl.rowSpan >= 4 && ucl.parentRow.rowType == RowTypes.BODY_ROW && ucl.allGraphics.length === 0){
                            bigSpans.push(ucl);
                        }
                    } catch (eUS) {}
                }
                for (var bs = bigSpans.length - 1; bs >= 0; bs--){
                    try {
                        bigSpans[bs].unmerge();
                        try { bigSpans[bs].verticalJustification = VerticalJustification.TOP_ALIGN; } catch (eVJ) {}
                    } catch (eUM) {}
                }
            } catch (eBigSpan) {}

            // --- make body rows breakable so tables can split across pages ----
            try {
                var rows = tb.rows;
                for (var r = 0; r < rows.length; r++){
                    var row = rows[r];
                    try { row.autoGrow = true; } catch (eA) {}
                    try { row.heightType = RowHeightType.AT_LEAST; } catch (eHT) {}
                    try { if (row.minimumHeight > 6) row.minimumHeight = 6; } catch (eMH) {}
                    var isBody = true;
                    try { isBody = (row.rowType == RowTypes.BODY_ROW); } catch (eRT) {}
                    if (isBody){ try { row.keepWithNextRow = false; rowsBreak++; } catch (eK) {} }
                }
            } catch (eRows) {}

            var placed = isTablePlaced(tb);
            var usable = usableWidthFor(tb);

            // If table is still unplaced in overset story text, shrink any over-wide
            // columns to usable width so it can flow cleanly, and skip cell-overset
            // tuning until after reflow places the table onto pages.
            if (!placed){
                if (tblWidth(tb) > usable + 0.5 && tb.columns.length > 0){
                    var scU = usable / tblWidth(tb);
                    for (var cu = 0; cu < tb.columns.length; cu++){
                        try { tb.columns[cu].width = Math.max(COL_FLOOR, tb.columns[cu].width * scU); } catch (eU) {}
                    }
                    st.recompose();
                }
                continue;
            }

            // --- red-dot fix (no font change) --------------------------------
            //  Strategy: shrink an over-wide table to the column, tighten insets,
            //  then feed width to the columns that hold overset cells (spare width
            //  first, then from the widest column that has room). Throughout, we
            //  remember the column layout that produced the FEWEST overset cells
            //  and restore that at the end — so the fix keeps every partial win and
            //  is never worse than where it started. Font size is never touched.
            var before = osCount(tb);
            if (before > 0){
                var best = { os: before, w: snapWidths(tb) };

                // 1) if the table is wider than the column, take width off the
                //    widest columns (down to the floor) until it fits — this also
                //    stops the table crossing the side margin.
                var guardW = 0;
                while (tblWidth(tb) > usable + 0.5 && guardW < 400){
                    guardW++;
                    // Shrink only a column that has NO overset content, so the number
                    // columns (and any text column) are never starved to hide data.
                    // Prefer a non-needy column; fall back to the widest overall only
                    // if every column already holds overset content.
                    var needW = needyCols(tb);
                    var wc = -1, wcW = COL_FLOOR;
                    for (var c=0;c<tb.columns.length;c++){
                        if (isNeedy(needW, c)) continue;
                        if (tb.columns[c].width > wcW){ wcW = tb.columns[c].width; wc = c; }
                    }
                    if (wc < 0){   // all columns are needy -> shrink the widest overall
                        for (var c2=0;c2<tb.columns.length;c2++){ if (tb.columns[c2].width > wcW){ wcW = tb.columns[c2].width; wc = c2; } }
                    }
                    if (wc < 0) break;
                    var cut = Math.min(6, tb.columns[wc].width - COL_FLOOR);
                    if (cut <= 0.5) break;
                    try { tb.columns[wc].width -= cut; } catch (e) { break; }
                    st.recompose();
                }
                checkpoint(tb, best);

                // 2) tighten side insets to 2pt, then feed the needy columns.
                for (var c=0;c<tb.cells.length;c++){
                    try { if (tb.cells[c].leftInset  > 2) tb.cells[c].leftInset  = 2; } catch (e) {}
                    try { if (tb.cells[c].rightInset > 2) tb.cells[c].rightInset = 2; } catch (e) {}
                }
                st.recompose(); checkpoint(tb, best);

                var isSmallTable = (!isNestedTable(tb) && tb.columns.length <= 2);
                var exhausted1 = {}, wrapped1 = {};
                for (var pass=0; pass<400; pass++){
                    var need = needyCols(tb); if (need.length === 0) break;
                    var slack = isSmallTable ? 0 : (usable - tblWidth(tb));
                    var donor = -1, dLines1 = 0;
                    if (slack > 0.5){
                        var giveS = Math.min(6, slack);
                        var shS = giveS / need.length;
                        for (var i=0;i<need.length;i++){ try { tb.columns[need[i]].width += shS; } catch (e) {} }
                        st.recompose();
                    } else {
                        // Prefer non-needy donors that haven't wrapped extra lines yet;
                        // fall back to wrapped donors only if no non-wrapped donor remains.
                        var bestW1 = COL_FLOOR, bestWrap1 = COL_FLOOR, wrapCand1 = -1;
                        for (var c1=0; c1<tb.columns.length; c1++){
                            if (isNeedy(need, c1) || exhausted1[c1]) continue;
                            var w1 = tb.columns[c1].width;
                            if (!wrapped1[c1] && w1 > bestW1){ bestW1 = w1; donor = c1; }
                            else if (wrapped1[c1] && w1 > bestWrap1){ bestWrap1 = w1; wrapCand1 = c1; }
                        }
                        if (donor < 0) donor = wrapCand1;
                        if (donor < 0) break;
                        var room = tb.columns[donor].width - COL_FLOOR;
                        if (room <= 0.5) { exhausted1[donor] = true; continue; }
                        dLines1 = colLineCount(tb.columns[donor]);
                        var took1 = tryTake1(tb, st, donor, need, Math.min(4, room));
                        if (!took1 && room >= 1.5 && Math.min(4, room) > 2) took1 = tryTake1(tb, st, donor, need, 2);
                        if (!took1 && room >= 1) took1 = tryTake1(tb, st, donor, need, 1);
                        if (!took1 && room >= 0.5) took1 = tryTake1(tb, st, donor, need, 0.5);
                        if (!took1){
                            exhausted1[donor] = true;
                            continue;
                        }
                        if (!wrapped1[donor] && colLineCount(tb.columns[donor]) > dLines1){
                            // Remember that shrinking this donor wrapped lines; prefer other
                            // donors with spare room before shrinking this one further.
                            wrapped1[donor] = true;
                        }
                    }
                    checkpoint(tb, best);
                }

                // 3) still tight? drop side insets to 0 and feed once more.
                if (osCount(tb) > 0){
                    for (var c3=0;c3<tb.cells.length;c3++){
                        try { if (tb.cells[c3].leftInset  > 0) tb.cells[c3].leftInset  = 0; } catch (e) {}
                        try { if (tb.cells[c3].rightInset > 0) tb.cells[c3].rightInset = 0; } catch (e) {}
                    }
                    st.recompose(); checkpoint(tb, best);
                    var exhausted2 = {};
                    for (var pass2=0; pass2<400; pass2++){
                        var need2 = needyCols(tb); if (need2.length === 0) break;
                        var slack2 = isSmallTable ? 0 : (usable - tblWidth(tb));
                        var d2 = -1;
                        if (slack2 > 0.5){
                            var give2S = Math.min(6, slack2);
                            var sh2S = give2S / need2.length;
                            for (var j=0;j<need2.length;j++){ try { tb.columns[need2[j]].width += sh2S; } catch (e) {} }
                            st.recompose();
                        } else {
                            var bestW2 = COL_FLOOR;
                            for (var c2=0; c2<tb.columns.length; c2++){
                                if (isNeedy(need2, c2) || exhausted2[c2]) continue;
                                if (tb.columns[c2].width > bestW2){ bestW2 = tb.columns[c2].width; d2 = c2; }
                            }
                            if (d2 < 0) break;
                            var room2 = tb.columns[d2].width - COL_FLOOR;
                            if (room2 <= 0.5) { exhausted2[d2] = true; continue; }
                            var took2 = tryTake1(tb, st, d2, need2, Math.min(4, room2));
                            if (!took2 && room2 >= 1.5 && Math.min(4, room2) > 2) took2 = tryTake1(tb, st, d2, need2, 2);
                            if (!took2 && room2 >= 1) took2 = tryTake1(tb, st, d2, need2, 1);
                            if (!took2 && room2 >= 0.5) took2 = tryTake1(tb, st, d2, need2, 0.5);
                            if (!took2){
                                exhausted2[d2] = true;
                                continue;
                            }
                        }
                        checkpoint(tb, best);
                    }
                }

                // 4) settle on the best layout we saw (fewest overset cells).
                if (best.os < osCount(tb)){ restoreWidths(tb, best.w); st.recompose(); }
                var after = osCount(tb);
                cellsFixedTotal += (before - after);
                if (after > 0) tablesStillOverset++;
            }
        }
    }

    doc.viewPreferences.rulerOrigin = oldRuler;
    "ROWS_BREAKABLE=" + rowsBreak + "|TABLES=" + tablesTouched +
    "|CELLS_FIXED=" + cellsFixedTotal + "|TABLES_STILL_OVERSET=" + tablesStillOverset;
    '''
