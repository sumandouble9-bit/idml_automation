import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from indesign_jobs import JS

_CAP_JS = r'''
var NL = String.fromCharCode(10);
var MM2PT = 72.0 / 25.4, PT2MM = 25.4 / 72.0;
var A_TARGET = 3.0 * MM2PT;
var C_TARGET = 2.0 * MM2PT;
var N_TARGET = 3.0 * MM2PT;
var TOL = 0.25 * MM2PT;
var PASSES = 12;
var PLAUSIBLE = 30.0 * MM2PT;
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}

function nameOf(gr) { try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; } }
function isLogo(n) { if (!n) return false; var u = n.toUpperCase(); return u.indexOf("LEAF-BOUND") >= 0 || u.indexOf("LOGO") >= 0; }
function anchoredInText(fr) {
    try { return fr.parent && fr.parent.constructor &&
        (fr.parent.constructor.name === "Character" || fr.parent.constructor.name === "InsertionPoint"); } catch(e) { return false; }
}
function paraAt(st, idx) { try { if (idx >= 0 && idx < st.characters.length) return st.characters[idx].paragraphs[0]; } catch(e) {} return null; }
function pTop(p) { try { var c = p.characters[0]; return c.baseline - 0.75 * c.pointSize; } catch(e) { return null; } }
function pBot(p) { try { var c = p.characters[-1]; return c.baseline + 0.25 * c.pointSize; } catch(e) { return null; } }
function hasLetters(s) { return /[A-Za-z0-9]/.test(s); }
function ok(x) { return (x !== null && x > -10 * MM2PT && x < PLAUSIBLE); }

function captionPara(ip) {
    // Return the paragraph after the image if it is a fig caption, else null.
    var st = ip.parentStory;
    var cap = paraAt(st, ip.characters[-1].index + 1);
    if (!cap) return null;
    var sn = ""; try { sn = String(cap.appliedParagraphStyle.name).toLowerCase(); } catch(e) {}
    var tx = ""; try { tx = String(cap.contents).replace(/^\s+/, ""); } catch(e) {}
    if (sn.indexOf("caption") >= 0 || sn.indexOf("fig") >= 0 || tx.indexOf("[Illustration") === 0) return cap;
    return null;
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

function gaps(fr, ip, cap) {
    // The three gaps around (image, caption), from paragraph geometry.
    var gb = fr.geometricBounds;
    var st = ip.parentStory;
    var prev = paraAt(st, ip.characters[0].index - 1);
    var nxt = paraAt(st, cap.characters[-1].index + 1);
    return { above: (prev ? gb[0] - pBot(prev) : null),
             imgcap: pTop(cap) - gb[2],
             capnext: (nxt ? pTop(nxt) - pBot(cap) : null) };
}

var gs = doc.allGraphics;
var items = [];
for (var i = 0; i < gs.length; i++) {
    var nm = nameOf(gs[i]);
    if (isLogo(nm)) continue;
    var fr = gs[i].parent;
    if (!fr || !anchoredInText(fr)) continue;
    var ip; try { ip = fr.parent.paragraphs[0]; } catch(e) { continue; }
    var cap = captionPara(ip);
    if (!cap) continue;
    items.push({ fr: fr, ip: ip, name: nm });
}

var logs = [], fixed = 0, skipped = 0, reverted = 0;
for (var i = 0; i < items.length; i++) {
    var it = items[i];
    var fr = it.fr, ip = it.ip;
    var cap = captionPara(ip);
    if (!cap) continue;
    var g0 = gaps(fr, ip, cap);
    var pg; try { pg = "p." + (fr.parentPage.documentOffset + 1); } catch(e) { pg = "p.?"; }
    if (!ok(g0.imgcap)) { skipped++; logs.push(it.name + " | " + pg + " | SKIPPED (image/caption wraps page)"); continue; }

    var orig = {};
    try { orig.ps = ip.characters[0].pointSize; } catch(e) { orig.ps = 9; }
    try { orig.ipLead = ip.leading; } catch(e) {}
    try { orig.ipSb = ip.spaceBefore; } catch(e) {}
    try { orig.ipSa = ip.spaceAfter; } catch(e) {}
    try { orig.spAbove = fr.anchoredObjectSettings.anchorSpaceAbove; } catch(e) {}
    try { orig.capLead = cap.leading; } catch(e) {}
    try { orig.capSa = cap.spaceAfter; } catch(e) {}
    var capLines = 1; try { capLines = cap.lines.length; } catch(e) {}

    try { ip.characters.everyItem().pointSize = 1; } catch(e) {}
    try { ip.leading = 1; ip.spaceBefore = 0; ip.spaceAfter = 0; } catch(e) {}
    try { doc.recompose(); } catch(e) {}

    for (var p = 0; p < PASSES; p++) {
        var cp = captionPara(ip); if (!cp) break;
        var g = gaps(fr, ip, cp);
        if (ok(g.above)) { var ea = g.above - A_TARGET; try { fr.anchoredObjectSettings.anchorSpaceAbove = Math.max(0, fr.anchoredObjectSettings.anchorSpaceAbove - ea); } catch(e) {} }
        if (capLines <= 1 && ok(g.imgcap)) {
            var ec = g.imgcap - C_TARGET;
            try { var nl = cp.leading - ec; if (nl < 3) nl = 3; cp.leading = nl; } catch(e) {}
        }
        if (ok(g.capnext)) { var en = g.capnext - N_TARGET; try { cp.spaceAfter = Math.max(0, cp.spaceAfter - en); } catch(e) {} }
        try { doc.recompose(); } catch(e) {}
    }

    var ov = overlapCount(fr);
    var cp2 = captionPara(ip);
    var gf = cp2 ? gaps(fr, ip, cp2) : { above: null, imgcap: null, capnext: null };
    if (ov > 0) {
        try { ip.characters.everyItem().pointSize = orig.ps; } catch(e) {}
        try { ip.leading = orig.ipLead; ip.spaceBefore = orig.ipSb; ip.spaceAfter = orig.ipSa; } catch(e) {}
        try { fr.anchoredObjectSettings.anchorSpaceAbove = orig.spAbove; } catch(e) {}
        if (cp2) { try { cp2.leading = orig.capLead; cp2.spaceAfter = orig.capSa; } catch(e) {} }
        try { doc.recompose(); } catch(e) {}
        reverted++;
        logs.push(it.name + " | " + pg + " | REVERTED (would overlap) -> left as original");
        continue;
    }
    fixed++;
    function mm(x) { return (x === null ? "?" : (x * PT2MM).toFixed(2)); }
    logs.push(it.name + " | " + pg + " | above=" + mm(gf.above) + "mm img-cap=" + mm(gf.imgcap) + "mm cap-next=" + mm(gf.capnext) +
              "mm | overlap=" + ov + (capLines > 1 ? " | multi-line cap (img-cap left as-is)" : ""));
}
try { doc.recompose(); } catch(e) {}
"CAPFIT=" + fixed + " skipped=" + skipped + " reverted=" + reverted + NL + logs.join(NL);
'''


class CaptionGapFit:
    """Force the strict stack paragraph -3mm- image -2mm- fig caption -3mm- paragraph on captioned images,
    using the image anchorSpaceAbove (top gap), the caption leading (image->caption, single-line only), and
    the caption spaceAfter (caption->next). Images are kept 'Above Line' so they always reserve their space;
    any image whose fix would put text inside the picture is reverted, and captions that wrap page are skipped."""

    LABEL = "caption_gap_fit"

    def __init__(self, app=None):
        self._app = app

    def apply(self):
        """Run the captioned-image gap fix on the open document; return (fixed_count, log_lines)."""
        out = self._app.DoScript(_CAP_JS, JS) or ""
        lines = [ln for ln in out.split("\n") if ln.strip()]
        count = 0
        if lines and lines[0].startswith("CAPFIT="):
            head = lines[0]
            try:
                count = int(head.split("=", 1)[1].split()[0])
            except (ValueError, IndexError):
                count = 0
            lines = [f"Caption Gap Fit: 3mm/2mm/3mm stack on captioned images ({head[7:]})."] + lines[1:]
        return count, lines
