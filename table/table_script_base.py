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

    @staticmethod
    def fast_wrap(body_js: str) -> str:
        """Wrap ExtendScript body in fast no-redraw / single-undo-step harness."""
        return _fast_js(body_js)

    def build(self) -> str:
        """Return the ExtendScript payload to execute via app.DoScript."""
        raise NotImplementedError
