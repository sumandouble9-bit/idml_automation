import os
import re


class PushedImage:

    def __init__(self, name, page, prev_page, prev_gap_pt, diff_pct):
        self.name = name
        self.page = page
        self.prev_page = prev_page
        self.prev_gap_pt = prev_gap_pt
        self.diff_pct = diff_pct

    def __repr__(self):
        return f"<PushedImage {self.name} p.{self.page} prevGap={self.prev_gap_pt:.0f}pt diff={self.diff_pct:.0f}%>"


class GapLogReader:

    _ROW = re.compile(r"^\s*\d+\s*\|")

    def __init__(self, log_dir, log_suffix):
        self._log_dir = log_dir
        self._log_suffix = log_suffix

    def log_path(self, book_id):
        """Path to the gap-analysis log for one book."""
        return os.path.join(self._log_dir, book_id, f"{book_id}{self._log_suffix}")

    def read(self, book_id):
        """Return the images that DO NOT fit their previous-page gap (the 'Exceeds' rows of the log)."""
        path = self.log_path(book_id)
        if not os.path.isfile(path):
            return []
        images = []
        for line in open(path, encoding="utf-8"):
            if not self._ROW.match(line):
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 7:
                continue
            name = parts[1]
            diff = parts[6]
            if not name or "exceeds" not in diff.lower():
                continue
            images.append(PushedImage(name, self._int(parts[2]), self._int(parts[3]),
                                      self._float(parts[4]), self._float(diff)))
        return images

    @staticmethod
    def _int(cell):
        """Parse a leading integer out of a cell like 'p.32' or '32' (0 when absent)."""
        m = re.search(r"\d+", cell or "")
        return int(m.group()) if m else 0

    @staticmethod
    def _float(cell):
        """Parse the leading float (points) out of a cell like '201.4 pt (38.6%)' (0.0 when absent)."""
        m = re.search(r"[-+]?\d+\.?\d*", cell or "")
        return float(m.group()) if m else 0.0
