import os
import sys
import time
import subprocess
from datetime import datetime

import win32com.client

JS = 1246973031

try:
    import table_scripts as ts
    import table_border_sync as tbs
except ImportError:
    from . import table_scripts as ts
    from . import table_border_sync as tbs


def _is_rpc_error(exc: Exception) -> bool:
    """True if the exception is an InDesign COM hang/crash/modal condition worth restarting for."""
    s = str(exc).lower()
    return (
        "remote procedure call" in s
        or "rpc server" in s
        or "-2147023170" in s
        or "-2147023174" in s
        or "call was rejected" in s
        or "modal dialog or alert is active" in s
        or "30486" in s
    )


def restart_indesign(wait_seconds: int = 6):
    """Force-kill InDesign, relaunch it, and return a fresh COM Application object."""
    print("  [restart] Killing InDesign.exe ...", flush=True)
    for proc in ("InDesign.exe", "Adobe Crash Processor.exe"):
        try:
            subprocess.run(["taskkill", "/F", "/IM", proc], capture_output=True)
        except Exception:
            pass
    time.sleep(wait_seconds)
    print("  [restart] Relaunching InDesign via COM ...", flush=True)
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
            print("  [restart] InDesign is back.", flush=True)
            return app
        except Exception:
            time.sleep(5)
    raise RuntimeError("Could not restart InDesign after multiple attempts")


def _break_poem_tables(app):
    """Split poem/verse tables so they can break across pages instead of overflowing."""
    return app.DoScript(ts._break_poem_tables_js(), JS)


def _split_multicolumn_list_rows(app):
    """Split tall 1-row multi-column list tables into per-item breakable rows."""
    return app.DoScript(ts._split_multicolumn_list_rows_js(), JS)

def _fix_tables_and_breakable(app):
    """Resize table columns/insets to fit the text and mark rows breakable across pages."""
    return app.DoScript(ts._fix_tables_and_breakable_js(), JS)

def _fix_vertical(app):
    """Reflow tables vertically so a tall table splits across pages rather than growing the frame."""
    return app.DoScript(ts._fix_vertical_js(), JS)

def _align_autogrow_cells(app):
    """Left-align and auto-grow table cells so their text stays visible."""
    return app.DoScript(ts._align_autogrow_cells_js(), JS)

def _hyphenate_overset_cells(app):
    """Enable hyphenation in overset cells so long words break and the text fits."""
    return app.DoScript(ts._hyphenate_overset_cells_js(), JS)

def _center_narrow_tables(app):
    """Center narrow left-aligned tables within the text column."""
    return app.DoScript(ts._center_narrow_tables_js(), JS)


def enforce_text_size(app, size=9.65):
    """Force NORMAL body text and TABLE text to a fixed point size (default 9.65),"""
    return app.DoScript(ts.enforce_text_size_js(size), JS)


def _collapse_empty_rows(app, const_h=4.0):
    """Remove genuinely-empty table rows (spacer rows whose every cell has no text"""
    return app.DoScript(ts._collapse_empty_rows_js(), JS)


def _sync_table_borders(app, epub_path=None):
    """Preserve visible EPUB table borders (0.5 pt solid) and remove borders on borderless EPUB tables."""
    return tbs.sync_table_borders_from_epub(app, epub_path=epub_path)


def _left_align_table_cells(app):
    """Left-align every text cell in every table and keep column alignment uniform."""
    return app.DoScript(ts._left_align_table_cells_js(), JS)


def _compact_cell_content(app):
    """Make data-table rows compact and tidy, without losing text."""
    return app.DoScript(ts._compact_cell_content_js(), JS)


def _flow_overset_tail(app):
    """Dedicated handler for poem / single-cell table text."""
    return app.DoScript(ts._flow_overset_tail_js(), JS)


def convert_single_cell_tables(app):
    """Convert every single-cell (1 row x 1 col, no image) table into flowing text."""
    return app.DoScript(ts.convert_single_cell_tables_js(), JS)


def _fit_image_tables_to_margin(app):
    """Shrink an IMAGE table so it fits the text area, WITHOUT changing the"""
    return app.DoScript(ts._fit_image_tables_to_margin_js(), JS)


def normalize_post_table_gap(app):
    """Remove empty blank paragraphs immediately after text tables and match
    the post-table gap to normal body paragraph spacing."""
    return app.DoScript(ts._normalize_post_table_gap_js(), JS)


def _run_step(label, fn):
    from book_workflow.core.indesign_health_monitor import get_health_monitor
    t0 = time.time()
    print(f"    [table] {label}...", flush=True)
    with get_health_monitor().watch_step(f"table:{label}"):
        res = fn()
    print(f"    [table] {label} done ({time.time() - t0:.1f}s)", flush=True)
    return res


def fix_tables_in_doc(app, epub_path=None):
    """Public entry point for the pipeline, run on the already-open document."""
    rS = _run_step("enforce_text_size", lambda: enforce_text_size(app, 9.65))
    rE = _run_step("collapse_empty_rows", lambda: _collapse_empty_rows(app))
    rC = _run_step("compact_cell_content", lambda: _compact_cell_content(app))
    rSp = "LIST_TABLES_SPLIT=via_text_flow"
    r0 = _run_step("break_poem_tables", lambda: _break_poem_tables(app))
    rML = _run_step("split_multicolumn_list_rows", lambda: _split_multicolumn_list_rows(app))
    rA = _run_step("align_autogrow_cells", lambda: _align_autogrow_cells(app))
    rL = _run_step("left_align_table_cells", lambda: _left_align_table_cells(app))
    r1 = _run_step("fix_tables_and_breakable", lambda: _fix_tables_and_breakable(app))
    rI = _run_step("fit_image_tables", lambda: _fit_image_tables_to_margin(app))
    r2 = _run_step("center_narrow_tables", lambda: _center_narrow_tables(app))
    r3 = _run_step("fix_vertical", lambda: _fix_vertical(app))
    rF = _run_step("flow_overset_tail", lambda: _flow_overset_tail(app))
    rH = _run_step("hyphenate_overset_cells", lambda: _hyphenate_overset_cells(app))
    rF2 = _run_step("flow_overset_tail_2", lambda: _flow_overset_tail(app))
    rH2 = ""
    if "TAIL_PAGES_ADDED=0" not in str(rF2):
        rH2 = " | " + str(_run_step("hyphenate_overset_cells_2", lambda: _hyphenate_overset_cells(app)))
    r2_post = ""
    if "OVERSET_FIXED=0" not in str(rH) or "TAIL_PAGES_ADDED=0" not in str(rF2) or rH2:
        r2_post = " | " + str(_run_step("center_narrow_tables_post", lambda: _center_narrow_tables(app)))
    rB = _run_step("sync_table_borders", lambda: _sync_table_borders(app, epub_path=epub_path))
    rG = _run_step("normalize_post_table_gap", lambda: normalize_post_table_gap(app))
    return "%s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s%s%s | %s | %s" % (rS, rE, rC, rSp, r0, rML, rA, rL, r1, r2, r3, rF, rI, rH, rF2, rH2, r2_post, rB, rG)


def _open_doc(app, idml_path):
    """Open an IDML in InDesign with user interaction and redraw disabled."""
    js = f'''
    app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;
    app.scriptPreferences.enableRedraw = false;
    var doc = app.open(new File("{idml_path.replace(chr(92), '/')}"));
    try {{ doc.textPreferences.smartTextReflow = false; }} catch (e1) {{}}
    try {{ app.textPreferences.smartTextReflow = false; }} catch (e2) {{}}
    doc.pages.length + "";
    '''
    return app.DoScript(js, JS)


def _export_and_close(app, out_path):
    """Export the active document back to IDML and close it without saving."""
    js = f'''
    var outFile = new File("{out_path.replace(chr(92), '/')}");
    app.activeDocument.exportFile(ExportFormat.INDESIGN_MARKUP, outFile);
    app.activeDocument.close(SaveOptions.NO);
    app.scriptPreferences.enableRedraw = true;
    "ok";
    '''
    return app.DoScript(js, JS)


def _collect_targets(target):
    """Return the list of target IDML paths from a file or directory argument."""
    if os.path.isfile(target) and target.lower().endswith(".idml"):
        return [target]
    if os.path.isdir(target):
        return [os.path.join(target, f) for f in sorted(os.listdir(target))
                if f.lower().endswith(".idml")]
    return []


def main():
    """Standalone entry point: run the table-fit passes over a file or folder of IDMLs."""
    _HERE = os.path.dirname(os.path.abspath(__file__))
    default_in  = os.path.join(_HERE, "output_files", "idml_files")
    out_dir     = os.path.join(_HERE, "output_files", "table_output_file")

    target = sys.argv[1] if len(sys.argv) > 1 else default_in
    idmls = _collect_targets(target)
    if not idmls:
        print(f"No .idml files found at: {target}")
        return

    os.makedirs(out_dir, exist_ok=True)

    try:
        app = win32com.client.Dispatch("InDesign.Application")
    except Exception:
        print("Error: Ensure Adobe InDesign is installed and running.")
        return
    try:
        app.DoScript(
            "app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;",
            JS,
        )
    except Exception:
        pass

    print(f"Found {len(idmls)} IDML file(s).")
    print(f"Writing fixed copies to: {out_dir}\n")
    log = [f"=== Table fit / visibility fix — {datetime.now():%Y-%m-%d %H:%M:%S} ===",
           f"Output folder: {out_dir}"]

    MAX_RETRIES = 3
    for idml_path in idmls:
        name = os.path.basename(idml_path)
        out_path = os.path.join(out_dir, name)
        attempts = 0
        while True:
            try:
                print(f"{'-'*56}\nProcessing: {name}")
                pages_before = _open_doc(app, idml_path)
                print(f"  Pages before: {pages_before}")

                r0 = _break_poem_tables(app)
                print(f"  Poems:  {r0}")
                log.append(f"{name}: {r0}")

                r1 = _fix_tables_and_breakable(app)
                print(f"  Tables: {r1}")
                log.append(f"{name}: {r1}")

                r2 = _fix_vertical(app)
                print(f"  Layout: {r2}")
                log.append(f"{name}: {r2}")

                pages_after = "0"
                try:
                    pages_after = app.DoScript("app.activeDocument.pages.length + '';", JS)
                except Exception:
                    pass
                print(f"  Pages after:  {pages_after}")

                _export_and_close(app, out_path)
                print(f"  Saved: table_output_file\\{name}")
                log.append(f"{name}: pages {pages_before} -> {pages_after}")
                break

            except Exception as err:
                if _is_rpc_error(err) and attempts < MAX_RETRIES:
                    attempts += 1
                    print(f"  [!] InDesign hang on {name} "
                          f"(attempt {attempts}/{MAX_RETRIES}): {err}", flush=True)
                    try:
                        app = restart_indesign()
                    except Exception as re:
                        print(f"  [!] Restart failed: {re}", flush=True)
                        log.append(f"{name}: restart failed {re}")
                        break
                    continue
                print(f"  [!] Error on {name}: {err}", flush=True)
                log.append(f"{name}: ERROR {err}")
                break

    log_path = os.path.join(out_dir, "table_fit_log.txt")
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("\n".join(log))
    except Exception:
        pass

    print(f"\n{'-'*56}\nDone. Fixed copies in: {out_dir}\n  Log: {log_path}")


if __name__ == "__main__":
    main()

format_tables_in_doc = fix_tables_in_doc
