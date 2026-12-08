import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from indesign_jobs import JS

_MM2PT = 72.0 / 25.4
_GAP_ABOVE_PT = 2.0 * _MM2PT
_GAP_IMGCAP_PT = 1.0 * _MM2PT
_GAP_BELOW_PT = 2.0 * _MM2PT

_GAP_JS = r'''
var NL = String.fromCharCode(10);
var GAP_ABOVE = __GAP_ABOVE__;
var GAP_IMGCAP = __GAP_IMGCAP__;
var GAP_BELOW = __GAP_BELOW__;
var MARGIN_TOL = 6.0;
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}
var pageH = doc.documentPreferences.pageHeight;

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

function paraAt(story, idx) {
    // The paragraph at the given character index, or null.
    try { if (idx >= 0 && idx < story.characters.length) return story.characters[idx].paragraphs[0]; } catch(e) {}
    return null;
}

var removedEmpty = 0;
(function () {
    var imgs = doc.allGraphics;
    var dels = [];
    var seen = {};
    for (var i = 0; i < imgs.length; i++) {
        try {
            var gr = imgs[i];
            var nm = nameOf(gr);
            if (isLogo(nm)) continue;
            var fr = gr.parent;
            if (!fr || !anchoredInText(fr)) continue;
            var ip = null; try { ip = fr.parent.paragraphs[0]; } catch(e) {}
            if (!ip) continue;
            var st = ip.parentStory;
            var fidx = ip.characters[0].index;
            if (fidx <= 0) continue;
            var prev = st.characters[fidx - 1].paragraphs[0];
            var pidx = prev.characters[0].index;
            if (seen[pidx]) continue;
            var c = ""; try { c = String(prev.contents); } catch(e) {}
            var isEmpty = (c.search(/\S/) < 0);
            var noItems = true; try { noItems = (prev.pageItems.length === 0); } catch(e) {}
            var noBreak = true; try { noBreak = (prev.startParagraph == StartParagraph.ANYWHERE); } catch(e) {}
            var styleOk = true;
            try {
                var sn = String(prev.appliedParagraphStyle.name).toLowerCase();
                styleOk = (sn.indexOf("chapter") < 0 && sn.indexOf("head") < 0 && sn.indexOf("title") < 0);
            } catch(e) {}
            if (isEmpty && noItems && noBreak && styleOk) { seen[pidx] = true; dels.push({ p: prev, idx: pidx }); }
        } catch(e) {}
    }
    dels.sort(function (a, b) { return b.idx - a.idx; });
    for (var d = 0; d < dels.length; d++) { try { dels[d].p.remove(); removedEmpty++; } catch(e) {} }
})();
try { doc.recompose(); } catch(e) {}

var mergedPairs = 0;
var pairDiag = [];
(function () {
    var imgs = doc.allGraphics;
    var ents = [];
    for (var i = 0; i < imgs.length; i++) {
        try {
            var gr = imgs[i];
            if (isLogo(nameOf(gr))) continue;
            var fr = gr.parent;
            if (!fr || !anchoredInText(fr)) continue;
            var ip = fr.parent.paragraphs[0];
            var gb = fr.geometricBounds;
            var pg = ""; try { pg = "p." + (fr.parentPage.documentOffset + 1); } catch(e) {}
            ents.push({ story: ip.parentStory, name: nameOf(gr), page: pg, ip: ip,
                        first: ip.characters[0].index,
                        y1: gb[0], x1: gb[1], y2: gb[2], x2: gb[3] });
        } catch(e) {}
    }
    ents.sort(function (a, b) { return a.first - b.first; });
    var joins = [];
    for (var i = 0; i + 1 < ents.length; i++) {
        var a = ents[i], b = ents[i + 1];
        if (a.story !== b.story) continue;
        var samePage = (a.page !== "" && a.page === b.page);
        var vover = (a.y1 < b.y2 - 1) && (b.y1 < a.y2 - 1);
        var sideBySide = (a.x2 <= b.x1 + 2) || (b.x2 <= a.x1 + 2);
        var pair = samePage && vover && sideBySide;
        pairDiag.push("PAIR " + a.name + "[" + a.page + "] + " + b.name + "[" + b.page + "]" +
            " | A.x=[" + a.x1.toFixed(0) + "," + a.x2.toFixed(0) + "] B.x=[" + b.x1.toFixed(0) + "," + b.x2.toFixed(0) + "]" +
            " | A.y=[" + a.y1.toFixed(0) + "," + a.y2.toFixed(0) + "] B.y=[" + b.y1.toFixed(0) + "," + b.y2.toFixed(0) + "]" +
            " | samePage=" + samePage + " vover=" + vover + " sideBySide=" + sideBySide + " -> merge=" + pair);
        if (pair) joins.push({ ip: a.ip, order: a.first });
    }
    joins.sort(function (x, y) { return y.order - x.order; });
    for (var r = 0; r < joins.length; r++) {
        try {
            var lastCh = joins[r].ip.characters[-1];
            if (String(lastCh.contents) === "\r") { lastCh.remove(); mergedPairs++; }
        } catch(e) {}
    }
})();
try { doc.recompose(); } catch(e) {}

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

        var page = null;
        try { page = fr.parentPage; } catch(eP) {}
        if (!page) continue;

        var mp = page.marginPreferences;
        var marginTop = mp.top;
        var marginBottom = pageH - mp.bottom;
        var gb = fr.geometricBounds;
        var top = gb[0], bot = gb[2];
        var atTop = (top - marginTop) <= MARGIN_TOL;
        var atBottom = (marginBottom - bot) <= MARGIN_TOL;

        var anchor = fr.parent;
        var imgPara = null;
        try { imgPara = anchor.paragraphs[0]; } catch(e) {}
        if (!imgPara) continue;
        var story = imgPara.parentStory;

        var firstIdx = imgPara.characters[0].index;
        var lastIdx = imgPara.characters[-1].index;
        var prevPara = (firstIdx > 0) ? paraAt(story, firstIdx - 1) : null;
        var capPara = paraAt(story, lastIdx + 1);
        var nextPara = null;
        if (capPara) nextPara = paraAt(story, capPara.characters[-1].index + 1);

        var pgN = "p." + (page.documentOffset + 1);
        var parts = [];

        if (!atTop) {
            try { fr.anchoredObjectSettings.anchorSpaceAbove = GAP_ABOVE; } catch(eA) {}
            imgPara.spaceBefore = 0;
            if (prevPara) prevPara.spaceAfter = 0;
            parts.push("above=2mm");
        } else {
            try { fr.anchoredObjectSettings.anchorSpaceAbove = 0; } catch(eA) {}
        }
        if (capPara) {
            imgPara.spaceAfter = GAP_IMGCAP;
            capPara.spaceBefore = 0;
            parts.push("img-cap=1mm");
        }
        if (!atBottom && capPara && nextPara) {
            capPara.spaceAfter = GAP_BELOW;
            nextPara.spaceBefore = 0;
            parts.push("below-cap=2mm");
        }

        if (parts.length > 0) {
            cnt++;
            logs.push([nm, pgN, "GAP SET", parts.join(", ") +
                       (atTop ? " [top margin: no above]" : "") +
                       (atBottom ? " [bottom margin: no below]" : "")].join(" | "));
        } else {
            logs.push([nm, pgN, "GAP UNCHANGED",
                       (atTop ? "top margin" : (atBottom ? "bottom margin" : "no adjacent paragraph"))].join(" | "));
        }
    } catch(eItem) {}
}

"GAP=" + cnt + " REMOVED_EMPTY=" + removedEmpty + " MERGED_PAIRS=" + mergedPairs + NL +
    "--- PAIR DIAGNOSTICS ---" + NL + pairDiag.join(NL) + NL + "--- GAPS ---" + NL + logs.join(NL);
'''.replace("__GAP_ABOVE__", "%.5f" % _GAP_ABOVE_PT) \
   .replace("__GAP_IMGCAP__", "%.5f" % _GAP_IMGCAP_PT) \
   .replace("__GAP_BELOW__", "%.5f" % _GAP_BELOW_PT)


class GapNormalizer:
    """Set the gaps around each anchored image: paragraph->image 2 mm, image->caption 1 mm, caption->next
    paragraph 2 mm (above/below skipped at the page top/bottom margin). Runs on the already-open document."""

    def __init__(self, app=None):
        self._app = app

    def apply(self):
        """Run the gap normalization on the open document; return (count, log_lines)."""
        out = self._app.DoScript(_GAP_JS, JS) or ""
        lines = [ln for ln in out.split("\n") if ln.strip()]
        count = 0
        if lines and lines[0].startswith("GAP="):
            header = lines[0]
            try:
                count = int(header.split("GAP=", 1)[1].split()[0])
            except (ValueError, IndexError):
                count = 0
            def _grab(key):
                if key in header:
                    try:
                        return int(header.split(key, 1)[1].split()[0])
                    except (ValueError, IndexError):
                        return 0
                return 0
            removed = _grab("REMOVED_EMPTY=")
            merged = _grab("MERGED_PAIRS=")
            notes = []
            if removed:
                notes.append(f"removed {removed} empty paragraph(s) above images")
            if merged:
                notes.append(f"merged {merged} side-by-side pair(s) onto one line")
            lines = ([f"({'; '.join(notes)})"] if notes else []) + lines[1:]
        return count, lines
