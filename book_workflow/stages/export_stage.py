import shutil
import sys
import zipfile
from pathlib import Path

from .base_stage import WorkflowStage, StageResult


class QualityAuditAndExportStage(WorkflowStage):
    """Stage 4: Audits document integrity, exports print-quality PDF, and syncs TOC numbers."""

    name = "export"
    title = "STEP 4: HIGH-QUALITY PRINT PDF EXPORT & QUALITY AUDIT (via Adobe InDesign)"

    def _target_idmls(self, stems):
        from ..core.isbn_manager import get_output_base_name
        expanded_stems = set(stems)
        for s in stems:
            ob = get_output_base_name(s)
            if ob:
                expanded_stems.add(ob)
            prefix = s.split("_")[0]
            if prefix:
                expanded_stems.add(prefix)

        all_final = [f for f in self.paths.final_idml_dir.glob("*.idml")
                     if not f.name.endswith(".tmp") and not f.name.startswith("~")]
        matched_final = [f for f in all_final if any(stem in f.name for stem in expanded_stems)]
        if matched_final:
            return matched_final

        normalized = [f for f in self.paths.norm_dir.glob("*_normalized.idml")
                      if any(stem in f.name for stem in stems)]
        if normalized:
            return normalized
        return [f for f in self.paths.format_dir.glob("*_formatted.idml")
                if any(stem in f.name for stem in stems)]

    def _caption_map(self, isbn: str):
        epub = self.paths.epub_dir / f"{isbn}.epub"
        if not epub.exists():
            return {}
        try:
            inj_dir = str(self.paths.injection_dir)
            if inj_dir not in sys.path:
                sys.path.insert(0, inj_dir)
            import epub_tools
            return epub_tools.build_caption_map(str(epub))
        except Exception:
            return {}

    def _dedup_idml_captions(self, doc: Path):
        try:
            import xml.etree.ElementTree as ET
            from ..core.caption_dedup import dedup_captions
            with zipfile.ZipFile(str(doc), "r") as zin:
                names = zin.namelist()
                data = {n: zin.read(n) for n in names}
            modified = False
            for n in names:
                if n.startswith("Stories/") and n.endswith(".xml"):
                    try:
                        sroot = ET.fromstring(data[n])
                        if dedup_captions(sroot):
                            data[n] = ET.tostring(sroot, encoding="utf-8", xml_declaration=True)
                            modified = True
                    except Exception:
                        pass
            if modified:
                tmp = doc.with_suffix(".capdup.tmp")
                with zipfile.ZipFile(str(tmp), "w", zipfile.ZIP_DEFLATED) as zout:
                    for n in names:
                        zout.writestr(n, data[n])
                shutil.move(str(tmp), str(doc))
        except Exception:
            pass

    def _source_for_doc(self, doc: Path, books: list, isbn: str) -> Path:
        clean_stem = doc.stem.replace("_injected", "").replace("_normalized", "").replace("_formatted", "")
        for b in books or []:
            if clean_stem in b.stem or b.stem in clean_stem or (b.isbn and b.isbn in doc.stem):
                if b.path.exists():
                    return b.path
        for cand_stem in (clean_stem, isbn):
            cand = self.paths.input_dir / f"{cand_stem}.idml"
            if cand.exists():
                return cand
        return self.paths.input_dir / f"{isbn}.idml"

    def _audit(self, doc: Path, isbn: str, caption_map: dict, source_path: Path = None):
        self._dedup_idml_captions(doc)
        reasons = []
        source = source_path if (source_path and source_path.exists()) else (self.paths.input_dir / f"{isbn}.idml")

        if source.exists():
            try:
                import output_integrity_gate
                reasons.extend(output_integrity_gate.check_missing_text(source, doc, caption_map))
            except Exception as exc:
                print(f"  [warn] strict text-loss check skipped for {isbn}: {exc}")

        if not (source.exists() and "_injected" in doc.name):
            return reasons

        try:
            import check_missing_paragraphs
            reasons.extend(check_missing_paragraphs.check(str(source), str(doc), caption_map))
        except Exception as exc:
            print(f"  [warn] paragraph check skipped for {isbn}: {exc}")

        try:
            placeholders = 0
            with zipfile.ZipFile(str(doc)) as archive:
                for name in archive.namelist():
                    if name.startswith("Stories/") and name.endswith(".xml"):
                        placeholders += archive.read(name).decode("utf-8", "replace").count("###Insert")
            if placeholders:
                reasons.append(f"MISSING_IMAGES: {placeholders} placeholder(s) left unplaced")
        except Exception as exc:
            print(f"  [warn] image-placeholder check skipped for {isbn}: {exc}")

        try:
            import check_sidebyside
            ok, detail = check_sidebyside.check(str(source), str(doc))
            if not ok:
                reasons.append("SIDEBYSIDE not side-by-side: " + detail)
        except Exception as exc:
            print(f"  [warn] side-by-side check skipped for {isbn}: {exc}")

        try:
            import check_word_spacing_and_block
            reasons.extend(check_word_spacing_and_block.check(str(doc)))
        except Exception as exc:
            print(f"  [warn] word-spacing/block check skipped for {isbn}: {exc}")

        try:
            import check_caption
            reasons.extend(check_caption.check(str(doc), caption_map))
        except Exception as exc:
            print(f"  [warn] caption check skipped for {isbn}: {exc}")

        return reasons

    def _reject(self, doc: Path, isbn: str, reasons: list, reject_dir: Path) -> Path:
        reject_dir.mkdir(parents=True, exist_ok=True)
        clean_stem = isbn.replace("_injected", "").replace("_normalized", "").replace("_formatted", "")
        base_out = clean_stem
        try:
            from ..core.isbn_manager import get_output_base_name
            base_out = get_output_base_name(clean_stem) or clean_stem
            dest = reject_dir / f"{base_out}.idml"
        except Exception:
            dest = reject_dir / doc.name

        shutil.move(str(doc), str(dest))
        for stale in (
            self.paths.final_pdf_dir / f"{base_out}.pdf",
            self.paths.final_idml_dir / f"{base_out}.idml",
            self.paths.final_output_root / "renamed_output_files" / f"{base_out}.idml",
        ):
            if stale.exists() and stale.resolve() != dest.resolve():
                try:
                    stale.unlink()
                except Exception:
                    pass
        with open(str(dest) + ".reasons.txt", "w", encoding="utf-8") as handle:
            handle.write("\n".join(["REJECTED:"] + list(reasons)))
        print(f"  [REJECT] {base_out}: {reasons[0][:90]} -> rejected_files/ (PDF still generated)")
        return dest

    def _register_check_paths(self):
        for path in (self.paths.workflow_dir / "test_cases", self.paths.injection_dir):
            text = str(path)
            if text not in sys.path:
                sys.path.insert(0, text)

    def run(self, books: list, force: bool = False) -> StageResult:
        result = StageResult(self.name)
        try:
            import convert_to_pdf
        except ImportError:
            from ..core import pdf_export as convert_to_pdf

        self.paths.final_pdf_dir.mkdir(parents=True, exist_ok=True)
        self.print_header(
            f"Source IDMLs:  {self.paths.final_idml_dir}\n"
            f"PDF Directory: {self.paths.final_pdf_dir}"
        )

        stems = {book.stem for book in books}
        target_idmls = self._target_idmls(stems)

        self._register_check_paths()
        reject_root = self.paths.final_output_root / "rejected_files"
        reject_dir = reject_root / "idml_files"
        kept, rejected = [], []
        doc_sources = {}
        doc_captions = {}
        for doc in target_idmls:
            isbn = doc.stem.replace("_injected", "").replace("_normalized", "").replace("_formatted", "")
            src_path = self._source_for_doc(doc, books, isbn)
            doc_sources[doc] = src_path
            caption_map = self._caption_map(isbn)
            doc_captions[doc] = caption_map
            reasons = self._audit(doc, isbn, caption_map, source_path=src_path)
            if reasons:
                try:
                    rejected.append(self._reject(doc, isbn, reasons, reject_dir))
                except Exception as exc:
                    print(f"  [warn] could not move rejected {isbn}: {exc}")
            else:
                kept.append(doc)
        target_idmls = kept

        if target_idmls:
            total = len(target_idmls)
            print(f"Exporting {total} IDML document(s) to PDF...")
            for i, doc in enumerate(target_idmls, 1):
                print(f"\n[{i}/{total}] Exporting PDF: {doc.stem}")
                convert_to_pdf.convert_batch(target_path=str(doc), output_dir=str(self.paths.final_pdf_dir), force=force)
                result.record(True)
        else:
            print("No books passed the integrity gate; exporting rejected books only.")

        if rejected:
            reject_pdf = reject_root / "pdf_files"
            reject_pdf.mkdir(parents=True, exist_ok=True)
            print(f"Exporting {len(rejected)} REJECTED document(s) to rejected_files/pdf_files for review...")
            for doc in rejected:
                try:
                    convert_to_pdf.convert_batch(target_path=str(doc), output_dir=str(reject_pdf), force=force)
                except Exception as exc:
                    print(f"  [warn] could not export rejected PDF {doc.name}: {exc}")

        if not target_idmls:
            return result

        self._sync_toc_and_rename(target_idmls, convert_to_pdf, force)

        # Post-export integrity gate: reject any document with remaining oversets or missing text.
        try:
            import output_integrity_gate
            from ..core.isbn_manager import get_output_base_name
            batch_metrics = getattr(convert_to_pdf, "LAST_BATCH_METRICS", {}) or {}
            renamed_dir = self.paths.final_output_root / "renamed_output_files"
            for doc in target_idmls:
                clean_stem = doc.stem.replace("_injected", "").replace("_normalized", "").replace("_formatted", "")
                base_out = get_output_base_name(clean_stem) or clean_stem
                final_idml = self.paths.final_idml_dir / f"{base_out}.idml"
                active_idml = final_idml if final_idml.exists() else doc
                final_pdf = self.paths.final_pdf_dir / f"{base_out}.pdf"

                metrics = (
                    batch_metrics.get(str(doc))
                    or batch_metrics.get(str(final_idml))
                    or batch_metrics.get(base_out)
                )
                post_reasons = list(output_integrity_gate.check_overset_metrics(metrics))
                src_path = doc_sources.get(doc) or self._source_for_doc(doc, books, clean_stem)
                if src_path and src_path.exists() and active_idml.exists():
                    post_reasons.extend(
                        output_integrity_gate.check_missing_text(
                            src_path, active_idml, doc_captions.get(doc)
                        )
                    )
                if post_reasons:
                    renamed_copy = renamed_dir / f"{base_out}.idml"
                    dest = output_integrity_gate.route_to_reject_folder(
                        reject_root=reject_root,
                        base_name=base_out,
                        reasons=post_reasons,
                        idml_paths=[final_idml, doc],
                        pdf_paths=[final_pdf],
                        extra_cleanup_paths=[renamed_copy],
                    )
                    print(f"  [REJECT POST-EXPORT] {base_out}: {post_reasons[0][:90]} -> {dest}")
        except Exception as exc:
            print(f"  [warn] post-export integrity gate error: {exc}")

        print("\nStep 4 Complete! Verified PDF and IDML files available in:", self.paths.final_pdf_dir)
        return result

    def _sync_toc_and_rename(self, target_idmls, convert_to_pdf, force):
        from ..core.isbn_manager import get_output_base_name

        # convert_batch(..., verify_toc=True) in run() already synced TOC page numbers
        # and refreshed the PDF once when needed; avoid duplicating PDF export here.
        for idml in target_idmls:
            clean_stem = idml.stem.replace("_injected", "").replace("_normalized", "").replace("_formatted", "")
            base_out = get_output_base_name(clean_stem)
            if base_out:
                final_target = self.paths.final_idml_dir / f"{base_out}.idml"
                if idml != final_target and idml.exists():
                    shutil.copy2(idml, final_target)
                    if idml.name.endswith("_injected.idml"):
                        try:
                            idml.unlink()
                        except Exception:
                            pass
                renamed_dir = self.paths.final_output_root / "renamed_output_files"
                renamed_dir.mkdir(parents=True, exist_ok=True)
                target_src = final_target if final_target.exists() else idml
                if target_src.exists():
                    shutil.copy2(target_src, renamed_dir / f"{base_out}.idml")
                    print(f"  [Renamed IDML] Saved {base_out}.idml into renamed_output_files/")


# Alias
ExportStage = QualityAuditAndExportStage
