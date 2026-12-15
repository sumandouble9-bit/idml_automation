from pathlib import Path
import xml.etree.ElementTree as ET
import re

stories_dir = Path(r"D:\idml_automation\resize_images\output\18722\18722\Stories")
output_file = Path(r"D:\idml_automation\tables_log.xml")
search_phrases = [
    "average annual cost of",
]


def normalize_text(value):
    cleaned = value.replace("\u2028", " ").replace("\u2029", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", cleaned).lower()


def collect_text(element):
    return "".join(node.text or "" for node in element.iter("Content"))


def find_matching_tables(stories_dir, needles):
    for xml_file in stories_dir.glob("*.xml"):
        tree = ET.parse(xml_file)
        for table in tree.iter("Table"):
            text = normalize_text(collect_text(table))
            if any(needle in text for needle in needles):
                yield xml_file.name, table


def write_log(output_file, matches):
    with output_file.open("w", encoding="utf-8") as log:
        for file_name, table in matches:
            log.write(f"\n=== {file_name} | Table {table.get('Self')} ===\n")
            log.write(ET.tostring(table, encoding="unicode") + "\n")
            print(f"Saved Table {table.get('Self')} from {file_name}")


needles = [normalize_text(p) for p in search_phrases]
write_log(output_file, find_matching_tables(stories_dir, needles))
print(f"Done -> {output_file}")
