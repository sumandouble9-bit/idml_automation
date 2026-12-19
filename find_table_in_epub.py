"""Find a table inside an EPUB by a phrase in its cells, using an XML parser.

Usage:
    python find_table_in_epub.py <epub_path> <phrase>
"""
import sys
import zipfile
import xml.etree.ElementTree as ET


def strip_ns(tag):
    return tag.split("}", 1)[1] if "}" in tag else tag


def iter_text(elem):
    parts = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        parts.append(iter_text(child))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def iter_tables(root):
    for elem in root.iter():
        if strip_ns(elem.tag).lower() == "table":
            yield elem


def main():
    if len(sys.argv) < 3:
        print("Usage: python find_table_in_epub.py <epub> <phrase>")
        sys.exit(1)
    epub, phrase = sys.argv[1], sys.argv[2]
    phrase_l = phrase.lower()
    found = 0

    with zipfile.ZipFile(epub) as z:
        for name in z.namelist():
            if not name.lower().endswith((".xhtml", ".html", ".htm")):
                continue
            try:
                root = ET.fromstring(z.read(name))
            except ET.ParseError as e:
                print(f"skip (parse error) {name}: {e}")
                continue
            for i, tbl in enumerate(iter_tables(root), 1):
                text = iter_text(tbl)
                if phrase_l in text.lower():
                    found += 1
                    print(f"\n===== MATCH {found} in {name} (table #{i}) =====")
                    preview = " ".join(text.split())[:400]
                    print(f"Preview: {preview}")
                    xml_str = ET.tostring(tbl, encoding="unicode")
                    print(f"XML (first 800 chars):\n{xml_str[:800]}")

    if not found:
        print(f"No table containing '{phrase}' in {epub}")


if __name__ == "__main__":
    main()
