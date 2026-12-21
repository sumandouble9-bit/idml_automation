"""ExtendScript builder for fast post-layout table cell overset guard in Step 4 export."""

try:
    from table_script_base import BaseTableScript
except ImportError:
    from .table_script_base import BaseTableScript


class TableOversetGuardScript(BaseTableScript):
    """Scans placed text tables via everyItem().overflows and repairs any post-balance cell oversets."""

    def build(self) -> str:
        """Fast post-layout table cell overset guard for Step 4 export."""
        return self.fast_wrap(r'''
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
            if (leftover > 4 && tw <= usable * 0.68){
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
