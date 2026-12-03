import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RESIZE_DIR = HERE
REPO = os.path.dirname(HERE)
CLASSIFIER_DIR = os.path.join(REPO, "image_classifier")
sys.path.insert(0, HERE)
sys.path.insert(0, CLASSIFIER_DIR)

import indesign_jobs
from idml_paragraphs import Paragraph


class Step4Config:
    """Thresholds that govern the Step 4 live above-paragraph reflow loop (no resizing is ever done)."""

    def __init__(self):
        self.min_gap_pt = 20.0               # a genuine previous-page gap is at least this
        self.n_context = 3                   # try up to 3 body paragraphs above the image (ABOVE-1/2/3)
        self.limit = 10                      # process only the first N distinct images (None = all)
        self.export = True                   # export the IDML + PDF (pass 'log' on the CLI for log-only)
        self.max_passes = 6                  # re-scan + re-fix this many times (shifting moves other images)
        self.max_attempts = 2                # per image, across passes, before giving up on it


class MoveCandidate:
    """One ABOVE paragraph Step 4 may move below the image: its label, its side, and its text."""

    def __init__(self, label, side, text):
        self.label = label
        self.side = side                      # always "above" in this step
        self.text = text


class GapImage:
    """An image that currently causes a previous-page gap on the LIVE document, with its neighbours."""

    def __init__(self, name, path, prev_page, gap, diff, top_off=0.0):
        self.name = name
        self.path = path                      # the image file path reported by InDesign
        self.prev_page = prev_page
        self.gap = gap
        self.diff = diff                      # gap% - image% (negative = image exceeds the gap)
        self.top_off = top_off                # pt the image top sits below its own page's top margin
        self.above = []                       # [(style, text)] nearest-first, raw (unfiltered)


class ReflowEngine:
    """Drives InDesign: scan the live document for images that cause a previous-page gap, and move a
    neighbour (above) paragraph across an image. No resizing is performed by Step 4."""

    _PREFIX_LEN = 32

    _MOVE_JS = r'''
    var NL = String.fromCharCode(10);
    var IMG = "__IMG__", PREFIX = "__PREFIX__", SIDE = "__SIDE__";

    var doc = app.activeDocument;
    doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN;
    doc.recompose();
    var pageH = doc.documentPreferences.pageHeight;

    function baseName(p){ if(!p) return ""; var s=String(p).replace(/\\/g,"/"); s=s.substring(s.lastIndexOf("/")+1); return s; }
    function nameOf(gr){ try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e){ return ""; } }
    function anchoredInText(fr){ try { return fr.parent && fr.parent.constructor && (fr.parent.constructor.name==="Character"||fr.parent.constructor.name==="InsertionPoint"); } catch(e){ return false; } }

    var mainStory=null, maxLen=-1;
    for (var s=0; s<doc.stories.length; s++){ try { if (doc.stories[s].characters.length>maxLen){ maxLen=doc.stories[s].characters.length; mainStory=doc.stories[s]; } } catch(eS){} }

    function bodyFrameOn(page){
        try { var tfs=page.textFrames, best=null, bestLen=-1;
            for (var i=0;i<tfs.length;i++){ try { if (mainStory && tfs[i].parentStory.id===mainStory.id){ var L=tfs[i].characters.length; if (L>bestLen){ bestLen=L; best=tfs[i]; } } } catch(eF){} }
            return best; } catch(e){ return null; }
    }
    function gapOn(page){
        var mp=page.marginPreferences; var marginTop=mp.top, marginBot=pageH-mp.bottom; var fH=marginBot-marginTop;
        var tf=bodyFrameOn(page); var lastBase=marginTop;
        try { if (tf && tf.lines.length>0) lastBase=tf.lines[-1].baseline; } catch(eL){}
        var gap=marginBot-lastBase; if (gap<0) gap=0;
        return { gap:gap, pct:(fH>0 ? gap/fH*100 : 0), frameH:fH };
    }
    function isCaptionPara(p){
        var sn=""; try { sn=String(p.appliedParagraphStyle.name).toLowerCase(); } catch(e){}
        var tx=""; try { tx=String(p.contents).replace(/^\s+/, ""); } catch(e){}
        return (sn.indexOf("caption")>=0 || sn.indexOf("fig")>=0 || sn.indexOf("illus")>=0 ||
                tx.indexOf("[Illustration")===0 || tx.indexOf("Illustration")===0 ||
                tx.indexOf("Figure")===0 || tx.indexOf("Fig.")===0 || tx.indexOf("Fig ")===0);
    }

    // Locate the target image's anchored frame.
    function findImageFrame(){
        var gs=doc.allGraphics;
        for (var g=0; g<gs.length; g++){
            try { var gr=gs[g]; if (baseName(nameOf(gr))!==IMG) continue;
                var fr=gr.parent; if (!anchoredInText(fr)) continue; return fr; } catch(e){}
        }
        return null;
    }
    // The image's own paragraph, and the last of its following fig-caption paragraphs.
    function imageParagraph(fr){ try { return fr.parent.paragraphs[0]; } catch(e){ return null; } }
    function lastCaptionParagraph(ap){
        try { var st=ap.parentStory; var idx=ap.insertionPoints[-1].index; var last=ap;
            for (var k=0; k<2 && idx<st.characters.length; k++){
                var p=st.insertionPoints[idx].paragraphs[0];
                if (!isCaptionPara(p)) break; last=p; idx=p.insertionPoints[-1].index;
            }
            return last; } catch(e){ return ap; }
    }
    // Find, on the requested side of the image paragraph, the body paragraph whose text starts with PREFIX.
    function normalize(s){ return String(s).replace(/^\s+/, "").replace(/\s+/g," "); }
    function findSourceParagraph(ap){
        // Walk insertion points out from the image paragraph (O(few)), not the whole story.
        try { var st=ap.parentStory;
            if (SIDE==="above"){ var ai=ap.insertionPoints[0].index-1, c=0;
                while (ai>=0 && c<20){ var p=st.insertionPoints[ai].paragraphs[0];
                    if (normalize(p.contents).substr(0, PREFIX.length)===PREFIX) return p;
                    ai=p.insertionPoints[0].index-1; c++; }
            } else { var bi=ap.insertionPoints[-1].index, c2=0;
                while (bi<st.characters.length && c2<20){ var p2=st.insertionPoints[bi].paragraphs[0];
                    if (normalize(p2.contents).substr(0, PREFIX.length)===PREFIX) return p2;
                    var nb=p2.insertionPoints[-1].index; if (nb<=bi) break; bi=nb; c2++; }
            }
        } catch(e){}
        return null;
    }

    function prevPageGapOf(fr){
        try { var pg=fr.parentPage; if (!pg || pg.documentOffset<1) return null;
            return gapOn(doc.pages[pg.documentOffset-1]); } catch(e){ return null; }
    }
    function blockHeight(fr, gi){
        try { var b=fr.geometricBounds; var imgH=b[2]-b[0];
            return { imgH:imgH, blockPct:(gi.frameH>0 ? imgH/gi.frameH*100 : 0) }; } catch(e){ return {imgH:0, blockPct:0}; }
    }

    function pageIndexOf(fr){ try { return fr.parentPage.documentOffset; } catch(e){ return -1; } }

    var fr=findImageFrame();
    if (fr===null){ "RESULT|notfound|0|0|0|0|0"; }
    else {
        var ap=imageParagraph(fr);
        var src=ap?findSourceParagraph(ap):null;
        if (src===null){ "RESULT|nosrc|0|0|0|0|0"; }
        else {
            var giBefore=prevPageGapOf(fr); var gapBefore=giBefore?giBefore.gap:0;
            var pageBefore=pageIndexOf(fr);

            // Move the source paragraph to the far side of the image: above->after the caption, below->before the image.
            try {
                if (SIDE==="above"){ var dest=lastCaptionParagraph(ap); src.texts[0].move(LocationOptions.AFTER, dest.insertionPoints[-1]); }
                else { src.texts[0].move(LocationOptions.BEFORE, ap.insertionPoints[0]); }
            } catch(eM){ "RESULT|moveerr|0|0|0|0|0|"; }
            doc.recompose();

            var fr2=findImageFrame();
            var giAfter=fr2?prevPageGapOf(fr2):null; var gapAfter=giAfter?giAfter.gap:gapBefore;
            var pageAfter=fr2?pageIndexOf(fr2):pageBefore;
            var bh=fr2&&giAfter?blockHeight(fr2, giAfter):{imgH:0, blockPct:0};
            var diffPct=(giAfter?giAfter.pct:0)-bh.blockPct;
            // The move is always KEPT (cumulative). It "fits" when the image now fits its gap or dropped
            // onto an earlier page. Python decides whether to add the next above paragraph or skip.
            var fits=((diffPct>=0) || (pageAfter>=0 && pageBefore>=0 && pageAfter<pageBefore))?"1":"0";
            "RESULT|kept|"+gapBefore.toFixed(1)+"|"+gapAfter.toFixed(1)+"|"+diffPct.toFixed(1)+"|"+fits+"|"+pageAfter;
        }
    }
    '''

    _MEASURE_JS = r'''
    var IMG = "__IMG__";
    var doc = app.activeDocument;
    doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN;
    doc.recompose();
    var pageH = doc.documentPreferences.pageHeight;

    function baseName(p){ if(!p) return ""; var s=String(p).replace(/\\/g,"/"); s=s.substring(s.lastIndexOf("/")+1); return s; }
    function nameOf(gr){ try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e){ return ""; } }
    function anchoredInText(fr){ try { return fr.parent && (fr.parent.constructor.name==="Character"||fr.parent.constructor.name==="InsertionPoint"); } catch(e){ return false; } }
    function bodyFrameOn(page){ try { var tfs=page.textFrames, best=null, bestLen=-1;
        for (var i=0;i<tfs.length;i++){ try { var L=tfs[i].characters.length; if (L>bestLen){ bestLen=L; best=tfs[i]; } } catch(eF){} } return best; } catch(e){ return null; } }
    function gapOn(page){ var mp=page.marginPreferences; var marginTop=mp.top, marginBot=pageH-mp.bottom; var fH=marginBot-marginTop;
        var tf=bodyFrameOn(page); var lastBase=marginTop; try { if (tf && tf.lines.length>0) lastBase=tf.lines[-1].baseline; } catch(eL){}
        var gap=marginBot-lastBase; if (gap<0) gap=0; return { gap:gap, pct:(fH>0 ? gap/fH*100 : 0), frameH:fH }; }

    var fr=null; var gs=doc.allGraphics;
    for (var g=0; g<gs.length; g++){ try { if (baseName(nameOf(gs[g]))===IMG && anchoredInText(gs[g].parent)){ fr=gs[g].parent; break; } } catch(e){} }
    if (fr===null){ "MEASURE|notfound|0|0|0"; }
    else {
        var pg=fr.parentPage;
        if (!pg || pg.documentOffset<1){ "MEASURE|nopage|0|0|0"; }
        else {
            var gi=gapOn(doc.pages[pg.documentOffset-1]);
            var b=fr.geometricBounds; var imgH=b[2]-b[0]; var blockPct=(gi.frameH>0?imgH/gi.frameH*100:0);
            var diff=gi.pct-blockPct; var fits=(diff>=0)?"1":"0";
            "MEASURE|ok|"+gi.gap.toFixed(1)+"|"+diff.toFixed(1)+"|"+fits;
        }
    }
    '''

    _SCAN_JS = r'''
    var NL=String.fromCharCode(10), TAB=String.fromCharCode(9);
    var MIN_GAP=__MIN_GAP__, LIMIT=__LIMIT__;
    var doc=app.activeDocument;
    doc.viewPreferences.rulerOrigin=RulerOrigin.PAGE_ORIGIN; doc.recompose();
    var pageH=doc.documentPreferences.pageHeight;

    function baseName(p){ if(!p) return ""; var s=String(p).replace(/\\/g,"/"); s=s.substring(s.lastIndexOf("/")+1); return s; }
    function nameOf(gr){ try{return gr.itemLink?gr.itemLink.name:"";}catch(e){return "";} }
    function pathOf(gr){ try{return gr.itemLink?gr.itemLink.filePath:"";}catch(e){return "";} }
    function isLogo(n){ if(!n) return false; var u=n.toUpperCase(); return u.indexOf("LEAF-BOUND")>=0||u.indexOf("LOGO")>=0; }
    function anchoredInText(fr){ try{return fr.parent&&(fr.parent.constructor.name==="Character"||fr.parent.constructor.name==="InsertionPoint");}catch(e){return false;} }
    function clean(s){ return String(s).replace(/[\t\n\r]/g," "); }
    function styleOf(p){ try{return clean(p.appliedParagraphStyle.name);}catch(e){return "";} }
    function textOf(p){ try{return clean(p.contents).substr(0,200);}catch(e){return "";} }

    var mainStory=null,maxLen=-1;
    for(var s=0;s<doc.stories.length;s++){ try{ if(doc.stories[s].characters.length>maxLen){maxLen=doc.stories[s].characters.length;mainStory=doc.stories[s];} }catch(eS){} }
    function bodyFrameOn(page){ try{ var tfs=page.textFrames,best=null,bl=-1; for(var i=0;i<tfs.length;i++){try{ if(mainStory&&tfs[i].parentStory.id===mainStory.id){var L=tfs[i].characters.length; if(L>bl){bl=L;best=tfs[i];}}}catch(e){}} return best;}catch(e){return null;} }
    function gapOn(page){ var mp=page.marginPreferences; var mt=mp.top,mb=pageH-mp.bottom,fH=mb-mt; var tf=bodyFrameOn(page),lb=mt; try{if(tf&&tf.lines.length>0)lb=tf.lines[-1].baseline;}catch(e){} var gap=mb-lb; if(gap<0)gap=0; return {gap:gap,pct:(fH>0?gap/fH*100:0),frameH:fH}; }

    var out=[]; var gs=doc.allGraphics;
    for(var g=0;g<gs.length;g++){
      try{
        var gr=gs[g]; var nm=nameOf(gr); if(!nm||isLogo(nm))continue;
        var fr=gr.parent; if(!anchoredInText(fr))continue;
        var inCell=false; try{inCell=(fr.parent&&fr.parent.constructor.name==="Cell");}catch(eC){} if(inCell)continue;
        var pg=fr.parentPage; if(!pg||pg.documentOffset<1)continue;
        var gi=gapOn(doc.pages[pg.documentOffset-1]); if(gi.gap<MIN_GAP)continue;
        var ib=fr.geometricBounds; var imgH=ib[2]-ib[0]; if(imgH<=0)continue;
        // The previous-page gap counts as caused by THIS image only if the image STARTS its own page
        // (it was bumped down to the next page). If body text sits above it on its own page, the
        // previous page's gap is just the normal last-line space and has nothing to do with the image.
        var mpN=pg.marginPreferences; var frameHN=pageH-mpN.top-mpN.bottom;
        var topOff=ib[0]-mpN.top; if(topOff<0)topOff=0;
        if(frameHN>0 && topOff>frameHN*0.33)continue;   // image sits mid-page -> not an image-caused gap
        var diff=gi.pct-(gi.frameH>0?imgH/gi.frameH*100:0);
        if(diff>=0)continue;                         // fits in its gap -> not a problem
        var ap=fr.parent.paragraphs[0]; var st=ap.parentStory;
        out.push("IMG"+TAB+baseName(nm)+TAB+clean(pathOf(gr))+TAB+pg.documentOffset+TAB+gi.gap.toFixed(1)+TAB+diff.toFixed(1)+TAB+topOff.toFixed(0));
        // Above neighbours by insertion-point walk (O(LIMIT) per image), not a full-story paragraph scan.
        var c=0, ai=ap.insertionPoints[0].index-1;
        while(ai>=0 && c<LIMIT){ var pa=st.insertionPoints[ai].paragraphs[0]; out.push("A"+TAB+styleOf(pa)+TAB+textOf(pa)); ai=pa.insertionPoints[0].index-1; c++; }
      }catch(eG){}
    }
    "SCAN"+NL+out.join(NL);
    '''

    def __init__(self, app):
        self.app = app

    def _prefix(self, text):
        """The normalised leading substring used to locate a paragraph inside ExtendScript."""
        return re.sub(r"\s+", " ", text.strip())[:self._PREFIX_LEN]

    def _esc(self, s):
        """Escape a Python string for embedding inside an ExtendScript double-quoted literal."""
        return s.replace("\\", "\\\\").replace('"', '\\"')

    def move(self, image_name, candidate):
        """Move one above paragraph below the image; return a dict with kept/gap/diff/fits."""
        js = self._MOVE_JS
        repl = {
            "__IMG__": self._esc(image_name),
            "__PREFIX__": self._esc(self._prefix(candidate.text)),
            "__SIDE__": candidate.side,
        }
        for k, v in repl.items():
            js = js.replace(k, v)
        raw = (self.app.DoScript(js, indesign_jobs.JS) or "").strip()
        return self._parse(raw, "RESULT", ("status", "gap_before", "gap_after", "diff", "fits", "page"))

    def measure(self, image_name):
        """Re-measure one image's previous-page gap/fit on the open document."""
        js = self._MEASURE_JS.replace("__IMG__", self._esc(image_name))
        raw = (self.app.DoScript(js, indesign_jobs.JS) or "").strip()
        return self._parse(raw, "MEASURE", ("status", "gap", "diff", "fits"))

    def scan_gaps(self, min_gap, neighbour_limit):
        """Scan the LIVE document and return GapImage list for every image still causing a prev-page gap."""
        js = self._SCAN_JS.replace("__MIN_GAP__", "%.2f" % min_gap).replace("__LIMIT__", str(neighbour_limit))
        raw = (self.app.DoScript(js, indesign_jobs.JS) or "")
        gaps, cur = [], None
        for ln in raw.split("\n"):
            parts = ln.rstrip("\r").split("\t")
            if parts[0] == "IMG" and len(parts) >= 6:
                top_off = self._float(parts[6]) if len(parts) > 6 else 0.0
                cur = GapImage(parts[1], parts[2], self._int(parts[3]), self._float(parts[4]),
                               self._float(parts[5]), top_off)
                gaps.append(cur)
            elif parts[0] == "A" and cur is not None:
                cur.above.append((parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else ""))
        return gaps

    @staticmethod
    def _int(v):
        """Parse an integer from ExtendScript output, 0 on failure."""
        try:
            return int(float(v))
        except ValueError:
            return 0

    @staticmethod
    def _float(v):
        """Parse a float from ExtendScript output, 0.0 on failure."""
        try:
            return float(v)
        except ValueError:
            return 0.0

    @staticmethod
    def _parse(raw, tag, fields):
        """Parse the last pipe-delimited line tagged `tag` into a dict with float/bool coercion."""
        line = ""
        for ln in raw.split("\n"):
            if ln.strip().startswith(tag + "|"):
                line = ln.strip()
        parts = line.split("|")[1:]
        out = {}
        for key, val in zip(fields, parts):
            if key == "status":
                out[key] = val
            elif key == "fits":
                out[key] = val == "1"
            else:
                try:
                    out[key] = float(val)
                except ValueError:
                    out[key] = 0.0
        out.setdefault("status", "error")
        out.setdefault("fits", False)
        return out


class ImageReflowResult:
    """What Step 4 did to one image: the above-paragraph moves made and whether it ended up fitting."""

    def __init__(self, name):
        self.name = name
        self.moves = []                       # list of (label, side, outcome)
        self.fitted = False
        self.fit_label = None                 # the ABOVE-N move that made the image fit, if any
        self.final_diff = None

    def summary(self):
        """One-line human summary of the moves and outcome for the log."""
        kept = [lbl for (lbl, _side, outcome) in self.moves if outcome == "kept"]
        parts = []
        if kept:
            parts.append("moved " + ", ".join(kept))
        if self.fitted:
            parts.append(f"FITS at {self.fit_label}" if self.fit_label else "FITS")
        else:
            parts.append("skipped (still exceeds, original size kept)")
        return "; ".join(parts) if parts else "no movable above paragraph"


class Step4Runner:
    """Opens the Step 3 IDML, moves above paragraphs to fit still-exceeding images, exports, and logs."""

    def __init__(self, app=None, config=None):
        self.config = config or Step4Config()
        self.app = app
        self.input_dir = os.path.join(RESIZE_DIR, "step3_output")          # Step 3 docs are the input
        self.output_dir = os.path.join(RESIZE_DIR, "step4_output")
        self.engine = None

    def connect(self):
        """Connect to InDesign (once) and build the reflow engine; return True on success."""
        if self.app is None:
            self.app = indesign_jobs.connect()
        if self.app is None:
            return False
        self.engine = ReflowEngine(self.app)
        return True

    def _resolve(self, target):
        """Resolve a book id/path to (idml_path, book_id); the Step 3 output IDML is the input."""
        if os.path.isfile(target) and target.lower().endswith(".idml"):
            return target, os.path.splitext(os.path.basename(target))[0].replace("_injected", "")
        bid = os.path.splitext(os.path.basename(target))[0].replace("_injected", "")
        cand = os.path.join(self.input_dir, bid, bid + ".idml")
        return (cand if os.path.isfile(cand) else None), bid

    def _body_texts(self, pairs):
        """Keep only real body paragraphs (drop captions/headings/short), nearest-first, up to n_context."""
        out = []
        for style, text in pairs:
            if Paragraph(text, style, "", "").is_body:
                out.append(text)
                if len(out) >= self.config.n_context:
                    break
        return out

    def _reflow_image(self, name, candidates):
        """Shift the ABOVE paragraphs below the image NEAREST-FIRST until it fits; NEVER resize.

        Move ABOVE-1; if the image now fits its previous-page gap (or dropped onto that page) stop and go
        to the next image. Otherwise move ABOVE-2, check; then ABOVE-3, check. If it still does not fit
        after the available above paragraphs, skip it and leave the image at its ORIGINAL size."""
        result = ImageReflowResult(name)
        pre = self.engine.measure(name)
        if pre["status"] != "ok":
            return result
        if pre["fits"]:
            result.fitted = True
            result.final_diff = pre["diff"]
            return result
        for cand in candidates:
            preview = re.sub(r"\s+", " ", cand.text.strip())[:40]
            out = self.engine.move(name, cand)
            result.moves.append((cand.label, cand.side, out["status"]))
            if out["status"] != "kept":
                print(f"[step4]        {cand.label} ('{preview}...'): {out['status']}", flush=True)
                continue
            result.final_diff = out.get("diff")
            if out["fits"]:
                result.fitted = True
                result.fit_label = cand.label
                print(f"[step4]        moved {cand.label} ('{preview}...') -> fits", flush=True)
                break
            print(f"[step4]        moved {cand.label} ('{preview}...') -> off "
                  f"{out.get('diff', 0):+.0f}%; trying next above paragraph", flush=True)
        if not result.fitted:
            result.final_diff = self.engine.measure(name).get("diff")
            print(f"[step4]        {name}: still does not fit after {len(result.moves)} move(s); "
                  f"skip (original size kept, no resize)", flush=True)
        return result

    def process(self, target):
        """Run Step 4 for one book as a LIVE loop: scan the open document for images that still cause a
        previous-page gap, move the ABOVE paragraphs below each image nearest-first to make it fit, then
        re-scan and repeat (because shifting repaginates other images) until no gaps remain or no progress."""
        idml, bid = self._resolve(target)
        if not idml:
            print(f"[step4] no Step 3 IDML for {bid} (run step3_gap_fit first): "
                  f"{os.path.join(self.input_dir, bid, bid + '.idml')}", flush=True)
            return
        book_out = os.path.join(self.output_dir, bid)
        os.makedirs(book_out, exist_ok=True)

        mode = "log only" if not self.config.export else "IDML+PDF"
        cap = self.config.limit if self.config.limit else "all"
        print(f"[step4] Opening {bid} ({os.path.basename(idml)})... cap={cap} [{mode}]", flush=True)
        indesign_jobs.open_doc(self.app, idml)

        results = {}                                      # image_name -> latest ImageReflowResult
        attempts = {}                                     # image_name -> times tried
        processed = []                                    # distinct image order (for the limit + log)
        for ps in range(self.config.max_passes):
            print(f"[step4]   pass {ps + 1}: scanning the document for previous-page gaps...", flush=True)
            gaps = self.engine.scan_gaps(self.config.min_gap_pt, self.config.n_context + 4)
            gaps = [g for g in gaps if attempts.get(g.name, 0) < self.config.max_attempts]
            if self.config.limit:                         # only the first N distinct images
                allowed = []
                seen = set(processed)
                for g in gaps:
                    if g.name in seen or len(seen) < self.config.limit:
                        seen.add(g.name)
                        allowed.append(g)
                gaps = allowed
            if not gaps:
                print(f"[step4]   pass {ps + 1}: no images with a previous-page gap -- done", flush=True)
                break
            queue = ", ".join(g.name for g in gaps)
            print(f"[step4]   pass {ps + 1}: {len(gaps)} image(s) with a gap -> {queue}", flush=True)
            any_fit = False
            for n, g in enumerate(gaps, 1):
                if g.name not in processed:
                    processed.append(g.name)
                attempts[g.name] = attempts.get(g.name, 0) + 1
                print(f"[step4]   -> ({n}/{len(gaps)}) {g.name} (prev p.{g.prev_page}, "
                      f"gap {g.gap:.0f}pt, off {g.diff:+.0f}%, top-of-page +{g.top_off:.0f}pt): working...",
                      flush=True)
                above = self._body_texts(g.above)
                cands = [MoveCandidate(f"ABOVE-{i + 1}", "above", t) for i, t in enumerate(above)]
                res = self._reflow_image(g.name, cands)
                results[g.name] = res
                if res.fitted:
                    any_fit = True
                print(f"[step4]      {g.name}: {res.summary()}", flush=True)
            if not any_fit:
                print(f"[step4]   pass {ps + 1}: no image improved -- stopping", flush=True)
                break

        out_idml = os.path.join(book_out, bid + ".idml")
        if self.config.export:
            indesign_jobs.export_idml(self.app, out_idml)
            out_pdf = os.path.join(book_out, bid + ".pdf")
            try:
                indesign_jobs.export_pdf(self.app, out_pdf)
            except Exception as exc:
                print(f"[step4] PDF export skipped (is {os.path.basename(out_pdf)} open?): {exc}", flush=True)
        indesign_jobs.close_doc(self.app)

        ordered_results = [results[n] for n in processed if n in results]
        report_path = os.path.join(book_out, bid + "_step4_log.txt")
        Step4Report(self.config).write(report_path, bid, out_idml, ordered_results)
        fitted = sum(1 for r in ordered_results if r.fitted)
        tail = out_idml if self.config.export else f"(log only) {report_path}"
        print(f"[step4] {bid}: {len(ordered_results)} image(s) touched, now fitting {fitted}, "
              f"still exceeding {len(ordered_results) - fitted} -> {tail}", flush=True)

    def _targets(self, args):
        """Resolve CLI arguments to a list of book ids/paths (no argument = every book in step3_output/)."""
        if args:
            return args
        if not os.path.isdir(self.input_dir):
            return []
        return sorted(d for d in os.listdir(self.input_dir) if os.path.isdir(os.path.join(self.input_dir, d)))

    def run(self, args):
        """Entry point: connect, then process every requested book.

        Keywords (not book ids): 'all' = every image; 'limit=N' = cap at N images; 'log' = write the log
        only (no IDML/PDF). Default is the first 10 images WITH the IDML + PDF exported. Book ids (which
        may be all-numeric ISBNs) are passed through untouched."""
        args = list(args)
        books = []
        for a in args:
            low = a.lower()
            if low == "all":
                self.config.limit = None
            elif low == "log":
                self.config.export = False
            elif low.startswith("limit="):
                try:
                    self.config.limit = int(low.split("=", 1)[1])
                except ValueError:
                    pass
            else:
                books.append(a)                          # a book id or .idml path
        targets = self._targets(books)
        if not targets:
            print("[step4] no books found. Usage: python resize_images/step4_reflow_fit.py <book_id_or_path>",
                  flush=True)
            return
        print(f"[step4] starting: {len(targets)} book(s), cap={self.config.limit or 'all'}, "
              f"export={self.config.export}", flush=True)
        print("[step4] connecting to InDesign (this can take 10-30s)...", flush=True)
        if not self.connect():
            print("[step4] could not connect to InDesign.", flush=True)
            return
        os.makedirs(self.output_dir, exist_ok=True)
        for t in targets:
            try:
                self.process(t)
            except Exception as exc:
                print(f"[step4] ERROR on {t}: {exc}", flush=True)


class Step4Report:
    """Writes the Step 4 log: one line per still-exceeding image with the above moves made and outcome."""

    def __init__(self, config):
        self.config = config

    def write(self, path, book_id, idml_path, results):
        """Write the Step 4 reflow log for one book; return the count still exceeding."""
        fitted = sum(1 for r in results if r.fitted)
        with open(path, "w", encoding="utf-8") as f:
            f.write("=" * 140 + "\n")
            f.write(f"STEP 4 RESULT -- ABOVE-PARAGRAPH REFLOW TO FIT IMAGES FOR: {book_id}\n")
            f.write("=" * 140 + "\n")
            f.write(f"Document File: {idml_path}\n")
            f.write("Method: For each image that still exceeds its previous-page gap, the paragraphs ABOVE the\n")
            f.write("image are moved below it NEAREST-FIRST (ABOVE-1 -> ABOVE-2 -> ABOVE-3), stopping as soon as\n")
            f.write("the image fits its previous-page gap. No image is EVER resized; an image that still does\n")
            f.write("not fit after the available above paragraphs is skipped and left at its original size.\n")
            f.write(f"Images now fitting: {fitted} / {len(results)}\n")
            f.write("=" * 140 + "\n\n")
            f.write("# | IMAGE | FIT AT | FINAL DIFF (GAP - IMAGE) % | OUTCOME\n")
            f.write("-" * 140 + "\n")
            for i, r in enumerate(results, 1):
                diff = f"{r.final_diff:+.1f}%" if r.final_diff is not None else "   ?  "
                best = r.fit_label or "-"
                f.write(f"{i:>2} | {r.name:<16} | {best:<8} | {diff:>12} | {r.summary()}\n")
        return len(results) - fitted


def main():
    """Run Step 4 above-paragraph reflow fit over the requested book(s)."""
    Step4Runner().run(sys.argv[1:])


if __name__ == "__main__":
    main()
