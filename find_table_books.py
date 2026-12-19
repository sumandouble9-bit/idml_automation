"""Find top 10 EPUBs with the most tables and copy them to a target folder."""
import os
import sys
import re
import shutil
import zipfile

SOURCE = r'\\192.168.4.28\Santosh Kumar Chaurasiya\outgoing\All_sequence_Description\laptop Backup bwagon\double9'
DEST = r'C:\Users\User\Downloads\tables_epub_files'
TOP_N = 10
MIN_TABLES = 20

TABLE_RE = re.compile(rb"<table[\s>]", re.IGNORECASE)


def count_tables(path):
    try:
        with zipfile.ZipFile(path) as z:
            total = 0
            for name in z.namelist():
                low = name.lower()
                if not (low.endswith(".xhtml") or low.endswith(".html") or low.endswith(".htm")):
                    continue
                try:
                    data = z.read(name)
                except Exception:
                    continue
                total += len(TABLE_RE.findall(data))
            return total
    except Exception:
        return 0


def walk_epubs(root):
    for dirpath, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".epub"):
                yield os.path.join(dirpath, f)


def main():
    root = sys.argv[1] if len(sys.argv) >= 2 else SOURCE
    if not os.path.isdir(root):
        print(f"Not a folder: {root}")
        sys.exit(1)

    os.makedirs(DEST, exist_ok=True)

    results = []
    scanned = 0
    for epub in walk_epubs(root):
        scanned += 1
        n = count_tables(epub)
        if n >= MIN_TABLES:
            results.append((n, epub))
            print(f"  [match {len(results)}/{TOP_N}] {n:4d} tables  {os.path.basename(epub)}")
            if len(results) >= TOP_N:
                print("  reached top-N, stopping scan")
                break
        if scanned % 100 == 0:
            print(f"  ... scanned {scanned}, matches so far: {len(results)}")

    results.sort(key=lambda x: -x[0])
    top = results[:TOP_N]

    report = os.path.join(DEST, "table_books_report.txt")
    with open(report, "w", encoding="utf-8") as f:
        f.write(f"Scanned: {scanned}  Table-heavy (>= {MIN_TABLES}): {len(results)}  Top: {len(top)}\n\n")
        for n, p in top:
            f.write(f"{n}\t{os.path.basename(p)}\t{p}\n")

    print(f"\nTop {len(top)} books:")
    for n, p in top:
        dst = os.path.join(DEST, os.path.basename(p))
        shutil.copy2(p, dst)
        print(f" {n:5d} {os.path.basename(p)}")

    print(f"\nCopied to: {DEST}")
    print(f"Report: {report}")


if __name__ == "__main__":
    main()
