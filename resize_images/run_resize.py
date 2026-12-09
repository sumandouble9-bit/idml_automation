import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import indesign_jobs
from step1_resize import Step1Pipeline, INPUT_DIR
from step2_width_log import Step2WidthLogger
from dpi_boost import IdmlDpiPacker
from display_quality import DisplayQuality

REPO_ROOT = os.path.dirname(HERE)


class ResizePipeline:
    """Runs the image-resize pipeline for each book over ONE InDesign connection:
        step1  final_output_files/idml_files -> resize_images/output  (band resize)
        step2  resize_images/output          -> resize_images/step2_output  (width/side-gap log only)
        step3  resize_images/output          -> resize_images/output  (retag links to 300 dpi in place + log)
       (once)  InDesign Default View          -> High Quality Display
    """

    def __init__(self, app=None):
        self.app = app

    def _books(self, args):
        """Book ids/paths from args, or every <book>.idml in the step 1 input folder when none given."""
        if args:
            return args
        if not os.path.isdir(INPUT_DIR):
            return []
        return sorted(os.path.splitext(f)[0] for f in os.listdir(INPUT_DIR)
                      if f.lower().endswith(".idml") and not f.lower().endswith("_injected.idml"))

    def process(self, book):
        """Run the resize step for one book."""
        print(f"\n========== IMAGE-RESIZE PIPELINE: {book} ==========", flush=True)
        print("[run_resize] STEP 1 - band resize", flush=True)
        Step1Pipeline(self.app).process(book)
        print("[run_resize] STEP 2 - width / side-gap log", flush=True)
        Step2WidthLogger(self.app).process(book)
        print("[run_resize] STEP 3 - dpi boost (retag links to 300 dpi)", flush=True)
        print("  " + IdmlDpiPacker().pack_book(book, REPO_ROOT), flush=True)
        print(f"[run_resize] DONE {book} -> resize_images/output/{book}/ (300 dpi) ; "
              f"width log -> resize_images/step2_output/{book}/", flush=True)

    def run(self, args):
        """Connect to InDesign once, then run the pipeline for each requested book."""
        books = self._books(list(args))
        if not books:
            print("[run_resize] no books. Usage: python resize_images/run_resize.py <book_id> [more...]",
                  flush=True)
            return
        print("[run_resize] connecting to InDesign (this can take 10-30s)...", flush=True)
        self.app = indesign_jobs.connect()
        if self.app is None:
            print("[run_resize] could not connect to InDesign.", flush=True)
            return
        print("[run_resize] " + DisplayQuality().apply(self.app), flush=True)
        for b in books:
            try:
                self.process(b)
            except Exception as exc:
                print(f"[run_resize] ERROR on {b}: {exc}", flush=True)


def main():
    """Run the image-resize pipeline (step 1) over the requested book(s)."""
    ResizePipeline().run(sys.argv[1:])


if __name__ == "__main__":
    main()
