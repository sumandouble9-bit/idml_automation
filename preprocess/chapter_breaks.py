import re
import zipfile
from pathlib import Path
from typing import Iterable, Optional, Dict


PAGE_BREAKS = {"NextPage", "NextOddPage", "NextEvenPage"}


class ChapterBreakFixer:
    """Force every chapter_name paragraph onto a new page.

    Many source IDMLs ship with `chapter_name` PSRs whose `StartParagraph` is
    "Anywhere" (or missing) AND whose preceding PSR also lacks a page break.
    Chapters then flow into the previous section's tail frame → text overflows
    → the overset resolver inflates frames to monster heights (>3000pt) → one
    frame ends up empty with an overset marker on a late page.

    This preprocess walks every story, locates each `chapter_name` PSR without
    a preceding page break, and sets its own `StartParagraph="NextOddPage"`
    (right-hand page; matches book convention). The first chapter_name of a
    story is left alone — it starts at the top of the story naturally.
    """

    name = "chapter_breaks"
    title = "STEP 0a: FORCE PAGE BREAK ON EVERY CHAPTER_NAME"

    DEFAULT_BREAK = "NextOddPage"
    CHAPTER_STYLE_KEY = "chapter_name"

    def __init__(self, break_kind: str = DEFAULT_BREAK):
        """Store the StartParagraph value used when a chapter break is missing."""
        self.break_kind = break_kind

    MAX_FRAME_HEIGHT_PT = 800.0  # anything taller is an overset-resolver inflation artifact

    def apply_to_file(self, src_idml: Path, dst_idml: Optional[Path] = None) -> int:
        """Rewrite one IDML to force chapter breaks AND shrink inflated frames.

        Returns the total count of fixes (chapter breaks + frame shrinks).
        """
        src_idml = Path(src_idml)
        dst = Path(dst_idml) if dst_idml else src_idml
        if not src_idml.exists():
            raise FileNotFoundError(src_idml)

        tmp = dst.with_suffix(dst.suffix + ".tmp")
        fixed_total = 0

        with zipfile.ZipFile(src_idml, "r") as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.startswith("Stories/") and item.filename.endswith(".xml"):
                    new_data, n = self._patch_story(data)
                    if n:
                        data = new_data
                        fixed_total += n
                elif item.filename.startswith("Spreads/") and item.filename.endswith(".xml"):
                    new_data, n = self._shrink_inflated_frames(data)
                    if n:
                        data = new_data
                        fixed_total += n
                zout.writestr(item, data)

        if dst.exists():
            dst.unlink()
        tmp.replace(dst)
        return fixed_total

    def _shrink_inflated_frames(self, data: bytes) -> tuple[bytes, int]:
        """Reset any TextFrame taller than MAX_FRAME_HEIGHT_PT down to a normal body height.

        The overset resolver, when it can't find natural breaks, grows a text
        frame's path points by hundreds of points until the content fits. Those
        monster frames survive into later runs and keep producing empty overset
        pages. We rewrite each oversized frame's bottom anchors back to
        (top + 666pt), which is the standard 5.5×8.5 inch book body height.
        """
        raw = data.decode("utf-8", errors="ignore")
        if "<TextFrame" not in raw:
            return data, 0

        STANDARD_BODY_HEIGHT = 666.0  # 5.5x8.5 book at 72dpi, minus margins ≈ 666pt
        fixes = 0
        out_parts = []
        cursor = 0
        for m in re.finditer(r'(<TextFrame\b.*?</TextFrame>)', raw, re.DOTALL):
            blob = m.group(1)
            anchors = re.findall(r'<PathPointType\b[^>]*Anchor="([-\d. ]+)"', blob)
            if not anchors:
                continue
            ys = [float(a.split()[1]) for a in anchors]
            h = max(ys) - min(ys)
            if h <= self.MAX_FRAME_HEIGHT_PT:
                continue
            top_y = min(ys)
            new_bottom_y = top_y + STANDARD_BODY_HEIGHT

            def replace_y(match):
                parts = match.group(1).split()
                x, y = float(parts[0]), float(parts[1])
                if y > top_y + 1:  # bottom anchor
                    y = new_bottom_y
                return f'Anchor="{x} {y}"'

            new_blob = re.sub(r'Anchor="([-\d. ]+)"', replace_y, blob)
            out_parts.append(raw[cursor:m.start()])
            out_parts.append(new_blob)
            cursor = m.end()
            fixes += 1

        if not fixes:
            return data, 0
        out_parts.append(raw[cursor:])
        return "".join(out_parts).encode("utf-8"), fixes

    def _patch_story(self, data: bytes) -> tuple[bytes, int]:
        """Walk PSRs of one story and inject StartParagraph on broken chapters."""
        raw = data.decode("utf-8", errors="ignore")
        if self.CHAPTER_STYLE_KEY not in raw:
            return data, 0

        psrs = list(re.finditer(r'<ParagraphStyleRange\b([^>]*)>', raw))
        if not psrs:
            return data, 0

        edits = []  # (match_start, match_end, new_attrs_text)
        prev_sp = None
        for i, m in enumerate(psrs):
            attrs = m.group(1)
            is_chap = f'AppliedParagraphStyle="ParagraphStyle/{self.CHAPTER_STYLE_KEY}"' in attrs
            own_sp = self._extract_sp(attrs)
            if is_chap and i > 0 and own_sp not in PAGE_BREAKS and prev_sp not in PAGE_BREAKS:
                new_attrs = self._set_or_add_sp(attrs, self.break_kind)
                edits.append((m.start(1), m.end(1), new_attrs))
            prev_sp = own_sp

        if not edits:
            return data, 0

        out_parts = []
        cursor = 0
        for s, e, new_attrs in edits:
            out_parts.append(raw[cursor:s])
            out_parts.append(new_attrs)
            cursor = e
        out_parts.append(raw[cursor:])
        return "".join(out_parts).encode("utf-8"), len(edits)

    def _extract_sp(self, attrs: str) -> str:
        """Return the StartParagraph value from an attrs string, or empty string."""
        m = re.search(r'StartParagraph="([^"]+)"', attrs)
        return m.group(1) if m else ""

    def _set_or_add_sp(self, attrs: str, value: str) -> str:
        """Replace StartParagraph in an attrs string, inserting it if absent."""
        if 'StartParagraph="' in attrs:
            return re.sub(r'StartParagraph="[^"]*"', f'StartParagraph="{value}"', attrs)
        return attrs.rstrip() + f' StartParagraph="{value}"'

    def apply_batch(self, src_files: Iterable[Path], out_dir: Optional[Path] = None) -> Dict[str, int]:
        """Apply the fix to a sequence of IDMLs; overwrite in place when out_dir is None."""
        report = {}
        for src in src_files:
            src = Path(src)
            dst = (Path(out_dir) / src.name) if out_dir is not None else None
            if out_dir is not None:
                Path(out_dir).mkdir(parents=True, exist_ok=True)
            try:
                n = self.apply_to_file(src, dst)
                report[src.name] = n
            except Exception as exc:
                report[src.name] = f"ERROR: {exc}"
        return report


def force_chapter_breaks(src: Path, dst: Optional[Path] = None) -> int:
    """Convenience one-shot wrapper."""
    return ChapterBreakFixer().apply_to_file(src, dst)
