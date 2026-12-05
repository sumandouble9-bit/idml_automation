import os
import sys
import glob

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from indesign_jobs import JS

STEP1_DIR = os.path.join(HERE, "output")          # step 1 output (input for this step)
OUT_DIR = os.path.join(HERE, "step2_output")      # this step's output (new step 2)

_WIDTH_JS = r'''
var NL = String.fromCharCode(10);
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { app.activeDocument.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}
var pageW = doc.documentPreferences.pageWidth;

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

// The placed-picture bounds (the real image), falling back to the frame when no graphic is present.
function picBounds(fr) {
    try { if (fr.graphics.length > 0) return fr.graphics[0].geometricBounds; } catch(e) {}
    return fr.geometricBounds;
}

// Collect every anchored, non-logo image with its page-relative bounds, keyed by page offset.
var gs = doc.allGraphics;
var pages = {};   // offset -> { label, colLeft, colRight, items: [ {name, y1, x1, y2, x2} ] }

for (var g = 0; g < gs.length; g++) {
    try {
        var gr = gs[g];
        var nm = nameOf(gr);
        if (!nm) nm = "Graphic_" + (g + 1);
        if (isLogo(nm)) continue;

        var fr = gr.parent;
        if (!fr || !anchoredInText(fr)) continue;

        var page = null;
        try { page = fr.parentPage; } catch(eP) {}
        if (!page) continue;

        var off = page.documentOffset;
        if (!pages[off]) {
            var mp = page.marginPreferences;
            pages[off] = { label: "p." + (off + 1), colLeft: mp.left, colRight: pageW - mp.right, items: [] };
        }
        var pb = picBounds(fr);   // [y1, x1, y2, x2], page-relative (ruler origin = page)
        pages[off].items.push({ name: nm, y1: pb[0], x1: pb[1], y2: pb[2], x2: pb[3] });
    } catch(eItem) {}
}

// Two images are "side by side" (one line) when their vertical ranges overlap. Such a run is reported as
// ONE row whose width spans from the leftmost picture edge to the rightmost -- i.e. both images' width.
function vOverlap(a, b) {
    return (a.y1 < b.y2 - 1) && (b.y1 < a.y2 - 1);
}

var logs = [];
for (var off in pages) {
    var pg = pages[off];
    var its = pg.items;
    var colW = pg.colRight - pg.colLeft;
    var used = [];
    for (var i = 0; i < its.length; i++) used.push(false);

    for (var i = 0; i < its.length; i++) {
        if (used[i]) continue;
        var group = [its[i]];
        used[i] = true;
        // greedily pull in any later image that overlaps vertically with anything already in the group
        var grew = true;
        while (grew) {
            grew = false;
            for (var j = 0; j < its.length; j++) {
                if (used[j]) continue;
                for (var k = 0; k < group.length; k++) {
                    if (vOverlap(group[k], its[j])) { group.push(its[j]); used[j] = true; grew = true; break; }
                }
            }
        }
        // combined span of the group (one image, or two+ side by side)
        var minLeft = group[0].x1, maxRight = group[0].x2, names = [group[0].name];
        for (var k = 1; k < group.length; k++) {
            if (group[k].x1 < minLeft) minLeft = group[k].x1;
            if (group[k].x2 > maxRight) maxRight = group[k].x2;
            names.push(group[k].name);
        }
        var width = maxRight - minLeft;
        var leftGap = minLeft - pg.colLeft;
        var rightGap = pg.colRight - maxRight;
        if (leftGap < 0) leftGap = 0;
        if (rightGap < 0) rightGap = 0;
        var widthPct = colW > 0 ? (width / colW * 100) : 0;
        var leftPct = colW > 0 ? (leftGap / colW * 100) : 0;
        var rightPct = colW > 0 ? (rightGap / colW * 100) : 0;
        names.sort();

        logs.push([names.join(" + "), pg.label,
                   width.toFixed(1) + " pt (" + widthPct.toFixed(1) + "%)" + (group.length > 1 ? " (" + group.length + " imgs)" : ""),
                   leftGap.toFixed(1) + " pt (" + leftPct.toFixed(1) + "%)",
                   rightGap.toFixed(1) + " pt (" + rightPct.toFixed(1) + "%)"].join(" | "));
    }
}

logs.join(NL);
'''


class Step2WidthLogger:
    """Measures each image's width and its left/right side gap from the STEP 1 output IDML and writes a
    width log into a new step2_output folder. This is a measurement-only pass (the document is not changed)."""

    LABEL = "step2"

    def __init__(self, app=None):
        self._app = app
        self.input_dir = STEP1_DIR
        self.out_dir = OUT_DIR

    def _resolve(self, book):
        """Resolve a book id/path to its STEP 1 output IDML (output/<bid>/<bid>.idml) and its book id."""
        if os.path.isfile(book) and book.lower().endswith(".idml"):
            return book, os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        bid = os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        return os.path.join(self.input_dir, bid, bid + ".idml"), bid

    def measure(self):
        """Run the width/side-gap measurement on the open document; return the log lines."""
        out = self._app.DoScript(_WIDTH_JS, JS) or ""
        return [ln for ln in out.split("\n") if ln.strip()]

    @staticmethod
    def _write_log(path, bid, rows):
        """Write the STEP 2 width log: one line per image with width and left/right side gap."""
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"STEP 2 Image Width / Side-Gap Log for {bid}\n")
            f.write("=" * 120 + "\n")
            f.write("Measured on the STEP 1 output IDML (widths/gaps are AFTER step 1).\n")
            f.write("Left/Right gap = blank space between the picture edge and the COLUMN (page margin) edge.\n")
            f.write("Two images on the same line (side by side) are reported as ONE row; WIDTH = both images' span.\n")
            f.write("=" * 120 + "\n")
            f.write(f"Total Images: {len(rows)}\n")
            f.write("=" * 120 + "\n\n")
            f.write("IMAGE | PAGE NO. | WIDTH | LEFT GAP | RIGHT GAP\n")
            f.write("-" * 120 + "\n")
            for ln in rows:
                f.write(ln + "\n")

    def process(self, book):
        """Open one STEP 1 output IDML, measure widths/side gaps, and write the STEP 2 log (no changes)."""
        idml, bid = self._resolve(book)
        if not os.path.isfile(idml):
            print(f"[{self.LABEL}] no STEP 1 IDML for {bid}: {idml}")
            return
        book_out = os.path.join(self.out_dir, bid)
        os.makedirs(book_out, exist_ok=True)

        indesign_jobs.open_doc(self._app, idml)
        rows = self.measure()
        indesign_jobs.close_doc(self._app)

        report = os.path.join(book_out, bid + "_step2_width_log.txt")
        self._write_log(report, bid, rows)
        print(f"[{self.LABEL}] {bid}: {len(rows)} image(s); log -> {report}")

    def _targets(self, argv):
        """Resolve the requested book(s); no argument means every book with a STEP 1 output folder."""
        if argv:
            return argv
        if not os.path.isdir(self.input_dir):
            return []
        return sorted(d for d in os.listdir(self.input_dir)
                      if os.path.isfile(os.path.join(self.input_dir, d, d + ".idml")))

    def run(self, argv=None):
        """Connect to InDesign and measure each requested book with per-book error isolation."""
        argv = argv if argv is not None else sys.argv[1:]
        books = self._targets(argv)
        if not books:
            print(f"[{self.LABEL}] no books. Run step 1 first (output/<book>/<book>.idml).")
            return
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
    """Run the STEP 2 width/side-gap measurement over the requested book(s)."""
    Step2WidthLogger().run(argv)


if __name__ == "__main__":
    main()
