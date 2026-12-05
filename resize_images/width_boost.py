import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from indesign_jobs import JS

# Width-boost table, keyed on the COMBINED width as a % of the column (two side-by-side images count as
# ONE combined width spanning both):
#   < 20%      ->  NOT resized (left as-is)
#   20% - 25%  ->  widen to 45% of the column
#   25% - 30%  ->  widen to 40% of the column
#   30% - 35%  ->  widen to 45% of the column
#   35% - 40%  ->  widen to 50% of the column
#   40% - 45%  ->  widen to 55% of the column
#   45% - 50%  ->  widen to 50% of the column
# Separately, a near-full-width unit whose side gap is <= 10% of the column is shrunk so each side gets 15%.
# The boost changes WIDTH only (horizontal scale); every image in a side-by-side group is scaled by the
# same factor. It runs in the same Step 1 pass, right after the height band resize, so the height band
# stays as Step 1 set it.
_WIDTH_BOOST_JS = r'''
var NL = String.fromCharCode(10);
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}
var pageW = doc.documentPreferences.pageWidth;
var SIDE_GAP_TRIGGER_PCT = 10.0; // only when each side gap is <= this % of the column do we widen the gap
var SIDE_GAP_TARGET_PCT = 15.0;  // ... and then set each side to this % of the column of blank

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

// From the current combined width % of the column, the target width % (0 = no boost).
// Units below 20% of the column width are NOT resized (left as-is).
function targetPct(pct) {
    if (pct >= 45 && pct < 50) return 50;
    if (pct >= 40 && pct < 45) return 55;
    if (pct >= 35 && pct < 40) return 50;
    if (pct >= 30 && pct < 35) return 45;
    if (pct >= 25 && pct < 30) return 40;
    if (pct >= 20 && pct < 25) return 45;
    return 0;
}

// Scale ONE image's width only (horizontal), then refit its frame to the content.
function scaleW(it, factor) {
    it.g.horizontalScale = it.g.horizontalScale * factor;
    it.fr.fit(FitOptions.FRAME_TO_CONTENT);
    try { it.fr.fit(FitOptions.CENTER_CONTENT); } catch(e) {}
}

// Two images are "side by side" (one line) when their vertical ranges overlap.
function vOverlap(a, b) { return (a.y1 < b.y2 - 1) && (b.y1 < a.y2 - 1); }

// Collect every anchored, non-logo image with its page-relative bounds + its graphic, keyed by page.
var gs = doc.allGraphics;
var pages = {};
for (var i = 0; i < gs.length; i++) {
    try {
        var gr = gs[i];
        var nm = nameOf(gr);
        if (!nm) nm = "Graphic_" + (i + 1);
        if (isLogo(nm)) continue;
        var fr = gr.parent;
        if (!fr || !anchoredInText(fr) || fr.graphics.length === 0) continue;
        var page = null;
        try { page = fr.parentPage; } catch(eP) {}
        if (!page) continue;
        var off = page.documentOffset;
        if (!pages[off]) {
            var mp = page.marginPreferences;
            pages[off] = { label: "p." + (off + 1), colLeft: mp.left, colRight: pageW - mp.right, items: [] };
        }
        var pb = fr.graphics[0].geometricBounds;   // [y1, x1, y2, x2], page-relative
        pages[off].items.push({ g: fr.graphics[0], fr: fr, name: nm, y1: pb[0], x1: pb[1], y2: pb[2], x2: pb[3] });
    } catch(eItem) {}
}

var cnt = 0;
var logs = [];

for (var off in pages) {
    var pg = pages[off];
    var its = pg.items;
    var colW = pg.colRight - pg.colLeft;
    if (colW <= 0) continue;
    var used = [];
    for (var a = 0; a < its.length; a++) used.push(false);

    for (var a = 0; a < its.length; a++) {
        if (used[a]) continue;
        var group = [its[a]]; used[a] = true;
        var grew = true;
        while (grew) {
            grew = false;
            for (var b = 0; b < its.length; b++) {
                if (used[b]) continue;
                for (var k = 0; k < group.length; k++) {
                    if (vOverlap(group[k], its[b])) { group.push(its[b]); used[b] = true; grew = true; break; }
                }
            }
        }

        // combined span of the group (one image, or two+ side by side) = both images' width
        var minLeft = group[0].x1, maxRight = group[0].x2, names = [group[0].name];
        for (var k = 1; k < group.length; k++) {
            if (group[k].x1 < minLeft) minLeft = group[k].x1;
            if (group[k].x2 > maxRight) maxRight = group[k].x2;
            names.push(group[k].name);
        }
        names.sort();
        var combW = maxRight - minLeft;
        var pct = combW / colW * 100;
        var sideGapPct = (colW - combW) / 2 / colW * 100;
        var tag = (group.length > 1 ? " (" + group.length + " imgs)" : "");

        // Near-full-width unit: side gap <= trigger% -> shrink so each side gets SIDE_GAP_TARGET_PCT%.
        if (sideGapPct <= SIDE_GAP_TRIGGER_PCT) {
            var targetComb = colW * (1 - 2 * SIDE_GAP_TARGET_PCT / 100);
            if (targetComb > 0 && targetComb < combW - 0.5) {
                for (var k = 0; k < group.length; k++) scaleW(group[k], targetComb / combW);
                cnt += group.length;
                logs.push([names.join(" + "), pg.label,
                           combW.toFixed(1) + " pt wide (side gap " + sideGapPct.toFixed(1) + "%)" + tag,
                           targetComb.toFixed(1) + " pt wide (side gap " + SIDE_GAP_TARGET_PCT.toFixed(0) + "%)",
                           "WIDTH SHRINK",
                           "Side gap " + sideGapPct.toFixed(1) + "% <= " + SIDE_GAP_TRIGGER_PCT.toFixed(0) + "% -> " + SIDE_GAP_TARGET_PCT.toFixed(0) + "% each side"].join(" | "));
            }
            continue;
        }

        if (pct < 20) {
            logs.push([names.join(" + "), pg.label,
                       combW.toFixed(1) + " pt wide (" + pct.toFixed(1) + "%)" + tag, "-", "NOT RESIZED",
                       "Width " + pct.toFixed(1) + "% < 20% of column -> not resized"].join(" | "));
            continue;
        }

        var tgt = targetPct(pct);
        if (tgt <= 0) continue;
        var targetComb = colW * tgt / 100;
        if (targetComb <= combW + 1) continue;   // only widen, never shrink here

        for (var k = 0; k < group.length; k++) scaleW(group[k], targetComb / combW);
        cnt += group.length;
        logs.push([names.join(" + "), pg.label,
                   combW.toFixed(1) + " pt wide (" + pct.toFixed(1) + "%)" + tag,
                   targetComb.toFixed(1) + " pt wide (" + tgt + "%)",
                   "WIDTH BOOST",
                   "Width " + pct.toFixed(1) + "% -> widened to " + tgt + "% of column"].join(" | "));
    }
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
