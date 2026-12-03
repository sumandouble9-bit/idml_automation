import time
import subprocess

import win32com.client

JS = 1246973031


def connect(attempts=3):
    """Connect to InDesign via COM, killing a stuck instance once if needed; return the app or None.

    The Dispatch call launches InDesign if it is not already running, which can take 30-90s cold; a
    short status line is printed per attempt so a long wait is visible rather than looking frozen."""
    for attempt in range(attempts):
        try:
            print(f"[indesign] connect attempt {attempt + 1}/{attempts} "
                  f"(launching InDesign if it is not already open)...", flush=True)
            app = win32com.client.Dispatch("InDesign.Application")
            app.DoScript("app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;", JS)
            print("[indesign] connected.", flush=True)
            return app
        except Exception as exc:
            print(f"[indesign] attempt {attempt + 1} failed ({exc}); retrying...", flush=True)
            time.sleep(3)
            if attempt == 1:
                print("[indesign] force-killing a stuck InDesign and relaunching...", flush=True)
                subprocess.run(["taskkill", "/F", "/IM", "InDesign.exe"], capture_output=True)
                time.sleep(3)
    return None


def open_doc(app, path):
    """Open an IDML with redraw and smart text reflow disabled."""
    p = path.replace("\\", "/")
    app.DoScript(
        'app.scriptPreferences.enableRedraw=false;'
        'var d=app.open(new File("%s"));'
        'try{d.textPreferences.smartTextReflow=false;}catch(e){}'
        'try{d.recompose();}catch(e){}' % p,
        JS,
    )


def export_idml(app, path):
    """Export the active document as IDML."""
    app.DoScript('app.activeDocument.exportFile(ExportFormat.INDESIGN_MARKUP, new File("%s"));' % path.replace("\\", "/"), JS)


def export_pdf(app, path):
    """Export the active document to PDF with the High Quality Print preset."""
    p = path.replace("\\", "/")
    app.DoScript(
        'var pr=app.pdfExportPresets.itemByName("[High Quality Print]");'
        'if(!pr.isValid)pr=app.pdfExportPresets[0];'
        'app.activeDocument.exportFile(ExportFormat.PDF_TYPE, new File("%s"), false, pr);' % p,
        JS,
    )


def close_doc(app):
    """Close the active document without saving."""
    app.DoScript("app.activeDocument.close(SaveOptions.NO);", JS)
