import os
import sys
import glob
import re

from PIL import Image

from idml_archive import IdmlArchive

TARGET_DPI = 300
RESIZED_ROOT = "final_output_files/_resized"
RESIZE_OUTPUT = "resize_images/output"
URI_PATTERN = re.compile(r'file:([^"]+\.(?:jpg|jpeg|png|tif|tiff))', re.IGNORECASE)


class DpiBoost:
    """Retag a raster image to a target DPI without changing its pixels, like Photoshop's Image Size with
    Resample off. Only the stored resolution metadata changes."""

    def __init__(self, target_dpi=TARGET_DPI):
        self._target = target_dpi

    @property
    def target(self):
        """The DPI value images are retagged to."""
        return self._target

    def retag(self, src, dst):
        """Copy src to dst with its DPI tag set to the target, pixels unchanged; return the DPI it had."""
        img = Image.open(src)
        dpi = img.info.get("dpi")
        current = float(dpi[0]) if dpi and dpi[0] else 0.0
        save_kwargs = {"dpi": (self._target, self._target)}
        if img.format == "JPEG":
            save_kwargs["quality"] = 95
        img.save(dst, format=img.format, **save_kwargs)
        return current


class LinkRewriter:
    """Repoints each image link URI in an IDML's XML to a retagged copy in links_dir, skipping the logo, and
    records every image's previous DPI."""

    def __init__(self, booster, links_dir):
        self._booster = booster
        self._links_dir = links_dir
        self.records = []
        self.missing = []
        self._seen = {}

    @staticmethod
    def _is_logo(path):
        """True for logo artwork that must not be retagged."""
        upper = path.upper()
        return "/LOGO/" in upper or "LEAF-BOUND" in upper

    def _replace(self, match):
        """Retag the referenced image into links_dir and return its new file URI, or the original on a miss."""
        src = match.group(1)
        if self._is_logo(src):
            return match.group(0)
        name = os.path.basename(src)
        key = name.lower()
        if key not in self._seen:
            if not os.path.isfile(src):
                self.missing.append(name)
                self._seen[key] = None
                return match.group(0)
            old = self._booster.retag(src, os.path.join(self._links_dir, name))
            self.records.append((name, old))
            self._seen[key] = name
        elif self._seen[key] is None:
            return match.group(0)
        return "file:" + os.path.join(self._links_dir, name).replace(os.sep, "/")

    def rewrite(self, text):
        """Return text with every non-logo image URI repointed to its retagged copy."""
        return URI_PATTERN.sub(self._replace, text)


class IdmlDpiPacker:
    """Builds a self-contained copy of a resized book IDML whose linked images are tagged at the target DPI.
    Images are copied into dpi_output/<book>/Links at the target DPI (pixels unchanged), the IDML link paths
    are repointed to them, and a per-book DPI log is written. The originals and the logo link are left alone."""

    LABEL = "dpi_boost"

    def __init__(self, target_dpi=TARGET_DPI):
        self._booster = DpiBoost(target_dpi)

    def _write_log(self, out_dir, bid, records, missing):
        """Write <bid>_dpi_log.txt listing each image's previous DPI and the new DPI."""
        target = self._booster.target
        lines = [f"DPI change log for {bid}", f"target dpi: {target}", "",
                 f"{'image':<24} {'old dpi':>8} {'new dpi':>8}"]
        for name, old in sorted(records):
            lines.append(f"{name:<24} {(f'{old:.0f}' if old else 'none'):>8} {target:>8}")
        if missing:
            lines += ["", "missing (link file not found, left as-is):"]
            lines += [f"  {name}" for name in sorted(set(missing))]
        lines += ["", f"total retagged: {len(records)}"]
        with open(os.path.join(out_dir, bid + "_dpi_log.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))

    def pack_book(self, bid, repo_root):
        """Retag every linked image in output/<bid>/<bid>.idml to the target DPI, in place."""
        src_idml = os.path.join(repo_root, RESIZE_OUTPUT, bid, bid + ".idml")
        if not os.path.isfile(src_idml):
            return f"{bid} | SKIPPED (no resized IDML in {RESIZE_OUTPUT}/{bid})"
        out_dir = os.path.join(repo_root, RESIZE_OUTPUT, bid)
        links_dir = os.path.join(out_dir, "Links")
        os.makedirs(links_dir, exist_ok=True)
        rewriter = LinkRewriter(self._booster, links_dir)
        archive = IdmlArchive(src_idml)
        with archive:
            for xml in archive.xml_files():
                with open(xml, "r", encoding="utf-8") as fh:
                    text = fh.read()
                if "file:" not in text:
                    continue
                new_text = rewriter.rewrite(text)
                if new_text != text:
                    with open(xml, "w", encoding="utf-8") as fh:
                        fh.write(new_text)
            out_idml = os.path.join(out_dir, bid + ".idml")
            archive.repack(out_idml)
        self._write_log(out_dir, bid, rewriter.records, rewriter.missing)
        note = f" ({len(set(rewriter.missing))} missing, left as-is)" if rewriter.missing else ""
        return f"{bid} | {len(rewriter.records)} image(s) -> {TARGET_DPI} dpi{note} | {RESIZE_OUTPUT}/{bid}/{bid}.idml"

    def pack_all(self, repo_root):
        """Retag every resized book's output IDML in place; return the status lines."""
        books = sorted(os.path.basename(p)
                       for p in glob.glob(os.path.join(repo_root, RESIZED_ROOT, "*"))
                       if os.path.isdir(p))
        return [self.pack_book(bid, repo_root) for bid in books]


def repo_root():
    """The repository root: the folder that holds the resize_images package this file lives in."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv=None):
    """Retag resized books' output IDMLs to target-DPI image links in place. No args = every book; else given ids."""
    argv = argv if argv is not None else sys.argv[1:]
    root = repo_root()
    packer = IdmlDpiPacker()
    print(f"[{IdmlDpiPacker.LABEL}] writing to {RESIZE_OUTPUT}/")
    lines = [packer.pack_book(bid, root) for bid in argv] if argv else packer.pack_all(root)
    for line in lines:
        print("  " + line)


if __name__ == "__main__":
    main()
