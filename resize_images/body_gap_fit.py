import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from indesign_jobs import JS

_BODY_JS = r'''
var NL = String.fromCharCode(10);
var MM2PT = 72.0 / 25.4, PT2MM = 25.4 / 72.0;
var TARGET = 3.0 * MM2PT;
var TOL = 0.25 * MM2PT;
var MARGIN_TOL = 6.0;
var PASSES = 12;
var PLAUSIBLE = 30.0 * MM2PT;
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}
var pageH = doc.documentPreferences.pageHeight;

function nameOf(gr) { try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; } }
function isLogo(n) { if (!n) return false; var u = n.toUpperCase(); return u.indexOf("LEAF-BOUND") >= 0 || u.indexOf("LOGO") >= 0; }
function anchoredInText(fr) {
    try { return fr.parent && fr.parent.constructor &&
        (fr.parent.constructor.name === "Character" || fr.parent.constructor.name === "InsertionPoint"); } catch(e) { return false; }
}
function inCell(fr) { try { return fr.parent && fr.parent.parent && fr.parent.parent.constructor && fr.parent.parent.constructor.name === "Cell"; } catch(e) { return false; } }
function paraAt(st, idx) { try { if (idx >= 0 && idx < st.characters.length) return st.characters[idx].paragraphs[0]; } catch(e) {} return null; }
function pTop(p) { try { var c = p.characters[0]; return c.baseline - 0.75 * c.pointSize; } catch(e) { return null; } }
function pBot(p) { try { var c = p.characters[-1]; return c.baseline + 0.25 * c.pointSize; } catch(e) { return null; } }
function hasLetters(s) { return /[A-Za-z0-9]/.test(s); }
function ok(x) { return (x !== null && x > -10 * MM2PT && x < PLAUSIBLE); }

function captionLess(ip) {
    // True when the paragraph after the image is NOT a fig caption.
    var cap = paraAt(ip.parentStory, ip.characters[-1].index + 1);
    if (!cap) return true;
    var sn = ""; try { sn = String(cap.appliedParagraphStyle.name).toLowerCase(); } catch(e) {}
    var tx = ""; try { tx = String(cap.contents).replace(/^\s+/, ""); } catch(e) {}
    if (sn.indexOf("caption") >= 0 || sn.indexOf("fig") >= 0 || tx.indexOf("[Illustration") === 0) return false;
    return true;
}

function overlapCount(fr) {
    // Count body-text lines that fall inside the picture on its page.
    var page; try { page = fr.parentPage; } catch(e) { return 0; }
    if (!page) return 0;
    var gb = fr.geometricBounds, it = gb[0], il = gb[1], ib = gb[2], ir = gb[3], n = 0;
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
            if ((Math.min(lx1, lx2) < ir - 3) && (Math.max(lx1, lx2) > il + 3) && lt < ib - 3 && lbt > it + 3) n++;
        }
    }
    return n;
}

function gaps(fr, ip) {
    // Above gap (to prev paragraph), below gap (to next paragraph), and whether the image sits at a margin.
    var gb = fr.geometricBounds, page;
    try { page = fr.parentPage; } catch(e) { page = null; }
    var atTop = false, atBottom = false;
    if (page) { var mp = page.marginPreferences; atTop = (gb[0] - mp.top) <= MARGIN_TOL; atBottom = ((pageH - mp.bottom) - gb[2]) <= MARGIN_TOL; }
    var st = ip.parentStory;
    var prev = paraAt(st, ip.characters[0].index - 1);
    var nxt = paraAt(st, ip.characters[-1].index + 1);
    return { atTop: atTop, atBottom: atBottom,
             above: (prev ? gb[0] - pBot(prev) : null),
             below: (nxt ? pTop(nxt) - gb[2] : null) };
}

var gs = doc.allGraphics;
var items = [];
for (var i = 0; i < gs.length; i++) {
    var nm = nameOf(gs[i]);
    if (isLogo(nm)) continue;
    var fr = gs[i].parent;
    if (!fr || !anchoredInText(fr)) continue;
    if (inCell(fr)) continue;
    var ip; try { ip = fr.parent.paragraphs[0]; } catch(e) { continue; }
    if (!captionLess(ip)) continue;
    items.push({ fr: fr, ip: ip, name: nm });
}

var logs = [], fixed = 0, reverted = 0, skipped = 0;
for (var i = 0; i < items.length; i++) {
    var fr = items[i].fr, ip = items[i].ip;
    var g0 = gaps(fr, ip);
    var pg; try { pg = "p." + (fr.parentPage.documentOffset + 1); } catch(e) { pg = "p.?"; }
    var canAbove = (!g0.atTop && ok(g0.above));
    var canBelow = (!g0.atBottom && ok(g0.below));
    if (!canAbove && !canBelow) { skipped++; logs.push(items[i].name + " | " + pg + " | SKIPPED (both sides at margin / cross-page)"); continue; }

    var orig = {};
    try { orig.ps = ip.characters[0].pointSize; } catch(e) { orig.ps = 9; }
    try { orig.lead = ip.leading; } catch(e) {}
    try { orig.sb = ip.spaceBefore; } catch(e) {}
    try { orig.sa = ip.spaceAfter; } catch(e) {}
    try { orig.spAbove = fr.anchoredObjectSettings.anchorSpaceAbove; } catch(e) {}

    try { ip.characters.everyItem().pointSize = 1; } catch(e) {}
    try { ip.leading = 1; ip.spaceBefore = 0; ip.spaceAfter = 0; } catch(e) {}
    try { doc.recompose(); } catch(e) {}

    for (var p = 0; p < PASSES; p++) {
        var g = gaps(fr, ip);
        if (!g.atTop && ok(g.above)) { var ea = g.above - TARGET; try { fr.anchoredObjectSettings.anchorSpaceAbove = Math.max(0, fr.anchoredObjectSettings.anchorSpaceAbove - ea); } catch(e) {} }
        if (!g.atBottom && ok(g.below)) { var eb = g.below - TARGET; try { ip.spaceAfter = Math.max(0, ip.spaceAfter - eb); } catch(e) {} }
        try { doc.recompose(); } catch(e) {}
    }

    var ov = overlapCount(fr);
    var gf = gaps(fr, ip);
    if (ov > 0) {
        try { ip.characters.everyItem().pointSize = orig.ps; } catch(e) {}
        try { ip.leading = orig.lead; ip.spaceBefore = orig.sb; ip.spaceAfter = orig.sa; } catch(e) {}
        try { fr.anchoredObjectSettings.anchorSpaceAbove = orig.spAbove; } catch(e) {}
        try { doc.recompose(); } catch(e) {}
        reverted++;
        logs.push(items[i].name + " | " + pg + " | REVERTED (would overlap) -> left as original");
        continue;
    }
    fixed++;
    function mm(x) { return (x === null ? "?" : (x * PT2MM).toFixed(2)); }
    var av = g0.atTop ? "margin" : mm(gf.above);
    var bv = g0.atBottom ? "margin" : mm(gf.below);
    logs.push(items[i].name + " | " + pg + " | above=" + av + "mm below=" + bv + "mm | overlap=" + ov);
}
try { doc.recompose(); } catch(e) {}
"BODYFIT=" + fixed + " reverted=" + reverted + " skipped=" + skipped + NL + logs.join(NL);
'''


class BodyGapFit:
    """Force the blank gap above and below caption-less single images (image followed by ordinary body text)
    to 3 mm, using the image anchorSpaceAbove (top) and the image paragraph spaceAfter (bottom) after collapsing
    the empty anchor line. The picture stays 'Above Line' so it always reserves its space; any image whose fix
    would put text inside the picture is reverted. Table twins and captioned images are left untouched."""

    LABEL = "body_gap_fit"

    def __init__(self, app=None):
        self._app = app

    def apply(self):
        """Run the caption-less single-image gap fix on the open document; return (fixed_count, log_lines)."""
        out = self._app.DoScript(_BODY_JS, JS) or ""
        lines = [ln for ln in out.split("\n") if ln.strip()]
        count = 0
        if lines and lines[0].startswith("BODYFIT="):
            head = lines[0]
            try:
                count = int(head.split("=", 1)[1].split()[0])
            except (ValueError, IndexError):
                count = 0
            lines = [f"Body Gap Fit: 3mm above/below on caption-less single images ({head[8:]})."] + lines[1:]
        return count, lines
