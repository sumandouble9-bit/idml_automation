"""Base class and shared ExtendScript mixins for modular table formatting scripts."""

try:
    from table_scripts_extra import _fast_js
except ImportError:
    from .table_scripts_extra import _fast_js


class BaseTableScript:
    """Abstract base builder for InDesign ExtendScript table-processing passes."""

    MARGIN_WIDTH_JS = r'''    function marginWidth(pg){
        var pb = pg.bounds, mp = pg.marginPreferences, l, r;
        if (facing && pg.side == PageSideOptions.LEFT_HAND){ l = pb[1]+mp.right; r = pb[3]-mp.left; }
        else { l = pb[1]+mp.left; r = pb[3]-mp.right; }
        return r - l;
    }'''

    COLLECT_TABLES_JS = r'''    function isNestedTable(tb){
        try { return !!(tb && tb.parent && tb.parent.constructor && tb.parent.constructor.name === "Cell"); } catch (e) { return false; }
    }
    function nestedUsableWidth(tb){
        try {
            if (isNestedTable(tb)){
                var pCell = tb.parent;
                var cw = pCell.width;
                var li = 0, ri = 0;
                try { li = pCell.leftInset; } catch (e1) {}
                try { ri = pCell.rightInset; } catch (e2) {}
                var innerW = cw - li - ri - 2;
                return innerW > 16 ? innerW : 16;
            }
        } catch (eN) {}
        return 0;
    }
    function isTablePlacedAny(tb){
        try {
            var cur = tb;
            while (cur && isNestedTable(cur)){
                cur = cur.parent.parent;
            }
            return !!(cur && cur.storyOffset && cur.storyOffset.parentTextFrames.length > 0);
        } catch (e) { return false; }
    }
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
        try {
            for (var t = 0; t < st.tables.length; t++) collectTablesBottomUp(st.tables[t], out);
        } catch (eSt) {}
        return out;
    }'''

    BLOCK_INDENT_JS = r'''    function surroundingBlockIndent(tb, usableW){
        var res = { li: 0, ri: 0 };
        try {
            var st = tb.storyOffset.parentStory;
            var tp = tb.storyOffset.paragraphs[0];
            var tpIdx = tp.index;
            var paras = st.paragraphs;
            var pos = -1;
            for (var pi = 0; pi < paras.length; pi++){
                if (paras[pi].index === tpIdx){ pos = pi; break; }
            }
            if (pos <= 0) return res;
            function findAdj(dir){
                var idx = pos + dir;
                while (idx >= 0 && idx < paras.length){
                    var pr = paras[idx];
                    var txt = "";
                    try { txt = String(pr.contents).replace(/[\s\u00a0\r\n\u2028\ufeff]+/g, ""); } catch (eT) {}
                    if (txt.length > 0) return pr;
                    idx += dir;
                }
                return null;
            }
            function isHeadPara(pr){
                try {
                    var sn = String(pr.appliedParagraphStyle.name).toLowerCase();
                    return (sn.indexOf("chap") >= 0 || sn.indexOf("head") >= 0 || sn.indexOf("title") >= 0 || sn.indexOf("toc") >= 0);
                } catch (e) { return false; }
            }
            function isBlockStyle(pr){
                try {
                    var sn = String(pr.appliedParagraphStyle.name).toLowerCase();
                    if (/^block_\d+$/.test(sn)) return false;
                    return (sn.indexOf("quote") >= 0 || sn.indexOf("block") >= 0 || sn.indexOf("extract") >= 0 ||
                            sn.indexOf("footnote") >= 0 || sn.indexOf("verse") >= 0 || sn.indexOf("poem") >= 0 ||
                            sn.indexOf("indent") >= 0);
                } catch (e) { return false; }
            }
            var prevP = findAdj(-1);
            if (!prevP || isHeadPara(prevP)) return res;
            var prevLI = 0, prevRI = 0;
            try { prevLI = prevP.leftIndent || 0; } catch (e1) {}
            try { prevRI = prevP.rightIndent || 0; } catch (e2) {}
            if (prevLI < 12) return res;

            var nextP = findAdj(1);
            var nextLI = 0;
            if (nextP && !isHeadPara(nextP)){
                try { nextLI = nextP.leftIndent || 0; } catch (e3) {}
            }
            if (!(nextLI >= 12 || (isBlockStyle(prevP) && tb.rows.length <= 20))) return res;

            var bLI = (nextLI >= 12) ? Math.min(prevLI, nextLI) : prevLI;
            var maxAllow = (usableW && usableW > 120) ? usableW * 0.42 : 130;
            if (bLI > maxAllow) bLI = maxAllow;
            res.li = (bLI >= 12) ? bLI : 0;
            res.ri = (prevRI > 0 && prevRI < maxAllow) ? prevRI : 0;
        } catch (eBI) {}
        return res;
    }'''

    @staticmethod
    def fast_wrap(body_js: str) -> str:
        """Wrap ExtendScript body in fast no-redraw / single-undo-step harness."""
        return _fast_js(body_js)

    def build(self) -> str:
        """Return the ExtendScript payload to execute via app.DoScript."""
        raise NotImplementedError
