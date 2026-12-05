import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from indesign_jobs import JS

# Width-boost table, keyed on the image's current width as a % of the column:
#   < 25%      ->  NOT resized (left as-is)
#   25% - 35%  ->  widen to 45% of the column
#   35% - 40%  ->  widen to 50% of the column
#   40% - 45%  ->  widen to 55% of the column
#   45% - 50%  ->  widen to 50% of the column
# Separately, a near-full-width image whose side gap is <= 6 pt is shrunk so each side gets 12 pt.
# The boost changes WIDTH only (horizontal scale); it runs in the same Step 1 pass, right after the
# height band resize, so an image's height band stays as Step 1 set it.
_WIDTH_BOOST_JS = r'''
var NL = String.fromCharCode(10);
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
var pageW = doc.documentPreferences.pageWidth;
var SIDE_GAP_TRIGGER = 6.0; // only when each side gap is <= this many pt do we widen the gap
var SIDE_GAP_MIN = 12.0;    // ... and then set each side to this many pt of blank

function isLogo(n) {
    if (!n) return false;
    var u = n.toUpperCase();
    return u.indexOf("LEAF-BOUND") >= 0 || u.indexOf("LOGO") >= 0;
}

function nameOf(gr) {
    try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; }
}

function anchoredInText(fr) {
    try {
        return fr.parent && fr.parent.constructor &&
            (fr.parent.constructor.name === "Character" || fr.parent.constructor.name === "InsertionPoint");
    } catch(e) { return false; }
}

function frameBoxW(page) {
    var mp = page.marginPreferences;
    return (pageW - mp.right) - mp.left;
}

// The real placed-picture width (from the graphic), not the frame.
function contentW(fr) {
    try { if (fr.graphics.length > 0) { var gb = fr.graphics[0].geometricBounds; return gb[3] - gb[1]; } } catch(e) {}
    var b = fr.geometricBounds; return b[3] - b[1];
}

// From the current width % of the column, the target width % (0 = no boost).
// Images below 25% of the column width are NOT resized (left as-is).
function targetPct(pct) {
    if (pct >= 45 && pct < 50) return 50;
    if (pct >= 40 && pct < 45) return 55;
    if (pct >= 35 && pct < 40) return 50;
    if (pct >= 25 && pct < 35) return 45;
    return 0;
}

var gs = doc.allGraphics;
var cnt = 0;
var logs = [];

for (var i = 0; i < gs.length; i++) {
    try {
        var gr = gs[i];
        var nm = nameOf(gr);
        if (!nm) nm = "Graphic_" + (i + 1);
        if (isLogo(nm)) continue;

        var fr = gr.parent;
        if (!fr || !anchoredInText(fr)) continue;
        if (fr.graphics.length === 0) continue;

        var page = null;
        try { page = fr.parentPage; } catch(eP) {}
        if (!page) continue;

        var colW = frameBoxW(page);
        if (colW <= 0) continue;
        var curW = contentW(fr);
        var pct = curW / colW * 100;
        var pgN = "p." + (page.documentOffset + 1);
        var g = fr.graphics[0];

        // Near-full-width images: if each side gap is <= SIDE_GAP_TRIGGER pt, shrink the width so each side
        // gets exactly SIDE_GAP_MIN pt of blank space (width only; the height band stays as Step 1 set it).
        var sideGap = (colW - curW) / 2;
        if (sideGap <= SIDE_GAP_TRIGGER) {
            var newW = colW - 2 * SIDE_GAP_MIN;
            if (newW > 0 && newW < curW - 0.5) {
                g.horizontalScale = g.horizontalScale * (newW / curW);
                fr.fit(FitOptions.FRAME_TO_CONTENT);
                try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eC) {}
                cnt++;
                logs.push([nm, pgN,
                           curW.toFixed(1) + " pt wide (side gap " + sideGap.toFixed(1) + " pt)",
                           newW.toFixed(1) + " pt wide (side gap " + SIDE_GAP_MIN.toFixed(0) + " pt)",
                           "WIDTH SHRINK",
                           "Side gap " + sideGap.toFixed(1) + " pt < " + SIDE_GAP_MIN.toFixed(0) + " pt -> " + SIDE_GAP_MIN.toFixed(0) + " pt each side"].join(" | "));
            }
            continue;
        }

        if (pct < 25) {
            logs.push([nm, pgN,
                       curW.toFixed(1) + " pt wide (" + pct.toFixed(1) + "%)", "-", "NOT RESIZED",
                       "Width " + pct.toFixed(1) + "% < 25% of column -> not resized"].join(" | "));
            continue;
        }
        var tgt = targetPct(pct);
        if (tgt <= 0) continue;

        var newW = colW * tgt / 100;
        if (newW <= curW + 1) continue;    // only widen, never shrink here

        var scale = newW / curW;
        g.horizontalScale = g.horizontalScale * scale;   // WIDTH only (height band stays as Step 1 set it)
        fr.fit(FitOptions.FRAME_TO_CONTENT);
        try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eC) {}
        cnt++;

        logs.push([nm, pgN,
                   curW.toFixed(1) + " pt wide (" + pct.toFixed(1) + "%)",
                   newW.toFixed(1) + " pt wide (" + tgt + "%)",
                   "WIDTH BOOST",
                   "Width " + pct.toFixed(1) + "% -> widened to " + tgt + "% of column"].join(" | "));
    } catch(eItem) {}
}

"WBOOST=" + cnt + NL + logs.join(NL);
'''


class WidthBoost:
    """Widens anchored images by their width % of the column (25-35% -> 40%, 35-45% -> 50%), width only."""

    def __init__(self, app=None):
        self._app = app

    def apply(self):
        """Run the width-boost on the open document; return (count, log_lines)."""
        out = self._app.DoScript(_WIDTH_BOOST_JS, JS) or ""
        lines = [ln for ln in out.split("\n") if ln.strip()]
        count = 0
        if lines and lines[0].startswith("WBOOST="):
            try:
                count = int(lines[0].split("=", 1)[1])
            except ValueError:
                count = 0
            lines = lines[1:]
        return count, lines
