"""ExtendScript builders for poem/single-cell table text-flow and vertical reflow."""

try:
    from table_script_base import BaseTableScript
except ImportError:
    from .table_script_base import BaseTableScript


class TableFlowScript(BaseTableScript):
    """Builds ExtendScript passes for breaking tall single-cell tables and reflowing vertical frames."""

    def build_split_multicolumn_list_rows(self) -> str:
        """ExtendScript: split 1-row 2..4-col list tables into per-item breakable rows."""
        return self.fast_wrap(r'''
    var doc = app.activeDocument;
    function nonWsStr(s){ return String(s || "").replace(/[\s\r\n\u00a0\ufeff\u2028]+/g, ""); }
    function nonWsLen(obj){ try { return nonWsStr(obj.contents).length; } catch (e) { return 0; } }
    function hasAnyGraphic(tb){
        for (var c = 0; c < tb.cells.length; c++){
            try { if (tb.cells[c].allGraphics.length > 0) return true; } catch (eG) {}
        }
        return false;
    }
    function isFlatTextCell(cl){
        try { if (cl.tables.length > 0) return false; } catch (eNT) {}
        return true;
    }
    var tablesSplit = 0, rowsAdded = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        for (var t = 0; t < st.tables.length; t++){
            var tb = st.tables[t];
            try {
                if (tb.rows.length !== 1) continue;
                var nCols = tb.columns.length;
                if (nCols < 2 || nCols > 4) continue;
                if (hasAnyGraphic(tb)) continue;
                var r0 = tb.rows[0];
                if (r0.cells.length !== nCols) continue;
                var flatOk = true;
                var nonEmptyCols = 0, maxParas = 0, totalCharsBefore = 0;
                var colParaLists = [];
                for (var ci = 0; ci < nCols; ci++){
                    var cl = r0.cells[ci];
                    if (!isFlatTextCell(cl)){ flatOk = false; break; }
                    totalCharsBefore += nonWsLen(cl);
                    var plist = [];
                    var ps = cl.paragraphs;
                    for (var pi = 0; pi < ps.length; pi++){
                        if (nonWsLen(ps[pi]) > 0) plist.push(pi);
                    }
                    colParaLists.push(plist);
                    if (plist.length > 0) nonEmptyCols++;
                    if (plist.length > maxParas) maxParas = plist.length;
                }
                if (!flatOk || nonEmptyCols < 2 || maxParas < 5) continue;
                var r0H = 0; try { r0H = r0.height; } catch (eRH) {}
                var anyOset = false;
                for (var ci2 = 0; ci2 < nCols; ci2++){ try { if (r0.cells[ci2].overflows) anyOset = true; } catch (eO) {} }
                if (r0H <= 90 && maxParas < 8 && !anyOset) continue;

                var cProps = [];
                for (var ci3 = 0; ci3 < nCols; ci3++){
                    var sc = r0.cells[ci3];
                    cProps.push({
                        ti: sc.topInset, bi: sc.bottomInset, li: sc.leftInset, ri: sc.rightInset,
                        tw: sc.topEdgeStrokeWeight, bw: sc.bottomEdgeStrokeWeight, lw: sc.leftEdgeStrokeWeight, rw: sc.rightEdgeStrokeWeight
                    });
                }

                for (var ar = 1; ar < maxParas; ar++){
                    var nr = tb.rows.add(LocationOptions.AT_END);
                    try { nr.autoGrow = true; nr.heightType = RowHeightType.AT_LEAST; nr.minimumHeight = 3; nr.keepWithNextRow = false; } catch (eNR) {}
                    for (var ci4 = 0; ci4 < nCols && ci4 < nr.cells.length; ci4++){
                        var dc = nr.cells[ci4], cp = cProps[ci4];
                        try {
                            dc.topInset = cp.ti; dc.bottomInset = cp.bi; dc.leftInset = cp.li; dc.rightInset = cp.ri;
                            dc.topEdgeStrokeWeight = cp.tw; dc.bottomEdgeStrokeWeight = cp.bw;
                            dc.leftEdgeStrokeWeight = cp.lw; dc.rightEdgeStrokeWeight = cp.rw;
                        } catch (eCP) {}
                    }
                }

                var copyOk = true;
                for (var ci5 = 0; ci5 < nCols && copyOk; ci5++){
                    var srcCell = r0.cells[ci5];
                    var idxs = colParaLists[ci5];
                    for (var k = 1; k < idxs.length; k++){
                        var srcP = srcCell.paragraphs[idxs[k]];
                        var dstCell = tb.rows[k].cells[ci5];
                        var expLen = nonWsLen(srcP);
                        try {
                            var chLen = srcP.characters.length;
                            var endI = chLen - 1;
                            while (endI >= 0 && (srcP.characters[endI].contents === "\r" || srcP.characters[endI].contents === "\n")) endI--;
                            if (endI >= 0){
                                srcP.characters.itemByRange(srcP.characters[0], srcP.characters[endI]).duplicate(LocationOptions.AT_BEGINNING, dstCell.insertionPoints[0]);
                            }
                            try {
                                dstCell.paragraphs[0].appliedParagraphStyle = srcP.appliedParagraphStyle;
                                dstCell.paragraphs[0].justification = srcP.justification;
                                dstCell.paragraphs[0].leftIndent = 0;
                                dstCell.paragraphs[0].firstLineIndent = 0;
                            } catch (eDP) {}
                        } catch (eDup) { copyOk = false; break; }
                        if (nonWsLen(dstCell) !== expLen){ copyOk = false; break; }
                    }
                }

                if (!copyOk){
                    for (var rr = tb.rows.length - 1; rr >= 1; rr--){ try { tb.rows[rr].remove(); } catch (eRm) {} }
                    continue;
                }

                for (var ci6 = 0; ci6 < nCols; ci6++){
                    var sc6 = r0.cells[ci6];
                    var idxs6 = colParaLists[ci6];
                    var keepIdx = (idxs6.length > 0) ? idxs6[0] : -1;
                    for (var pRev = sc6.paragraphs.length - 1; pRev >= 0; pRev--){
                        if (pRev !== keepIdx){
                            try { sc6.paragraphs[pRev].remove(); } catch (eRmP) {}
                        }
                    }
                    try {
                        if (sc6.characters.length > 0 && sc6.characters[-1].contents === "\r") sc6.characters[-1].remove();
                    } catch (eTrim) {}
                }
                try { r0.autoGrow = true; r0.heightType = RowHeightType.AT_LEAST; r0.minimumHeight = 3; r0.keepWithNextRow = false; } catch (eR0) {}
                tablesSplit++;
                rowsAdded += (maxParas - 1);
            } catch (eTbl) {}
        }
    }
    __res = "LIST_ROWS_SPLIT=" + tablesSplit + "|ROWS_ADDED=" + rowsAdded;
    ''')

    def build_break_poem_tables(self) -> str:
        """ExtendScript for _break_poem_tables(): converts tall or overset 1x1 tables to text."""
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

    def build_fix_vertical(self) -> str:
        """ExtendScript for _fix_vertical(): resets grown frames and adds margin-bounded pages."""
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

    def build(self) -> str:
        return self.build_fix_vertical()
