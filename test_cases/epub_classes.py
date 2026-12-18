import re, html, zipfile

KEYLEN = 60


_INDEX_HEAD_RE = re.compile(
    r"^\s*(?:index|índice|indice)(?:\s+(?:of\s+(?:authors|subjects|names|places|topics|contents|persons|titles)|de\s+\w+|general|alfab[ée]tico|onom[áa]stico|anal[íi]tico))?\.?\s*$",
    re.I,
)


def _key(text):
    return re.sub(r"[^a-zA-Z0-9\u00c0-\u017f]", "", html.unescape(text or "")).lower()[:KEYLEN]


def _strip_tags(s):
    return html.unescape(re.sub(r"(?is)<[^>]+>", "", s)).strip()


def extract(epub_path):
    """Return normalized-prefix-key sets per alignment role, derived dynamically
    from the book's own CSS + XHTML, keeping Index entries isolated from main chapters."""
    center_cls, block_cls, right_cls, left_cls, bold_cls = set(), set(), set(), set(), set()
    out = {
        "center": set(),
        "block": set(),
        "right": set(),
        "block_left": set(),
        "index_center": set(),
        "index_block": set(),
        "index_right": set(),
        "index_bold": set(),
    }
    try:
        z = zipfile.ZipFile(epub_path, "r")
    except Exception:
        return out

    css = ""
    for n in z.namelist():
        if n.lower().endswith(".css"):
            try:
                css += z.read(n).decode("utf-8", "ignore")
            except Exception:
                pass
    for m in re.finditer(r"\.([A-Za-z0-9_-]+)\s*\{([^}]*)\}", css):
        cls, body = m.group(1), m.group(2)
        if re.search(r"text-align\s*:\s*center", body, re.I):
            center_cls.add(cls)
        if re.search(r"text-align\s*:\s*right", body, re.I):
            right_cls.add(cls)
        if re.search(r"text-align\s*:\s*left", body, re.I):
            left_cls.add(cls)
        if re.search(r"font-weight\s*:\s*(bold|700|800|900)", body, re.I):
            bold_cls.add(cls)

    for n in sorted(z.namelist()):
        if not n.lower().endswith((".xhtml", ".html", ".htm")):
            continue
        try:
            d = z.read(n).decode("utf-8", "ignore")
        except Exception:
            continue
        in_index = "index" in n.lower() or bool(re.search(r'epub:type=["\']index|role=["\']doc-index', d, re.I))
        for tag, attrs, inner in re.findall(r"(?is)<(h[1-6]|p|div|blockquote)\b([^>]*)>(.*?)</\1>", d):
            tl = tag.lower()
            if re.search(r"(?is)<(p|div|table|blockquote)\b", inner):
                continue  # skip container elements; only key leaf text blocks
            plain = _strip_tags(inner)
            if tl.startswith("h"):
                if _INDEX_HEAD_RE.match(plain):
                    in_index = True
                elif tl == "h1" and plain:
                    in_index = False
                continue
            cls = (re.search(r'class="([^"]*)"', attrs) or [None, ""])[1]
            sty = (re.search(r'style="([^"]*)"', attrs) or [None, ""])[1]
            classes = set(cls.split())
            key = _key(plain)
            if len(key) < 2:
                continue
            is_blk = tl == "blockquote" or any("block" in c.lower() or "quote" in c.lower() for c in classes)
            is_ctr = (classes & center_cls) or any("center" in c for c in classes) or bool(re.search(r"text-align\s*:\s*center", sty, re.I))
            is_rgt = (classes & right_cls) or "right" in classes or bool(re.search(r"text-align\s*:\s*right", sty, re.I))
            if in_index:
                if is_blk:
                    out["index_block"].add(key)
                if is_ctr:
                    out["index_center"].add(key)
                if is_rgt:
                    out["index_right"].add(key)
                if (classes & bold_cls) or re.search(r"(?is)<(?:b|strong)\b", inner) or re.search(r"font-weight\s*:\s*(bold|700|800|900)", sty, re.I):
                    out["index_bold"].add(key)
                continue
            if len(key) < 4:
                continue
            if is_blk:
                out["block"].add(key)
                if (classes & left_cls) or re.search(r"text-align\s*:\s*left", sty, re.I):
                    out["block_left"].add(key)
            if is_ctr:
                out["center"].add(key)
            if is_rgt:
                out["right"].add(key)
    return out


if __name__ == "__main__":
    import sys
    r = extract(sys.argv[1])
    for k in ("center", "block", "right", "block_left"):
        print("%-10s : %d" % (k, len(r[k])))
