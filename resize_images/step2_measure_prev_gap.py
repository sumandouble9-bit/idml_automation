import os
import sys
import glob

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import indesign_jobs

JS = indesign_jobs.JS
OUTPUT_DIR = os.path.join(HERE, "output")
INPUT_DIR = os.path.join(REPO, "final_output_files", "idml_files")


_EXTENDSCRIPT = r'''
var NL = String.fromCharCode(10);
var doc = app.activeDocument;
doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN;
doc.recompose();

var pageH = doc.documentPreferences.pageHeight;
var pageW = doc.documentPreferences.pageWidth;
var PUSH_TOL = 24.0;
var MIN_GAP = 20.0;

function isLogo(n) {
    if (!n) return false;
    var u = n.toUpperCase();
    return u.indexOf("LEAF-BOUND") >= 0 || u.indexOf("LOGO") >= 0;
}

function nameOf(gr) {
    try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; }
}

function frameBox(page) {
    var mp = page.marginPreferences;
    var top = mp.top;
    var bot = pageH - mp.bottom;
    var left = mp.left;
    var right = pageW - mp.right;
    return {
        top: top,
        bot: bot,
        h: bot - top,
        left: left,
        right: right,
        w: right - left
    };
}

function anchoredInText(fr) {
    try {
        return fr.parent && fr.parent.constructor &&
            (fr.parent.constructor.name === "Character" || fr.parent.constructor.name === "InsertionPoint");
    } catch(e) {
        return false;
    }
}

// Find main body text story
var mainStory = null, maxLen = -1;
for (var s = 0; s < doc.stories.length; s++) {
    try {
        if (doc.stories[s].characters.length > maxLen) {
            maxLen = doc.stories[s].characters.length;
            mainStory = doc.stories[s];
        }
    } catch(eS) {}
}

function bodyFrameOn(page) {
    try {
        var tfs = page.textFrames, best = null, bestLen = -1;
        for (var i = 0; i < tfs.length; i++) {
            try {
                if (mainStory && tfs[i].parentStory.id === mainStory.id) {
                    var L = tfs[i].characters.length;
                    if (L > bestLen) { bestLen = L; best = tfs[i]; }
                }
            } catch(eF) {}
        }
        return best;
    } catch(e) {
        return null;
    }
}

function prevPageGap(prevPage) {
    var box = frameBox(prevPage);
    var tf = bodyFrameOn(prevPage);
    var lb = box.top;
    var lastLineTxt = "";
    if (tf && tf.lines.length > 0) {
        try {
            var lastLine = tf.lines[tf.lines.length - 1];
            lb = lastLine.baseline;
            lastLineTxt = String(lastLine.contents).replace(/[\r\n\t]+/g, " ").replace(/^\s+|\s+$/g, "");
            if (lastLineTxt.length > 55) lastLineTxt = lastLineTxt.substring(0, 52) + "...";
        } catch(eL) {}
    } else {
        lastLineTxt = "[Empty page / no text frame]";
    }
    var gap = box.bot - lb;
    if (gap < 0) gap = 0;
    return {
        gap: gap,
        lastLineText: lastLineTxt
    };
}

// Caption detection with safe Auto-Leading handling
function getCaptionInfo(fr) {
    try {
        var anchor = fr.parent;
        var imgPara = anchor.paragraphs[0];
        var story = imgPara.parentStory;
        var capPara = null;

        // 1. Next paragraph
        try {
            var lastIdx = imgPara.insertionPoints[-1].index;
            if (lastIdx < story.characters.length) {
                var nextP = story.insertionPoints[lastIdx].paragraphs[0];
                var sn = "";
                try { sn = String(nextP.appliedParagraphStyle.name).toLowerCase(); } catch(eS) {}
                var pText = "";
                try { pText = String(nextP.contents).replace(/^\s+/, ""); } catch(eT) {}
                var isCap = (sn.indexOf("caption") !== -1 || sn.indexOf("fig") !== -1 || sn.indexOf("illus") !== -1 ||
                             pText.indexOf("[Illustration") === 0 || pText.indexOf("Illustration") === 0 ||
                             pText.indexOf("Figure") === 0 || pText.indexOf("Fig.") === 0 || pText.indexOf("Fig ") === 0);
                if (isCap) {
                    capPara = nextP;
                }
            }
        } catch(eN) {}

        // 2. Same paragraph fallback
        if (!capPara) {
            try {
                var selfText = String(imgPara.contents).replace(/^\s+/, "");
                if (selfText.indexOf("[Illustration") === 0 || selfText.indexOf("Illustration") === 0 ||
                    selfText.indexOf("Figure") === 0 || selfText.indexOf("Fig.") === 0) {
                    capPara = imgPara;
                }
            } catch(eS) {}
        }

        if (!capPara) return { height: 0, text: "", lines: 0 };

        var lines = capPara.lines.length || 1;
        var pts = 9;
        try { pts = capPara.lines[0].pointSize; } catch(ePt) {}
        if (!(pts > 0) || pts > 100) pts = 9;
        var lead = pts * 1.2;
        try {
            var ld = capPara.lines[0].leading;
            // Only accept explicit numeric leading (ignore Leading.AUTO enum constant)
            if (ld > 0 && ld <= 100) lead = ld;
        } catch(eL) {}
        var sb = 0, sa = 0;
        try { sb = capPara.spaceBefore; if (!(sb >= 0) || sb > 100) sb = 0; } catch(eSb) {}
        try { sa = capPara.spaceAfter;  if (!(sa >= 0) || sa > 100) sa = 0; } catch(eSa) {}

        var capH = lines * lead + sb + sa + 4;
        if (capH > 250) capH = lines * (pts * 1.2) + 4;

        var capText = "";
        try { capText = String(capPara.contents).replace(/[\r\n\t]+/g, " ").replace(/^\s+|\s+$/g, ""); } catch(eCT) {}
        if (capText.length > 55) capText = capText.substring(0, 52) + "...";

        return { height: capH, text: capText, lines: lines };
    } catch(e) {
        return { height: 0, text: "", lines: 0 };
    }
}

var gs = doc.allGraphics;
var rows = [];

for (var g = 0; g < gs.length; g++) {
    try {
        var gr = gs[g];
        var nm = nameOf(gr);
        if (!nm || isLogo(nm)) continue;

        var fr = gr.parent;
        if (!fr || !anchoredInText(fr)) continue;

        var inCell = false;
        try { inCell = (fr.parent && fr.parent.constructor.name === "Cell"); } catch(eC) {}
        if (inCell) continue;

        var page = null;
        try { page = fr.parentPage; } catch(eP) {}
        if (!page || page.documentOffset < 1) continue; // Page 2+ only

        var currBox = frameBox(page);
        var ib = fr.geometricBounds;
        var imgH = ib[2] - ib[0];
        var imgW = ib[3] - ib[1];
        if (imgH <= 0 || imgW <= 0) continue;

        // Condition 1: Image must be pushed to top of page (no text above it)
        // With PUSH_TOL = 24.0, images with body text lines above them (>= 24 pt) are NOT pushed
        var distFromTop = ib[0] - currBox.top;
        if (distFromTop > PUSH_TOL) continue;

        var currPgNum = page.documentOffset + 1;
        var prevPgNum = page.documentOffset;
        var prevPage = doc.pages[page.documentOffset - 1];

        // Condition 2: Previous page must have a genuine blank gap (>= 20.0 pt)
        // A full page of text ends within 1 to 15 pt of the bottom margin.
        var prevData = prevPageGap(prevPage);
        var gapPt = prevData.gap;
        if (gapPt < MIN_GAP) continue; // Skip full pages

        var capInfo = getCaptionInfo(fr);
        var capH = capInfo.height;
        var totalBlockH = imgH + capH;

        var prevBox = frameBox(prevPage);
        var gapPct = (gapPt / prevBox.h) * 100;
        var blockPct = (totalBlockH / prevBox.h) * 100;
        var diffPt = gapPt - totalBlockH;
        var diffPct = gapPct - blockPct;

        rows.push({
            page: currPgNum,
            prevPage: prevPgNum,
            image: nm,
            imgH: imgH,
            capH: capH,
            totalBlockH: totalBlockH,
            blockPct: blockPct,
            gapPt: gapPt,
            gapPct: gapPct,
            diffPt: diffPt,
            diffPct: diffPct,
            lastLineText: prevData.lastLineText
        });
    } catch(eG) {}
}

rows.sort(function(a, b) { return a.page - b.page; });

var out = [];
for (var r = 0; r < rows.length; r++) {
    var it = rows[r];
    var diffStr = it.diffPt >= 0 ?
        ("+" + it.diffPt.toFixed(1) + " pt (+" + it.diffPct.toFixed(1) + "%) [Fits, " + it.diffPt.toFixed(1) + " pt left]") :
        (it.diffPt.toFixed(1) + " pt (" + it.diffPct.toFixed(1) + "%) [Exceeds by " + Math.abs(it.diffPt).toFixed(1) + " pt]");

    var imgSizeWithCap = it.totalBlockH.toFixed(1) + " pt (" + it.blockPct.toFixed(1) + "%)" +
        (it.capH > 0 ? (" [Img: " + it.imgH.toFixed(1) + " pt + Cap: " + it.capH.toFixed(1) + " pt]") : "");

    var gapStr = it.gapPt.toFixed(1) + " pt (" + it.gapPct.toFixed(1) + "%)";

    out.push([
        (r + 1),
        it.image,
        "p." + it.page,
        "p." + it.prevPage,
        gapStr,
        imgSizeWithCap,
        diffStr,
        "\"" + it.lastLineText + "\""
    ].join(" | "));
}
out.join(NL);
'''


class PrevGapMeasurer:

    LABEL = "measure_prev_gap"

    def __init__(self, app=None):
        self._app = app
        self.output_dir = OUTPUT_DIR
        self.input_dir = INPUT_DIR

    def _resolve_idml(self, target):
        """Resolve a target to an IDML: a direct path, else the Step 1 output, else the input IDML."""
        if os.path.isfile(target):
            return target, os.path.splitext(os.path.basename(target))[0].replace("_injected", "")
        bid = os.path.splitext(os.path.basename(target))[0].replace("_injected", "")
        cand_out = os.path.join(self.output_dir, bid, bid + ".idml")
        if os.path.isfile(cand_out):
            return cand_out, bid
        cand_in = os.path.join(self.input_dir, bid + ".idml")
        if os.path.isfile(cand_in):
            return cand_in, bid
        return None, bid

    def measure(self, target):
        """Open an IDML, measure previous-page gaps for all pushed images, and save the report."""
        idml_path, bid = self._resolve_idml(target)
        if not idml_path or not os.path.isfile(idml_path):
            print(f"[{self.LABEL}] IDML not found for: {target}")
            return
        book_out = os.path.join(self.output_dir, bid)
        os.makedirs(book_out, exist_ok=True)
        report_path = os.path.join(book_out, f"{bid}_prev_page_gap_log.txt")

        print(f"[{self.LABEL}] Opening {bid} ({os.path.basename(idml_path)})...", flush=True)
        indesign_jobs.open_doc(self._app, idml_path)
        raw_out = self._app.DoScript(_EXTENDSCRIPT, JS) or ""
        indesign_jobs.close_doc(self._app)

        lines = [ln.strip() for ln in raw_out.split("\n") if ln.strip()]
        with open(report_path, "w", encoding="utf-8") as f:
            f.write("=" * 140 + "\n")
            f.write(f"PREVIOUS PAGE GAP ANALYSIS LOG FOR: {bid}\n")
            f.write("=" * 140 + "\n")
            f.write(f"Document File: {idml_path}\n")
            f.write("Measurement: Blank gap on previous page between the last body text line and the bottom margin (glue line).\n")
            f.write("Criteria for Pushed Images:\n")
            f.write("  1. Image is at the top of the page (no body text preceding it on that page).\n")
            f.write("  2. Previous page has a genuine empty gap (>= 20.0 pt). Normal full pages of text (< 20 pt) are excluded.\n")
            f.write("Block Height: Total combined height = Image Height + Fig Caption Height.\n")
            f.write(f"Total Pushed Images Causing Gaps: {len(lines)}\n")
            f.write("=" * 140 + "\n\n")
            f.write("# | IMAGE | PAGE NO. | PREV PAGE | PREV PAGE GAP | IMAGE SIZE (WITH CAPTION) | DIFFERENCE (GAP - IMAGE) | LAST LINE ON PREV PAGE\n")
            f.write("-" * 140 + "\n")
            for ln in lines:
                f.write(ln + "\n")

        print(f"[{self.LABEL}] Done! {len(lines)} pushed image gap(s) logged -> {report_path}", flush=True)
        return report_path, len(lines)

    def _targets(self, args):
        """Resolve the requested book(s); no argument means every book folder in output/."""
        if args:
            return args
        return sorted(d for d in os.listdir(self.output_dir) if os.path.isdir(os.path.join(self.output_dir, d)))

    def run(self, args=None):
        """Connect to InDesign and measure each requested book with per-book error isolation."""
        args = args if args is not None else sys.argv[1:]
        targets = self._targets(args)
        if not targets:
            print("Usage: python resize_images/measure_prev_gap.py <book_id_or_path>")
            return
        self._app = indesign_jobs.connect()
        if self._app is None:
            print(f"[{self.LABEL}] Error: Could not connect to Adobe InDesign.")
            return
        for target in targets:
            try:
                self.measure(target)
            except Exception as exc:
                print(f"[{self.LABEL}] ERROR processing {target}: {exc}", flush=True)


def main():
    """Measure previous-page gaps for the requested book(s)."""
    PrevGapMeasurer().run()


if __name__ == "__main__":
    main()
