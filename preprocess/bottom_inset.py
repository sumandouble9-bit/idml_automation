import re
import zipfile
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple
import xml.etree.ElementTree as ET


IDML_NS = "http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging"
ET.register_namespace("idPkg", IDML_NS)

# Paragraph-style keywords that identify FRONT-MATTER paragraphs.
FRONT_MATTER_STYLE_KEYS = (
    "main_page_title", "author_name",
    "verso_title", "verso_author",
    "copyright_text", "doublenine_books",
    "toc_normaltext", "tochead", "tocch", "toc_bold", "part_contents_text",
    "content_ch", "about_the_auther", "about_the_authorh",
    "centre_align",
)


def _lname(tag: str) -> str:
    """Return the local element name, stripping any XML namespace."""
    return tag.split("}")[-1] if "}" in tag else tag


def build_smart_bottom_align_js(
    bottom_pt: float = 1.0,
    max_gap_pt: float = 24.0,
    psl_pt: float = 5.0,
    min_lines: int = 15,
    max_line_stretch_pt: float = 0.65,
    max_para_delta_pt: float = 6.0,
) -> str:
    """Return ExtendScript that closes small bottom gaps on full body frames without stretching lines.

    Three-pass InDesign logic on the active document:
      1. Exclude non-body frames (master/pasteboard, page-2 copyright/verso, front-matter styles,
         frames with graphics, tables, chapter/section headings, sparse frames, or overset frames)
         and force them to TOP_ALIGN + 0pt bottom inset. Reset candidate body frames to TOP_ALIGN +
         bottom_pt inset and recompose once so true unstretched gaps are measured cleanly.
      2. Measure each body frame's true unstretched bottom gap and natural line/paragraph steps:
         - gap <= 1.2 pt       : already flush at bottom -> keep TOP_ALIGN + bottom_pt inset.
         - gap > max_gap_pt    : sparse / image-pushed / chapter-end -> TOP_ALIGN + 0pt inset.
         - 1.2 < gap <= max_gap: apply JUSTIFY_ALIGN + bottom_pt inset + ParagraphSpacingLimit=psl_pt.
      3. Recompose once, measure actual intra-paragraph line stretch and paragraph gap delta on every
         justified frame, and revert any frame that stretched beyond tolerance back to TOP_ALIGN + 0pt.
    """
    return """
    (function(){
        var doc = app.activeDocument;
        var J = VerticalJustification;
        try {
            doc.viewPreferences.horizontalMeasurementUnits = MeasurementUnits.POINTS;
            doc.viewPreferences.verticalMeasurementUnits = MeasurementUnits.POINTS;
        } catch(eU) {}

        var BOTTOM_PT = %.4f;
        var MAX_GAP_PT = %.4f;
        var PSL_PT = %.4f;
        var MIN_LINES = %d;
        var MAX_LINE_STRETCH = %.4f;
        var MAX_PARA_DELTA = %.4f;

        function onMasterSpread(frame){
            try { var p = frame.parentPage; return !p || (!!p.parent && p.parent.constructor.name === "MasterSpread"); }
            catch (eM) { return true; }
        }
        function getInsetBottom(tfp){
            try { var ins = tfp.insetSpacing; return (ins instanceof Array) ? ins[2] : ins; } catch(e) { return 0; }
        }
        function setInsetBottom(tfp, val){
            try {
                var ins = tfp.insetSpacing;
                if (ins instanceof Array) tfp.insetSpacing = [ins[0], ins[1], val, ins[3]];
                else tfp.insetSpacing = [ins, ins, val, ins];
            } catch(e) {}
        }
        function measureSteps(tf){
            var nl = 0; try { nl = tf.lines.length; } catch(e) {}
            var maxIntra = 0, maxPara = 0;
            for (var l = 0; l + 1 < nl; l++) {
                try {
                    var d = tf.lines[l + 1].baseline - tf.lines[l].baseline;
                    if (d >= 40.0) continue; // skip anchored-object jump
                    var sameP = false;
                    try { sameP = (tf.lines[l].paragraphs[0] === tf.lines[l + 1].paragraphs[0]); } catch(eP) {}
                    if (sameP) { if (d > maxIntra) maxIntra = d; }
                    else { if (d > maxPara) maxPara = d; }
                } catch(eL) {}
            }
            return { maxIntra: maxIntra, maxPara: maxPara };
        }

        var bodyFrames = [];
        var needRecompose1 = false;
        var excluded = 0;

        for (var s = 0; s < doc.stories.length; s++){
            var st = doc.stories[s];
            for (var f = 0; f < st.textContainers.length; f++){
                var tf = st.textContainers[f];
                if (tf.constructor.name !== "TextFrame") continue;
                var pg = null; try { pg = tf.parentPage; } catch(ePg) {}
                if (!pg || onMasterSpread(tf) || pg.documentOffset === 1) continue;

                var isCopyright = false, hasHead = false, isFront = false;
                try {
                    for (var pi = 0; pi < tf.paragraphs.length; pi++){
                        var sn = String(tf.paragraphs[pi].appliedParagraphStyle.name).toLowerCase();
                        if (sn.indexOf("copyright") >= 0 || sn.indexOf("verso_") >= 0 || sn.indexOf("doublenine") >= 0) isCopyright = true;
                        if (sn.indexOf("chapter") >= 0 || sn.indexOf("sub-heading") >= 0 || sn.indexOf("heading") >= 0 || sn.indexOf("title") >= 0) hasHead = true;
                        if (sn.indexOf("toc") >= 0 || sn.indexOf("main_page") >= 0 || sn.indexOf("author_name") >= 0 ||
                            sn.indexOf("about_the_auther") >= 0 || sn.indexOf("part_contents") >= 0 || sn.indexOf("content_ch") >= 0) isFront = true;
                    }
                } catch(eC){}
                if (isCopyright) continue;

                var tfp = tf.textFramePreferences;
                var hasImg = false; try { hasImg = (tf.allGraphics.length > 0); } catch(eG){}
                var hasTbl = false; try { hasTbl = (tf.tables.length > 0); } catch(eT){}
                var nl = 0; try { nl = tf.lines.length; } catch(eNl){}
                var isOv = false; try { isOv = tf.overflows; } catch(eOv){}

                if (hasTbl || isFront || (hasImg ? nl < 3 : nl < MIN_LINES) || (hasHead && nl < 20) || isOv){
                    if (tfp.verticalJustification !== J.TOP_ALIGN || Math.abs(getInsetBottom(tfp)) > 0.01){
                        tfp.verticalJustification = J.TOP_ALIGN;
                        setInsetBottom(tfp, 0);
                        needRecompose1 = true;
                    }
                    excluded++;
                    continue;
                }

                if (tfp.verticalJustification !== J.TOP_ALIGN || Math.abs(getInsetBottom(tfp) - BOTTOM_PT) > 0.01){
                    tfp.verticalJustification = J.TOP_ALIGN;
                    setInsetBottom(tfp, BOTTOM_PT);
                    needRecompose1 = true;
                }
                bodyFrames.push({ tf: tf, hasImg: hasImg, hasHead: hasHead });
            }
        }

        if (needRecompose1){
            try { doc.recompose(); } catch(eR1){}
        }

        var candidates = [];
        var bigGapTop = 0, flushTop = 0;
        for (var i = 0; i < bodyFrames.length; i++){
            var item = bodyFrames[i];
            var tf = item.tf;
            var tfp = tf.textFramePreferences;
            var nl = 0; try { nl = tf.lines.length; } catch(eL){}
            var isOv = false; try { isOv = tf.overflows; } catch(eOv2){}
            if ((item.hasImg ? nl < 3 : nl < MIN_LINES) || (item.hasHead && nl < 20) || isOv){
                tfp.verticalJustification = J.TOP_ALIGN;
                setInsetBottom(tfp, 0);
                excluded++;
                continue;
            }
            var gb = tf.geometricBounds;
            var fBot = gb[2] - BOTTOM_PT;
            var lastB = tf.lines[nl - 1].baseline;
            var gap = fBot - lastB;

            if (gap <= 1.2){
                flushTop++;
                continue;
            }
            if (gap > MAX_GAP_PT){
                tfp.verticalJustification = J.TOP_ALIGN;
                setInsetBottom(tfp, 0);
                bigGapTop++;
                continue;
            }
            var nat = measureSteps(tf);
            tfp.verticalJustification = J.JUSTIFY_ALIGN;
            tfp.verticalThreshold = PSL_PT;
            candidates.push({ tf: tf, nat: nat });
        }

        if (candidates.length > 0){
            try { doc.recompose(); } catch(eR2){}
        }

        var justified = 0, reverted = 0, needRecompose3 = false;
        for (var j = 0; j < candidates.length; j++){
            var c = candidates[j];
            var tf = c.tf;
            var tfp = tf.textFramePreferences;
            var post = measureSteps(tf);
            var isOvPost = false; try { isOvPost = tf.overflows; } catch(eOv3){}
            var lineStretch = post.maxIntra - c.nat.maxIntra;
            var paraDelta = post.maxPara - c.nat.maxPara;
            if (lineStretch > MAX_LINE_STRETCH || paraDelta > MAX_PARA_DELTA || isOvPost){
                tfp.verticalJustification = J.TOP_ALIGN;
                setInsetBottom(tfp, 0);
                reverted++;
                needRecompose3 = true;
            } else {
                justified++;
            }
        }

        if (needRecompose3){
            try { doc.recompose(); } catch(eR3){}
        }

        return "SMART_VJUST justified=" + justified + " flush=" + flushTop + " top=" + (excluded + bigGapTop) + " reverted=" + reverted;
    })();
    """ % (bottom_pt, max_gap_pt, psl_pt, min_lines, max_line_stretch_pt, max_para_delta_pt)


class BottomInsetApplier:
    """Replicate the manual Find/Change > Object > Change All preset on body-text frames only.

    Preset = `Vertical Justification Align: Justify` (`JustifyAlign`) + `Inset Spacing Bottom: 1 pt`.
    This is what pushes the last body line down to the bottom margin, leaving a 1pt gap.

    Frames the preset must NOT be applied to:
      * Front-matter frames whose ParentStory is pure front-matter (title, copyright-only).
      * Frames inside a mixed story (About + TOC + body in one chained story) whose
        chain position lies BEFORE the first chapter_name paragraph. These hold the About
        page, blank spacer pages, and the TOC page.

    The first body frame of a mixed story chain is computed by counting
    `StartParagraph="NextPage|NextOddPage|NextEvenPage"` breaks before the first
    `chapter_name` PSR:
      * NextPage → +1 frame
      * NextOddPage / NextEvenPage → +2 frames (parity skip reserves a blank frame)
    """

    name = "bottom_inset"
    title = "STEP 0: BOTTOM INSET 1pt + VERTICAL JUSTIFY (body frames only)"

    DEFAULT_BOTTOM_PT = 1.0
    DEFAULT_V_JUST = "JustifyAlign"
    DEFAULT_PSL_PT = 5.0
    DEFAULT_MAX_GAP_PT = 24.0
    DEFAULT_MIN_LINES = 15
    DEFAULT_MAX_LINE_STRETCH_PT = 0.65
    DEFAULT_MAX_PARA_DELTA_PT = 6.0
    CHAPTER_STYLE_KEY = "chapter_name"
    PAGE_BREAK_SINGLE = {"NextPage"}
    PAGE_BREAK_DOUBLE = {"NextOddPage", "NextEvenPage"}

    def __init__(self, bottom_pt: float = DEFAULT_BOTTOM_PT, v_justification: str = DEFAULT_V_JUST,
                 paragraph_spacing_limit_pt: float = DEFAULT_PSL_PT,
                 max_gap_pt: float = DEFAULT_MAX_GAP_PT,
                 min_lines: int = DEFAULT_MIN_LINES):
        """Store the bottom inset, vertical-justification, paragraph-spacing-limit, and gap thresholds."""
        self.bottom_pt = float(bottom_pt)
        self.v_justification = v_justification
        self.paragraph_spacing_limit_pt = float(paragraph_spacing_limit_pt)
        self.max_gap_pt = float(max_gap_pt)
        self.min_lines = int(min_lines)

    def build_indesign_js(self) -> str:
        """Build the 3-pass InDesign ExtendScript using this applier's configured thresholds."""
        return build_smart_bottom_align_js(
            bottom_pt=self.bottom_pt,
            max_gap_pt=self.max_gap_pt,
            psl_pt=self.paragraph_spacing_limit_pt,
            min_lines=self.min_lines,
            max_line_stretch_pt=self.DEFAULT_MAX_LINE_STRETCH_PT,
            max_para_delta_pt=self.DEFAULT_MAX_PARA_DELTA_PT,
        )

    def apply_to_file(self, src_idml: Path, dst_idml: Optional[Path] = None) -> int:
        """Rewrite one IDML so every body text frame carries the preset; returns #prefs changed."""
        src_idml = Path(src_idml)
        dst = Path(dst_idml) if dst_idml else src_idml
        if not src_idml.exists():
            raise FileNotFoundError(src_idml)

        stories = self._read_stories(src_idml)
        front_matter_stories = self._collect_pure_front_matter_stories(stories)
        first_body_frame_pos = self._compute_first_body_frame_positions(stories)
        chain_positions = self._collect_global_chain_positions(src_idml)
        story_frame_counts = self._count_frames_per_story(chain_positions, src_idml)
        image_skip = self._compute_image_affected_positions(stories, story_frame_counts)

        tmp = dst.with_suffix(dst.suffix + ".tmp")
        changed_total = 0

        with zipfile.ZipFile(src_idml, "r") as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.startswith("Spreads/") and item.filename.endswith(".xml"):
                    new_data, n = self._apply_to_spread(data, front_matter_stories, first_body_frame_pos, chain_positions, image_skip)
                    if n:
                        data = new_data
                        changed_total += n
                zout.writestr(item, data)

        if dst.exists():
            dst.unlink()
        tmp.replace(dst)
        return changed_total

    def _read_stories(self, src_idml: Path) -> Dict[str, str]:
        """Return {story_self_id: raw_xml_text} for every story in the archive."""
        cache = {}
        with zipfile.ZipFile(src_idml, "r") as zin:
            for item in zin.infolist():
                if not (item.filename.startswith("Stories/") and item.filename.endswith(".xml")):
                    continue
                raw = zin.read(item.filename).decode("utf-8", errors="ignore")
                for m in re.finditer(r'<Story\s[^>]*Self="([^"]+)"', raw):
                    cache[m.group(1)] = raw
        return cache

    def _collect_pure_front_matter_stories(self, stories: Dict[str, str]) -> set:
        """Return Self-ids of stories whose paragraphs are ENTIRELY front-matter styles."""
        pure = set()
        for sid, raw in stories.items():
            styles = re.findall(r'AppliedParagraphStyle="([^"]+)"', raw)
            if styles and all(any(k in s.lower() for k in FRONT_MATTER_STYLE_KEYS) for s in styles):
                pure.add(sid)
        return pure

    def _compute_first_body_frame_positions(self, stories: Dict[str, str]) -> Dict[str, int]:
        """For each mixed story, return the chain position of the first body frame.

        Mixed = contains chapter_name AND front-matter PSRs. Position is computed by
        walking PSRs in story order and counting forced page breaks before the first
        chapter_name PSR; NextOddPage/NextEvenPage count as 2 (blank spacer + content),
        NextPage counts as 1.
        """
        positions = {}
        for sid, raw in stories.items():
            frame_offset = 0
            found_chapter = False
            for m in re.finditer(r'<ParagraphStyleRange\b([^>]*)>', raw):
                attrs = m.group(1)
                style_match = re.search(r'AppliedParagraphStyle="([^"]+)"', attrs)
                style = style_match.group(1).lower() if style_match else ""
                if self.CHAPTER_STYLE_KEY in style:
                    found_chapter = True
                    break
                sp_match = re.search(r'StartParagraph="([^"]+)"', attrs)
                sp = sp_match.group(1) if sp_match else ""
                if sp in self.PAGE_BREAK_DOUBLE:
                    frame_offset += 2
                elif sp in self.PAGE_BREAK_SINGLE:
                    frame_offset += 1
            if found_chapter and frame_offset > 0:
                positions[sid] = frame_offset
        return positions

    def _count_frames_per_story(self, chain_positions: Dict[str, int], src_idml: Path) -> Dict[str, int]:
        """Return {story_self_id: chain_length} — total frames threaded in each story."""
        counts = {}
        with zipfile.ZipFile(src_idml, "r") as zin:
            for item in zin.infolist():
                if not (item.filename.startswith("Spreads/") and item.filename.endswith(".xml")):
                    continue
                raw = zin.read(item.filename).decode("utf-8", errors="ignore")
                for m in re.finditer(r'<TextFrame\b[^>]*Self="([^"]+)"[^>]*ParentStory="([^"]+)"', raw):
                    sid = m.group(2)
                    counts[sid] = counts.get(sid, 0) + 1
        return counts

    def _compute_image_affected_positions(self, stories: Dict[str, str], frame_counts: Dict[str, int]) -> Dict[str, set]:
        """Return {story_self_id: set_of_chain_positions} that are likely under-filled.

        Covers THREE kinds of under-filled frames (where JustifyAlign would stretch):
          1. Frames containing or adjacent to an anchored image (page-size images
             consume a full frame so neighbors are half-empty).
          2. Frames right BEFORE a forced page break (StartParagraph=NextPage /
             NextOddPage / NextEvenPage) — the paragraph before the break only
             partially fills its frame.
          3. The chain position BEFORE a "centre_align" or chapter_name block that
             follows a page break — the preceding chapter's tail sits half-filled.

        Chain-position for each PSR is estimated via weighted content volume: each
        text character counts 1 weight-unit, each anchored image counts
        AVG_FRAME_CHARS (so a page-size image occupies ~one frame on its own).
        """
        AVG_FRAME_CHARS = 1500  # ~45 lines x ~60 chars; close enough for ordering
        affected: Dict[str, set] = {}
        for sid, raw in stories.items():
            n_frames = frame_counts.get(sid, 0)
            if n_frames == 0:
                continue
            psr_weights = []
            image_psr_idx = []
            break_psr_idx = []  # PSRs that FORCE a page break (NextPage/NextOdd/NextEven)
            idx = 0
            for m in re.finditer(r'<ParagraphStyleRange\b([^>]*)>(.*?)</ParagraphStyleRange>', raw, re.DOTALL):
                attrs = m.group(1)
                blob = m.group(0)
                content_chars = sum(len(c) for c in re.findall(r'<Content>([^<]*)</Content>', blob))
                has_image = "<Rectangle" in blob or "<Image " in blob
                weight = content_chars + (AVG_FRAME_CHARS if has_image else 0)
                psr_weights.append(weight)
                if has_image:
                    image_psr_idx.append(idx)
                sp_match = re.search(r'StartParagraph="([^"]+)"', attrs)
                sp = sp_match.group(1) if sp_match else ""
                if sp in self.PAGE_BREAK_SINGLE or sp in self.PAGE_BREAK_DOUBLE:
                    break_psr_idx.append(idx)
                idx += 1
            if not image_psr_idx and not break_psr_idx:
                continue
            total = sum(psr_weights) or 1
            per_frame = total / n_frames
            cum = 0
            psr_to_frame = []
            for w in psr_weights:
                psr_to_frame.append(min(int(cum / per_frame), n_frames - 1))
                cum += w
            frames_hit = set()
            # Image-affected frames: self + 1 neighbor on each side.
            for ipi in image_psr_idx:
                fi = psr_to_frame[ipi]
                for d in (-1, 0, 1):
                    nf = fi + d
                    if 0 <= nf < n_frames:
                        frames_hit.add(nf)
            # Frame BEFORE each forced break + the break-paragraph's own frame.
            for bpi in break_psr_idx:
                fi = psr_to_frame[bpi]
                for d in (-1, 0):
                    nf = fi + d
                    if 0 <= nf < n_frames:
                        frames_hit.add(nf)
            affected[sid] = frames_hit
        return affected

    def _apply_to_spread(
        self,
        data: bytes,
        front_matter_stories: set,
        first_body_frame_pos: Dict[str, int],
        chain_positions: Dict[str, int],
        image_skip: Dict[str, set],
    ) -> Tuple[bytes, int]:
        """Patch every eligible TextFrame in one spread XML blob.

        Since we no longer apply JustifyAlign (only the 1pt bottom inset), the
        inset is SAFE on every frame — it just adds a 1pt bottom margin and can
        never cause stretching. So we apply uniformly except on pure front-matter
        stories (title/copyright) where the layout is tightly controlled.
        """
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            return data, 0

        changed = 0
        for tf in root.iter():
            if _lname(tf.tag) != "TextFrame":
                continue
            story_id = tf.attrib.get("ParentStory", "")
            # Skip pure front-matter stories (title/copyright-only) — their layout
            # is author-authored and shouldn't be nudged.
            if story_id in front_matter_stories:
                if self._scrub_pref(tf):
                    changed += 1
                continue
            pref = self._get_or_create_pref(tf)
            if self._patch_pref(pref):
                changed += 1

        if changed == 0:
            return data, 0

        header = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        try:
            first_line_end = data.index(b"\n") + 1
            if data[:first_line_end].startswith(b"<?xml"):
                header = data[:first_line_end]
        except ValueError:
            pass
        body = ET.tostring(root, encoding="utf-8", xml_declaration=False)
        return header + body, changed

    def _collect_global_chain_positions(self, src_idml: Path) -> Dict[str, int]:
        """Return {frame_self: chain_position_0based} across EVERY spread.

        Position 0 is a chain-start frame (PreviousTextFrame="n"), 1 is its Next, and
        so on. Walks each chain from its start frame via NextTextFrame. Frames not
        reachable from any chain-start are omitted.
        """
        frames = {}
        with zipfile.ZipFile(src_idml, "r") as zin:
            for item in zin.infolist():
                if not (item.filename.startswith("Spreads/") and item.filename.endswith(".xml")):
                    continue
                raw = zin.read(item.filename).decode("utf-8", errors="ignore")
                for m in re.finditer(r'<TextFrame\b([^>]*)', raw):
                    attrs = m.group(1)
                    self_m = re.search(r'Self="([^"]+)"', attrs)
                    next_m = re.search(r'NextTextFrame="([^"]+)"', attrs)
                    prev_m = re.search(r'PreviousTextFrame="([^"]+)"', attrs)
                    if not self_m:
                        continue
                    frames[self_m.group(1)] = (
                        prev_m.group(1) if prev_m else "n",
                        next_m.group(1) if next_m else "n",
                    )

        positions = {}
        for fid, (prev, _nxt) in frames.items():
            if prev == "n":
                cur = fid
                pos = 0
                while cur and cur != "n" and cur in frames:
                    positions[cur] = pos
                    _p, nxt = frames[cur]
                    if not nxt or nxt == "n":
                        break
                    cur = nxt
                    pos += 1
        return positions

    def _get_or_create_pref(self, tf: ET.Element) -> ET.Element:
        """Return the TextFramePreference child, creating one if missing."""
        for child in list(tf):
            if _lname(child.tag) == "TextFramePreference":
                return child
        return ET.SubElement(tf, "TextFramePreference")

    def _patch_pref(self, pref: ET.Element) -> bool:
        """Apply ONLY the 1pt bottom inset; never set VerticalJustification.

        JustifyAlign stretches underfilled frames (chapter ends, image pages,
        page breaks), producing huge line gaps that the user explicitly rejects.
        TopAlign (InDesign's default) never stretches — so we leave vertical
        alignment untouched and only add the 1pt bottom margin.
        """
        touched = False
        # Explicitly remove any prior JustifyAlign we may have set.
        if pref.attrib.get("VerticalJustification") == self.v_justification:
            del pref.attrib["VerticalJustification"]
            touched = True
        for attr in ("VerticalThreshold", "MinimumParagraphSpacingLimit"):
            if attr in pref.attrib:
                del pref.attrib[attr]
                touched = True

        props = self._get_or_create_properties(pref)

        inset = self._get_or_create_inset(props)
        items = [c for c in list(inset) if _lname(c.tag) == "ListItem"]
        while len(items) < 4:
            items.append(ET.SubElement(inset, "ListItem", {"type": "unit"}))
            items[-1].text = "0"
        bottom = items[2]
        new_bottom = self._fmt_pt(self.bottom_pt)
        if (bottom.text or "").strip() != new_bottom:
            bottom.text = new_bottom
            touched = True
        return touched

    def _scrub_pref(self, tf: ET.Element) -> bool:
        """Undo JustifyAlign + MinimumParagraphSpacingLimit + 1pt bottom inset on this frame."""
        touched = False
        for pref in list(tf):
            if _lname(pref.tag) != "TextFramePreference":
                continue
            if pref.attrib.get("VerticalJustification") == self.v_justification:
                del pref.attrib["VerticalJustification"]
                touched = True
            for attr in ("VerticalThreshold", "MinimumParagraphSpacingLimit"):
                if attr in pref.attrib:
                    del pref.attrib[attr]
                    touched = True
            for props in list(pref):
                if _lname(props.tag) != "Properties":
                    continue
                for inset in list(props):
                    if _lname(inset.tag) != "InsetSpacing":
                        continue
                    items = [c for c in list(inset) if _lname(c.tag) == "ListItem"]
                    if len(items) >= 3 and (items[2].text or "").strip() == self._fmt_pt(self.bottom_pt):
                        items[2].text = "0"
                        touched = True
        return touched

    def _get_or_create_properties(self, pref: ET.Element) -> ET.Element:
        """Return the Properties child of a TextFramePreference, creating one if missing."""
        for child in list(pref):
            if _lname(child.tag) == "Properties":
                return child
        return ET.SubElement(pref, "Properties")

    def _get_or_create_inset(self, props: ET.Element) -> ET.Element:
        """Return the InsetSpacing child of a Properties node, creating one with 0s if missing."""
        for child in list(props):
            if _lname(child.tag) == "InsetSpacing":
                return child
        inset = ET.SubElement(props, "InsetSpacing", {"type": "list"})
        for _ in range(4):
            ET.SubElement(inset, "ListItem", {"type": "unit"}).text = "0"
        return inset

    def _fmt_pt(self, v: float) -> str:
        """Format a point value the way IDML stores inset values (no trailing zeros)."""
        s = f"{v:.6f}".rstrip("0").rstrip(".")
        return s or "0"

    def apply_batch(self, src_files: Iterable[Path], out_dir: Optional[Path] = None) -> Dict[str, int]:
        """Apply the preset to a sequence of IDMLs; write to out_dir or overwrite in place."""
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


def apply_preset(src: Path, dst: Optional[Path] = None, bottom_pt: float = 1.0) -> int:
    """Convenience one-shot wrapper used by the workflow stage."""
    return BottomInsetApplier(bottom_pt=bottom_pt).apply_to_file(src, dst)
