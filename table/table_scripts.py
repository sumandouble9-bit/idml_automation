"""ExtendScript (InDesign JS) builders for table fitting; each returns the script text for app.DoScript."""

try:
    from table_scripts_extra import *
except ImportError:
    from .table_scripts_extra import *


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
    return r'''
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
                var hasImg = false;
                for (var c0 = 0; c0 < tb.cells.length && !hasImg; c0++){
                    try { if (tb.cells[c0].allGraphics.length > 0) hasImg = true; } catch (eH) {}
                }
                if (hasImg) continue;                      // leave image tables alone

                for (var c = 0; c < tb.cells.length; c++){
                    var cell = tb.cells[c];
                    try {
                        var ps = cell.paragraphs;
                        for (var p = 0; p < ps.length; p++){
                            var pp = ps[p];
                            // Hyphenate long cell words so they fit in a narrow column
                            // WITHOUT stealing width from the number columns (which
                            // would hide the data). Left-align so justified text does
                            // not spread words apart.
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
                for (var r = 0; r < tb.rows.length; r++){
                    try { tb.rows[r].autoGrow = true; } catch (eR) {}
                    try { tb.rows[r].heightType = RowHeightType.AT_LEAST; } catch (eRT) {}
                }
                touched++;
            } catch (eT) {}
        }
    }
    "CELLS_ALIGNED=" + touched;
    '''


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
                try { tpara.leftIndent = leftover / 2; } catch (eL) {}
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
                    if (rc.leftInset > 0) { rc.leftInset = 0; zeroed = true; }
                    if (rc.rightInset > 0) { rc.rightInset = 0; zeroed = true; }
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

def _center_narrow_tables_js():
    """ExtendScript for _center_narrow_tables()."""
    return r'''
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
    function tblWidth(tb){ var w = 0; for (var c=0;c<tb.columns.length;c++) w += tb.columns[c].width; return w; }
    function osCount(tb){ var n = 0; for (var c=0;c<tb.cells.length;c++){ if (tb.cells[c].overflows) n++; } return n; }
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
    // Tighten columns that hold only single-line or empty cells with unused
    // right-side slack so over-stretched tables can be centered cleanly.
    // Never runs if any cell is already overset, and immediately rolls back
    // if recomposition introduces any overset or extra line wrap.
    function shrinkSlackColumnsForCenter(tb, st, usable){
        if (tb.columns.length < 2) return;
        if (osCount(tb) > 0) return;

        var nCols = tb.columns.length;
        var origW = [];
        var targetW = [];
        for (var c = 0; c < nCols; c++){
            var cw = tb.columns[c].width;
            origW.push(cw);
            targetW.push(cw);
        }

        var prevLines = [];
        for (var k = 0; k < tb.cells.length; k++){
            var lc = 0;
            try { lc = tb.cells[k].lines.length; } catch (eL) { return; }
            prevLines.push(lc);
        }

        var spanned = [];
        for (var ci = 0; ci < nCols; ci++){
            var colCells;
            try { colCells = tb.columns[ci].cells; } catch (eC) { continue; }
            var lockCol = false;
            var hasNonEmpty = false;
            var maxNeed = 0;
            for (var j = 0; j < colCells.length; j++){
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

        // Ensure column-spanning header/title cells still fit on one line without wrapping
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
                for (var x2 = cs; x2 < cs + spanLen && deficit > 0.5; x2++){
                    var cap = origW[x2] - targetW[x2];
                    if (cap > 0){
                        var add = Math.min(cap, deficit);
                        targetW[x2] += add;
                        deficit -= add;
                    }
                }
            }
        }

        var newTw = 0, oldTw = 0;
        for (var c2 = 0; c2 < nCols; c2++){ oldTw += origW[c2]; newTw += targetW[c2]; }
        if (oldTw - newTw <= 4 || usable - newTw <= 4) return;

        for (var c3 = 0; c3 < nCols; c3++){
            try { tb.columns[c3].width = targetW[c3]; } catch (eW) {}
        }
        st.recompose();

        var bad = (osCount(tb) > 0);
        if (!bad){
            for (var k2 = 0; k2 < tb.cells.length; k2++){
                try {
                    if (tb.cells[k2].lines.length > prevLines[k2]){ bad = true; break; }
                } catch (eChk) { bad = true; break; }
            }
        }
        if (bad){
            for (var c4 = 0; c4 < nCols; c4++){
                try { tb.columns[c4].width = origW[c4]; } catch (eRst) {}
            }
            st.recompose();
        }
    }

    var centered = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                // skip image tables (positioned by the image layout pass)
                var hasImg = false;
                for (var c0 = 0; c0 < tb.cells.length && !hasImg; c0++){
                    try { if (tb.cells[c0].allGraphics.length > 0) hasImg = true; } catch (eH) {}
                }
                if (hasImg) continue;

                var usable = usableWidthFor(tb);
                // Never allow more usable width than the page MARGIN box. The frame
                // may have been grown wider than the margin by the reflow jam-escape;
                // centring against that would push the table past the margin. Capping
                // to the margin keeps every table inside the text area (all files).
                try {
                    var _pg = tb.storyOffset.parentTextFrames[0].parentPage;
                    var _mw = marginWidth(_pg);
                    if (_mw > 0 && usable > _mw) usable = _mw;
                } catch (eMW) {}
                shrinkSlackColumnsForCenter(tb, st, usable);
                var tw = tblWidth(tb);
                var leftover = usable - tw;

                // Always normalise the table paragraph's indents. A table anchored in
                // a styled paragraph (e.g. quotes_normal) inherits that paragraph's
                // left indent, which shifts the whole table right and pushes a
                // full-width table past the margin. Clear it, then centre only if the
                // table is genuinely narrower than the column.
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
            } catch (eTbl) {}
        }
    }
    doc.viewPreferences.rulerOrigin = oldRuler;
    "TABLES_CENTERED=" + centered;
    '''
