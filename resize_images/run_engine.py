import os
import re
import sys
import glob
import zipfile

from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "injection"))

from book_workflow.env_loader import load_repo_env, resolve_epub_input_dir, resolve_idml_input_dir
load_repo_env(Path(REPO) / ".env")

import epub_tools

import indesign_jobs
from size_range import ImageSizer
from first_guess import FirstGuessPlacer
from placement import ImagePlacer
from refine import GapRefiner

EPUB_DIR = str(resolve_epub_input_dir(Path(REPO)) or Path(REPO) / "epub_input_files")
IDML_DIR = str(resolve_idml_input_dir(Path(REPO)) or Path(REPO) / "idml_input_files")
OUT_DIR = os.path.join(HERE, "output")

_MARKER_RE = re.compile(r"###Insert\s+(\S+?)\s+here###", re.I)


class InjectEngine:

    LABEL = "engine"

    def __init__(self, app=None):
        self._app = app
        self._sizer = ImageSizer()
        self._first_guess = FirstGuessPlacer()

    @staticmethod
    def marker_names(idml_path):
        """Return the image filenames referenced by ###Insert ... here### markers, in first-seen order."""
        seen, order = set(), []
        try:
            with zipfile.ZipFile(idml_path) as z:
                for n in z.namelist():
                    if not (n.startswith("Stories/") and n.endswith(".xml")):
                        continue
                    xml = z.read(n).decode("utf-8", "replace")
                    text = re.sub(r"<[^>]+>", " ", xml)
                    for m in _MARKER_RE.finditer(text):
                        nm = m.group(1).strip()
                        if nm and nm.lower() not in seen:
                            seen.add(nm.lower())
                            order.append(nm)
        except Exception:
            pass
        return order

    @staticmethod
    def _find_image(raw_dir, name):
        """Resolve a marker name to an extracted file path (case-insensitive), or None."""
        exact = os.path.join(raw_dir, name)
        if os.path.isfile(exact):
            return exact
        low = name.lower()
        for f in os.listdir(raw_dir):
            if f.lower() == low:
                return os.path.join(raw_dir, f)
        return None

    @staticmethod
    def _resolve(book):
        """Resolve a book id/path to (idml_path, epub_path, book_id)."""
        if os.path.isfile(book) and book.lower().endswith(".idml"):
            idml = book
            bid = os.path.splitext(os.path.basename(book))[0]
        else:
            bid = os.path.splitext(os.path.basename(book))[0]
            idml = os.path.join(IDML_DIR, bid + ".idml")
        epub = os.path.join(EPUB_DIR, bid + ".epub")
        return idml, epub, bid

    def process(self, book):
        """Run all steps for one book and write the injected IDML, PDF and audit report."""
        idml, epub, bid = self._resolve(book)
        if not os.path.isfile(idml):
            print(f"[{self.LABEL}] no IDML for {bid}: {idml}")
            return
        book_out = os.path.join(OUT_DIR, bid)
        raw_dir = os.path.join(book_out, "raw_images")
        links_dir = os.path.join(book_out, bid + "_Links")
        os.makedirs(book_out, exist_ok=True)

        if os.path.isfile(epub):
            epub_tools.extract_epub(epub, raw_dir)
        names = self.marker_names(idml)
        plans = []
        for nm in names:
            if nm.lower().startswith("cover"):
                continue
            path = self._find_image(raw_dir, nm) if os.path.isdir(raw_dir) else None
            if not path:
                continue
            pl = self._sizer.plan_image(path, nm)
            if pl:
                plans.append(pl)
        print(f"[{self.LABEL}] {bid}: {len(names)} markers, {len(plans)} sizable image(s)")
        if not plans:
            return

        self._first_guess.place(plans)
        name_to_path = ImagePlacer.write_sized_images(plans, links_dir)

        indesign_jobs.open_doc(self._app, idml)
        placed, failed, failures = ImagePlacer(self._app).place_all(name_to_path)
        print(f"[{self.LABEL}] placed {placed}, failed {failed}")

        try:
            import resolve_overset as _ro
            pages_added, overset_left, jams = _ro.resolve_overset(self._app)
            print(f"[{self.LABEL}] overset reflow: +{pages_added} page(s), {overset_left} frame(s) still overset, {len(jams)} jam(s)")
        except Exception as exc:
            print(f"[{self.LABEL}] overset reflow skipped: {exc}")

        audit = GapRefiner(self._app).refine(plans)

        out_idml = os.path.join(book_out, bid + ".idml")
        out_pdf = os.path.join(book_out, bid + ".pdf")
        indesign_jobs.export_idml(self._app, out_idml)
        indesign_jobs.export_pdf(self._app, out_pdf)
        indesign_jobs.close_doc(self._app)

        report = os.path.join(book_out, bid + ".audit.txt")
        with open(report, "w", encoding="utf-8") as f:
            f.write(f"Image engine audit for {bid}\n")
            f.write(f"markers={len(names)} sized={len(plans)} placed={placed} failed={failed}\n")
            f.write("-" * 60 + "\n")
            if failures:
                f.write("PLACEMENT FAILURES:\n")
                for x in failures:
                    f.write("  " + x + "\n")
                f.write("-" * 60 + "\n")
            f.write("PAGES STILL OUTSIDE THE GAP RULE (%d):\n" % len(audit))
            for ln in audit:
                f.write("  " + ln + "\n")
        print(f"[{self.LABEL}] {bid}: audit -> {report}  ({len(audit)} page(s) flagged)")

    def run(self, argv=None):
        """Process the requested book(s); with no argument, every IDML in idml_input_files."""
        argv = argv if argv is not None else sys.argv[1:]
        books = argv or sorted(glob.glob(os.path.join(IDML_DIR, "*.idml")))
        self._app = indesign_jobs.connect()
        if self._app is None:
            print(f"[{self.LABEL}] could not connect to InDesign.")
            return
        os.makedirs(OUT_DIR, exist_ok=True)
        for book in books:
            try:
                self.process(book)
            except Exception as exc:
                print(f"[{self.LABEL}] ERROR on {book}: {exc}")


def main(argv=None):
    """Run the full inject/place/refine engine over the requested book(s)."""
    InjectEngine().run(argv)


if __name__ == "__main__":
    main()
