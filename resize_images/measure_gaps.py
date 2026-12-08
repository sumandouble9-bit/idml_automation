import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from indesign_jobs import JS

STEP1_DIR = os.path.join(HERE, "output")              # step 1 output (input for this measurement)
OUT_DIR = os.path.join(HERE, "gap_measure_output")    # where the real-gap report is written

# Measures the ACTUAL rendered gaps around each anchored image, straight from InDesign geometry, and
# reports them in mm. This is read-only: nothing in the document is changed. Gaps are measured from the
# image frame edge to the real edge of the nearest line of text (baseline +/- an ascent/descent estimate
# from the line's own point size), so the numbers reflect what is visible on the page.
_MEASURE_JS = r'''
var NL = String.fromCharCode(10);
var PT2MM = 25.4 / 72.0;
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
function nameOf(gr) { try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e) { return ""; } }
function anchoredInText(fr) {
    try {
        return fr.parent && fr.parent.constructor &&
            (fr.parent.constructor.name === "Character" || fr.parent.constructor.name === "InsertionPoint");
    } catch(e) { return false; }
}
function paraAt(story, idx) {
    try { if (idx >= 0 && idx < story.characters.length) return story.characters[idx].paragraphs[0]; } catch(e) {}
    return null;
}
// Bottom edge of a paragraph's last line (baseline + descent estimate), or null.
function paraBottom(p) {
    try { var c = p.characters[-1]; return c.baseline + 0.25 * c.pointSize; } catch(e) { return null; }
}
// Top edge of a paragraph's first line (baseline - ascent estimate), or null.
function paraTop(p) {
    try { var c = p.characters[0]; return c.baseline - 0.75 * c.pointSize; } catch(e) { return null; }
}
function mm(pt) { return (pt * PT2MM).toFixed(2) + " mm"; }

var gs = doc.allGraphics;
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
        var gb = fr.geometricBounds;   // [y1,x1,y2,x2], page-relative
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
        var nextPara = capPara ? paraAt(story, capPara.characters[-1].index + 1) : null;

        var pgN = "p." + (page.documentOffset + 1);
        var parts = [];

        // Gap ABOVE the image (text above -> image top)
        if (atTop) {
            parts.push("above=[top margin]");
        } else {
            var pb = prevPara ? paraBottom(prevPara) : null;
            parts.push("above=" + (pb === null ? "?" : mm(top - pb)));
        }
        // Gap image -> fig caption (image bottom -> caption top)
        if (capPara) {
            var ct = paraTop(capPara);
            parts.push("img-cap=" + (ct === null ? "?" : mm(ct - bot)));
        } else {
            parts.push("img-cap=[no caption]");
        }
        // Gap caption -> next paragraph (caption bottom -> next top)
        if (capPara && nextPara && !atBottom) {
            var cb = paraBottom(capPara);
            var nt = paraTop(nextPara);
            parts.push("cap-next=" + ((cb === null || nt === null) ? "?" : mm(nt - cb)));
        } else if (atBottom) {
            parts.push("cap-next=[bottom margin]");
        } else {
            parts.push("cap-next=[none]");
        }

        logs.push([nm, pgN, parts.join(" | ")].join(" | "));
    } catch(eItem) {}
}

logs.join(NL);
'''


class GapMeasurer:
    """Measures the real rendered gaps (above image, image->caption, caption->next) in mm from the STEP 1
    output IDML and writes a report. Read-only: the document is not changed."""

    LABEL = "gap_measure"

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
        """Run the gap measurement on the open document; return the report lines."""
        out = self._app.DoScript(_MEASURE_JS, JS) or ""
        return [ln for ln in out.split("\n") if ln.strip()]

    @staticmethod
    def _write(path, bid, rows):
        """Write the gap report: one line per image with above / image-caption / caption-next gaps in mm."""
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"ACTUAL rendered gaps for {bid} (measured in InDesign, in mm)\n")
            f.write("=" * 110 + "\n")
            f.write("Targets: above=2mm, img-cap=1mm, cap-next=2mm. '[top/bottom margin]' = glued, not measured.\n")
            f.write("Gaps are frame-edge to the nearest text line edge (baseline +/- ascent/descent estimate).\n")
            f.write("=" * 110 + "\n")
            f.write(f"Total images: {len(rows)}\n")
            f.write("=" * 110 + "\n\n")
            f.write("IMAGE | PAGE | GAPS\n")
            f.write("-" * 110 + "\n")
            for ln in rows:
                f.write(ln + "\n")

    def process(self, book):
        """Open one STEP 1 output IDML, measure the gaps, and write the report (no changes to the doc)."""
        idml, bid = self._resolve(book)
        if not os.path.isfile(idml):
            print(f"[{self.LABEL}] no STEP 1 IDML for {bid}: {idml}")
            return
        book_out = os.path.join(self.out_dir, bid)
        os.makedirs(book_out, exist_ok=True)

        indesign_jobs.open_doc(self._app, idml)
        rows = self.measure()
        indesign_jobs.close_doc(self._app)

        report = os.path.join(book_out, bid + "_gap_measure.txt")
        self._write(report, bid, rows)
        print(f"[{self.LABEL}] {bid}: {len(rows)} image(s); report -> {report}")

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
    """Measure the real rendered gaps for the requested book(s) and write per-book reports."""
    GapMeasurer().run(argv)


if __name__ == "__main__":
    main()
