import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from indesign_jobs import JS

_TABLE_JS = r'''
var NL = String.fromCharCode(10);
var MM2PT = 72.0 / 25.4, PT2MM = 25.4 / 72.0;
var TARGET = 3.0 * MM2PT;
var TOL = 0.3 * MM2PT;
var PASSES = 10;
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}

function nameOf(gr) { try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; } }
function isLogo(n) { if (!n) return false; var u = n.toUpperCase(); return u.indexOf("LEAF-BOUND") >= 0 || u.indexOf("LOGO") >= 0; }
function hasLetters(s) { return /[A-Za-z0-9]/.test(s); }
function cx(f) { var g = f.geometricBounds; return (g[1] + g[3]) / 2; }

function cellOf(fr) {
    // Return the table cell this frame is anchored in, else null.
    try {
        var ch = fr.parent;
        if (!ch || !ch.constructor) return null;
        if (ch.constructor.name !== "Character" && ch.constructor.name !== "InsertionPoint") return null;
        var cell = ch.parent;
        if (cell && cell.constructor && cell.constructor.name === "Cell") return cell;
    } catch(e) {}
    return null;
}

function measure(frs) {
    // Gaps from the image row to the nearest real body-text line above/below, plus a count of body-text lines inside any picture.
    var top = 1e9, bot = -1e9, il = 1e9, ir = -1e9, page = null;
    for (var k = 0; k < frs.length; k++) {
        var g; try { g = frs[k].geometricBounds; } catch(e) { return null; }
        if (g[0] < top) top = g[0];
        if (g[2] > bot) bot = g[2];
        if (g[1] < il) il = g[1];
        if (g[3] > ir) ir = g[3];
        try { page = frs[k].parentPage; } catch(e) {}
    }
    if (!page) return null;
    var aboveBot = -1e9, belowTop = 1e9, overlap = 0;
    var tfs = page.textFrames;
    for (var t = 0; t < tfs.length; t++) {
        var lines; try { lines = tfs[t].lines; } catch(e) { continue; }
        for (var L = 0; L < lines.length; L++) {
            var ln = lines[L], lb; try { lb = ln.baseline; } catch(e) { continue; }
            var cc = ""; try { cc = String(ln.contents); } catch(e) {}
            if (!hasLetters(cc)) continue;
            var ps = 11; try { ps = ln.characters[0].pointSize; } catch(e) {}
            var lt = lb - 0.75 * ps, lbt = lb + 0.25 * ps;
            var lx1, lx2; try { lx1 = ln.characters[0].horizontalOffset; lx2 = ln.characters[-1].horizontalOffset; } catch(e) { lx1 = il; lx2 = ir; }
            var xo = (Math.min(lx1, lx2) < ir - 3) && (Math.max(lx1, lx2) > il + 3);
            if (xo && lt < bot - 3 && lbt > top + 3) overlap++;
            if (lbt <= top + 1 && lbt > aboveBot) aboveBot = lbt;
            if (lt >= bot - 1 && lt < belowTop) belowTop = lt;
        }
    }
    return { above: (aboveBot > -1e8 ? top - aboveBot : null),
             below: (belowTop < 1e8 ? belowTop - bot : null), overlap: overlap };
}

var gs = doc.allGraphics;
var tables = [];
for (var i = 0; i < gs.length; i++) {
    var nm = nameOf(gs[i]);
    if (isLogo(nm)) continue;
    var fr = gs[i].parent;
    if (!fr) continue;
    var cell = cellOf(fr);
    if (!cell) continue;
    var tbl; try { tbl = cell.parent; } catch(e) { continue; }
    var tid; try { tid = tbl.id; } catch(e) { continue; }
    var found = -1;
    for (var t = 0; t < tables.length; t++) { if (tables[t].id === tid) { found = t; break; } }
    if (found < 0) tables.push({ id: tid, table: tbl, frames: [fr], cells: [cell], names: [nm] });
    else { tables[found].frames.push(fr); tables[found].cells.push(cell); tables[found].names.push(nm); }
}

var logs = [];
var fixed = 0;
for (var t = 0; t < tables.length; t++) {
    var T = tables[t];
    if (T.frames.length < 2) continue;
    var origCx = [];
    for (var k = 0; k < T.frames.length; k++) origCx.push(cx(T.frames[k]));
    var before = measure(T.frames);

    var maxH = 0;
    for (var k = 0; k < T.frames.length; k++) { var g = T.frames[k].geometricBounds; var h = g[2] - g[0]; if (h > maxH) maxH = h; }

    for (var k = 0; k < T.frames.length; k++) {
        var ip; try { ip = T.frames[k].parent.paragraphs[0]; } catch(e) { ip = null; }
        if (ip) {
            try { ip.characters.everyItem().pointSize = 1; } catch(e) {}
            try { ip.leading = 1; ip.spaceBefore = 0; ip.spaceAfter = 0; } catch(e) {}
        }
        try { T.frames[k].anchoredObjectSettings.anchorSpaceAbove = 0; } catch(e) {}
        try { T.cells[k].topInset = 0; T.cells[k].bottomInset = 0; } catch(e) {}
    }
    try { var rows = T.table.rows; for (var r = 0; r < rows.length; r++) { try { rows[r].minimumHeight = 1; } catch(e1) {} try { rows[r].height = maxH; } catch(e2) {} } } catch(e) {}
    try { T.table.spaceBefore = 0; T.table.spaceAfter = 0; } catch(e) {}
    try { doc.recompose(); } catch(e) {}

    for (var p = 0; p < PASSES; p++) {
        var m = measure(T.frames);
        if (!m) break;
        if (m.above !== null) { var ae = m.above - TARGET; try { T.table.spaceBefore = Math.max(0, T.table.spaceBefore - ae); } catch(e) {} }
        if (m.below !== null) { var be = m.below - TARGET; try { T.table.spaceAfter = T.table.spaceAfter - be; } catch(e) {} }
        try { doc.recompose(); } catch(e) {}
    }

    var after = measure(T.frames);
    var pg; try { pg = "p." + (T.frames[0].parentPage.documentOffset + 1); } catch(e) { pg = "p.?"; }
    var ov = after ? after.overlap : 0;
    var av = (after && after.above !== null) ? (after.above * PT2MM).toFixed(2) : "?";
    var bv = (after && after.below !== null) ? (after.below * PT2MM).toFixed(2) : "?";
    var xd = 0; for (var k = 0; k < T.frames.length; k++) xd += Math.abs(origCx[k] - cx(T.frames[k]));
    fixed++;
    logs.push(T.names.join("+") + " | " + pg + " | above=" + av + "mm below=" + bv + "mm | overlap=" + ov +
              " | xdrift=" + xd.toFixed(1) + "pt");
}
try { doc.recompose(); } catch(e) {}
"TABLEFIT=" + fixed + NL + logs.join(NL);
'''


class TableGapFit:
    """Force the blank gap above and below each side-by-side image table (twin layout) to 3 mm by collapsing
    the in-cell anchor lines, shrinking the row to the picture height, and tuning the table space-before/after.
    Images stay in their cells so body text can never run behind them; an overlap count is reported per table."""

    LABEL = "table_gap_fit"

    def __init__(self, app=None):
        self._app = app

    def apply(self):
        """Run the table-gap fix on the open document; return (table_count, log_lines)."""
        out = self._app.DoScript(_TABLE_JS, JS) or ""
        lines = [ln for ln in out.split("\n") if ln.strip()]
        count = 0
        if lines and lines[0].startswith("TABLEFIT="):
            try:
                count = int(lines[0].split("=", 1)[1].strip())
            except ValueError:
                count = 0
            note = f"Table Gap Fit: forced 3 mm above/below on {count} side-by-side image table(s) (overlap must be 0)."
            lines = [note] + lines[1:]
        return count, lines
