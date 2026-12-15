import win32com.client
from pathlib import Path

output_file = Path(r"D:\idml_automation\table\overset_log.txt")


def connect_indesign():
    return win32com.client.Dispatch("InDesign.Application")


def get_active_document(app):
    if app.Documents.Count == 0:
        raise RuntimeError("No document is open in InDesign.")
    return app.ActiveDocument


def frame_page_name(frame):
    try:
        return frame.ParentPage.Name
    except Exception:
        return None


def table_start_page(table):
    try:
        for cell in table.Cells:
            if not cell.Overflows:
                for ip in cell.InsertionPoints:
                    for frame in ip.ParentTextFrames:
                        name = frame_page_name(frame)
                        if name:
                            return name
                    break
    except Exception:
        pass
    try:
        containers = table.ParentStory.TextContainers
        last = containers[len(containers) - 1]
        name = frame_page_name(last)
        if name:
            return name + "+"
    except Exception:
        pass
    return "overset"


def iter_overset_cells(doc):
    for story in doc.Stories:
        for table in story.Tables:
            overset_cells = [c for c in table.Cells if c.Overflows]
            if not overset_cells:
                continue
            page = table_start_page(table)
            for cell in overset_cells:
                yield {
                    "table": table.ID,
                    "cell": cell.Name,
                    "page": page,
                    "text": (cell.Contents or "")[:60] if isinstance(cell.Contents, str) else "",
                }


def write_log(output_file, matches):
    with output_file.open("w", encoding="utf-8") as log:
        header = f"{'Table ID':<14}{'Cell':<10}{'Page':>8}  Preview\n"
        log.write(header)
        log.write("-" * 100 + "\n")
        last_table = None
        count = 0
        tables_seen = set()
        for m in matches:
            if m["table"] != last_table and last_table is not None:
                log.write("\n")
            log.write(f"{m['table']:<14}{m['cell']:<10}{str(m['page']):>8}  {m['text']}\n")
            tables_seen.add(m["table"])
            last_table = m["table"]
            count += 1
        log.write(f"\nTotal overset cells: {count} across {len(tables_seen)} tables\n")
        print(f"Found {count} overset cells across {len(tables_seen)} tables")


app = connect_indesign()
doc = get_active_document(app)
print(f"Reading: {doc.Name}")
write_log(output_file, iter_overset_cells(doc))
print(f"Done -> {output_file}")
