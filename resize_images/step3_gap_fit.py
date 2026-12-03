import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RESIZE_DIR = HERE
sys.path.insert(0, HERE)

import indesign_jobs


class Step3Config:
    """Thresholds (points / percent) that govern the anchor fix and the band resize."""

    def __init__(self):
        self.band_pct = 12.0                               # resize images exceeding the gap by up to this %
        self.buffer_pt = 16.0                              # safety margin kept above the bottom margin
        self.min_gap_pt = 20.0                             # a genuine previous-page gap is at least this
        self.min_img_h_pt = 72.0                           # STEP 3's only size floor (~1 inch); standalone, no step1 35% floor
        self.convert_inline = True                         # fix the "Above Line" anchoring so images can flow up

    def js_replacements(self):
        """Return the token->value map substituted into the ExtendScript template."""
        return {
            "__BAND__": "%.2f" % self.band_pct,
            "__BUFFER__": "%.2f" % self.buffer_pt,
            "__MIN_GAP__": "%.2f" % self.min_gap_pt,
            "__MIN_IMG_H__": "%.2f" % self.min_img_h_pt,
            "__INLINE__": "true" if self.convert_inline else "false",
        }


class Step3Row:
    """One image's STEP 3 result parsed from the ExtendScript output (all heights in points)."""

    FIELDS = ("name", "prev_pg", "orig_pg", "gap", "gap_pct", "img_h", "cap_h",
              "block_pct", "diff_pct", "action", "scale", "new_img_h", "gap_after", "final_pg")

    def __init__(self, values):
        for key, val in zip(self.FIELDS, values):
            setattr(self, key, val)

    @classmethod
    def parse(cls, raw_line):
        """Build a row from a pipe-delimited ExtendScript line, or None when it is malformed."""
        parts = raw_line.strip().split("|")
        if len(parts) != len(cls.FIELDS):
            return None
        return cls(parts)

    @property
    def resized(self):
        """True when this image was actually shrunk."""
        return self.action.startswith("resized")

    @property
    def moved_up(self):
        """True when the image ended on an earlier page than it started on."""
        try:
            return int(self.final_pg) < int(self.orig_pg)
        except (ValueError, TypeError):
            return False


class GapFitEngine:
    """Drives InDesign to inline-fix and gap-fit every near-fit image in one open document."""

    _TEMPLATE = r'''
    var NL = String.fromCharCode(10);
    var BAND = __BAND__, BUFFER = __BUFFER__, MIN_GAP = __MIN_GAP__;
    var MIN_IMG_H = __MIN_IMG_H__, DO_INLINE = __INLINE__;

    var doc = app.activeDocument;
    doc.viewPreferences.rulerOrigin = RulerOrigin.PAGE_ORIGIN;
    doc.recompose();
    var pageH = doc.documentPreferences.pageHeight;

    function isLogo(n){ if(!n) return false; var u=n.toUpperCase(); return u.indexOf("LEAF-BOUND")>=0 || u.indexOf("LOGO")>=0; }
    function nameOf(gr){ try { return gr.itemLink ? gr.itemLink.name : ""; } catch(e){ return ""; } }
    function baseName(p){ if(!p) return ""; var s=String(p).replace(/\\/g,"/"); s=s.substring(s.lastIndexOf("/")+1); return s; }
    function pageOf(fr){ try { return fr.parentPage; } catch(e){ return null; } }
    function pageNum(fr){ var p=pageOf(fr); return p?(p.documentOffset+1):-1; }
    function frameH(fr){ var b=fr.geometricBounds; return b[2]-b[0]; }
    function anchoredInText(fr){ try { return fr.parent && fr.parent.constructor && (fr.parent.constructor.name==="Character"||fr.parent.constructor.name==="InsertionPoint"); } catch(e){ return false; } }

    // Main body story = the longest story.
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

    // Height (pt) of one fig-caption paragraph (Auto-leading safe).
    function oneCaptionHeight(cap){
        var lines=cap.lines.length||1; var pts=9;
        try { pts=cap.lines[0].pointSize; } catch(ePt){} if (!(pts>0)||pts>100) pts=9;
        var lead=pts*1.2; try { var ld=cap.lines[0].leading; if (ld>0 && ld<=100) lead=ld; } catch(eLd){}
        var sb=0, sa=0; try { sb=cap.spaceBefore; if (!(sb>=0)||sb>100) sb=0; } catch(eSb){}
        try { sa=cap.spaceAfter; if (!(sa>=0)||sa>100) sa=0; } catch(eSa){}
        var h=lines*lead+sb+sa+4; if (h>250) h=lines*(pts*1.2)+4;
        return h;
    }
    // Total caption height = every fig-caption paragraph that follows the image (0 when none).
    // The image's "original height" for the gap decision is image + caption; no caption -> image only.
    function captionHeight(fr){
        try { var caps=captionParasOf(fr); var tot=0;
            for (var i=0;i<caps.length;i++) tot+=oneCaptionHeight(caps[i]);
            return tot;
        } catch(e){ return 0; }
    }

    // Collect non-logo, non-cell anchored images in document (story) order, with their start page.
    var graphics=doc.allGraphics, items=[];
    for (var g=0; g<graphics.length; g++){
        try { var gr=graphics[g]; var nm=nameOf(gr); if (!nm || isLogo(nm)) continue;
            var fr=gr.parent; if (!anchoredInText(fr)) continue;
            var inCell=false; try { inCell=(fr.parent && fr.parent.constructor.name==="Cell"); } catch(eC){}
            if (inCell) continue;
            var idx=1e15; try { idx=fr.storyOffset.index; } catch(e1){ try { idx=fr.parentPage.documentOffset*100000; } catch(e2){} }
            items.push({ fid:fr.id, name:baseName(nm), idx:idx, origPg:pageNum(fr) });
        } catch(eG){}
    }
    items.sort(function(a,b){ return a.idx-b.idx; });

    // Re-resolve a frame by its stable id each iteration (reflow invalidates earlier references).
    function frameById(fid){ var gs=doc.allGraphics; for (var j=0;j<gs.length;j++){ try { if (gs[j].parent.id===fid) return gs[j].parent; } catch(eJ){} } return null; }

    // The fig-caption paragraph(s) that follow an image's own paragraph (style says caption/fig/illus,
    // or text starts with [Illustration / Figure / Fig.). Up to two consecutive caption paragraphs.
    function isCaptionPara(p){
        var sn=""; try { sn=String(p.appliedParagraphStyle.name).toLowerCase(); } catch(e){}
        var tx=""; try { tx=String(p.contents).replace(/^\s+/, ""); } catch(e){}
        return (sn.indexOf("caption")>=0 || sn.indexOf("fig")>=0 || sn.indexOf("illus")>=0 ||
                tx.indexOf("[Illustration")===0 || tx.indexOf("Illustration")===0 ||
                tx.indexOf("Figure")===0 || tx.indexOf("Fig.")===0 || tx.indexOf("Fig ")===0);
    }
    function captionParasOf(fr){
        var out=[];
        try { var ap=fr.parent.paragraphs[0]; var st=ap.parentStory; var idx=ap.insertionPoints[-1].index;
            for (var k=0; k<2 && idx<st.characters.length; k++){
                var p=st.insertionPoints[idx].paragraphs[0];
                if (!isCaptionPara(p)) break;
                out.push(p); idx=p.insertionPoints[-1].index;
            }
        } catch(e){}
        return out;
    }
    // Glue an image to its caption(s) so the caption can never spill onto the next page without the image.
    function bindCaption(fr){
        try { var ap=fr.parent.paragraphs[0]; var caps=captionParasOf(fr); if (caps.length===0) return 0;
            ap.keepWithNext=1;
            for (var i=0;i<caps.length;i++){
                try { caps[i].keepWithPrevious=true; } catch(e1){}
                try { caps[i].keepLinesTogether=true; caps[i].keepAllLinesTogether=true; } catch(e2){}
                if (i<caps.length-1){ try { caps[i].keepWithNext=1; } catch(e3){} }
            }
            return caps.length;
        } catch(e){ return 0; }
    }

    // An INLINE image sits on its anchor character's line and extends UPWARD from the baseline; if
    // that line's leading is the small fixed body leading, the image overlaps the text above it. The
    // fix that PERSISTS to IDML (leading overrides do not): make the anchor character's point size the
    // image height and switch it to auto leading, so the line reserves the full image height. Called
    // on conversion and after every shrink so the reserved height always matches the image.
    function reserveHeight(fr){
        try { var b=fr.geometricBounds; var h=b[2]-b[0]; if (h<=0) return;
            fr.parent.pointSize=h; fr.parent.autoLeading=100; fr.parent.leading=Leading.AUTO;
        } catch(e){}
    }

    function shrink(fr, scale){
        try { var gph=(fr.graphics.length>0)?fr.graphics[0]:null;
            if (gph!==null){ gph.horizontalScale=gph.horizontalScale*scale; gph.verticalScale=gph.verticalScale*scale;
                fr.fit(FitOptions.FRAME_TO_CONTENT); try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eCC){} }
            else { var ib=fr.geometricBounds; fr.geometricBounds=[ib[0], ib[1], ib[0]+(ib[2]-ib[0])*scale, ib[1]+(ib[3]-ib[1])*scale];
                fr.fit(FitOptions.CONTENT_TO_FRAME); try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eCC2){} }
        } catch(eRz){}
        reserveHeight(fr);                                     // keep the reserved line height in sync
    }

    // PHASE 1: for every image -- (a) convert "Above Line" to INLINE so it can flow up into gaps,
    // (b) reserve its full height so text never overlaps it, and (c) clear the "Start Paragraph on
    // Next Page" keep option the injector put on each image paragraph (that break pins every image to
    // the top of its own page, so two images can never share a page and gaps can never be filled).
    // Only the image's own paragraph is cleared -- chapter-heading breaks are left untouched.
    var inlined=0, unbroken=0, boundCap=0;
    if (DO_INLINE){
        for (var c=0; c<items.length; c++){
            try { var frc=frameById(items[c].fid); if (!frc) continue;
                frc.anchoredObjectSettings.anchoredPosition = AnchorPosition.INLINE_POSITION;
                reserveHeight(frc);
                try { var ap=frc.parent.paragraphs[0];
                    if (String(ap.startParagraph)!=="Anywhere"){ ap.startParagraph=StartParagraph.ANYWHERE; unbroken++; }
                } catch(eB){}
                if (bindCaption(frc)>0) boundCap++;           // keep image + fig caption together
                inlined++;
            } catch(eI){}
        }
        doc.recompose();
    }

    // PHASE 2: band resize in document order, re-measuring the previous-page gap live.
    var results=[];
    for (var k=0; k<items.length; k++){
        var it=items[k];
        var rec={ name:it.name, origPg:it.origPg, prevPg:"?", gap:0, gapPct:0, imgH:0, capH:0,
                  blockPct:0, diffPct:0, action:"skip", scale:1.0, newH:0, gapAfter:0 };
        try {
            doc.recompose();
            var fr=frameById(it.fid); if (fr===null){ rec.action="skip(not-found)"; results.push(rec); continue; }
            var page=pageOf(fr); if (page===null){ rec.action="skip(no-page)"; results.push(rec); continue; }
            var cp=page.documentOffset+1;
            if (page.documentOffset<1){ rec.action="skip(first-page)"; results.push(rec); continue; }

            var ib=fr.geometricBounds; rec.imgH=ib[2]-ib[0];
            if (rec.imgH<=0){ rec.action="skip(no-size)"; results.push(rec); continue; }

            rec.prevPg=page.documentOffset;
            var prevPage=doc.pages[page.documentOffset-1];
            var gi=gapOn(prevPage); rec.gap=gi.gap; rec.gapPct=gi.pct; rec.gapAfter=gi.gap;
            if (rec.gap<MIN_GAP){ rec.action="skip(no-gap)"; results.push(rec); continue; }

            rec.capH=captionHeight(fr);
            var block=rec.imgH+rec.capH; rec.blockPct=(gi.frameH>0 ? block/gi.frameH*100 : 0);
            rec.diffPct=rec.gapPct-rec.blockPct;                 // >0 fits with room, <0 exceeds

            if (rec.diffPct>=0){
                rec.action="fits(flowed-inline)";                // already fits; inline let it flow up
            } else if (rec.diffPct< -BAND){
                rec.action="skip(outside-band)";                 // exceeds by >15%; left alone
            } else {
                var targetImg=rec.gap-BUFFER-rec.capH;            // image height that makes image+caption fit the gap
                if (targetImg<MIN_IMG_H){
                    // Even at the 1-inch minimum the block would not fit this gap -> do NOT resize;
                    // keep the image at its STEP 1 size (shrinking it would not drop it into the gap).
                    rec.action="skip(cannot-fit)";
                } else if (targetImg<rec.imgH-1){
                    rec.scale=targetImg/rec.imgH; rec.newH=rec.imgH*rec.scale;
                    shrink(fr, rec.scale); doc.recompose();      // resized so it now fits the previous-page gap
                    rec.action="resized";
                } else {
                    rec.action="fits(flowed-inline)";
                }
            }

            doc.recompose();
            var pp=doc.pages[rec.prevPg-1]; var ga=pp?gapOn(pp):null; rec.gapAfter=ga?ga.gap:rec.gap;
        } catch(eItem){
            rec.action="error:"+eItem.message;
        }
        results.push(rec);
    }

    // PHASE 3: final pagination -- where did each image end up?
    doc.recompose();
    var out=[];
    for (var r=0; r<results.length; r++){
        var x=results[r]; var frF=frameById(items[r].fid); var finalPg=frF?pageNum(frF):-1;
        out.push([ x.name, String(x.prevPg), String(x.origPg), x.gap.toFixed(1), x.gapPct.toFixed(1),
                   x.imgH.toFixed(1), x.capH.toFixed(1), x.blockPct.toFixed(1), x.diffPct.toFixed(1),
                   x.action, x.scale.toFixed(3), x.newH.toFixed(1), x.gapAfter.toFixed(1), String(finalPg) ].join("|"));
    }
    "INLINED="+inlined+" UNBROKEN="+unbroken+" CAPBOUND="+boundCap+NL+out.join(NL);
    '''

    def __init__(self, app, config=None):
        self.app = app
        self.config = config or Step3Config()
        self.inlined = 0
        self.unbroken = 0
        self.capbound = 0

    def _script(self):
        """Return the ExtendScript with this run's thresholds substituted in."""
        js = self._TEMPLATE
        for token, value in self.config.js_replacements().items():
            js = js.replace(token, value)
        return js

    def run(self, idml_path):
        """Open the IDML, inline-fix then gap-fit every image in order; return the parsed rows."""
        indesign_jobs.open_doc(self.app, idml_path)
        return self.fit_open()

    def fit_open(self):
        """Run the inline-fix + gap-fit pass on the ALREADY-OPEN active document and return the parsed
        rows. Lets another step (e.g. Step 4 reflow) reuse Step 3's exact resize logic after a change
        without reopening the file."""
        raw = self.app.DoScript(self._script(), indesign_jobs.JS) or ""
        rows = []
        for line in raw.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("INLINED="):
                for tok in line.split():
                    k, _, v = tok.partition("=")
                    try:
                        if k == "INLINED": self.inlined = int(v)
                        elif k == "UNBROKEN": self.unbroken = int(v)
                        elif k == "CAPBOUND": self.capbound = int(v)
                    except ValueError:
                        pass
                continue
            row = Step3Row.parse(line)
            if row is not None:
                rows.append(row)
        return rows

    _FIT_ONE_JS = r'''
    var NL = String.fromCharCode(10);
    var IMG = "__IMG__";
    var BAND = __BAND__, BUFFER = __BUFFER__, MIN_GAP = __MIN_GAP__, MIN_IMG_H = __MIN_IMG_H__;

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
    function isCaptionPara(p){ var sn=""; try { sn=String(p.appliedParagraphStyle.name).toLowerCase(); } catch(e){}
        var tx=""; try { tx=String(p.contents).replace(/^\s+/, ""); } catch(e){}
        return (sn.indexOf("caption")>=0 || sn.indexOf("fig")>=0 || sn.indexOf("illus")>=0 ||
                tx.indexOf("[Illustration")===0 || tx.indexOf("Illustration")===0 ||
                tx.indexOf("Figure")===0 || tx.indexOf("Fig.")===0 || tx.indexOf("Fig ")===0); }
    function oneCaptionHeight(cap){ var lines=cap.lines.length||1; var pts=9;
        try { pts=cap.lines[0].pointSize; } catch(ePt){} if (!(pts>0)||pts>100) pts=9;
        var lead=pts*1.2; try { var ld=cap.lines[0].leading; if (ld>0 && ld<=100) lead=ld; } catch(eLd){}
        var sb=0, sa=0; try { sb=cap.spaceBefore; if (!(sb>=0)||sb>100) sb=0; } catch(eSb){}
        try { sa=cap.spaceAfter; if (!(sa>=0)||sa>100) sa=0; } catch(eSa){}
        var h=lines*lead+sb+sa+4; if (h>250) h=lines*(pts*1.2)+4; return h; }
    function captionParasOf(fr){ var out=[]; try { var ap=fr.parent.paragraphs[0]; var st=ap.parentStory; var idx=ap.insertionPoints[-1].index;
        for (var k=0; k<2 && idx<st.characters.length; k++){ var p=st.insertionPoints[idx].paragraphs[0]; if (!isCaptionPara(p)) break; out.push(p); idx=p.insertionPoints[-1].index; } } catch(e){} return out; }
    function captionHeight(fr){ try { var caps=captionParasOf(fr); var tot=0; for (var i=0;i<caps.length;i++) tot+=oneCaptionHeight(caps[i]); return tot; } catch(e){ return 0; } }
    function reserveHeight(fr){ try { var b=fr.geometricBounds; var h=b[2]-b[0]; if (h<=0) return; fr.parent.pointSize=h; fr.parent.autoLeading=100; fr.parent.leading=Leading.AUTO; } catch(e){} }
    function shrink(fr, scale){ try { var gph=(fr.graphics.length>0)?fr.graphics[0]:null;
        if (gph!==null){ gph.horizontalScale=gph.horizontalScale*scale; gph.verticalScale=gph.verticalScale*scale; fr.fit(FitOptions.FRAME_TO_CONTENT); try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eCC){} }
        else { var ib=fr.geometricBounds; fr.geometricBounds=[ib[0], ib[1], ib[0]+(ib[2]-ib[0])*scale, ib[1]+(ib[3]-ib[1])*scale]; fr.fit(FitOptions.CONTENT_TO_FRAME); try { fr.fit(FitOptions.CENTER_CONTENT); } catch(eCC2){} }
    } catch(eRz){} reserveHeight(fr); }

    var fr=null; var gs=doc.allGraphics;
    for (var g=0; g<gs.length; g++){ try { if (baseName(nameOf(gs[g]))===IMG && anchoredInText(gs[g].parent)){ fr=gs[g].parent; break; } } catch(e){} }
    if (fr===null){ "FITONE|notfound"; }
    else {
        var pg=fr.parentPage;
        if (!pg || pg.documentOffset<1){ "FITONE|nopage"; }
        else {
            var gi=gapOn(doc.pages[pg.documentOffset-1]);
            var ib=fr.geometricBounds; var imgH=ib[2]-ib[0]; var capH=captionHeight(fr);
            var block=imgH+capH; var diff=gi.pct-(gi.frameH>0?block/gi.frameH*100:0);
            if (gi.gap<MIN_GAP){ "FITONE|skip(no-gap)"; }
            else if (diff>=0){ "FITONE|fits"; }
            else if (diff< -BAND){ "FITONE|skip(outside-band)"; }
            else { var targetImg=gi.gap-BUFFER-capH;
                if (targetImg<MIN_IMG_H){ "FITONE|skip(cannot-fit)"; }
                else if (targetImg<imgH-1){ var scale=targetImg/imgH; shrink(fr, scale); doc.recompose(); "FITONE|resized|"+scale.toFixed(3); }
                else { "FITONE|fits"; }
            }
        }
    }
    '''

    def fit_one(self, image_name):
        """Reuse Step 3's band-resize logic on a SINGLE named image in the open document (fast path for
        Step 4): same gap/caption/target math as the full pass, but it touches only this one image.
        Returns the raw action string (e.g. 'resized', 'fits', 'skip(cannot-fit)')."""
        js = self._FIT_ONE_JS.replace("__IMG__", image_name.replace("\\", "\\\\").replace('"', '\\"'))
        for token, value in self.config.js_replacements().items():
            js = js.replace(token, value)
        raw = (self.app.DoScript(js, indesign_jobs.JS) or "").strip()
        for ln in raw.split("\n"):
            if ln.strip().startswith("FITONE|"):
                return ln.strip().split("|", 1)[1]
        return "error"

    def measure(self):
        """Re-measure the open (resized) document with the measure_prev_gap script, so STEP 3's log
        is in the exact same format as the STEP 2 (prev_page_gap) log; return its formatted rows."""
        import step2_measure_prev_gap as mpg
        raw = self.app.DoScript(mpg._EXTENDSCRIPT, indesign_jobs.JS) or ""
        return [ln.strip() for ln in raw.split("\n") if ln.strip()]


class Step3Report:
    """Writes the STEP 3 log in the SAME format as the STEP 2 (prev_page_gap) log: the post-resize
    gap analysis, one row per image still causing a gap -- no per-row reason column."""

    def __init__(self, config):
        self.config = config

    def write(self, path, book_id, idml_path, measured_lines, inlined, unbroken, capbound, resized, moved):
        """Write the post-STEP 3 gap-analysis log for one book; return the remaining gap count."""
        with open(path, "w", encoding="utf-8") as f:
            f.write("=" * 140 + "\n")
            f.write(f"STEP 3 RESULT -- PREVIOUS PAGE GAP ANALYSIS LOG FOR: {book_id}\n")
            f.write("=" * 140 + "\n")
            f.write(f"Document File: {idml_path}\n")
            f.write("Measurement: Blank gap on previous page between the last body text line and the bottom margin (glue line).\n")
            f.write("Criteria for Pushed Images:\n")
            f.write("  1. Image is at the top of the page (no body text preceding it on that page).\n")
            f.write("  2. Previous page has a genuine empty gap (>= 20.0 pt). Normal full pages of text (< 20 pt) are excluded.\n")
            f.write("Block Height: Total combined height = Image Height + Fig Caption Height.\n")
            f.write(f"STEP 3 actions: Inlined {inlined}   Page-breaks cleared {unbroken}   "
                    f"Image+caption bound {capbound}   Resized (<= {self.config.band_pct:.0f}% band) {resized}   "
                    f"Moved up a page {moved}\n")
            f.write(f"Pushed Images Still Causing Gaps: {len(measured_lines)}\n")
            f.write("=" * 140 + "\n\n")
            f.write("# | IMAGE | PAGE NO. | PREV PAGE | PREV PAGE GAP | IMAGE SIZE (WITH CAPTION) | "
                    "DIFFERENCE (GAP - IMAGE) | LAST LINE ON PREV PAGE\n")
            f.write("-" * 140 + "\n")
            for ln in measured_lines:
                f.write(ln + "\n")
        return len(measured_lines)


class Step3Runner:
    """Resolves books, runs the gap-fit engine, and exports the resized IDML/PDF plus the log."""

    def __init__(self, app=None, config=None):
        self.config = config or Step3Config()
        self.app = app
        self.input_dir = os.path.join(RESIZE_DIR, "output")               # Step 1 resized docs
        self.output_dir = os.path.join(RESIZE_DIR, "step3_output")
        self.engine = None
        self.report = Step3Report(self.config)

    def connect(self):
        """Connect to InDesign (once) and build the engine; return True on success."""
        if self.app is None:
            self.app = indesign_jobs.connect()
        if self.app is None:
            return False
        self.engine = GapFitEngine(self.app, self.config)
        return True

    def _resolve(self, target):
        """Resolve a book id/path to (idml_path, book_id); the Step 1 output IDML is preferred."""
        if os.path.isfile(target) and target.lower().endswith(".idml"):
            return target, os.path.splitext(os.path.basename(target))[0].replace("_injected", "")
        bid = os.path.splitext(os.path.basename(target))[0].replace("_injected", "")
        cand = os.path.join(self.input_dir, bid, bid + ".idml")
        return (cand if os.path.isfile(cand) else None), bid

    def process(self, target):
        """Run STEP 3 for one book: inline-fix + resize, export IDML + PDF, and write the log."""
        idml, bid = self._resolve(target)
        if not idml:
            print(f"[step3] no Step 1 IDML for {bid} (run step1_resize first): "
                  f"{os.path.join(self.input_dir, bid, bid + '.idml')}", flush=True)
            return
        book_out = os.path.join(self.output_dir, bid)
        os.makedirs(book_out, exist_ok=True)

        print(f"[step3] Opening {bid} ({os.path.basename(idml)})...", flush=True)
        rows = self.engine.run(idml)
        resized = sum(1 for r in rows if r.resized)
        moved = sum(1 for r in rows if r.moved_up)
        measured = self.engine.measure()                      # post-resize, in the STEP 2 log format

        out_idml = os.path.join(book_out, bid + ".idml")
        out_pdf = os.path.join(book_out, bid + ".pdf")
        indesign_jobs.export_idml(self.app, out_idml)
        try:
            indesign_jobs.export_pdf(self.app, out_pdf)
        except Exception as exc:
            print(f"[step3] PDF export skipped (is {os.path.basename(out_pdf)} open?): {exc}", flush=True)
        indesign_jobs.close_doc(self.app)

        report_path = os.path.join(book_out, bid + "_step3_log.txt")
        remaining = self.report.write(report_path, bid, out_idml, measured, self.engine.inlined,
                                      self.engine.unbroken, self.engine.capbound, resized, moved)
        print(f"[step3] {bid}: {len(rows)} image(s), inlined {self.engine.inlined}, "
              f"breaks-cleared {self.engine.unbroken}, caption-bound {self.engine.capbound}, "
              f"resized {resized}, moved up {moved}, gaps left {remaining} -> {out_idml}", flush=True)

    def _targets(self, args):
        """Resolve CLI arguments to a list of book ids/paths (no argument = every book in output/)."""
        if args:
            return args
        if not os.path.isdir(self.input_dir):
            return []
        return sorted(d for d in os.listdir(self.input_dir) if os.path.isdir(os.path.join(self.input_dir, d)))

    def run(self, args):
        """Entry point: connect, then process every requested book."""
        targets = self._targets(args)
        if not targets:
            print(f"[step3] no books found. Usage: python resize_images/step3_gap_fit.py <book_id_or_path>", flush=True)
            return
        if not self.connect():
            print("[step3] could not connect to InDesign.", flush=True)
            return
        os.makedirs(self.output_dir, exist_ok=True)
        for t in targets:
            try:
                self.process(t)
            except Exception as exc:
                print(f"[step3] ERROR on {t}: {exc}", flush=True)


def main():
    """Run STEP 3 gap-fit resize over the requested book(s)."""
    Step3Runner().run(sys.argv[1:])


if __name__ == "__main__":
    main()
