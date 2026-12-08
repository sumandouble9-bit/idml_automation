import os
import sys

import pymupdf

EDGE_BAND_PT = 40.0
MIN_BODY_CHARS = 2


class TrimBlankPages:
    """Remove the run of empty pages at the END of an exported PDF (pages after the book text ends that show
    only a running footer or nothing). Works on the PDF file only; the source IDML keeps all its pages. A page
    counts as empty when it has no image and no text block inside the body area (text in the top/bottom edge
    band, i.e. a header or footer page number, is ignored). Only the trailing empty run is removed, so
    front-matter blanks and any blank page in the middle of the book are kept."""

    LABEL = "trim_blank_pages"

    def __init__(self):
        self._out_path = None

    @staticmethod
    def _is_empty(page):
        """True when the page has no image and no real text outside the top/bottom edge band."""
        if page.get_images(full=True):
            return False
        h = page.rect.height
        for block in page.get_text("blocks"):
            x0, y0, x1, y1, text = block[0], block[1], block[2], block[3], block[4]
            if len(text.strip()) < MIN_BODY_CHARS:
                continue
            mid = (y0 + y1) / 2.0
            if EDGE_BAND_PT < mid < (h - EDGE_BAND_PT):
                return False
        return True

    def trim(self, pdf_path):
        """Remove trailing empty pages from pdf_path in place; return (removed_count, remaining_count)."""
        if not os.path.isfile(pdf_path):
            return 0, 0
        doc = pymupdf.open(pdf_path)
        last_content = -1
        for i in range(doc.page_count - 1, -1, -1):
            if not self._is_empty(doc[i]):
                last_content = i
                break
        removed = doc.page_count - (last_content + 1)
        remaining = last_content + 1
        if removed <= 0:
            doc.close()
            return 0, doc.page_count
        doc.delete_pages(from_page=last_content + 1, to_page=doc.page_count - 1)
        tmp = pdf_path + ".tmp"
        doc.save(tmp, garbage=3, deflate=True)
        doc.close()
        try:
            os.replace(tmp, pdf_path)
            self._out_path = pdf_path
        except OSError:
            base, ext = os.path.splitext(pdf_path)
            fallback = base + "_trimmed" + ext
            os.replace(tmp, fallback)
            self._out_path = fallback
        return removed, remaining

    def apply(self, pdf_path):
        """Run the trim and print a short summary line; return (removed_count, remaining_count). A trim failure
        is reported but never raised, so it cannot abort the pipeline."""
        try:
            removed, remaining = self.trim(pdf_path)
        except Exception as exc:
            print(f"[{self.LABEL}] skipped ({exc}).")
            return 0, 0
        if removed:
            where = os.path.basename(self._out_path) if self._out_path else os.path.basename(pdf_path)
            note = "" if self._out_path == pdf_path else f" (original locked; wrote {where})"
            print(f"[{self.LABEL}] removed {removed} trailing blank page(s) from "
                  f"{os.path.basename(pdf_path)} ({remaining} page(s) kept){note}.")
        else:
            print(f"[{self.LABEL}] no trailing blank pages in {os.path.basename(pdf_path)}.")
        return removed, remaining


def main(argv=None):
    """Trim trailing blank pages from each PDF given on the command line."""
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print("usage: python resize_images/trim_blank_pages.py <pdf> [more...]")
        return
    for path in argv:
        TrimBlankPages().apply(path)


if __name__ == "__main__":
    main()
