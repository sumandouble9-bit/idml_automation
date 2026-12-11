import subprocess
import sys
from pathlib import Path

from .base_stage import PipelineStage, StageResult
from preprocess.bottom_inset import BottomInsetApplier


class BottomInsetStage(PipelineStage):
    """Step 0: Writes a 1pt bottom inset and BottomAlign vertical justification on every
    text frame of every book's IDML before any other stage runs.

    Reads from the discovery path (idml_input_files by default) and writes an aligned
    copy into `paths.bottom_inset_dir` (final_output_files/bottom_inset by default).
    Formatting and later stages pick up the preprocessed file.
    """

    name = "bottom_inset"
    title = "STEP 0: BOTTOM INSET (1pt) + BOTTOM VERTICAL ALIGN (pure XML pass)"

    def __init__(self, paths, bottom_pt: float = 1.0):
        """Store workflow paths and the bottom inset size in points."""
        super().__init__(paths)
        self.applier = BottomInsetApplier(bottom_pt=bottom_pt)
        self.out_dir = self._resolve_out_dir()

    def _resolve_out_dir(self) -> Path:
        """Pick the output folder: paths.bottom_inset_dir if defined, else a sibling of valign_dir."""
        candidate = getattr(self.paths, "bottom_inset_dir", None)
        if candidate is None:
            root = Path(getattr(self.paths, "repo_root", Path.cwd()))
            candidate = root / "Output" / "bottom_inset_output"
        candidate = Path(candidate)
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate

    def process_book(self, book) -> bool:
        """Apply the bottom inset to every post-export IDML for this book, then re-export PDFs.

        Runs AFTER step 4 (export) because injection/export rewrite the IDML and strip
        any earlier preset. Scans the final-IDML directory for any file whose name
        contains the book's ISBN (handles the ISBN rename to the hyphen-less edition).
        Patches each match in place, then re-runs the PDF converter on them so the
        final PDFs reflect the preset.
        """
        final_idml_dir = Path(self.paths.final_idml_dir)
        final_pdf_dir = Path(getattr(self.paths, "final_pdf_dir", final_idml_dir.parent / "pdf_files"))

        if not final_idml_dir.exists():
            print(f"       [!] No final IDML dir for {book.stem}; skip.")
            return False

        targets = self._collect_target_idmls(book, final_idml_dir)
        if not targets:
            print(f"       [!] No final IDML found for {book.stem}; run step 4 first.")
            return False

        patched_any = False
        for idml_path in targets:
            changed = self.applier.apply_to_file(idml_path, idml_path)
            print(f"       [Final] {changed} body text frame(s) patched -> {idml_path.name}")
            patched_any = True

        if patched_any:
            self._reexport_pdfs(targets, final_pdf_dir)

        return patched_any

    def _collect_target_idmls(self, book, final_idml_dir: Path) -> list:
        """Return every final-output IDML whose name belongs to this book (stem or renamed)."""
        matches = []
        stem_candidates = [book.stem]
        isbn = getattr(book, "isbn", None) or getattr(book, "isbn13", None)
        if isbn:
            stem_candidates.append(str(isbn))
        for p in sorted(final_idml_dir.glob("*.idml")):
            name = p.stem
            if any(cand in name for cand in stem_candidates) or name.startswith(book.stem.split("_")[0] + "_"):
                matches.append(p)
        return matches

    def _reexport_pdfs(self, idml_files: list, pdf_out_dir: Path) -> None:
        """Invoke Scripts/convert_to_pdf.py to regenerate PDFs for the patched IDMLs."""
        script = Path(getattr(self.paths, "repo_root", Path.cwd())) / "Scripts" / "convert_to_pdf.py"
        if not script.exists():
            print(f"       [!] convert_to_pdf.py not found at {script}; skip re-export.")
            return
        pdf_out_dir.mkdir(parents=True, exist_ok=True)
        for idml_path in idml_files:
            cmd = [sys.executable, str(script), str(idml_path), "--output-dir", str(pdf_out_dir), "--force"]
            try:
                subprocess.run(cmd, check=False)
                print(f"       [Re-export] PDF regenerated for {idml_path.name}")
            except Exception as exc:
                print(f"       [!] PDF re-export failed for {idml_path.name}: {exc}")
