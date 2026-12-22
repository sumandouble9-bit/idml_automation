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

    @staticmethod
    def fast_wrap(body_js: str) -> str:
        """Wrap ExtendScript body in fast no-redraw / single-undo-step harness."""
        return _fast_js(body_js)

    def build(self) -> str:
        """Return the ExtendScript payload to execute via app.DoScript."""
        raise NotImplementedError
