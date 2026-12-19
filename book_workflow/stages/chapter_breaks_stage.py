from pathlib import Path

from .base_stage import PipelineStage
from preprocess.chapter_breaks import ChapterBreakFixer


class ChapterBreaksStage(PipelineStage):
    """STEP 3g: Force a page break on every chapter_name without a preceding break.

    Runs after injection so the final IDML in `final_output_files/idml_files` is
    patched before step 4 (PDF export). Without this stage, any chapter whose
    source has `StartParagraph="Anywhere"` and no preceding NextPage break flows
    into the previous section — the overset resolver then grows frames to
    monster sizes (>3000pt), leaving an empty overset frame on a late page.
    """

    name = "chapter_breaks"
    title = "STEP 3g: FORCE PAGE BREAK ON EVERY CHAPTER_NAME"

    def __init__(self, paths, break_kind: str = "NextOddPage"):
        """Store workflow paths and the StartParagraph value used for missing breaks."""
        super().__init__(paths)
        self.fixer = ChapterBreakFixer(break_kind=break_kind)

    def process_book(self, book) -> bool:
        """Patch every final-output IDML belonging to this book; returns True if any PSR edited."""
        final_idml_dir = Path(self.paths.final_idml_dir)
        if not final_idml_dir.exists():
            print(f"       [!] No final IDML dir for {book.stem}; skip.")
            return False

        targets = self._collect_target_idmls(book, final_idml_dir)
        if not targets:
            print(f"       [!] No final IDML found for {book.stem}; run step 3 first.")
            return False

        fixed_any = False
        for idml_path in targets:
            fixed = self.fixer.apply_to_file(idml_path, idml_path)
            print(f"       [ChapterBreaks] {fixed} chapter(s) forced -> {idml_path.name}")
            if fixed:
                fixed_any = True
        return fixed_any

    def _collect_target_idmls(self, book, final_idml_dir: Path) -> list:
        """Return every final-output IDML whose name belongs to this book."""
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
