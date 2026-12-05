import os
import sys
import glob
from math import sqrt

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import geometry as G
import indesign_jobs
from indesign_jobs import JS
from width_boost import WidthBoost

INPUT_DIR = os.path.join(REPO, "final_output_files", "idml_files")
OUT_DIR = os.path.join(HERE, "output")

_STEP1_JS = r'''
var NL = String.fromCharCode(10);
var doc = app.activeDocument;
doc.recompose();
var pageH = doc.documentPreferences.pageHeight;
var pageW = doc.documentPreferences.pageWidth;
var SIDE_MIN_PCT = 15.0;   // every image must leave >= this % of the column blank on EACH side
var GATE_MAX_PCT = 10.0;   // the 40-50% / 30-40% height bands resize only when each side gap <= this %

function isLogo(n) {
    if (!n) return false;
    var u = n.toUpperCase();
    return u.indexOf("LEAF-BOUND") >= 0 || u.indexOf("LOGO") >= 0;
}

function frameBoxH(page) {
    var mp = page.marginPreferences;
    return (pageH - mp.bottom) - mp.top;
}

function frameBoxW(page) {
    var mp = page.marginPreferences;
    return (pageW - mp.right) - mp.left;
}

// The actual placed-picture width (from the graphic), not the frame. For a small image centered in a
// column-wide frame this is the real picture width, so its true side gaps can be measured.
function contentW(fr) {
    try { if (fr.graphics.length > 0) { var gb = fr.graphics[0].geometricBounds; return gb[3] - gb[1]; } } catch(e) {}
    return frameW(fr);
}

// One side's blank gap as a % of the column, for a centered image: (column - picture) / 2 / column.
function sideGapPct(picW, colW) {
    if (colW <= 0) return 0;
    var g = (colW - picW) / 2 / colW * 100;
    return g < 0 ? 0 : g;
}

function frameH(fr) {
    var b = fr.geometricBounds;
    return b[2] - b[0];
}

function frameW(fr) {
    var b = fr.geometricBounds;
    return b[3] - b[1];
}

function nameOf(gr) {
    try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; }
}

function anchoredInText(fr) {
    try {
        return fr.parent && fr.parent.constructor &&
            (fr.parent.constructor.name === "Character" || fr.parent.constructor.name === "InsertionPoint");
    } catch(e) {
        return false;
    }
}

function resizeTo(fr, g, targetH) {
    var curH = frameH(fr);
    if (curH <= 0) return;
    var sc = targetH / curH;
    try {
        g.horizontalScale = g.horizontalScale * sc;
        g.verticalScale = g.verticalScale * sc;
        fr.fit(FitOptions.FRAME_TO_CONTENT);
        try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eC) {}
    } catch(e) {}
}

// Band logic (pct = FULL block height (image + caption) as % of the text frame). Each "by" band shrinks
// the block by a flat base%; each "to" band sets the block to base% of the frame. Bases per band:
// 90% – 100%: by 45                                (always)
// 80% –  90%: by 45                                (always)
// 70% –  80%: by 40                                (always)
// 60% –  70%: by 35                                (always)
// 50% –  60%: by 30                                (always)
// 40% –  50%: by 35               -- GATED: only when each side gap <= 10% of the column
// 35% –  40%: TO 30% of frame     -- GATED: only when each side gap <= 10% of the column
// 30% –  35%: GROW TO 40% of frame -- always (no side-gap condition)
// 25% –  30%: GROW TO 30% of frame -- always (no side-gap condition)
// 20% –  25%: GROW TO 25% of frame -- always (no side-gap condition)
// < 20%: not resized
// mode "by" -> reduce the block height by base%; mode "to" -> set the block to base% of frame.
// gated -> this height band resizes only when the image already has <= 10% side gaps on BOTH sides.
function bandPlan(pct) {
    if (pct >= 90) return { mode: "by", base: 45, floor: 90, gated: false };   // 90-100%
    if (pct >= 80) return { mode: "by", base: 45, floor: 80, gated: false };   // 80-90%
    if (pct >= 70) return { mode: "by", base: 40, floor: 70, gated: false };   // 70-80%
    if (pct >= 60) return { mode: "by", base: 35, floor: 60, gated: false };   // 60-70%
    if (pct >= 50) return { mode: "by", base: 30, floor: 50, gated: false };   // 50-60%
    if (pct >= 40) return { mode: "by", base: 35, floor: 40, gated: true };    // 40-50% (needs <=10% side gaps)
    if (pct >= 35) return { mode: "to", base: 30, floor: 35, gated: true };    // 35-40% -> 30% of frame (needs <=10% side gaps)
    if (pct >= 30) return { mode: "to", base: 40, floor: 30, gated: false, grow: true };  // 30-35% -> GROW to 40% of frame
    if (pct >= 25) return { mode: "to", base: 30, floor: 25, gated: false, grow: true };  // 25-30% -> GROW to 30% of frame
    if (pct >= 20) return { mode: "to", base: 25, floor: 20, gated: false, grow: true };  // 20-25% -> GROW to 25% of frame
    return { mode: "none", base: 0, floor: 0, gated: false };
}

function bandName(pct) {
    if (pct >= 90) return "90-100%";
    if (pct >= 80) return "80-90%";
    if (pct >= 70) return "70-80%";
    if (pct >= 60) return "60-70%";
    if (pct >= 50) return "50-60%";
    if (pct >= 40) return "40-50%";
    if (pct >= 35) return "35-40%";
    if (pct >= 30) return "30-35%";
    if (pct >= 25) return "25-30%";
    if (pct >= 20) return "20-25%";
    return "<20%";
}

// Detect caption paragraph (next paragraph or within same paragraph) and measure its height
function getCaptionInfo(fr) {
    try {
        var anchor = fr.parent;
        var imgPara = anchor.paragraphs[0];
        var story = imgPara.parentStory;
        var capPara = null;

        // 1. Check paragraph immediately after the image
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

        // 2. Fallback: check if the image's own paragraph contains caption text
        if (!capPara) {
            try {
                var selfText = String(imgPara.contents).replace(/^\s+/, "");
                if (selfText.indexOf("[Illustration") === 0 || selfText.indexOf("Illustration") === 0 ||
                    selfText.indexOf("Figure") === 0 || selfText.indexOf("Fig.") === 0) {
                    capPara = imgPara;
                }
            } catch(eS) {}
        }

        if (!capPara) return { para: null, height: 0, text: "" };

        var lines = capPara.lines.length || 1;
        var pts = 9;
        try { pts = capPara.lines[0].pointSize; } catch(ePt) {}
        if (!(pts > 0) || pts > 100) pts = 9;
        var lead = pts * 1.2;
        try {
            var ld = capPara.lines[0].leading;
            // InDesign returns Leading.AUTO (enum value ~1635019122) when auto-leading is set.
            // Only accept explicit numeric leading within a normal typographic range (<= 100 pt).
            if (ld > 0 && ld <= 100) lead = ld;
        } catch(eL) {}
        var sb = 0, sa = 0;
        try { sb = capPara.spaceBefore; if (!(sb >= 0) || sb > 100) sb = 0; } catch(eSb) {}
        try { sa = capPara.spaceAfter;  if (!(sa >= 0) || sa > 100) sa = 0; } catch(eSa) {}

        var capH = lines * lead + sb + sa + 4;
        if (capH > 250) capH = lines * (pts * 1.2) + 4;
        var capText = "";
        try { capText = String(capPara.contents).replace(/[\r\n\t]+/g, " ").replace(/^\s+|\s+$/g, ""); } catch(eCT) {}
        if (capText.length > 50) capText = capText.substring(0, 47) + "...";

        return { para: capPara, height: capH, text: capText };
    } catch(e) {
        return { para: null, height: 0, text: "" };
    }
}

var gs = doc.allGraphics;
var cnt = 0;
var logs = [];

for (var g = 0; g < gs.length; g++) {
    try {
        var gr = gs[g];
        var nm = nameOf(gr);
        if (!nm) nm = "Graphic_" + (g + 1);

        if (isLogo(nm)) {
            logs.push([nm, "-", "-", "-", "NOT RESIZED", "Logo graphic (excluded from resize)"].join(" | "));
            continue;
        }

        var fr = gr.parent;
        if (!fr) {
            logs.push([nm, "-", "-", "-", "NOT RESIZED", "No parent frame found"].join(" | "));
            continue;
        }

        var page = null;
        try { page = fr.parentPage; } catch(eP) {}
        var pgN = page ? ("p." + (page.documentOffset + 1)) : "Pasteboard";

        if (!anchoredInText(fr)) {
            var inCell = false;
            try { inCell = (fr.parent && fr.parent.constructor.name === "Cell"); } catch(eC) {}
            var reason = inCell ? "Inside table cell (not inline body text)" : "Not anchored in text (floating/master page)";
            var b0 = fr.geometricBounds;
            var h0 = (b0[2] - b0[0]).toFixed(1);
            var w0 = (b0[3] - b0[1]).toFixed(1);
            logs.push([nm, pgN, w0 + " x " + h0 + " pt", "-", "NOT RESIZED", reason].join(" | "));
            continue;
        }

        if (page === null) {
            logs.push([nm, "Pasteboard", "-", "-", "NOT RESIZED", "On pasteboard (no page assigned)"].join(" | "));
            continue;
        }

        var fh = frameBoxH(page);
        var imgH = frameH(fr);
        var imgW = frameW(fr);
        if (fh <= 0 || imgH <= 0) {
            logs.push([nm, pgN, "-", "-", "NOT RESIZED", "Invalid frame or image height (<= 0)"].join(" | "));
            continue;
        }

        // Image height + Fig Caption height come together as Origin Height
        var capInfo = getCaptionInfo(fr);
        var capH = capInfo.height;
        var capText = capInfo.text;
        var originH = imgH + capH;
        var pct = (originH / fh) * 100;

        // WIDTH FIT (only for the 30-40% bands: 30-35% and 35-40%): the image must leave at least
        // SIDE_MIN_PCT% of the column blank on EACH side. The maximum picture width is therefore
        // column * (1 - 2*SIDE_MIN_PCT/100). The real picture width is read from the placed graphic, so a
        // small centered image already inside those gutters is left alone; only an image wider than that is
        // scaled down (aspect kept) to it.
        if (pct >= 30 && pct < 40) {
            var colW = frameBoxW(page);
            var maxPicW = colW * (1 - 2 * SIDE_MIN_PCT / 100);
            var picW = contentW(fr);
            if (picW > maxPicW + 1 && maxPicW >= 36) {
                var wScale = maxPicW / picW;
                resizeTo(fr, gr, frameH(fr) * wScale);    // scale the whole image down to the gutter width
                cnt++;
                logs.push([nm, pgN,
                           picW.toFixed(1) + " pt wide (side gaps " + sideGapPct(picW, colW).toFixed(1) + "%)",
                           (picW * wScale).toFixed(1) + " pt wide (side gaps " + SIDE_MIN_PCT.toFixed(0) + "%)",
                           "RESIZED",
                           "Width: side gaps < " + SIDE_MIN_PCT.toFixed(0) + "% -> fit to " + maxPicW.toFixed(1) + " pt (" + SIDE_MIN_PCT.toFixed(0) + "% each side)"].join(" | "));
                imgH = frameH(fr); imgW = frameW(fr);     // refresh for the height band below
                originH = imgH + capH;
                pct = (originH / fh) * 100;
            }
        }

        var plan = bandPlan(pct);

        var origStr = originH.toFixed(1) + " pt (" + pct.toFixed(1) + "% of frame)" +
            (capH > 0 ? " [Image: " + imgH.toFixed(1) + " pt + Fig Caption: " + capH.toFixed(1) + " pt" + (capText ? " \"" + capText + "\"" : "") + "]" : " [Image: " + imgH.toFixed(1) + " x " + imgW.toFixed(1) + " pt]");

        if (plan.mode === "none") {
            logs.push([nm, pgN, origStr, "-", "NOT RESIZED", "Below 20% of frame (" + pct.toFixed(1) + "% < 20%) -> deferred"].join(" | "));
            continue;
        }

        // GATE: the 40-50% and 30-40% bands resize only when the image already sits near full width --
        // each side gap <= GATE_MAX_PCT% of the column. Otherwise the image is left at its current size.
        if (plan.gated) {
            var sg = sideGapPct(contentW(fr), frameBoxW(page));
            if (sg > GATE_MAX_PCT) {
                logs.push([nm, pgN, origStr, "-", "NOT RESIZED", "Band " + bandName(pct) + " but side gaps " + sg.toFixed(1) + "% > " + GATE_MAX_PCT.toFixed(0) + "% -> not height-resized"].join(" | "));
                continue;
            }
        }

        // "by"  -> reduce the block height by base%.
        // "to"  -> set the combined block height to base% of the frame height.
        var shrinkPct = plan.base;
        var targetTotal = (plan.mode === "to") ? fh * (plan.base / 100) : originH * (1 - shrinkPct / 100);
        var nhImg = targetTotal - capH;
        if (nhImg < 36) nhImg = 36; // Floor safety to prevent negative/zero image height

        var noChange = plan.grow ? (Math.abs(imgH - nhImg) <= 1) : (imgH - nhImg <= 1);
        if (noChange) {
            logs.push([nm, pgN, origStr, "-", "NOT RESIZED", "Band " + bandName(pct) + " target would change the image <= 1 pt" + (plan.grow ? "" : " (or would enlarge it)") + " -> left as-is"].join(" | "));
            continue;
        }

        resizeTo(fr, gr, nhImg);
        cnt++;

        var sc = nhImg / imgH;
        var nwImg = imgW * sc;
        var newTotal = nhImg + capH;
        var newPct = (newTotal / fh) * 100;

        var newStr = newTotal.toFixed(1) + " pt (" + newPct.toFixed(1) + "% of frame)" +
            (capH > 0 ? " [Image: " + nhImg.toFixed(1) + " x " + nwImg.toFixed(1) + " pt + Fig Caption: " + capH.toFixed(1) + " pt]" : " [Image: " + nhImg.toFixed(1) + " x " + nwImg.toFixed(1) + " pt]");

        var actionStr = (plan.mode === "to")
            ? ((plan.grow ? "grown to " : "shrunk to ") + plan.base + "% of frame")
            : ("shrunk by " + plan.base + "%");
        logs.push([nm, pgN, origStr, newStr, "RESIZED", "Band " + bandName(pct) + " -> " + actionStr].join(" | "));
    } catch(eItem) {
        logs.push([(nameOf(gs[g]) || ("Graphic_" + (g + 1))), "-", "-", "-", "ERROR", eItem.message].join(" | "));
    }
}
doc.recompose();
"STEP1=" + cnt + NL + logs.join(NL);
'''


class Step1BandResizer:

    def __init__(self, app):
        self._app = app

    def resize(self):
        """Apply the STEP 1 band-table shrink on the open document; return (count, log_lines)."""
        out = self._app.DoScript(_STEP1_JS, JS) or ""
        lines = [ln for ln in out.split("\n") if ln.strip()]
        count = 0
        if lines and lines[0].startswith("STEP1="):
            try:
                count = int(lines[0].split("=", 1)[1])
            except ValueError:
                count = 0
            lines = lines[1:]
        return count, lines


class Plan:

    def __init__(self, name, max_h, min_h):
        self.name = name
        self.max_h = max_h
        self.min_h_abs = min_h


class Step1Pipeline:

    LABEL = "step1"

    def __init__(self, app=None):
        self._app = app
        self.input_dir = INPUT_DIR
        self.out_dir = OUT_DIR

    @staticmethod
    def _list_images_js():
        """ExtendScript: list every non-logo linked image as 'name|frameW|frameH' (points), one per line."""
        return (
            'var doc=app.activeDocument; try{doc.recompose();}catch(e){}'
            'var gs=doc.allGraphics, out=[];'
            'for(var g=0;g<gs.length;g++){ try{ var gr=gs[g]; var fr=gr.parent;'
            ' var nm=""; try{ nm=gr.itemLink?gr.itemLink.name:""; }catch(e){}'
            ' if(!nm) continue; var U=nm.toUpperCase(); if(U.indexOf("LOGO")>=0||U.indexOf("LEAF-BOUND")>=0) continue;'
            ' var b=fr.geometricBounds; var w=(b[3]-b[1]).toFixed(2), h=(b[2]-b[0]).toFixed(2);'
            ' out.push(nm+"|"+w+"|"+h); }catch(e2){} }'
            'out.join(String.fromCharCode(10));'
        )

    @staticmethod
    def _bounds(w, h):
        """From a placed image's width/height (pt), return (image_h, image_h*rmin) per the area/column rules."""
        if w <= 0 or h <= 0:
            return None
        aspect = w / h
        h_width = G.TEXT_WIDTH_PT / aspect
        h_frame = G.FRAME_HEIGHT_PT - G.PAD_PT
        h_area_max = sqrt(G.AREA_MAX / aspect)
        max_h = min(h_width, h_frame, h_area_max)
        min_h = min(sqrt(G.AREA_MIN / aspect), max_h)
        return max_h, min_h

    def _plans_from_doc(self):
        """Build each placed image's size range from the IDML geometry only (keyed by link name)."""
        rows = self._app.DoScript(self._list_images_js(), indesign_jobs.JS) or ""
        seen, plans = set(), []
        for row in rows.split("\n"):
            parts = row.strip().split("|")
            if len(parts) != 3:
                continue
            name, w, h = parts[0].strip(), parts[1], parts[2]
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            try:
                band = self._bounds(float(w), float(h))
            except ValueError:
                band = None
            if band:
                plans.append(Plan(name, band[0], band[1]))
        return plans

    def _resolve(self, book):
        """Resolve a book id/path to the plain built IDML (<book>.idml, never _injected) and its book id."""
        if os.path.isfile(book) and book.lower().endswith(".idml"):
            return book, os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        bid = os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        return os.path.join(self.input_dir, bid + ".idml"), bid

    @staticmethod
    def _write_step1_log(path, bid, step1, step1_log):
        """Write the STEP 1 log: the band table and one line per image with full before/after numbers."""
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"STEP 1 Image Resize Log for {bid}\n")
            f.write("=" * 140 + "\n")
            f.write("Band Rules Applied (based on FULL block height = image + caption as % of text frame):\n")
            f.write("  90% - 100% of frame -> shrink image by 45\n")
            f.write("  80% -  90% of frame -> shrink image by 45\n")
            f.write("  70% -  80% of frame -> shrink image by 40\n")
            f.write("  60% -  70% of frame -> shrink image by 35\n")
            f.write("  50% -  60% of frame -> shrink image by 30\n")
            f.write("  40% -  50% of frame -> shrink image by 35   (only when each side gap <= 10% of column)\n")
            f.write("  35% -  40% of frame -> shrink image TO 30% of frame   (only when each side gap <= 10% of column)\n")
            f.write("  30% -  35% of frame -> GROW image TO 40% of frame   (always, no side-gap condition)\n")
            f.write("  25% -  30% of frame -> GROW image TO 30% of frame   (always, no side-gap condition)\n")
            f.write("  20% -  25% of frame -> GROW image TO 25% of frame   (always, no side-gap condition)\n")
            f.write("  < 20% of frame      -> NOT RESIZED (deferred / below 20%)\n")
            f.write("Width Rule (only for 30-40% bands): the image must keep at least 15% of the column blank on EACH side\n")
            f.write("  -> an image wider than column*(1 - 2*15%) is scaled down to that width (aspect kept).\n")
            f.write("Width Boost (by COMBINED width % of column, width only; side-by-side images count as one):\n")
            f.write("  < 20% -> NOT resized; 20-25% -> 45%; 25-30% -> 40%; 30-35% -> 45%; 35-40% -> 50%; 40-45% -> 55%; 45-50% -> 50%.\n")
            f.write("Width Shrink: a near-full-width image with side gap <= 10% of column is shrunk so each side gets 15%.\n")
            f.write("=" * 140 + "\n")
            f.write(f"Total Graphics in Document: {len(step1_log)}   |   Total Resized: {step1}   |   Step 2: Disabled (Step 1 only)\n")
            f.write("=" * 140 + "\n")
            f.write("\n")
            f.write("IMAGE | PAGE NO. | ORIGIN SIZE IMAGE | RESIZED IMAGE | RESIZED OR NOT | REASON\n")
            f.write("-" * 140 + "\n")
            for ln in step1_log:
                f.write(ln + "\n")

    def process(self, book):
        """Open one IDML, run STEP 1 only, export the IDML/PDF, and write the STEP 1 log."""
        idml, bid = self._resolve(book)
        if not os.path.isfile(idml):
            print(f"[{self.LABEL}] no IDML for {bid}: {idml}")
            return
        book_out = os.path.join(self.out_dir, bid)
        os.makedirs(book_out, exist_ok=True)

        indesign_jobs.open_doc(self._app, idml)
        plans = self._plans_from_doc()
        step1, step1_log = Step1BandResizer(self._app).resize()
        wcount, wlog = WidthBoost(self._app).apply()
        if wlog:
            step1_log += wlog
        print(f"[{self.LABEL}] {bid}: {len(plans)} image(s); step1 resized: {step1}; width-boosted: {wcount}")

        out_idml = os.path.join(book_out, bid + ".idml")
        out_pdf = os.path.join(book_out, bid + ".pdf")
        indesign_jobs.export_idml(self._app, out_idml)
        try:
            indesign_jobs.export_pdf(self._app, out_pdf)
        except Exception as exc:
            print(f"[{self.LABEL}] PDF export skipped (is {os.path.basename(out_pdf)} open?): {exc}")
        indesign_jobs.close_doc(self._app)

        step1_report = os.path.join(book_out, bid + "_step1_log.txt")
        self._write_step1_log(step1_report, bid, step1, step1_log)
        print(f"[{self.LABEL}] {bid}: -> {out_idml} ; log -> {step1_report}")

    def _targets(self, argv):
        """Resolve the requested book(s); no argument means every plain <book>.idml (not _injected)."""
        return argv or sorted(p for p in glob.glob(os.path.join(self.input_dir, "*.idml")) if not p.endswith("_injected.idml"))

    def run(self, argv=None):
        """Connect to InDesign and process each requested book with per-book error isolation."""
        argv = argv if argv is not None else sys.argv[1:]
        books = self._targets(argv)
        self._app = indesign_jobs.connect()
        if self._app is None:
            print(f"[{self.LABEL}] could not connect to InDesign.")
            return
        os.makedirs(self.out_dir, exist_ok=True)
        for book in books:
            try:
                self.process(book)
            except Exception as exc:
                print(f"[{self.LABEL}] ERROR on {book}: {exc}")


def main(argv=None):
    """Run the STEP 1 resize pipeline over the requested book(s)."""
    Step1Pipeline().run(argv)


if __name__ == "__main__":
    main()
