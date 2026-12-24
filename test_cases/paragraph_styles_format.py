import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import epub_classes

JS = 1246973031


def _obj(keys):
    """Formats a set of keys into a JavaScript object literal."""
    return "{" + ",".join('"%s":1' % k for k in keys if k) + "}"


_JS = r"""
var CENTER     = __CENTER__;
var BLOCK      = __BLOCK__;
var RIGHT      = __RIGHT__;
var BLOCK_LEFT = __BLOCK_LEFT__;
var IDX_CENTER = __IDX_CENTER__;
var IDX_BLOCK  = __IDX_BLOCK__;
var IDX_RIGHT  = __IDX_RIGHT__;
var IDX_BOLD   = __IDX_BOLD__;
var doc = app.activeDocument;
var _prevRedraw = app.scriptPreferences.enableRedraw;
app.scriptPreferences.enableRedraw = false;
function key(s){ return String(s).replace(/[^a-zA-Z0-9\u00c0-\u017f]/g, "").toLowerCase().substring(0, 60); }
function isProseSoftBlock(txt){
    var parts = String(txt || "").split(/[\u2028\n]+/);
    var maxLen = 0, nonEmpty = 0;
    for (var i = 0; i < parts.length; i++){
        var s = parts[i].replace(/^\s+|\s+$/g, "");
        if (!s) continue;
        nonEmpty++;
        if (s.length > maxLen) maxLen = s.length;
    }
    return (nonEmpty >= 1 && maxLen >= 80);
}
function isSkipStyle(sn){
    var skip = ["chapter","head","toc","title","copyright","verso","author","caption","folio","running","doublenine","master","index","verse","poem"];
    for (var i = 0; i < skip.length; i++){ if (sn.indexOf(skip[i]) >= 0) return true; }
    return false;
}
function isIndexHeading(ptxt, sn){
    var clean = String(ptxt || "").replace(/[\s\u2028\r\n\u00a0]+/g, " ").replace(/^\s+|\s+$/g, "");
    if (/^(?:index|índice|indice)(?:\s+(?:of\s+(?:authors|subjects|names|places|topics|contents|persons|titles)|de\s+\w+|general|alfab[ée]tico|onom[áa]stico|anal[íi]tico))?\.?$/i.test(clean)){
        return (sn.indexOf("chapter") >= 0 || sn.indexOf("head") >= 0 || sn.indexOf("title") >= 0 || clean.length <= 28);
    }
    return false;
}
function isFrontmatterStyle(sn){
    var fm = ["main_page","verso","copyright","author","doublenine","master","about_the_auther","half_title","cover"];
    for (var i = 0; i < fm.length; i++){ if (sn.indexOf(fm[i]) >= 0) return true; }
    return false;
}
function isTocStyle(sn){
    return (sn.indexOf("toc") >= 0 || sn.indexOf("content_ch") >= 0 || sn.indexOf("part_contents") >= 0);
}
var bodyStyle = null;
var noCharStyle = null;
try { noCharStyle = doc.characterStyles[0]; } catch(eCS0) {}
var _aps = doc.allParagraphStyles;
for (var _i = 0; _i < _aps.length; _i++){ if (_aps[_i].name == "body_text"){ bodyStyle = _aps[_i]; break; } }
var nCenter = 0, nBlock = 0, nRight = 0, nBlockJust = 0, nIdxClean = 0;
for (var si = 0; si < doc.stories.length; si++){
    var story = doc.stories[si];
    var paras = story.paragraphs;
    if (paras.length === 0) continue;
    // Skip standalone front-matter/master stories (title, copyright, cover); only touch below-TOC content.
    var lastTocIdx = -1;
    for (var ti = 0; ti < paras.length; ti++){
        var tsn = ""; try { tsn = paras[ti].appliedParagraphStyle.name.toLowerCase(); } catch(eTS){}
        if (isTocStyle(tsn)) lastTocIdx = ti;
    }
    var isFrontStory = false;
    if (lastTocIdx < 0 && paras.length <= 25){
        for (var fi = 0; fi < paras.length; fi++){
            var fsn = ""; try { fsn = paras[fi].appliedParagraphStyle.name.toLowerCase(); } catch(eFS){}
            if (isFrontmatterStyle(fsn)){ isFrontStory = true; break; }
        }
    }
    if (!isFrontStory && lastTocIdx < 0){
        try {
            if (story.textContainers.length === 1 && story.textContainers[0].parentPage){
                var pgNum = parseInt(story.textContainers[0].parentPage.name, 10);
                if (!isNaN(pgNum) && pgNum <= 4) isFrontStory = true;
            }
        } catch(ePG){}
    }
    if (isFrontStory) continue;

    var inIndex = false;
    for (var pi = lastTocIdx + 1; pi < paras.length; pi++){
        try {
            var p = paras[pi];
            var ptxt = ""; try { ptxt = p.contents; } catch(eT){}
            var sn = ""; try { sn = p.appliedParagraphStyle.name.toLowerCase(); } catch(e){}
            if (isIndexHeading(ptxt, sn)){
                inIndex = true;
                continue;
            }
            if (inIndex && (sn.indexOf("chapter_name") >= 0 || sn.indexOf("chapter-name") >= 0) && ptxt.replace(/\s+/g, "").length > 0){
                inIndex = false;
            }
            if (isSkipStyle(sn)) continue;
            var k = key(ptxt);
            if (inIndex){
                var idxCtr = !!IDX_CENTER[k];
                var idxRgt = !!IDX_RIGHT[k];
                var idxBlk = !!IDX_BLOCK[k];
                if (!idxBlk && (sn.indexOf("quote") >= 0 || sn.indexOf("block") >= 0)){
                    try { if (bodyStyle){ p.appliedParagraphStyle = bodyStyle; nBlock++; } } catch(e){}
                    try { p.leftIndent = 0; p.rightIndent = 0; } catch(e){}
                }
                if (idxCtr){
                    try { if (p.justification != Justification.CENTER_ALIGN){ p.justification = Justification.CENTER_ALIGN; nCenter++; } } catch(e){}
                } else if (idxRgt){
                    try { if (p.justification != Justification.RIGHT_ALIGN){ p.justification = Justification.RIGHT_ALIGN; nRight++; } } catch(e){}
                } else {
                    try { if (p.justification != Justification.LEFT_ALIGN){ p.justification = Justification.LEFT_ALIGN; } } catch(e){}
                    try { p.leftIndent = 0; p.rightIndent = 0; } catch(e){}
                }
                if (!IDX_BOLD[k]){
                    try {
                        var tsr = p.textStyleRanges;
                        for (var ri = 0; ri < tsr.length; ri++){
                            var r = tsr[ri];
                            var csn = ""; try { csn = r.appliedCharacterStyle.name.toLowerCase(); } catch(eC){}
                            var rfs = ""; try { rfs = String(r.fontStyle).toLowerCase(); } catch(eF){}
                            if (csn.indexOf("bold") >= 0 || csn === "b" || rfs.indexOf("bold") >= 0){
                                if (csn.indexOf("italic") >= 0 || rfs.indexOf("italic") >= 0){
                                    try { var itSt = doc.characterStyles.itemByName("italic"); if (itSt && itSt.isValid) r.appliedCharacterStyle = itSt; } catch(eIt){}
                                    try { r.fontStyle = "Italic"; } catch(eFI){}
                                } else {
                                    try { if (noCharStyle) r.appliedCharacterStyle = noCharStyle; } catch(eNC){}
                                    try { r.fontStyle = "Regular"; } catch(eFR){}
                                }
                                nIdxClean++;
                            }
                        }
                    } catch(eTSR){}
                }
                continue;
            }
            var isCenter = (k.length >= 4) ? !!CENTER[k] : false;
            var isRight = (k.length >= 4) ? !!RIGHT[k] : false;
            var isBlock = (k.length >= 4) ? !!BLOCK[k] : false;
            var isBlockLeft = (k.length >= 4) ? !!BLOCK_LEFT[k] : false;
            var hasSoft = (ptxt.indexOf("\u2028") >= 0 || ptxt.indexOf("\n") >= 0);
            var softIsProse = hasSoft && isProseSoftBlock(ptxt);

            if (isCenter){
                try { if (p.justification != Justification.CENTER_ALIGN){ p.justification = Justification.CENTER_ALIGN; nCenter++; } } catch(e){}
            } else if (isRight){
                try { if (p.justification != Justification.RIGHT_ALIGN){ p.justification = Justification.RIGHT_ALIGN; nRight++; } } catch(e){}
            }

            if ((sn.indexOf("quote") >= 0 || sn.indexOf("block") >= 0) && !isBlock && !isCenter && !isRight && k.length >= 4){
                try { if (bodyStyle){ p.appliedParagraphStyle = bodyStyle; nBlock++; } } catch(e){}
            }

            // Apply block justification to block/quote paragraphs (preserve EPUB justified prose blocks)
            if (!isCenter && !isRight && !isSkipStyle(sn) && (isBlock || sn.indexOf("quote") >= 0 || sn.indexOf("block") >= 0) && (!hasSoft || softIsProse)){
                try {
                    if (isBlockLeft){
                        if (p.justification != Justification.LEFT_ALIGN){ p.justification = Justification.LEFT_ALIGN; }
                    } else if (isBlock && p.justification != Justification.LEFT_JUSTIFIED){
                        p.justification = Justification.LEFT_JUSTIFIED;
                        nBlockJust++;
                    }
                } catch(e){}
            }

            // Guard short-line soft-break paragraphs (verse/headers) from loose justification; keep prose blocks justified
            if (hasSoft && !softIsProse){
                try {
                    if (isRight){
                        p.justification = Justification.RIGHT_ALIGN;
                    } else if (isCenter){
                        p.justification = Justification.CENTER_ALIGN;
                    } else if (p.justification == Justification.LEFT_JUSTIFIED || p.justification == Justification.FULLY_JUSTIFIED){
                        p.justification = Justification.LEFT_ALIGN;
                    }
                } catch(e){}
            }
        } catch(eP){}
    }
}
try { app.scriptPreferences.enableRedraw = _prevRedraw; } catch(eRD){}
"CENTER=" + nCenter + " BLOCK_RESET=" + nBlock + " BLOCK_JUST=" + nBlockJust + " RIGHT=" + nRight + " IDX_CLEAN=" + nIdxClean;
"""


def run(app, epub_path):
    """Re-apply EPUB paragraph alignment (center/right/justified block) and un-stick the
    block/quote style from normal paragraphs, driven dynamically by the book's own classes."""
    cls = epub_classes.extract(epub_path)
    js = (_JS.replace("__CENTER__", _obj(cls["center"]))
             .replace("__BLOCK__", _obj(cls["block"]))
             .replace("__RIGHT__", _obj(cls["right"]))
             .replace("__BLOCK_LEFT__", _obj(cls["block_left"]))
             .replace("__IDX_CENTER__", _obj(cls.get("index_center", ())))
             .replace("__IDX_BLOCK__", _obj(cls.get("index_block", ())))
             .replace("__IDX_RIGHT__", _obj(cls.get("index_right", ())))
             .replace("__IDX_BOLD__", _obj(cls.get("index_bold", ()))))
    return app.DoScript(js, JS)
