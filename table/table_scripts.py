"""ExtendScript (InDesign JS) builders for table fitting; each returns the script text for app.DoScript."""

try:
    from table_scripts_extra import *
    from table_scripts_extra import _fast_js
except ImportError:
    from .table_scripts_extra import *
    from .table_scripts_extra import _fast_js


def _break_poem_tables_js():
    """ExtendScript for _break_poem_tables()."""
    return r'''
    var doc = app.activeDocument;
    var pageH = doc.documentPreferences.pageHeight;

    function textAreaH(tb){
        var th = pageH - 90;   // fallback (~default top+bottom)
        try {
            var pg = tb.storyOffset.parentTextFrames[0].parentPage;
            var mp = pg.marginPreferences;
            th = pageH - mp.top - mp.bottom;
        } catch (e) {}
        return th;
    }

    // Collect qualifying tables first (converting changes the story as we go).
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
                // Convert a single-cell table to flowing text when it is taller than
                // the text area OR its cell is overset -- the text then flows onto the
                // next page (the split the user wants), losslessly.
                var oset = false; try { oset = tb.cells[0].overflows; } catch (eO) {}
                if (tb.rows[0].height > textAreaH(tb) + 1 || oset) victims.push(tb);
            } catch (eT) {}
        }
    }

    var converted = 0;
    for (var v = 0; v < victims.length; v++){
        try { victims[v].convertToText("\t", "\r"); converted++; }
        catch (eC) {
            try { victims[v].convertToText(); converted++; } catch (eC2) {}
        }
    }
    "POEM_TABLES_BROKEN=" + converted;
    '''


def _fix_tables_and_breakable_js():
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
        try { if (tb.storyOffset.parentTextFrames.length > 0) return true; } catch (e) {}
        return false;
    }

    var rowsBreak = 0, tablesTouched = 0, cellsFixedTotal = 0, tablesStillOverset = 0;

    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            tablesTouched++;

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

                var isSmallTable = (tb.columns.length <= 2);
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


def _fix_vertical_js():
    """ExtendScript for _fix_vertical()."""
    return r'''
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN;
    var pageH = doc.documentPreferences.pageHeight;
    var pageW = doc.documentPreferences.pageWidth;
    var facing = doc.documentPreferences.facingPages;

    var CAP_PER_STORY = 40;   // if a story needs more pages than this, revert it
    var framesReset = 0, framesReverted = 0, pagesAdded = 0;

    function frameGeom(page) {
        var mp = page.marginPreferences;
        var top = mp.top, bottom = pageH - mp.bottom, left, right;
        if (facing && page.side == PageSideOptions.LEFT_HAND) { left = mp.right; right = pageW - mp.left; }
        else { left = mp.left; right = pageW - mp.right; }
        return [top, left, bottom, right];
    }
    function storyOverset(s){ var n=0; var cs=s.textContainers; for (var j=0;j<cs.length;j++){ if (cs[j].overflows) n++; } return n; }

    for (var si = 0; si < doc.stories.length; si++){
        var s = doc.stories[si];
        if (s.textContainers.length === 0) continue;

        // Overset in this story BEFORE we touch it. We will not let it end worse.
        var osBefore = storyOverset(s);

        // Collect this story's threaded body frames grown past their margin box
        // (how the injection forces an un-splittable block onto one page).
        var grown = [];   // {f, saved, box}
        var cont = s.textContainers;
        for (var c = 0; c < cont.length; c++){
            var fr = cont[c];
            if (fr.constructor.name !== "TextFrame") continue;
            var threaded = false;
            try { if (fr.previousTextFrame !== null) threaded = true; } catch (ep) {}
            try { if (fr.nextTextFrame     !== null) threaded = true; } catch (en) {}
            if (!threaded) continue;
            var pg = null; try { pg = fr.parentPage; } catch (e) {}
            if (!pg) continue;
            var box = frameGeom(pg), gb;
            try { gb = fr.geometricBounds; } catch (e) { continue; }
            if (gb[2] > box[2] + 2 || gb[3] > box[3] + 2 || gb[0] < box[0] - 2 || gb[1] < box[1] - 2){
                grown.push({ f: fr, saved: gb, box: box });
            }
        }

        // Reset grown frames to their margin box so their content re-breaks.
        for (var g = 0; g < grown.length; g++){
            try { grown[g].f.geometricBounds = grown[g].box; } catch (e) {}
        }
        if (grown.length > 0) s.recompose();

        // Nothing to place and nothing was grown -> leave this story alone.
        if (grown.length === 0 && !s.textContainers[s.textContainers.length - 1].overflows) continue;

        // Reflow: add full-margin pages until the story is placed, within a
        // budget. Record added pages so we can undo cleanly.
        var addedPages = [];
        var lastFrame = s.textContainers[s.textContainers.length - 1];
        var jam = false, guard = 0;
        while (lastFrame.constructor.name === "TextFrame" && lastFrame.overflows){
            guard++;
            if (guard > CAP_PER_STORY){ jam = true; break; }          // runaway / limp
            var np = doc.pages.add();
            var nf = np.textFrames.add();
            nf.geometricBounds = frameGeom(np);
            lastFrame.nextTextFrame = nf;
            addedPages.push(np);
            lastFrame = nf;
            s.recompose();
            if (nf.characters.length === 0 && nf.tables.length === 0 && nf.overflows){ jam = true; break; }  // un-splittable / limping unit
        }

        // Undo the story's changes if it jammed / ran away, OR if we somehow
        // ended with MORE overset than we started with (never hide text).
        var mustRevert = jam || (storyOverset(s) > osBefore);
        if (mustRevert){
            for (var a = addedPages.length - 1; a >= 0; a--){
                try {
                    var pg2 = addedPages[a];
                    for (var f = pg2.textFrames.length - 1; f >= 0; f--){ try { pg2.textFrames[f].remove(); } catch (e) {} }
                    pg2.remove();
                } catch (e) {}
            }
            for (var g2 = 0; g2 < grown.length; g2++){
                try { grown[g2].f.geometricBounds = grown[g2].saved; } catch (e) {}
            }
            s.recompose();
            framesReverted += grown.length;
        } else {
            framesReset += grown.length;
            pagesAdded += addedPages.length;
        }
    }

    // FINAL PASS — place any text still overset (e.g. the width fixes made a
    // story a little taller). Pure page-adding, no frame resets, with strict
    // limp detection and a hard total budget so it can NEVER run away: if a
    // fresh full-page frame cannot even take 5 characters, the next unit is
    // un-splittable, so we stop that story and leave it rather than balloon.
    var TOTAL_CAP = 60;
    var tailPages = 0;
    for (var ti = 0; ti < doc.stories.length; ti++){
        var s2 = doc.stories[ti];
        if (s2.textContainers.length === 0) continue;
        s2.recompose();
        var lf2 = s2.textContainers[s2.textContainers.length - 1];
        while (lf2.constructor.name === "TextFrame" && lf2.overflows && tailPages < TOTAL_CAP){
            var np2 = doc.pages.add();
            var nf2 = np2.textFrames.add();
            nf2.geometricBounds = frameGeom(np2);
            lf2.nextTextFrame = nf2;
            lf2 = nf2;
            tailPages++;
            s2.recompose();
            if (nf2.overflows && nf2.characters.length === 0 && nf2.tables.length === 0) break;   // un-splittable -> stop this story
        }
    }
    pagesAdded += tailPages;

    doc.viewPreferences.rulerOrigin = oldRuler;

    var oversetLeft = 0;
    for (var q = 0; q < doc.stories.length; q++){
        var cs = doc.stories[q].textContainers;
        for (var j = 0; j < cs.length; j++){ if (cs[j].overflows) oversetLeft++; }
    }
    "FRAMES_RESET=" + framesReset + "|FRAMES_REVERTED=" + framesReverted +
    "|PAGES_ADDED=" + pagesAdded + "|TAIL_PAGES=" + tailPages + "|OVERSET_FRAMES=" + oversetLeft;
    '''


def _align_autogrow_cells_js():
    """ExtendScript for _align_autogrow_cells()."""
    return _fast_js(r'''
    var doc = app.activeDocument;
    var J = Justification;
    function isJust(j){ return j==J.LEFT_JUSTIFIED || j==J.RIGHT_JUSTIFIED || j==J.CENTER_JUSTIFIED || j==J.FULLY_JUSTIFIED; }
    // Ensure body_text does not keep all lines together so multi-page tables/flow never jam.
    try {
        var bSty = doc.paragraphStyles.itemByName("body_text");
        if (bSty && bSty.isValid){
            try { bSty.keepLinesTogether = false; } catch (eB1) {}
            try { bSty.keepAllLinesTogether = false; } catch (eB2) {}
            try { bSty.keepFirstAndLastLines = false; } catch (eB3) {}
            try { bSty.hyphenation = true; } catch (eB4) {}
            try { bSty.hyphenateAfterFirst = 3; } catch (eB5) {}
            try { bSty.hyphenateBeforeLast = 3; } catch (eB6) {}
            try { bSty.minimumHyphenatedWordLength = 6; } catch (eB7) {}
            try { bSty.hyphenationZone = 0; } catch (eB8) {}
        }
    } catch (eBS) {}
    var touched = 0;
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
                if (hasImg) continue;                      // leave image tables alone

                var batchedP = false;
                try {
                    var pe = tb.cells.everyItem().paragraphs.everyItem();
                    pe.hyphenation = true;
                    pe.hyphenateCapitalizedWords = true;
                    pe.hyphenateAfterFirst = 3;
                    pe.hyphenateBeforeLast = 3;
                    pe.minimumHyphenatedWordLength = 6;
                    pe.hyphenationZone = 0;
                    pe.hyphenateLastWord = true;
                    pe.keepLinesTogether = false;
                    pe.keepAllLinesTogether = false;
                    pe.keepFirstAndLastLines = false;
                    pe.rightIndent = 0;
                    var jArr = pe.justification;
                    var anyJ = false;
                    if (jArr && jArr.length){
                        for (var ji = 0; ji < jArr.length; ji++){
                            if (isJust(jArr[ji])){ anyJ = true; break; }
                        }
                    }
                    if (anyJ) pe.justification = J.LEFT_ALIGN;
                    batchedP = true;
                } catch (eBatP) {}
                if (!batchedP){
                    for (var c = 0; c < tb.cells.length; c++){
                        var cell = tb.cells[c];
                        try {
                            var ps = cell.paragraphs;
                            for (var p = 0; p < ps.length; p++){
                                var pp = ps[p];
                                try { pp.hyphenation = true; } catch (e1) {}
                                try { pp.hyphenateCapitalizedWords = true; } catch (e2) {}
                                try { pp.hyphenateAfterFirst = 3; } catch (e3) {}
                                try { pp.hyphenateBeforeLast = 3; } catch (e4) {}
                                try { pp.minimumHyphenatedWordLength = 6; } catch (e5) {}
                                try { pp.hyphenationZone = 0; } catch (e5b) {}
                                try { pp.hyphenateLastWord = true; } catch (e5c) {}
                                try { pp.keepLinesTogether = false; } catch (e5k1) {}
                                try { pp.keepAllLinesTogether = false; } catch (e5k2) {}
                                try { pp.keepFirstAndLastLines = false; } catch (e5k3) {}
                                try { pp.rightIndent = 0; } catch (e5d) {}
                                try { if (isJust(pp.justification)) pp.justification = J.LEFT_ALIGN; } catch (e6) {}
                            }
                        } catch (eC) {}
                    }
                }
                try {
                    var re = tb.rows.everyItem();
                    re.autoGrow = true;
                    re.heightType = RowHeightType.AT_LEAST;
                } catch (eBatR) {
                    for (var r = 0; r < tb.rows.length; r++){
                        try { tb.rows[r].autoGrow = true; } catch (eR) {}
                        try { tb.rows[r].heightType = RowHeightType.AT_LEAST; } catch (eRT) {}
                    }
                }
                touched++;
            } catch (eT) {}
        }
    }
    __res = "CELLS_ALIGNED=" + touched;
    ''')


def _hyphenate_overset_cells_js():
    """ExtendScript for _hyphenate_overset_cells(): column-width redistribution + hyphenation (no row-height bloat or font change)."""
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
            if (leftover > 4){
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


def _fix_overset_cells_quick_js():
    """Fast post-layout table cell overset guard for Step 4 export.

    Scans placed text tables via batched everyItem().overflows (<0.5s when clean)
    and fixes only tables with overflowing cells using width rebalancing, soft
    hyphenation, spacing cleanup, and inset/tracking/size fallback.
    """
    return _fast_js(r'''
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;
    var COL_FLOOR = 14, EMPTY_FLOOR = 6;
    var SHY = String.fromCharCode(173);
    var reLetter = /[A-Za-z\u00C0-\u024F]/;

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
            try { var mw = marginWidth(tf.parentPage); if (mw > 0 && w > mw) w = mw; } catch (eMW) {}
        } catch (eT) {}
        return (!w || w <= 0) ? 324 : w;
    }
    function isTablePlaced(tb){ try { return (tb.storyOffset.parentTextFrames.length > 0); } catch (e) { return false; } }
    function hasAnyImg(tb){
        try {
            var gArr = tb.cells.everyItem().allGraphics;
            if (gArr && gArr.length){
                for (var i = 0; i < gArr.length; i++){ if (gArr[i] && gArr[i].length > 0) return true; }
                return false;
            }
        } catch (eGA) {}
        for (var c0 = 0; c0 < tb.cells.length; c0++){ try { if (tb.cells[c0].allGraphics.length > 0) return true; } catch (eH) {} }
        return false;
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
        var n2 = 0;
        for (var c = 0; c < tb.cells.length; c++){ try { if (tb.cells[c].overflows) n2++; } catch (e) {} }
        return n2;
    }
    function tblWidth(tb){ var w = 0; for (var c = 0; c < tb.columns.length; c++) w += tb.columns[c].width; return w; }
    function colIsOverset(col){
        try { var cs = col.cells; for (var k = 0; k < cs.length; k++){ try { if (cs[k].overflows) return true; } catch (e) {} } } catch (e2) {}
        return false;
    }
    function colHasContent(col){
        try {
            var cs = col.cells;
            for (var k = 0; k < cs.length; k++){
                var raw = "";
                try { raw = cs[k].texts[0].contents; } catch (eT) {}
                if (raw && raw.constructor === Array) raw = raw.join("");
                if (String(raw).replace(/[\s\u00a0\u2028\r\n]/g, "").length > 0) return true;
            }
        } catch (e) {}
        return false;
    }
    function needyCols(tb){
        var a = [];
        for (var ci = 0; ci < tb.columns.length; ci++){ if (colIsOverset(tb.columns[ci])) a.push(ci); }
        return a;
    }
    function isInArr(arr, idx){ for (var i = 0; i < arr.length; i++) if (arr[i] === idx) return true; return false; }
    function snapWidths(tb){ var a = []; for (var c = 0; c < tb.columns.length; c++) a.push(tb.columns[c].width); return a; }
    function restoreWidths(tb, a){ for (var c = 0; c < tb.columns.length && c < a.length; c++){ try { tb.columns[c].width = a[c]; } catch (e) {} } }
    function colLineCountH(col){
        var ln = 0;
        try { var cs = col.cells; for (var k = 0; k < cs.length; k++){ try { ln += cs[k].lines.length; } catch (e) {} } } catch (e2) {}
        return ln;
    }
    function fitTableWithinUsable(tb, st){
        var usable = usableWidthFor(tb), guard = 0;
        while (tblWidth(tb) > usable + 0.5 && guard < 200){
            guard++;
            var needF = needyCols(tb), wc = -1, wcW = COL_FLOOR;
            for (var c = 0; c < tb.columns.length; c++){ if (!isInArr(needF, c) && tb.columns[c].width > wcW){ wcW = tb.columns[c].width; wc = c; } }
            if (wc < 0){ for (var c2 = 0; c2 < tb.columns.length; c2++){ if (tb.columns[c2].width > wcW){ wcW = tb.columns[c2].width; wc = c2; } } }
            if (wc < 0) break;
            var cut = Math.min(tblWidth(tb) - usable, Math.min(6, tb.columns[wc].width - COL_FLOOR));
            if (cut <= 0.25) break;
            try { tb.columns[wc].width -= cut; st.recompose(); } catch (e) { break; }
        }
    }
    function tryStealFromDonor(tb, st, donorIdx, need, amount){
        var beforeOs = fastOsCount(tb), snap = snapWidths(tb), share = amount / need.length;
        try {
            tb.columns[donorIdx].width -= amount;
            for (var j = 0; j < need.length; j++) tb.columns[need[j]].width += share;
        } catch (eMv) { restoreWidths(tb, snap); return false; }
        try { st.recompose(); } catch (eRM) {}
        if (fastOsCount(tb) > beforeOs || colIsOverset(tb.columns[donorIdx])){
            restoreWidths(tb, snap); try { st.recompose(); } catch (eRB) {}
            return false;
        }
        return true;
    }
    function rebalanceTableCols(tb, st, maxPasses){
        fitTableWithinUsable(tb, st);
        var usable = usableWidthFor(tb), exhausted = {}, wrapped = {};
        for (var pass = 0; pass < maxPasses; pass++){
            var need = needyCols(tb);
            if (need.length === 0) break;
            var slack = usable - tblWidth(tb);
            if (slack > 0.5 && tb.columns.length > 1){
                var shareS = Math.min(6, slack) / need.length;
                for (var i = 0; i < need.length; i++){ try { tb.columns[need[i]].width += shareS; } catch (eS) {} }
                try { st.recompose(); } catch (eRS) {}
                continue;
            }
            var donorIdx = -1, donorFloor = COL_FLOOR, bestW = 0;
            var wrapIdx = -1, wrapFloor = COL_FLOOR, bestWrapW = 0;
            for (var ci = 0; ci < tb.columns.length; ci++){
                if (isInArr(need, ci) || exhausted[ci]) continue;
                var emptyCol = !colHasContent(tb.columns[ci]);
                var fl = emptyCol ? EMPTY_FLOOR : COL_FLOOR;
                var w = tb.columns[ci].width;
                if (w - fl <= 0.5) continue;
                var score = emptyCol ? (w + 1000) : w;
                if (!wrapped[ci]){ if (score > bestW){ bestW = score; donorIdx = ci; donorFloor = fl; } }
                else { if (score > bestWrapW){ bestWrapW = score; wrapIdx = ci; wrapFloor = fl; } }
            }
            if (donorIdx < 0){ donorIdx = wrapIdx; donorFloor = wrapFloor; }
            if (donorIdx < 0) break;
            var dLinesBefore = colLineCountH(tb.columns[donorIdx]);
            var room = tb.columns[donorIdx].width - donorFloor;
            var steal6 = Math.min(6, room);
            var ok = tryStealFromDonor(tb, st, donorIdx, need, steal6);
            if (!ok && room >= 1.5 && steal6 > 2) ok = tryStealFromDonor(tb, st, donorIdx, need, Math.min(2, room));
            if (!ok && room >= 1 && steal6 > 1) ok = tryStealFromDonor(tb, st, donorIdx, need, 1);
            if (!ok && room >= 0.5 && steal6 > 0.5) ok = tryStealFromDonor(tb, st, donorIdx, need, 0.5);
            if (!ok) exhausted[donorIdx] = true;
            else if (!wrapped[donorIdx] && colLineCountH(tb.columns[donorIdx]) > dLinesBefore) wrapped[donorIdx] = true;
        }
    }
    function chunkAlpha34(core){
        var n = core.length; if (n < 6) return core;
        var out = "", i = 0;
        while (i < n){
            var rem = n - i;
            if (rem <= 4){ out += core.slice(i); break; }
            var step = (rem === 8) ? 4 : 3;
            if (rem - step < 3) step = rem - 3;
            out += core.slice(i, i + step) + SHY; i += step;
        }
        return out;
    }
    function addSoftHyphens34(txt){ return txt.split(SHY).join("").replace(/[A-Za-z\u00C0-\u024F]+/g, chunkAlpha34); }
    function prepCell(cell){
        var ps = cell.paragraphs;
        for (var p = 0; p < ps.length; p++){
            var pp = ps[p];
            try { pp.hyphenation = true; pp.hyphenateCapitalizedWords = true; pp.hyphenateAfterFirst = 3; pp.hyphenateBeforeLast = 3; pp.minimumHyphenatedWordLength = 6; pp.hyphenationZone = 0; pp.hyphenateLadderLimit = 0; pp.hyphenateLastWord = true; } catch (e1) {}
            try { pp.keepLinesTogether = false; pp.keepAllLinesTogether = false; pp.keepFirstAndLastLines = false; } catch (e2) {}
            try { pp.firstLineIndent = 0; pp.leftIndent = 0; pp.rightIndent = 0; pp.spaceBefore = 0; pp.spaceAfter = 0; } catch (e3) {}
        }
        try { cell.texts[0].noBreak = false; cell.clipContentToCell = false; } catch (e4) {}
        try {
            var chs = cell.characters;
            for (var ci = chs.length - 1; ci >= 0; ci--){ try { if (chs[ci].contents === "\u00a0") chs[ci].contents = " "; } catch (eNB) {} }
        } catch (eC) {}
    }
    function hyphenateCell(cell, minWordLen){
        try {
            var words = cell.words;
            for (var w = words.length - 1; w >= 0; w--){
                try {
                    var word = words[w], txt = word.contents;
                    if (typeof txt != "string" || !reLetter.test(txt)) continue;
                    var clean = txt.split(SHY).join("");
                    if (clean.length < minWordLen) continue;
                    var out = addSoftHyphens34(clean);
                    if (out !== txt) word.contents = out;
                } catch (eW) {}
            }
        } catch (eWs) {}
    }

    function normalizeTableMarginIndent(tb){
        try {
            var usable = usableWidthFor(tb), tw = tblWidth(tb), tpara = tb.storyOffset.paragraphs[0];
            try { tpara.firstLineIndent = 0; tpara.rightIndent = 0; tpara.justification = Justification.LEFT_ALIGN; } catch (eJ) {}
            var leftover = usable - tw;
            if (leftover > 4){
                var curLI = 0; try { curLI = tpara.leftIndent; } catch (eC) {}
                if (curLI <= 0.1 || curLI + tw > usable + 0.25){ try { tpara.leftIndent = leftover / 2; } catch (eL) {} }
            } else { try { tpara.leftIndent = 0; } catch (eL0) {} }
        } catch (eP) {}
    }

    var before = 0, after = 0, tblFixed = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stTables = null;
        try { stTables = st.tables; } catch (eT0) { continue; }
        if (!stTables || stTables.length === 0) continue;
        for (var t = 0; t < stTables.length; t++){
            var tb = stTables[t];
            if (!isTablePlaced(tb) || hasAnyImg(tb)) continue;
            var os0 = fastOsCount(tb);
            if (os0 === 0) continue;
            before += os0;
            tblFixed++;
            try {
                var re = tb.rows.everyItem();
                re.autoGrow = true; re.heightType = RowHeightType.AT_LEAST; re.minimumHeight = 3;
            } catch (eR) {}
            for (var ci = 0; ci < tb.cells.length; ci++){
                var c = tb.cells[ci];
                prepCell(c);
                try { if (c.overflows){ c.topInset = 1; c.bottomInset = 1; c.leftInset = 1; c.rightInset = 1; hyphenateCell(c, 5); } } catch (eC1) {}
            }
            try { st.recompose(); } catch (eRec1) {}
            if (fastOsCount(tb) > 0) rebalanceTableCols(tb, st, 80);
            if (fastOsCount(tb) > 0){
                for (var ci2 = 0; ci2 < tb.cells.length; ci2++){
                    var c2 = tb.cells[ci2];
                    try {
                        hyphenateCell(c2, 6);
                        if (c2.overflows){ c2.leftInset = 0; c2.rightInset = 0; c2.topInset = 0.5; c2.bottomInset = 0.5; }
                    } catch (eC2) {}
                }
                try { st.recompose(); } catch (eRec2) {}
                if (fastOsCount(tb) > 0) rebalanceTableCols(tb, st, 80);
            }
            var trSteps = [0, -15];
            for (var ts = 0; ts < trSteps.length && fastOsCount(tb) > 0; ts++){
                for (var ci3 = 0; ci3 < tb.cells.length; ci3++){ try { tb.cells[ci3].texts[0].tracking = trSteps[ts]; } catch (eT3) {} }
                try { st.recompose(); } catch (eRec3) {}
                if (fastOsCount(tb) > 0) rebalanceTableCols(tb, st, 80);
            }
            if (fastOsCount(tb) > 0){
                for (var ci4 = 0; ci4 < tb.cells.length; ci4++){
                    var c4 = tb.cells[ci4];
                    try {
                        if (!c4.overflows) continue;
                        c4.topInset = 0; c4.bottomInset = 0; c4.leftInset = 0; c4.rightInset = 0;
                        c4.texts[0].leading = 10.8;
                    } catch (eC4) {}
                }
                try { st.recompose(); } catch (eRec4) {}
                if (fastOsCount(tb) > 0) rebalanceTableCols(tb, st, 80);
                var szSteps = [9.0, 8.5, 8.0];
                for (var si = 0; si < szSteps.length && fastOsCount(tb) > 0; si++){
                    for (var ci5 = 0; ci5 < tb.cells.length; ci5++){
                        var c5 = tb.cells[ci5];
                        try { if (c5.overflows){ c5.texts[0].pointSize = szSteps[si]; c5.texts[0].leading = szSteps[si] + 1.5; } } catch (eC5) {}
                    }
                    try { st.recompose(); } catch (eRec5) {}
                }
            }
            normalizeTableMarginIndent(tb);
            after += fastOsCount(tb);
        }
    }
    doc.viewPreferences.rulerOrigin = oldRuler;
    __res = "OVERSET_BEFORE=" + before + " OVERSET_AFTER=" + after + " OVERSET_FIXED=" + (before - after) + " TABLES=" + tblFixed;
    ''')

def _stack_align_js_body():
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
                var maxDiff = (samePage || directlyAdjacent) ? 115 : 85;
                if (candMaxTw > candMinUs * 0.86 || (candMaxTw - candMinTw) > maxDiff) break;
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
            if (groupTargetTw <= grpMinUsable * 0.86 && groupTargetTw <= grpMinUsable - 12){
                for (var g2b = 0; g2b < grp.length; g2b++){
                    var nc2 = snapW[g2b].length;
                    var sumRow = 0;
                    for (var c9b = 0; c9b < nc2; c9b++) sumRow += targetRows[g2b][c9b];
                    var padLast = groupTargetTw - sumRow;
                    if (padLast > 0.1) targetRows[g2b][nc2 - 1] += padLast;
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
                        var ownLI = (usOwn - twOwn > 4) ? ((usOwn - twOwn) / 2) : 0;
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


def _align_table_stacks_js():
    """Fast ExtendScript pass to align stacked tables on their final paginated pages."""
    return _fast_js(r'''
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
    ''' + _stack_align_js_body() + r'''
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
                if (leftover > 4){
                    try { tpara.leftIndent = leftover / 2; aligned++; } catch (eLI) {}
                } else {
                    try { tpara.leftIndent = 0; } catch (eLI0) {}
                }
                if (leftover > 16 && fastOsCount(tb) === 0 && tb.columns.length >= 2){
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


def _center_narrow_tables_js():
    """ExtendScript for _center_narrow_tables()."""
    return _fast_js(r'''
    var doc = app.activeDocument;
    var oldRuler = doc.viewPreferences.rulerOrigin;
    doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;
    var facing = doc.documentPreferences.facingPages;
    var MIN_SPACE = 12;   // only centre when at least this much empty space remains

    // Gap above and below each table, matched to the body paragraph gap
    // (spaceBefore + spaceAfter) so a table is separated like two paragraphs.
    var TABLE_GAP = 4.5;
    try { var _bs = doc.paragraphStyles.itemByName("body_text"); if (_bs.isValid) TABLE_GAP = _bs.spaceBefore + _bs.spaceAfter; } catch (eGap) {}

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
        } catch (eT) {}
        if (!w || w <= 0){ try { w = marginWidth(tb.storyOffset.parentTextFrames[0].parentPage); } catch (eP) {} }
        if (!w || w <= 0) w = 324;
        return w;
    }
    function tblWidth(tb){ var w = 0; try { for (var c=0;c<tb.columns.length;c++) w += tb.columns[c].width; } catch (eTW) { return 0; } return w; }
    function osCount(tb){ var n = 0; try { for (var c=0;c<tb.cells.length;c++){ if (tb.cells[c].overflows) n++; } } catch (eOC) { return 999; } return n; }
    ''' + _stack_align_js_body() + r'''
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
                if (nLns > 1){ lockCol = true; break; }
                if (nLns === 1){
                    var rw = lineRenderedWidth(cl.lines[0]);
                    if (rw < 0){ lockCol = true; break; }
                    var li = 2, ri = 2;
                    try { li = cl.leftInset; } catch (eLI) {}
                    try { ri = cl.rightInset; } catch (eRI) {}
                    var need = rw + li + ri + 8;
                    if (need > maxNeed) maxNeed = need;
                }
            }
            if (lockCol) continue;
            if (!hasNonEmpty){
                targetW[ci] = Math.min(origW[ci], 14);
            } else if (maxNeed > 0){
                var candW = Math.max(16, Math.ceil(maxNeed));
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
        if (((oldTw - newTw <= 4) && !(maxColGain >= 10 && newTw <= oldTw + 0.5)) || usable - newTw <= 4) return null;

        for (var c3 = 0; c3 < nCols; c3++){
            try { tb.columns[c3].width = targetW[c3]; } catch (eW) {}
        }
        return { tb: tb, origW: origW, prevLines: prevLines, checkCells: checkCells };
        } catch (ePSS) { return null; }
    }

    function planWrapLongSentences(tb, usable, wrapFrac){
        try {
        if (tb.columns.length < 2) return null;
        if (osCount(tb) > 0) return null;
        var curTw = tblWidth(tb);
        if (curTw <= usable * 0.72) return null;
        var wf = wrapFrac || 0.62;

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
        if (curTw - newTw < 14 || newTw > usable * 0.85){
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
                var usable0 = usableWidthFor(tb0);
                var pgName0 = "";
                try {
                    var _pg0 = tb0.storyOffset.parentTextFrames[0].parentPage;
                    if (_pg0 && _pg0.isValid) pgName0 = String(_pg0.name);
                    var _mw0 = marginWidth(_pg0);
                    if (_mw0 > 0 && usable0 > _mw0) usable0 = _mw0;
                } catch (eMW) {}
                metaList.push({ tb: tb0, usable: usable0, pageName: pgName0 });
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
        var failedWrap = runWrapPass(metaList, 0.62);
        if (failedWrap.length > 0) runWrapPass(failedWrap, 0.72);

        // Phase 3: normalize paragraph spacing/indents, center individual narrow tables, and record stackable candidates
        var stGroupList = [];
        for (var m3 = 0; m3 < metaList.length; m3++){
            var tb = metaList[m3].tb;
            var usable = metaList[m3].usable;
            var pgName = metaList[m3].pageName;
            try {
                try {
                    var _pgCur = tb.storyOffset.parentTextFrames[0].parentPage;
                    if (_pgCur && _pgCur.isValid) pgName = String(_pgCur.name);
                } catch (ePg) {}
                var tw = tblWidth(tb);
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
                if (leftover > 4) {
                    try { tpara.leftIndent = leftover / 2; centered++; } catch (eI) {}
                } else {
                    try { tpara.leftIndent = 0; } catch (eI0) {}
                }
                if (leftover > 16 && osCount(tb) === 0 && tb.columns.length >= 2) {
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
