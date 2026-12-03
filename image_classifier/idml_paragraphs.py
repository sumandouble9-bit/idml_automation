import os
import re
import zipfile
import xml.etree.ElementTree as ET


def _local(tag):
    """Return an XML element's local tag name without its namespace."""
    return tag.split("}")[-1]


class Paragraph:

    def __init__(self, text, style, image_name, image_uri):
        self.text = text
        self.style = style
        self.image_name = image_name
        self.image_uri = image_uri

    @property
    def is_image(self):
        """True when this paragraph anchors a linked image."""
        return bool(self.image_name)

    @property
    def is_caption(self):
        """True when the paragraph is a fig/illustration caption rather than body text."""
        sn = (self.style or "").lower()
        tx = (self.text or "").lstrip()
        return ("caption" in sn or "fig" in sn or "illus" in sn or
                tx.startswith("[Illustration") or tx.startswith("Illustration") or
                tx.startswith("Figure") or tx.startswith("Fig.") or tx.startswith("Fig "))

    _HEADING_RE = re.compile(
        r"(?i)^(chapter|book|part|section|conclusion|appendix|contents|index|preface|introduction)\b")

    @property
    def is_body(self):
        """True only for real narrative body prose (skips headings, TOC, index, and short fragments)."""
        if self.is_image or self.is_caption:
            return False
        tx = (self.text or "").strip()
        words = tx.split()
        if len(words) < 10:
            return False
        if self._HEADING_RE.match(tx):
            return False
        digits = sum(c.isdigit() for c in tx)
        if digits / max(1, len(tx)) > 0.15:
            return False
        if len(re.findall(r"[A-Za-z]{2,},\s?\d+", tx)) >= 3:
            return False
        return True


class ImageContext:

    def __init__(self, name, image_path, above, below):
        self.name = name
        self.image_path = image_path
        self.above = above
        self.below = below


class IdmlParagraphExtractor:

    def __init__(self, n_context=3, resized_dir=None):
        self.n_context = n_context
        self.resized_dir = resized_dir

    def extract(self, idml_path, book_id=None):
        """Return {image_name: ImageContext} with the body paragraphs above/below each linked image."""
        out = {}
        try:
            with zipfile.ZipFile(idml_path) as z:
                stories = [n for n in z.namelist() if n.startswith("Stories/") and n.endswith(".xml")]
                for n in stories:
                    paras = self._story_paragraphs(z.read(n))
                    self._collect_images(paras, book_id, out)
        except Exception:
            pass
        return out

    def _story_paragraphs(self, xml_bytes):
        """Parse one story into an ordered list of Paragraph objects, one per real paragraph.

        A ParagraphStyleRange groups consecutive same-style paragraphs separated by <Br/>, so the
        story is flattened by walking Content/Br/Link in document order and splitting at each break
        (and at every new ParagraphStyleRange); an anchored image becomes its own paragraph unit.
        """
        paras = []
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError:
            return paras
        story = next((el for el in root.iter() if _local(el.tag) == "Story"), None)
        if story is None:
            return paras
        state = {"buf": [], "style": "", "img": None, "uri": None}

        def flush():
            text = re.sub(r"\s+", " ", "".join(state["buf"])).strip()
            if text or state["img"]:
                paras.append(Paragraph(text, state["style"], state["img"], state["uri"]))
            state["buf"], state["img"], state["uri"] = [], None, None

        for el in story.iter():
            lt = _local(el.tag)
            if lt == "ParagraphStyleRange":
                flush()
                state["style"] = (el.get("AppliedParagraphStyle", "") or "").split("/")[-1]
            elif lt == "Content" and el.text:
                state["buf"].append(el.text)
            elif lt == "Br":
                flush()
            elif lt == "Link":
                uri = el.get("LinkResourceURI", "")
                if uri and not state["img"]:
                    state["uri"] = uri
                    state["img"] = os.path.basename(uri.replace("\\", "/"))
        flush()
        return paras

    def _collect_images(self, paras, book_id, out):
        """For each image paragraph, gather up to n_context body paragraphs above and below it."""
        for idx, p in enumerate(paras):
            if not p.is_image or p.image_name in out:
                continue
            above = self._body_run(paras, idx - 1, -1)
            below = self._body_run(paras, idx + 1, 1)
            out[p.image_name] = ImageContext(
                p.image_name, self._resolve_image(p.image_uri, p.image_name, book_id), above, below)

    def _body_run(self, paras, start, step):
        """Walk from start in the given direction collecting up to n_context body paragraph texts."""
        found = []
        i = start
        while 0 <= i < len(paras) and len(found) < self.n_context:
            if paras[i].is_image:
                break
            if paras[i].is_body:
                found.append(paras[i].text)
            i += step
        return found

    def _resolve_image(self, uri, name, book_id):
        """Resolve an image to a local file path: the link URI, else the resized folder, else None."""
        if uri:
            path = re.sub(r"^file:/*", "", uri)
            if os.name == "nt" and re.match(r"^[A-Za-z]:", path) is None and re.match(r"^[A-Za-z]/", path):
                path = path[0] + ":" + path[1:]
            path = path.replace("/", os.sep)
            if os.path.isfile(path):
                return path
        if self.resized_dir and book_id:
            cand = os.path.join(self.resized_dir, book_id, name)
            if os.path.isfile(cand):
                return cand
        return None
