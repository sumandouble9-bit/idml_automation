"""ExtendScript builder for cell hyphenation, justification, and autoGrow normalization."""

try:
    from table_script_base import BaseTableScript
except ImportError:
    from .table_script_base import BaseTableScript


class TableCellAlignScript(BaseTableScript):
    """Configures table cell hyphenation, non-justified alignment, and autoGrow row sizing."""

    def build(self) -> str:
        """ExtendScript for _align_autogrow_cells()."""
        return self.fast_wrap(r'''
    var doc = app.activeDocument;
    var J = Justification;
    function isJust(j){ return j==J.LEFT_JUSTIFIED || j==J.RIGHT_JUSTIFIED || j==J.CENTER_JUSTIFIED || j==J.FULLY_JUSTIFIED; }
    // Ensure body_text does not keep all lines together so multi-page tables/flow never jam.
    try {
        var bSty = doc.paragraphStyles.itemByName("body_text");
        if (bSty && bSty.isValid){
            try { bSty.keepLinesTogether = false; } catch (eB1) {}
            try { bSty.keepAllLinesTogether = false; } catch (eB2) {}
            try { bSty.keepFirstAndLastLines = false; } catch (eB3) {}
            try { bSty.hyphenation = true; } catch (eB4) {}
            try { bSty.hyphenateAfterFirst = 3; } catch (eB5) {}
            try { bSty.hyphenateBeforeLast = 3; } catch (eB6) {}
            try { bSty.minimumHyphenatedWordLength = 6; } catch (eB7) {}
            try { bSty.hyphenationZone = 0; } catch (eB8) {}
        }
    } catch (eBS) {}
''' + self.COLLECT_TABLES_JS + r'''
    var touched = 0;
    for (var s = 0; s < doc.stories.length; s++){
        var st = doc.stories[s];
        var stListA = allStoryTables(st);
        for (var t = 0; t < stListA.length; t++){
            var tb = stListA[t];
            try {
                var gArr = null, hasImg = false;
                try { gArr = tb.cells.everyItem().allGraphics; } catch (eGA) {}
                if (gArr && gArr.length){
                    for (var c0 = 0; c0 < gArr.length; c0++){
                        if (gArr[c0] && gArr[c0].length > 0){ hasImg = true; break; }
                    }
                } else {
                    for (var c1 = 0; c1 < tb.cells.length && !hasImg; c1++){
                        try { if (tb.cells[c1].allGraphics.length > 0) hasImg = true; } catch (eH) {}
                    }
                }
                if (hasImg) continue;                      // leave image tables alone

                var batchedP = false;
                try {
                    var pe = tb.cells.everyItem().paragraphs.everyItem();
                    pe.hyphenation = true;
                    pe.hyphenateCapitalizedWords = true;
                    pe.hyphenateAfterFirst = 3;
                    pe.hyphenateBeforeLast = 3;
                    pe.minimumHyphenatedWordLength = 6;
                    pe.hyphenationZone = 0;
                    pe.hyphenateLastWord = true;
                    pe.keepLinesTogether = false;
                    pe.keepAllLinesTogether = false;
                    pe.keepFirstAndLastLines = false;
                    pe.rightIndent = 0;
                    var jArr = pe.justification;
                    var hasCentered = false;
                    var hasJust = false;
                    if (jArr && jArr.length){
                        for (var ji = 0; ji < jArr.length; ji++){
                            if (jArr[ji] == J.CENTER_ALIGN || jArr[ji] == J.RIGHT_ALIGN) hasCentered = true;
                            if (isJust(jArr[ji])) hasJust = true;
                        }
                    }
                    if (hasJust && !hasCentered) pe.justification = J.LEFT_ALIGN;
                    if (!hasCentered || !hasJust) batchedP = true;
                } catch (eBatP) {}
                if (!batchedP){
                    for (var c = 0; c < tb.cells.length; c++){
                        var cell = tb.cells[c];
                        try {
                            var ps = cell.paragraphs;
                            for (var p = 0; p < ps.length; p++){
                                var pp = ps[p];
                                try { pp.hyphenation = true; } catch (e1) {}
                                try { pp.hyphenateCapitalizedWords = true; } catch (e2) {}
                                try { pp.hyphenateAfterFirst = 3; } catch (e3) {}
                                try { pp.hyphenateBeforeLast = 3; } catch (e4) {}
                                try { pp.minimumHyphenatedWordLength = 6; } catch (e5) {}
                                try { pp.hyphenationZone = 0; } catch (e5b) {}
                                try { pp.hyphenateLastWord = true; } catch (e5c) {}
                                try { pp.keepLinesTogether = false; } catch (e5k1) {}
                                try { pp.keepAllLinesTogether = false; } catch (e5k2) {}
                                try { pp.keepFirstAndLastLines = false; } catch (e5k3) {}
                                try { pp.rightIndent = 0; } catch (e5d) {}
                                try { if (isJust(pp.justification)) pp.justification = J.LEFT_ALIGN; } catch (e6) {}
                            }
                        } catch (eC) {}
                    }
                }
                try {
                    var re = tb.rows.everyItem();
                    re.autoGrow = true;
                    re.heightType = RowHeightType.AT_LEAST;
                } catch (eBatR) {
                    for (var r = 0; r < tb.rows.length; r++){
                        try { tb.rows[r].autoGrow = true; } catch (eR) {}
                        try { tb.rows[r].heightType = RowHeightType.AT_LEAST; } catch (eRT) {}
                    }
                }
                touched++;
            } catch (eT) {}
        }
    }
    __res = "CELLS_ALIGNED=" + touched;
    ''')
