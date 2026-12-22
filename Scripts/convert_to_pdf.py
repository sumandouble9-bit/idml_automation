import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Paths
ROOT_DIR = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "Fonts").exists() else Path(__file__).resolve().parent
DEFAULT_INPUT_DIR = ROOT_DIR / "Output" / "injected_idml_files"
DEFAULT_OUTPUT_DIR = ROOT_DIR / "Output" / "pdf_files"
FONTS_DIR = ROOT_DIR / "Fonts"
FORMATTED_FONTS_DIR = ROOT_DIR / "Output" / "Document fonts"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(ROOT_DIR / "book_workflow") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "book_workflow"))

from book_workflow.env_loader import get_epub_search_dirs, load_repo_env

load_repo_env(ROOT_DIR / ".env")

JS = 1246973031


def clear_recovery_data():
    """Purge InDesign automatic recovery files so modal recovery prompts never block COM."""
    for base in [os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")]:
        if not base:
            continue
        indesign_base = os.path.join(base, "Adobe", "InDesign")
        if os.path.isdir(indesign_base):
            for root, dirs, files in os.walk(indesign_base):
                if os.path.basename(root) == "InDesign Recovery":
                    for f in files:
                        try:
                            os.remove(os.path.join(root, f))
                        except Exception:
                            pass


def restart_indesign(wait_seconds: int = 5):
    """Cleanly terminate and relaunch InDesign via COM."""
    import win32com.client
    for proc in ("InDesign.exe", "Adobe Crash Processor.exe"):
        try:
            subprocess.run(["taskkill", "/F", "/T", "/IM", proc], capture_output=True)
        except Exception:
            pass
    clear_recovery_data()
    time.sleep(wait_seconds)
    for _ in range(6):
        try:
            app = win32com.client.Dispatch("InDesign.Application")
            try:
                app.DoScript(
                    "app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;",
                    JS,
                )
            except Exception:
                pass
            return app
        except Exception:
            time.sleep(4)
    raise RuntimeError("Could not restart InDesign after multiple attempts.")


def ensure_document_fonts(target_dir: Path):
    """Ensure 'Document fonts' exists beside target IDMLs so InDesign activates them automatically."""
    target_fonts = target_dir / "Document fonts"
    if not target_fonts.exists():
        if FORMATTED_FONTS_DIR.is_dir():
            shutil.copytree(FORMATTED_FONTS_DIR, target_fonts)
        elif FONTS_DIR.is_dir():
            shutil.copytree(FONTS_DIR, target_fonts)


def release_pdf_lock(filepath: Path):
    """Ensure target PDF is not locked by an external reader like Adobe Acrobat."""
    if not filepath.exists():
        return
    try:
        with open(filepath, "r+b"):
            return
    except (PermissionError, IOError):
        try:
            subprocess.run(["taskkill", "/F", "/IM", "Acrobat.exe"], capture_output=True)
            time.sleep(1)
        except Exception:
            pass


def get_justification_spacing_js(
    min_word_pct: int = 95,
    des_word_pct: int = 100,
    max_word_pct: int = 120,
    min_letter_pct: int = -1,
    des_letter_pct: int = 0,
    max_letter_pct: int = 4,
) -> str:
    """Return ExtendScript snippet to enforce bounded word and letter spacing for justified body styles."""
    return f"""
    try {{
        var _justBody = ["Normal","NormalParagraphStyle","[Normal Paragraph Style]","[Basic Paragraph]","body_text","noindent","noindentj","noindent1","bodytext_noendent","bodytext_Noendent","copybody"];
        for (var _j = 0; _j < _justBody.length; _j++) {{
            var _bs = doc.paragraphStyles.itemByName(_justBody[_j]);
            if (_bs && _bs.isValid) {{
                try {{ _bs.justification = Justification.LEFT_JUSTIFIED; }} catch(e1) {{}}
                try {{ _bs.hyphenation = true; }} catch(e2) {{}}
                try {{ _bs.minimumWordSpacing = {min_word_pct}; _bs.desiredWordSpacing = {des_word_pct}; _bs.maximumWordSpacing = {max_word_pct}; }} catch(e3) {{}}
                try {{ _bs.minimumLetterSpacing = {min_letter_pct}; _bs.desiredLetterSpacing = {des_letter_pct}; _bs.maximumLetterSpacing = {max_letter_pct}; }} catch(e4) {{}}
            }}
        }}
        var _justBlock = ["quotes_normal"];
        for (var _qb = 0; _qb < _justBlock.length; _qb++) {{
            var _bsq = doc.paragraphStyles.itemByName(_justBlock[_qb]);
            if (_bsq && _bsq.isValid) {{ try {{ _bsq.justification = Justification.LEFT_JUSTIFIED; }} catch(e5b) {{}} }}
        }}
        var _justRag = ["verse","poem","block1","block","block2","blockleft"];
        for (var _q = 0; _q < _justRag.length; _q++) {{
            var _rs = doc.paragraphStyles.itemByName(_justRag[_q]);
            if (_rs && _rs.isValid) {{ try {{ _rs.justification = Justification.LEFT_ALIGN; }} catch(e5) {{}} }}
        }}
        var _spcStyles = ["Normal","body_text","block1","block","block2","copybody","quotes_normal","blockquote_italic","quote_italic_bold","blochquote_boldittalic","blockleft","bodytext_noendent","bodytext_Noendent"];
        for (var _si = 0; _si < _spcStyles.length; _si++) {{
            var _sst = doc.paragraphStyles.itemByName(_spcStyles[_si]);
            if (_sst && _sst.isValid) {{
                try {{ _sst.spaceBefore = 1.5; }} catch(eSb) {{}}
                try {{ _sst.spaceAfter = 3; }} catch(eSa) {{}}
            }}
        }}
        var _noHyph = ["chapter_name","chapter_name01","master_chapter_name","Sub-heading","after_chapter_name_heading","section_heading","Heading 1"];
        for (var _h = 0; _h < _noHyph.length; _h++) {{
            var _hs = doc.paragraphStyles.itemByName(_noHyph[_h]);
            if (_hs && _hs.isValid) {{ try {{ _hs.hyphenation = false; }} catch(e6) {{}} }}
        }}
    }} catch(eJust) {{}}
    """


def convert_single_idml(app, idml_path: Path, output_pdf_path: Path) -> dict:
    """Converts a single IDML file to High Quality Print PDF under parallel InDesign health monitoring."""
    from book_workflow.core.indesign_health_monitor import get_health_monitor
    with get_health_monitor().watch_step(f"pdf_export:{idml_path.stem}"):
        return _convert_single_idml_impl(app, idml_path, output_pdf_path)


def _convert_single_idml_impl(app, idml_path: Path, output_pdf_path: Path) -> dict:
    """Inner implementation for convert_single_idml."""
    try:
        wf_dir = ROOT_DIR if (ROOT_DIR / "run_book_pipeline.py").exists() else ROOT_DIR.parent
        sys.path.insert(0, str(wf_dir))
        sys.path.insert(0, str(ROOT_DIR / "Scripts"))
        sys.path.insert(0, str(ROOT_DIR / "Scripts" / "spanish"))
        sys.path.insert(0, str(ROOT_DIR / "test_cases"))
    except Exception:
        pass

    release_pdf_lock(output_pdf_path)

    # Pre-open guard: force COM-level NEVER_INTERACT and close any lingering
    # active document so the following `app.open` on an externally-modified
    # IDML (e.g. after a TOC-sync rewrite) cannot pop a modal "reload?" dialog
    # and hang the pipeline.
    try:
        app.scriptPreferences.userInteractionLevel = 1699640946  # NEVER_INTERACT
    except Exception:
        pass
    try:
        app.DoScript(
            "app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;"
            "while (app.documents.length > 0) { "
            "  try { app.documents[0].close(SaveOptions.NO); } catch (e) { break; } "
            "}",
            JS,
        )
    except Exception:
        pass

    clean_idml = str(idml_path).replace("\\", "/")
    clean_pdf = str(output_pdf_path).replace("\\", "/")

    # PHASE 1: open the document and enforce live styles/justification, then
    # recompose. The document is LEFT OPEN (becomes app.activeDocument) so the
    # proven overset resolver can add pages in THIS SAME InDesign session - the
    # only composition that matches exportFile. Resolving overset under a
    # separate recompose-only pass (as the injection step does) drifts from the
    # export pagination, so the tail re-oversets at export and every anchored
    # image past that point silently stops rendering (images vanish from the
    # middle of the book). Doing it here, in the exporting session, is the only
    # deterministic fix.
    js_open = f"""
    app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;
    var idmlFile = new File("{clean_idml}");
    var doc = app.open(idmlFile);

    try {{
        var bodyStyles = [
            "Normal", "[Basic Paragraph]", "NormalParagraphStyle", "[Normal Paragraph Style]",
            "body_text", "noindent", "noindentj", "noindent1", "bodytext_noendent",
            "bodytext_Noendent", "copybody", "centre_align", "center", "center1", "quotes_normal"
        ];
        for (var si = 0; si < bodyStyles.length; si++) {{
            var st = doc.paragraphStyles.itemByName(bodyStyles[si]);
            if (st && st.isValid) {{
                try {{ st.appliedFont = "Palatino Linotype"; }} catch(eF) {{}}
                try {{ st.pointSize = 9.65; }} catch(eS) {{}}
                try {{ st.leading = 12; }} catch(eL) {{}}
            }}
        }}
        var pFig = doc.paragraphStyles.itemByName("fig caption");
        if (pFig && pFig.isValid) {{
            try {{ pFig.appliedFont = "Palatino Linotype"; }} catch(eF) {{}}
            try {{ pFig.pointSize = 9; }} catch(eS) {{}}
        }}

    }} catch(eSty) {{}}

    // Ensure dedicated superscript and subscript character styles exist and are Black / non-underlined
    try {{
        var _cSup = doc.characterStyles.itemByName("superscript");
        if (!_cSup || !_cSup.isValid) {{
            _cSup = doc.characterStyles.add({{name: "superscript"}});
        }}
        try {{ _cSup.position = Position.SUPERSCRIPT; }} catch(eP1) {{}}
        try {{ _cSup.fillColor = "Black"; }} catch(eF1) {{}}
        try {{ _cSup.underline = false; }} catch(eU1) {{}}
    }} catch(eSup) {{}}
    try {{
        var _cSub = doc.characterStyles.itemByName("subscript");
        if (!_cSub || !_cSub.isValid) {{
            _cSub = doc.characterStyles.add({{name: "subscript"}});
        }}
        try {{ _cSub.position = Position.SUBSCRIPT; }} catch(eP2) {{}}
        try {{ _cSub.fillColor = "Black"; }} catch(eF2) {{}}
        try {{ _cSub.underline = false; }} catch(eU2) {{}}
    }} catch(eSub) {{}}

    // Remove all hyperlinks and force Hyperlink character style to Black with no underline
    try {{
        while (doc.hyperlinks.length > 0) {{
            try {{ doc.hyperlinks[0].remove(); }} catch(eHl1) {{ break; }}
        }}
    }} catch(eHl) {{}}
    try {{
        var _hl = doc.characterStyles.itemByName("Hyperlink");
        if (_hl && _hl.isValid) {{
            try {{ _hl.underline = false; }} catch(eU) {{}}
            try {{ _hl.fillColor = "Black"; }} catch(eC) {{}}
        }}
    }} catch(eHls) {{}}

    {get_justification_spacing_js()}

    // Guard short-line soft-break paragraphs (verse/poems) from stretched justification; leave justified prose intact
    try {{
        for (var s = 0; s < doc.stories.length; s++) {{
            var paras = doc.stories[s].paragraphs;
            for (var p = 0; p < paras.length; p++) {{
                try {{
                    var pp = paras[p];
                    var ptxt = pp.contents;
                    var _ls = String.fromCharCode(8232);
                    var _lf = String.fromCharCode(10);
                    if (ptxt.indexOf(_ls) >= 0 || ptxt.indexOf(_lf) >= 0) {{
                        var parts = ptxt.split(_ls);
                        var maxLen = 0;
                        for (var pi = 0; pi < parts.length; pi++) {{
                            var subParts = parts[pi].split(_lf);
                            for (var si = 0; si < subParts.length; si++) {{
                                var seg = subParts[si].replace(/^\\s+|\\s+$/g, "");
                                if (seg.length > maxLen) maxLen = seg.length;
                            }}
                        }}
                        if (maxLen < 80) {{
                            if (pp.justification == Justification.LEFT_JUSTIFIED || pp.justification == Justification.FULLY_JUSTIFIED) {{
                                pp.justification = Justification.LEFT_ALIGN;
                            }}
                        }}
                    }}
                }} catch(eP) {{}}
            }}
        }}
    }} catch(eSoft) {{}}

    // Normalize text frame bounds to page margins; only gently expand standalone unthreaded frames if needed
    try {{
        for (var s = 0; s < doc.stories.length; s++) {{
            var story = doc.stories[s];
            story.recompose();
            var isMultiFrameStory = (story.textContainers.length > 1);
            for (var f = 0; f < story.textContainers.length; f++) {{
                var tf = story.textContainers[f];
                if (tf.constructor.name !== "TextFrame") continue;
                var page = tf.parentPage;
                if (!page || !page.isValid) continue;
                var maxB = doc.documentPreferences.pageHeight - page.marginPreferences.bottom;
                var gb = tf.geometricBounds;
                var isThreaded = isMultiFrameStory || (tf.previousTextFrame !== null) || (tf.nextTextFrame !== null);
                if (isThreaded) {{
                    // Clamp threaded body frames strictly to margin box; overset_resolve flows remainder onto new pages
                    if (Math.abs(gb[2] - maxB) > 1.0 && (gb[2] > maxB + 1.0 || tf.overflows)) {{
                        tf.geometricBounds = [gb[0], gb[1], maxB, gb[3]];
                        story.recompose();
                    }}
                }} else if (tf.overflows) {{
                    if (gb[2] < maxB) {{
                        tf.geometricBounds = [gb[0], gb[1], maxB, gb[3]];
                        story.recompose();
                    }}
                    var step = 0;
                    var hardMaxB = doc.documentPreferences.pageHeight - 6;
                    while (tf.overflows && step < 4 && (tf.geometricBounds[2] + 36) <= hardMaxB) {{
                        var cgb = tf.geometricBounds;
                        tf.geometricBounds = [cgb[0], cgb[1], cgb[2] + 36, cgb[3]];
                        story.recompose();
                        step++;
                    }}
                }}
            }}
        }}
    }} catch(eGrow) {{}}
 
    // Ensure Page 2 Copyright TextFrame has CenterAlign vertical justification
    try {{
        if (doc.pages.length >= 2) {{
            var _p2 = doc.pages[1];
            for (var _tfi = 0; _tfi < _p2.textFrames.length; _tfi++) {{
                var _ctf = _p2.textFrames[_tfi];
                _ctf.textFramePreferences.verticalJustification = VerticalJustification.CENTER_ALIGN;
            }}
        }}
    }} catch(eCJ) {{}}

    // Recompose text frames to ensure complete flow and styling fidelity
    try {{ doc.recompose(); }} catch (eR) {{}}
    "OPENED";
    """
    app.DoScript(js_open, JS)

    # PHASE 2: repair placed table cell oversets before reflow so tall cramped tables break cleanly,
    # then resolve document overset in THIS session (guarantees no anchored image/table jams).
    try:
        from table import table_scripts as _tbl_scripts_pre
        _pre_ov = app.DoScript(_tbl_scripts_pre._fix_overset_cells_quick_js(), JS)
        if "OVERSET_BEFORE=0 " not in str(_pre_ov):
            print(f"      [Table cell pre-guard] {_pre_ov}")
    except Exception:
        pass
    overset_left = 0
    unresolved_jams = []
    try:
        import overset_resolve
        added, left, jams = overset_resolve.run(app)
        overset_left = int(left or 0)
        unresolved_jams = [j for j in (jams or []) if str(j).startswith(("UNRESOLVED", "ABORT"))]
        print(f"      [Overset] pages added={added}, overset left={left}, jams={len(jams)}")
        if jams:
            for jl in jams[:3]:
                print(f"               JAM: {jl[:160]}")
    except Exception as e_ov:
        print(f"      [Overset] resolver note: {e_ov}")

    # Re-apply EPUB paragraph alignment (center/right) and soft-break guard
    try:
        import paragraph_styles_format
        stem = idml_path.stem.split("_")[0]
        epub_cand = None
        for cand_dir in get_epub_search_dirs(ROOT_DIR, extra_dirs=(ROOT_DIR / "epub_input_files", ROOT_DIR.parent / "epub_input_files")):
            if cand_dir.is_dir():
                exact = cand_dir / f"{idml_path.stem}.epub"
                if exact.exists():
                    epub_cand = exact
                    break
                exact_stem = cand_dir / f"{stem}.epub"
                if exact_stem.exists():
                    epub_cand = exact_stem
                    break
                prefix_matches = list(cand_dir.glob(f"{stem}*.epub"))
                if prefix_matches:
                    epub_cand = prefix_matches[0]
                    break
        paragraph_styles_format.run(app, str(epub_cand) if (epub_cand and epub_cand.exists()) else None)
        try:
            from injection import injection_scripts as inj_js
            app.DoScript(inj_js.sanitize_vertical_justification_js(), JS)
        except Exception:
            pass
    except Exception as e_ps:
        pass

    # Real-layout front matter: chapters on an odd page, footer master from the real first content page.
    try:
        from book_workflow.core.frontmatter_flow import apply_frontmatter_flow, layout_changed
        ff_report = apply_frontmatter_flow(app)
        print(f"      [Front matter] {ff_report}")
        if layout_changed(ff_report):
            import overset_resolve
            overset_resolve.run(app)   # content moved a page: re-resolve overset
    except Exception as e_ff:
        print(f"      [Front matter] pass skipped: {e_ff}")

    # Re-align stacked narrow tables against the final resolved page layout, then
    # guarantee zero remaining table cell oversets before saving IDML/PDF.
    try:
        from table import table_scripts as _tbl_scripts
        _stack_res = app.DoScript(_tbl_scripts._align_table_stacks_js(), JS)
        print(f"      [Table stack align] {_stack_res}")
        _ov_guard_res = app.DoScript(_tbl_scripts._fix_overset_cells_quick_js(), JS)
        print(f"      [Table cell overset guard] {_ov_guard_res}")
        if "OVERSET_FIXED=" in str(_ov_guard_res) and not str(_ov_guard_res).endswith("OVERSET_FIXED=0 TABLES=0"):
            try:
                _stack_res2 = app.DoScript(_tbl_scripts._align_table_stacks_js(), JS)
                print(f"      [Table stack re-align] {_stack_res2}")
            except Exception:
                pass
        try:
            import overset_resolve
            _ov_a, _ov_l, _ov_j = overset_resolve.run(app)
            overset_left = int(_ov_l or 0)
            unresolved_jams = [j for j in (_ov_j or []) if str(j).startswith(("UNRESOLVED", "ABORT"))]
            if _ov_a or _ov_l:
                print(f"      [Overset post-stack] added={_ov_a}, left={_ov_l}")
        except Exception:
            pass
    except Exception as e_st:
        print(f"      [Table stack align] skipped: {e_st}")

    # Re-sync EPUB table borders & apply top/bottom borders across final page splits.
    try:
        from table import table_border_sync as _tbl_bsync
        _bsync_res = _tbl_bsync.sync_table_borders_from_epub(
            app,
            epub_path=epub_cand if (epub_cand and epub_cand.exists()) else None,
        )
        print(f"      [Table borders] {_bsync_res}")
        try:
            app.DoScript("app.activeDocument.recompose();", JS)
        except Exception:
            pass
        try:
            import overset_resolve
            _ov_b_a, _ov_b_l, _ov_b_j = overset_resolve.run(app)
            if _ov_b_a or _ov_b_l:
                overset_left = max(overset_left, int(_ov_b_l or 0))
                if _ov_b_j:
                    unresolved_jams.extend(j for j in _ov_b_j if str(j).startswith(("UNRESOLVED", "ABORT")))
                print(f"      [Overset post-borders] added={_ov_b_a}, left={_ov_b_l}")
        except Exception:
            pass
    except Exception as e_bs:
        print(f"      [Table borders] skipped: {e_bs}")

    # PHASE 3: trim trailing blank pages, SAVE the resolved pagination back to
    # the IDML (so the IDML deliverable matches the PDF - the overset fix lives
    # in the IDML, not only the PDF), then export the PDF, all from the same
    # open document.
    js_export = f"""
    var doc = app.activeDocument;
    var idmlFile = new File("{clean_idml}");
    try {{
        for (var _pi = doc.pages.length - 1; _pi >= 1; _pi--) {{
            var _pg = doc.pages[_pi];
            var _hasContent = false;
            var _items = _pg.pageItems;
            for (var _k = 0; _k < _items.length; _k++) {{
                var _it = _items[_k];
                try {{ if (_it.allGraphics && _it.allGraphics.length > 0) {{ _hasContent = true; break; }} }} catch (eG) {{}}
                try {{ if (String(_it.contents).replace(/\\s/g, "").length > 0) {{ _hasContent = true; break; }} }} catch (eC) {{}}
            }}
            if (!_hasContent) {{ _pg.remove(); }} else {{ break; }}
        }}
    }} catch (eTrim) {{}}

    var pageCount = doc.pages.length;
    var finalFrameOverset = 0;
    var finalCellOverset = 0;
    function _countNestedCells(tb){{
        try {{
            for (var _ci = 0; _ci < tb.cells.length; _ci++){{
                var _cl = tb.cells[_ci];
                try {{
                    if (_cl.overflows){{
                        var _placed = false;
                        try {{ _placed = (_cl.insertionPoints[0].parentTextFrames.length > 0); }} catch (eP) {{}}
                        if (_placed) finalCellOverset++;
                    }}
                }} catch (eOv) {{}}
                try {{
                    for (var _nt = 0; _nt < _cl.tables.length; _nt++) _countNestedCells(_cl.tables[_nt]);
                }} catch (eNT) {{}}
            }}
        }} catch (eTB) {{}}
    }}
    try {{
        for (var _qs = 0; _qs < doc.stories.length; _qs++){{
            var _st = doc.stories[_qs];
            for (var _qf = 0; _qf < _st.textContainers.length; _qf++){{
                try {{ if (_st.textContainers[_qf].overflows) finalFrameOverset++; }} catch (eFO) {{}}
            }}
            for (var _qt = 0; _qt < _st.tables.length; _qt++){{
                _countNestedCells(_st.tables[_qt]);
            }}
        }}
    }} catch (eChk) {{}}

    // Save the resolved pagination back to the IDML deliverable.
    try {{ doc.exportFile(ExportFormat.INDESIGN_MARKUP, idmlFile); }} catch (eSaveIdml) {{}}

    var pdfPreset = app.pdfExportPresets.itemByName("[High Quality Print]");
    if (!pdfPreset.isValid) {{ pdfPreset = app.pdfExportPresets[0]; }}

    var pdfFile = new File("{clean_pdf}");
    try {{
        app.pdfExportPreferences.properties = pdfPreset.properties;
        app.pdfExportPreferences.useDocumentBleedWithPDF = true;
        doc.exportFile(ExportFormat.PDF_TYPE, pdfFile, false);
    }} catch (eBleed) {{
        doc.exportFile(ExportFormat.PDF_TYPE, pdfFile, false, pdfPreset);
    }}

    doc.close(SaveOptions.NO);

    "PAGES=" + pageCount + "|FRAME_OVERSET=" + finalFrameOverset + "|CELL_OVERSET=" + finalCellOverset;
    """

    res = app.DoScript(js_export, JS)
    pages = 0
    final_frame_os = overset_left
    final_cell_os = 0
    if res and "PAGES=" in str(res):
        try:
            parts = dict(p.split("=", 1) for p in str(res).strip().split("|") if "=" in p)
            pages = int(parts.get("PAGES", "0"))
            final_frame_os = int(parts.get("FRAME_OVERSET", str(overset_left)))
            final_cell_os = int(parts.get("CELL_OVERSET", "0"))
        except Exception:
            pass

    pdf_size_mb = output_pdf_path.stat().st_size / (1024 * 1024) if output_pdf_path.exists() else 0
    return {
        "pages": pages,
        "size_mb": pdf_size_mb,
        "overset_left": final_frame_os,
        "cell_overset": final_cell_os,
        "unresolved_jams": unresolved_jams,
    }


LAST_BATCH_METRICS = {}


def convert_batch(
    target_path: str = None,
    output_dir: str = None,
    force: bool = False,
    limit: int = None,
    verify_toc: bool = True,
) -> int:
    start_time = time.time()

    # 1. Resolve paths
    if target_path:
        t_path = Path(target_path).resolve()
        if t_path.is_file():
            target_files = [t_path]
            input_folder = t_path.parent
        elif t_path.is_dir():
            input_folder = t_path
            target_files = sorted(input_folder.glob("*.idml"))
        else:
            print(f"[!] Target not found: {target_path}")
            return 1
    else:
        # Check default injected folder first, fallback to Output/
        if DEFAULT_INPUT_DIR.is_dir() and any(DEFAULT_INPUT_DIR.glob("*.idml")):
            input_folder = DEFAULT_INPUT_DIR
        else:
            input_folder = ROOT_DIR / "Output"
        target_files = sorted(input_folder.glob("*.idml"))

    target_files = [f for f in target_files if not f.name.startswith("~") and not f.name.startswith(".")]
    if limit and limit > 0:
        target_files = target_files[:limit]

    if not target_files:
        print(f"[!] No IDML files found to convert in: {input_folder}")
        return 1

    out_folder = Path(output_dir).resolve() if output_dir else DEFAULT_OUTPUT_DIR
    out_folder.mkdir(parents=True, exist_ok=True)

    # 2. Ensure Document Fonts are active
    ensure_document_fonts(input_folder)

    print("=" * 72)
    print("STANDALONE PDF CONVERTER MODULE")
    print(f"Input Directory:  {input_folder}")
    print(f"Output Directory: {out_folder}")
    print(f"Documents ({len(target_files)}): {[f.name for f in target_files]}")
    print("=" * 72)

    # 3. Connect to Adobe InDesign
    import win32com.client
    clear_recovery_data()
    app = None
    for attempt in range(4):
        try:
            app = win32com.client.Dispatch("InDesign.Application")
            app.DoScript(
                "app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;",
                JS,
            )
            break
        except Exception:
            try:
                app = restart_indesign(wait_seconds=4)
                break
            except Exception:
                time.sleep(3)

    if app is None:
        print("[!] Error: Could not connect to Adobe InDesign. Please ensure it is installed.")
        return 1

    success_count = 0
    fail_count = 0

    for idx, idml_file in enumerate(target_files, start=1):
        clean_name = idml_file.stem
        # Clean suffix for PDF name
        if clean_name.endswith("_injected"):
            clean_base = clean_name[:-9]
        elif clean_name.endswith("_normalized"):
            clean_base = clean_name[:-11]
        elif clean_name.endswith("_formatted"):
            clean_base = clean_name[:-10]
        else:
            clean_base = clean_name

        try:
            from core.isbn_manager import get_output_base_name
            pdf_base = get_output_base_name(clean_base)
        except Exception:
            pdf_base = clean_base

        out_pdf = out_folder / f"{pdf_base}.pdf"
        print(f"\n[{idx}/{len(target_files)}] Converting: {idml_file.name} -> {out_pdf.name}")

        if not force and out_pdf.exists() and out_pdf.stat().st_mtime >= idml_file.stat().st_mtime:
            print(f"      [SKIP] Already up-to-date: {out_pdf.name}")
            success_count += 1
            continue

        retries = 2
        for r in range(retries):
            try:
                res = convert_single_idml(app, idml_file, out_pdf)
                print(f"      [OK] Created PDF: {out_pdf.name} ({res['pages']} pages, {res['size_mb']:.2f} MB)")
                
                if verify_toc:
                    try:
                        from core.toc_synchronizer import sync_idml_toc_from_pdf
                        synced = sync_idml_toc_from_pdf(idml_file, out_pdf)
                        if synced > 0:
                            print(f"      [TOC Sync] Synchronized {synced} TOC entry(ies) in {idml_file.name}. Re-exporting synchronized PDF...")
                            res = convert_single_idml(app, idml_file, out_pdf)
                            print(f"      [OK] Synchronized PDF: {out_pdf.name} ({res['pages']} pages)")
                        else:
                            print(f"      [TOC Verified] TOC is 100% in sync with PDF.")
                    except Exception as e_sync:
                        print(f"      [TOC Sync Note] {e_sync}")

                # Save standardized final IDML name ({Sr No.}_{Spanish Print ISBN-13}.idml)
                try:
                    final_idml_path = idml_file.parent / f"{pdf_base}.idml"
                    if final_idml_path != idml_file:
                        shutil.copy2(idml_file, final_idml_path)
                        if idml_file.exists() and idml_file.name.endswith("_injected.idml"):
                            try:
                                idml_file.unlink()
                            except Exception:
                                pass
                        print(f"      [Final IDML] Saved: {final_idml_path.name}")
                except Exception:
                    pass

                # Mirror the renamed IDML + PDF into the dedicated renamed_output_files
                # folder next to idml_files/. Each copy is independent so one failure
                # never skips the others (no hard-coded machine paths).
                _renamed_dir = idml_file.parent.parent / "renamed_output_files"
                _final_src = final_idml_path if final_idml_path.exists() else idml_file
                for _src, _name in ((_final_src, f"{pdf_base}.idml"),):
                    try:
                        if Path(_src).exists():
                            _renamed_dir.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(_src, _renamed_dir / _name)
                    except Exception:
                        pass

                LAST_BATCH_METRICS[str(idml_file)] = res
                final_idml_path = idml_file.parent / f"{pdf_base}.idml"
                LAST_BATCH_METRICS[str(final_idml_path)] = res
                LAST_BATCH_METRICS[pdf_base] = res
                success_count += 1
                break
            except Exception as e_conv:
                if r < retries - 1:
                    print(f"      [!] Convert attempt {r+1} failed ({e_conv}). Restarting InDesign and retrying...")
                    try:
                        app = restart_indesign(wait_seconds=4)
                    except Exception:
                        pass
                else:
                    print(f"      [FAIL] Could not convert {idml_file.name}: {e_conv}")
                    fail_count += 1

    elapsed = round(time.time() - start_time, 2)
    print("\n" + "=" * 72)
    print(f"PDF CONVERSION COMPLETE in {elapsed}s")
    print(f"Success: {success_count} | Failed: {fail_count}")
    print(f"Output PDFs located in: {out_folder}")
    print("=" * 72)
    return 0 if fail_count == 0 else 1


def main():
    parser = argparse.ArgumentParser(description="Standalone High-Quality PDF Converter for IDML documents.")
    parser.add_argument("target", nargs="?", default=None, help="Target IDML file or input directory")
    parser.add_argument("--output-dir", "-o", default=None, help="Output directory for generated PDFs")
    parser.add_argument("--force", "-f", action="store_true", help="Force reconversion even if PDF exists and is up to date")
    parser.add_argument("--limit", type=int, default=None, help="Process first N documents")
    args = parser.parse_args()

    return convert_batch(args.target, args.output_dir, force=args.force, limit=args.limit)


if __name__ == "__main__":
    sys.exit(main())
