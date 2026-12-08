import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from indesign_jobs import JS

STEP1_DIR = os.path.join(HERE, "output")

# Read-only diagnostic: dumps the real anchored-object settings and the geometry around each image so we
# can see EXACTLY which property controls the space BELOW the picture (image -> caption). Changes nothing.
_INSPECT_JS = r'''
var NL = String.fromCharCode(10);
var PT2MM = 25.4 / 72.0;
var doc = app.activeDocument;
try { doc.recompose(); } catch(e) {}
try { doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN; } catch(e) {}

function isLogo(n){ if(!n) return false; var u=n.toUpperCase(); return u.indexOf("LEAF-BOUND")>=0||u.indexOf("LOGO")>=0; }
function nameOf(gr){ try{ return gr.itemLink?gr.itemLink.name:""; }catch(e){ return ""; } }
function anchoredInText(fr){ try{ return fr.parent&&fr.parent.constructor&&(fr.parent.constructor.name==="Character"||fr.parent.constructor.name==="InsertionPoint"); }catch(e){ return false; } }
function paraAt(story, idx){ try{ if(idx>=0&&idx<story.characters.length) return story.characters[idx].paragraphs[0]; }catch(e){} return null; }
function mm(pt){ return (pt*PT2MM).toFixed(2); }

var gs = doc.allGraphics;
var out = [];
var shownProps = false;
var done = 0;

for (var i = 0; i < gs.length && done < 6; i++) {
    try {
        var gr = gs[i];
        var nm = nameOf(gr); if(!nm) nm = "Graphic_"+(i+1);
        if (isLogo(nm)) continue;
        var fr = gr.parent;
        if (!fr || !anchoredInText(fr)) continue;

        var page=null; try{ page=fr.parentPage; }catch(eP){}
        var pgN = page ? ("p."+(page.documentOffset+1)) : "p.?";
        var gb = fr.geometricBounds;           // [y1,x1,y2,x2]
        var aos = fr.anchoredObjectSettings;

        // One-time: list EVERY property name on anchoredObjectSettings with its value (so we know the
        // real below/after lever, if any, exists).
        if (!shownProps) {
            shownProps = true;
            out.push("=== anchoredObjectSettings properties (image " + nm + ") ===");
            var pr = aos.reflect.properties;
            for (var p = 0; p < pr.length; p++) {
                var pnm = pr[p].name;
                var val = "?";
                try { val = String(aos[pnm]); } catch(ev) { val = "<err>"; }
                out.push("    " + pnm + " = " + val);
            }
            out.push("=== end properties ===");
        }

        var anchor = fr.parent;
        var imgPara=null; try{ imgPara=anchor.paragraphs[0]; }catch(e){}
        var story = imgPara ? imgPara.parentStory : null;
        var lastIdx = imgPara ? imgPara.characters[-1].index : -1;
        var capPara = story ? paraAt(story, lastIdx+1) : null;

        var imgLead="?", imgLeadAuto="?", imgSpAfter="?", imgBaseline="?";
        try { imgLead = String(imgPara.leading); } catch(e){}
        try { imgSpAfter = mm(imgPara.spaceAfter); } catch(e){}
        try { imgBaseline = imgPara.characters[0].baseline.toFixed(1); } catch(e){}

        var capLead="?", capSpBefore="?", capBaseline="?", capPS="?";
        if (capPara) {
            try { capLead = String(capPara.leading); } catch(e){}
            try { capSpBefore = mm(capPara.spaceBefore); } catch(e){}
            try { capBaseline = capPara.characters[0].baseline.toFixed(1); } catch(e){}
            try { capPS = String(capPara.characters[0].pointSize); } catch(e){}
        }

        out.push(nm + " | " + pgN +
            " | imgTop=" + gb[0].toFixed(1) + " imgBot=" + gb[2].toFixed(1) +
            " | anchorLineBaseline=" + imgBaseline +
            " | imgPara.leading=" + imgLead + " spaceAfter(mm)=" + imgSpAfter +
            " | capLead=" + capLead + " capSpBefore(mm)=" + capSpBefore +
            " capBaseline=" + capBaseline + " capPS=" + capPS +
            " | imgBot->capBaseline(mm)=" + (capBaseline!=="?" ? mm(parseFloat(capBaseline)-gb[2]) : "?"));
        done++;
    } catch(eItem) { out.push("ERR " + eItem); }
}

out.join(NL);
'''


class AnchorInspector:
    """Read-only: dumps anchored-object settings + surrounding geometry for the first few images, to find
    the real lever that controls the space below the picture."""

    LABEL = "inspect_anchor"

    def __init__(self, app=None):
        self._app = app
        self.input_dir = STEP1_DIR

    def _resolve(self, book):
        """Resolve a book id/path to its STEP 1 output IDML and book id."""
        if os.path.isfile(book) and book.lower().endswith(".idml"):
            return book, os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        bid = os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        return os.path.join(self.input_dir, bid, bid + ".idml"), bid

    def process(self, book):
        """Open one STEP 1 output IDML and print the anchored-object diagnostic (no changes)."""
        idml, bid = self._resolve(book)
        if not os.path.isfile(idml):
            print(f"[{self.LABEL}] no STEP 1 IDML for {bid}: {idml}")
            return
        indesign_jobs.open_doc(self._app, idml)
        out = self._app.DoScript(_INSPECT_JS, JS) or ""
        indesign_jobs.close_doc(self._app)
        print(f"===== {bid} =====")
        print(out)

    def run(self, argv=None):
        """Connect to InDesign and inspect each requested book."""
        argv = argv if argv is not None else sys.argv[1:]
        if not argv:
            if os.path.isdir(self.input_dir):
                argv = sorted(d for d in os.listdir(self.input_dir)
                              if os.path.isfile(os.path.join(self.input_dir, d, d + ".idml")))[:1]
        if not argv:
            print(f"[{self.LABEL}] no books. Run step 1 first.")
            return
        self._app = indesign_jobs.connect()
        if self._app is None:
            print(f"[{self.LABEL}] could not connect to InDesign.")
            return
        for book in argv:
            try:
                self.process(book)
            except Exception as exc:
                print(f"[{self.LABEL}] ERROR on {book}: {exc}")


def main(argv=None):
    """Inspect the anchored-object settings for the requested book(s)."""
    AnchorInspector().run(argv)


if __name__ == "__main__":
    main()
