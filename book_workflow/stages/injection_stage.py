import os
import subprocess
import sys
from pathlib import Path

from .base_stage import WorkflowStage, StageResult


class AssetInjectionStage(WorkflowStage):
    """Stage 3: Injects figures, images, and captions from EPUB, resolves overset, and fills gaps."""

    name = "injection"
    title = "STEP 3: EPUB ASSET, IMAGE & CAPTION INJECTION (via Adobe InDesign)"

    def _logo_path(self) -> str:
        candidates = (
            self.paths.workflow_dir / "logo" / "LEAF-BOUND-trimmed.png",
            self.paths.workflow_dir / "logo" / "LEAF-BOUND.png",
            self.paths.repo_dir / "input_files" / "logo" / "LEAF-BOUND-trimmed.png",
        )
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        return ""

    def inject(self, books, force=False) -> int:
        self.paths.final_idml_dir.mkdir(parents=True, exist_ok=True)
        self.print_header(
            f"Input directory:  {self.paths.norm_dir}\n"
            f"EPUB directory:   {self.paths.epub_dir}\n"
            f"Output directory: {self.paths.final_idml_dir}"
        )

        env = dict(os.environ)
        env["INJECT_INPUT"] = str(self.paths.norm_dir)
        env["INJECT_OUTBASE"] = str(self.paths.final_output_root)
        env["EPUB_DIR"] = str(self.paths.epub_dir)
        logo = self._logo_path()
        if logo:
            env["LOGO_PATH"] = logo
        env["INJECT_ONLY"] = ",".join(f"{book.stem}_normalized.idml" for book in books)
        if force:
            env["INJECT_FORCE"] = "1"

        try:
            from table.table_column_balancer import balance_idml_tables
            for book in books:
                norm_idml = self.paths.norm_dir / f"{book.stem}_normalized.idml"
                if norm_idml.exists():
                    balance_idml_tables(str(norm_idml))
        except Exception:
            pass

        script = self.paths.injection_dir / "inject_with_epub_captions.py"
        result = subprocess.run([sys.executable, "-u", str(script)], env=env)
        return result.returncode

    def fix_chapter_double_breaks(self, books):
        line = "=" * 70
        print(f"\n{line}\nSTEP 3d: CHAPTER DOUBLE-BREAK FIX (remove blank page before body chapters)")
        print(f"Target directory: {self.paths.final_idml_dir}\n{line}")

        from ..core.chapter_break_format import apply_to_idml as fix_chapter_breaks
        from ..core.isbn_manager import get_output_base_name
        stems = set()
        for book in books:
            stems.add(book.stem)
            out_base = get_output_base_name(book.stem)
            if out_base:
                stems.add(out_base)
            prefix = book.stem.split("_")[0]
            if prefix:
                stems.add(prefix)
        targets = [f for f in self.paths.final_idml_dir.glob("*.idml")
                   if any(stem in f.name for stem in stems) and not f.name.endswith(".tmp")]
        total = len(targets)
        for i, idml in enumerate(targets, 1):
            try:
                caption_map = None
                for book in books:
                    if book.stem in idml.name or book.stem.split("_")[0] in idml.name:
                        epub_cands = list(self.paths.epub_dir.glob(f"*{book.stem}*.epub"))
                        if not epub_cands:
                            prefix = book.stem.split("_")[0]
                            epub_cands = list(self.paths.epub_dir.glob(f"*{prefix}*.epub"))
                        if epub_cands:
                            try:
                                from injection import epub_tools
                                caption_map = epub_tools.build_caption_map(str(epub_cands[0]))
                            except Exception:
                                pass
                        break
                fixed = fix_chapter_breaks(idml, caption_map=caption_map)
                print(f"  [{i}/{total}] {idml.name}: chapter double-break fixed={fixed}")
            except Exception as exc:
                print(f"  {idml.name}: [!] chapter break fix failed: {exc}")

    def balance_tables(self, books):
        from table.table_column_balancer import balance_idml_tables
        from ..core.isbn_manager import get_output_base_name
        stems = set()
        for book in books:
            stems.add(book.stem)
            out_base = get_output_base_name(book.stem)
            if out_base:
                stems.add(out_base)
            prefix = book.stem.split("_")[0]
            if prefix:
                stems.add(prefix)
        targets = [f for f in self.paths.final_idml_dir.glob("*.idml")
                   if any(stem in f.name for stem in stems) and not f.name.endswith(".tmp")]
        for idml in targets:
            try:
                balance_idml_tables(str(idml))
            except Exception:
                pass

    def normalize_table_post_gaps(self, books):
        """Remove blank lines immediately after text tables and match normal paragraph gap."""
        from ..core.paragraph_spacing_manager import normalize_table_post_gaps
        from ..core.isbn_manager import get_output_base_name

        line = "=" * 70
        print(f"\n{line}\nSTEP 3e-2: TABLE POST-GAP NORMALIZATION (match normal paragraph spacing)")
        print(f"Target directory: {self.paths.final_idml_dir}\n{line}")

        stems = set()
        for book in books:
            stems.add(book.stem)
            out_base = get_output_base_name(book.stem)
            if out_base:
                stems.add(out_base)
            prefix = book.stem.split("_")[0]
            if prefix:
                stems.add(prefix)

        targets = [f for f in self.paths.final_idml_dir.glob("*.idml")
                   if any(stem in f.name for stem in stems) and not f.name.endswith(".tmp")]

        total = len(targets)
        for i, idml in enumerate(targets, 1):
            try:
                stats = normalize_table_post_gaps(idml)
                print(f"  [{i}/{total}] {idml.name}: post-table gaps trimmed={stats['gaps_trimmed']}, "
                      f"tables updated={stats['tables_updated']} (SpaceAfter={stats['space_after']})")
            except Exception as exc:
                print(f"  {idml.name}: [!] table post-gap normalization failed: {exc}")

    def normalize_paragraph_spacing(self, books):
        """Enforces standard normal paragraph spacing (SpaceBefore=1.5, SpaceAfter=3)

        across all body and block styles in final IDML files.
        """
        from ..core.paragraph_spacing_manager import apply_normal_paragraph_spacing
        from ..core.isbn_manager import get_output_base_name

        line = "=" * 70
        print(f"\n{line}\nSTEP 3f: PARAGRAPH SPACING NORMALIZATION (apply standard normal spacing)")
        print(f"Target directory: {self.paths.final_idml_dir}\n{line}")

        stems = set()
        for book in books:
            stems.add(book.stem)
            out_base = get_output_base_name(book.stem)
            if out_base:
                stems.add(out_base)
            prefix = book.stem.split("_")[0]
            if prefix:
                stems.add(prefix)

        targets = [f for f in self.paths.final_idml_dir.glob("*.idml")
                   if any(stem in f.name for stem in stems) and not f.name.endswith(".tmp")]

        total = len(targets)
        for i, idml in enumerate(targets, 1):
            try:
                stats = apply_normal_paragraph_spacing(idml)
                print(f"  [{i}/{total}] {idml.name}: styles updated={stats['styles_updated']}, "
                      f"breaks trimmed={stats['breaks_trimmed']} (SpaceBefore={stats['space_before']}, SpaceAfter={stats['space_after']})")
            except Exception as exc:
                print(f"  {idml.name}: [!] paragraph spacing update failed: {exc}")

    def fill_bottom_gaps(self, books):
        line = "=" * 70
        print(f"\n{line}\nSTEP 3b: TEXT BOTTOM-GAP FILLING (Reflow body lines down to bottom margin)")
        print(f"Input/Output: {self.paths.final_idml_dir}\n{line}")

        env = dict(os.environ)
        env["GAPFIX_INPUT"] = str(self.paths.final_idml_dir)
        env["GAPFIX_OUTPUT"] = str(self.paths.final_idml_dir)
        script = self.paths.workflow_dir / "text_bottom_gap_format.py"
        for book in books:
            print(f"  Fixing bottom gap for: {book.stem}")
            subprocess.run([sys.executable, "-u", str(script), book.stem], env=env)

    def run(self, books: list, force: bool = False) -> StageResult:
        result = StageResult(self.name)
        code = self.inject(books, force=force)
        result.record(code == 0)
        self.fix_chapter_double_breaks(books)
        self.balance_tables(books)
        self.normalize_table_post_gaps(books)
        self.normalize_paragraph_spacing(books)
        return result


# Alias
InjectionStage = AssetInjectionStage
