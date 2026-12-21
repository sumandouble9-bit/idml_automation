import os
import sys
import zipfile
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def get_clean_text(elem):
    if elem is None:
        return ""
    texts = [c.text for c in elem.iter() if c.tag.endswith("Content") and c.text]
    return "".join(texts).strip("\ufeff\u2028\u00a0 \t\r\n")


def get_cell(table, col_idx, row_idx):
    for cell in table.iter():
        if cell.tag.endswith("Cell") and cell.attrib.get("Name") == f"{col_idx}:{row_idx}":
            return cell
    return None


def _is_numeric_item(text):
    t = text.strip()
    return bool(t) and len(t) <= 6 and all(ch.isdigit() or ch in ".)-" for ch in t) and any(ch.isdigit() for ch in t)


def detect_imbalance(table, num_rows, num_cols, cur_widths):
    tot_w = sum(cur_widths)
    if num_rows < 2 or num_cols < 2 or tot_w <= 0:
        return False, set(), False

    is_all_24 = all(abs(w - 24.0) < 0.5 for w in cur_widths)
    if is_all_24:
        return True, set(), True

    title_rows = set()
    for r in range(min(2, num_rows)):
        cell0 = get_cell(table, 0, r)
        if cell0 is None or int(cell0.attrib.get("ColumnSpan", "1") or "1") > 1:
            continue
        c0_text = get_clean_text(cell0)
        other_empty = True
        for c in range(1, num_cols):
            if get_clean_text(get_cell(table, c, r)):
                other_empty = False
                break
        if c0_text and len(c0_text) >= 2 and not _is_numeric_item(c0_text) and other_empty:
            # Verify there is multi-column data below this row so 1-col lists aren't treated as titles
            has_multi_col_data = any(
                bool(get_clean_text(get_cell(table, c, dr)))
                for dr in range(num_rows) if dr != r
                for c in range(1, num_cols)
            )
            if has_multi_col_data:
                title_rows.add(r)

    if not title_rows:
        # Check for starved narrow columns alongside a bloated wide column (3+ cols)
        if num_cols >= 3:
            max_line_lens = []
            for c in range(num_cols):
                ml = 0
                for r in range(num_rows):
                    t = get_clean_text(get_cell(table, c, r))
                    if t:
                        for seg in t.replace("\r", "\n").replace("\u2028", "\n").split("\n"):
                            s_len = len(" ".join(seg.split()))
                            if s_len > ml:
                                ml = s_len
                max_line_lens.append(ml)
            est_needs = [max(18.0, min(ml, 12) * 5.2 + 9.0) if ml > 0 else 12.0 for ml in max_line_lens]
            has_starved = any(
                max_line_lens[c] > 0 and cur_widths[c] < min(est_needs[c] * 0.85, 48.0)
                for c in range(num_cols)
            )
            widest_i = max(range(num_cols), key=lambda idx: cur_widths[idx])
            widest_w = cur_widths[widest_i]
            # Check surplus capacity in the widest column: either > 45% of table width and > 140pt
            # (leaving >= 120pt for prose wrapping), or wider than its longest single line + 32pt.
            total_deficit = sum(
                max(0.0, min(est_needs[c], 56.0) - cur_widths[c])
                for c in range(num_cols)
                if c != widest_i and max_line_lens[c] > 0 and cur_widths[c] < min(est_needs[c] * 0.85, 48.0)
            )
            has_bloated = (
                widest_w > max(tot_w * 0.45, widest_i * 0 + 135.0)
                and (widest_w - total_deficit) >= max(115.0, tot_w * 0.35)
            ) or widest_w > max(tot_w * 0.45, max_line_lens[widest_i] * 4.5 + 32.0)
            if has_starved and has_bloated:
                return True, set(), False
        return False, set(), False

    col0_ratio = cur_widths[0] / tot_w
    col0_data_lens = []
    for r in range(num_rows):
        if r not in title_rows:
            t = get_clean_text(get_cell(table, 0, r))
            if t:
                col0_data_lens.append(len(t))

    avg_data = sum(col0_data_lens) / len(col0_data_lens) if col0_data_lens else 0
    max_data = max(col0_data_lens) if col0_data_lens else 0
    t0_len = max(len(get_clean_text(get_cell(table, 0, r))) for r in title_rows)

    all_col0_data_numeric = bool(col0_data_lens) and all(
        _is_numeric_item(get_clean_text(get_cell(table, 0, r)))
        for r in range(num_rows)
        if r not in title_rows and get_clean_text(get_cell(table, 0, r))
    )
    is_title_wider_than_col0_data = (
        len(col0_data_lens) == 0
        or t0_len > max_data
        or t0_len > 1.5 * avg_data
        or all_col0_data_numeric
    )
    need_rebalance = (
        col0_ratio > 0.40
        or cur_widths[0] > max(26.0, max_data * 5.8 + 12.0)
        or is_title_wider_than_col0_data
    )
    if is_title_wider_than_col0_data and need_rebalance:
        return True, title_rows, False

    return False, set(), False


def merge_spanning_cells(table, title_rows, num_cols):
    changed = False
    for r in title_rows:
        cell0 = get_cell(table, 0, r)
        if cell0 is not None and get_clean_text(cell0):
            other_cells = []
            for c in range(1, num_cols):
                other = get_cell(table, c, r)
                if other is not None and not get_clean_text(other):
                    other_cells.append(other)
            if len(other_cells) == num_cols - 1:
                cell0.set("ColumnSpan", str(num_cols))
                for other in other_cells:
                    try:
                        table.remove(other)
                        changed = True
                    except ValueError:
                        pass
    return changed


def compute_balanced_widths(table, num_rows, num_cols, title_rows, is_24, cur_widths, max_table_width=324.0):
    if is_24:
        col_max_words = []
        for c in range(num_cols):
            words = []
            for r in range(num_rows):
                txt = get_clean_text(get_cell(table, c, r))
                if txt:
                    words.extend([len(w) for w in txt.split()])
            col_max_words.append(max(words) if words else 0)

        if num_cols == 3 and col_max_words[0] > 10 and col_max_words[1] <= 4 and col_max_words[2] <= 4:
            return [240.0, 42.0, 42.0]
        if num_cols == 4 and col_max_words[0] > 10 and all(w <= 4 for w in col_max_words[1:]):
            return [240.0, 28.0, 28.0, 28.0]
        w = round(max_table_width / num_cols, 2)
        widths = [w] * num_cols
        diff = round(max_table_width - sum(widths), 2)
        widths[0] = round(widths[0] + diff, 2)
        return widths

    col_max_words = []
    col_max_lens = []
    has_data = []

    for c in range(num_cols):
        words = []
        lens = []
        line_lens = []
        for r in range(num_rows):
            if r not in title_rows:
                txt = get_clean_text(get_cell(table, c, r))
                if txt:
                    lens.append(len(txt))
                    for seg in txt.replace("\r", "\n").replace("\u2028", "\n").split("\n"):
                        seg_clean = " ".join(seg.split())
                        if seg_clean:
                            line_lens.append(len(seg_clean))
                    # Break on whitespace, slashes, soft breaks, and hyphens to gauge shortest unbreakable chunk
                    for tok in txt.replace("\u2028", " ").replace("-", "- ").replace("/", "/ ").split():
                        tok_clean = tok.strip("\xad")
                        if tok_clean:
                            words.append(len(tok_clean))
        col_max_lens.append(max(line_lens) if line_lens else (max(lens) if lens else 0))
        col_max_words.append(max(words) if words else 0)
        has_data.append(bool(lens))

    if not title_rows and not is_24 and num_cols >= 3:
        # Starved narrow columns vs bloated wide column: only expand starved data columns
        # and deduct the added width strictly from genuinely bloated column(s).
        tot_cur = min(max_table_width, max(sum(cur_widths), 1.0))
        scale_init = (max_table_width / sum(cur_widths)) if sum(cur_widths) > max_table_width + 0.5 else 1.0
        widths = [round(w * scale_init, 2) for w in cur_widths]
        total_added = 0.0
        bloated_indices = [
            c for c in range(num_cols)
            if widths[c] > max(tot_cur * 0.42, 120.0)
        ]
        if not bloated_indices:
            widest_i = max(range(num_cols), key=lambda i: widths[i])
            if widths[widest_i] > 100.0:
                bloated_indices = [widest_i]
        for c in range(num_cols):
            if c in bloated_indices or not has_data[c]:
                continue
            ml = col_max_lens[c]
            mw = col_max_words[c]
            if ml <= 11:
                need = min(56.0, round(max(19.0, ml * 5.2 + 10.0, mw * 5.5 + 10.0), 1))
                if need > widths[c] + 0.5:
                    total_added += (need - widths[c])
                    widths[c] = need
        if total_added > 0.5 and bloated_indices:
            bloated_sum = sum(widths[c] for c in bloated_indices)
            floor_b = 110.0 * len(bloated_indices)
            avail = max(0.0, bloated_sum - floor_b)
            deduct = min(total_added, avail)
            if deduct < total_added and deduct > 0:
                shrink_ratio = deduct / total_added
                for c in range(num_cols):
                    if c not in bloated_indices and widths[c] > cur_widths[c] * scale_init:
                        orig_w = cur_widths[c] * scale_init
                        widths[c] = round(orig_w + (widths[c] - orig_w) * shrink_ratio, 2)
                total_added = deduct
            for c in bloated_indices:
                share = total_added * (widths[c] / bloated_sum) if bloated_sum > 0 else 0.0
                widths[c] = round(widths[c] - share, 2)
            diff = round(tot_cur - sum(widths), 2)
            widths[bloated_indices[0]] = round(widths[bloated_indices[0]] + diff, 2)
            return widths

    if num_cols >= 3 and not has_data[0] and not has_data[-1] and any(has_data[1:-1]):
        inner_demands = []
        for c in range(1, num_cols - 1):
            mw = col_max_words[c]
            ml = col_max_lens[c]
            inner_demands.append(max(55.0, ml * 5.2 + 18.0, mw * 5.5 + 18.0))
        inner_sum = sum(inner_demands)
        flank_w = round(max(30.0, (max_table_width - inner_sum) / 2.0), 2)
        widths = [flank_w] + [round(x, 2) for x in inner_demands] + [flank_w]
        diff = round(max_table_width - sum(widths), 2)
        widths[0] = round(widths[0] + diff, 2)
        return widths

    title_min_w = 0.0
    for r in title_rows:
        t_txt = get_clean_text(get_cell(table, 0, r))
        if t_txt:
            title_min_w = max(title_min_w, len(t_txt) * 5.2 + 16.0)

    if num_cols == 2:
        ml0, mw0 = col_max_lens[0], col_max_words[0]
        ml1, mw1 = col_max_lens[1], col_max_words[1]
        w1 = max(55.0, ml1 * 5.2 + 16.0, mw1 * 5.5 + 16.0) if has_data[1] else 20.0
        if not has_data[0]:
            w0 = 20.0
        elif ml0 <= 4:
            w0 = max(24.0, ml0 * 5.2 + 12.0, mw0 * 5.5 + 12.0)
        elif ml0 <= 8:
            w0 = max(40.0, ml0 * 5.2 + 14.0, mw0 * 5.5 + 14.0)
        else:
            w0 = max(55.0, ml0 * 5.2 + 16.0, mw0 * 5.5 + 16.0)
        tot2 = max(w0 + w1, title_min_w)
        if tot2 > max_table_width:
            if ml0 <= 6:
                w0 = min(w0, max_table_width * 0.35)
                w1 = max_table_width - w0
            else:
                w1 = min(w1, max_table_width * 0.6)
                w0 = max_table_width - w1
        elif tot2 > w0 + w1:
            extra = tot2 - (w0 + w1)
            if ml0 <= 6:
                w1 += extra
            else:
                w0 += extra * 0.5
                w1 += extra * 0.5
        return [round(w0, 2), round(w1, 2)]

    demands = []
    floors = []
    for c in range(num_cols):
        mw = col_max_words[c]
        ml = col_max_lens[c]
        if not has_data[c]:
            demands.append(15.0)
            floors.append(12.0)
        elif ml <= 3:
            demands.append(max(24.0, mw * 5.5 + 12.0))
            floors.append(max(22.0, mw * 5.6 + 6.0))
        elif ml <= 8:
            demands.append(max(44.0, mw * 5.5 + 12.0))
            floors.append(max(24.0, min(mw, 6) * 5.8 + 6.0))
        elif ml <= 16:
            demands.append(max(58.0, mw * 5.5 + 14.0))
            floors.append(max(28.0, min(mw, 6) * 5.8 + 6.0))
        else:
            demands.append(max(72.0, ml * 5.0 + 16.0, mw * 5.5 + 16.0))
            floors.append(max(30.0, min(mw, 6) * 5.8 + 6.0))

    tot_d = sum(demands)
    target_w = min(max_table_width, max(tot_d, title_min_w))
    if tot_d > target_w and sum(floors) <= target_w:
        rem_w = target_w - sum(floors)
        excess = [max(0.0, d - fl) for d, fl in zip(demands, floors)]
        tot_ex = sum(excess)
        if tot_ex > 0:
            widths = [round(fl + rem_w * (ex / tot_ex), 2) for fl, ex in zip(floors, excess)]
        else:
            widths = [round(fl, 2) for fl in floors]
    else:
        scale = target_w / tot_d if tot_d > 0 else 1.0
        widths = [round(d * scale, 2) for d in demands]
    diff = round(target_w - sum(widths), 2)
    widest = max(range(num_cols), key=lambda i: widths[i])
    widths[widest] = round(widths[widest] + diff, 2)
    return widths


def balance_table(table, max_table_width=324.0):
    cols = [c for c in table if c.tag.endswith("Column")]
    rows = [r for r in table if r.tag.endswith("Row")]
    num_rows, num_cols = len(rows), len(cols)
    if num_rows <= 1 or num_cols <= 1:
        return False

    cur_widths = [float(c.attrib.get("SingleColumnWidth", 0)) for c in cols]
    is_imbal, title_rows, is_24 = detect_imbalance(table, num_rows, num_cols, cur_widths)

    changed = False
    if is_imbal:
        if title_rows:
            changed = merge_spanning_cells(table, title_rows, num_cols) or changed
        new_widths = compute_balanced_widths(table, num_rows, num_cols, title_rows, is_24, cur_widths, max_table_width)
        for col, w in zip(cols, new_widths):
            cur_w = float(col.attrib.get("SingleColumnWidth", 0))
            if abs(cur_w - w) > 0.05:
                col.set("SingleColumnWidth", str(w))
                changed = True
    else:
        tot_w = sum(cur_widths)
        if tot_w > max_table_width + 0.5:
            scale = max_table_width / tot_w
            scaled_widths = [round(w * scale, 2) for w in cur_widths]
            diff = round(max_table_width - sum(scaled_widths), 2)
            scaled_widths[0] = round(scaled_widths[0] + diff, 2)
            for col, w in zip(cols, scaled_widths):
                cur_w = float(col.attrib.get("SingleColumnWidth", 0))
                if abs(cur_w - w) > 0.05:
                    col.set("SingleColumnWidth", str(w))
                    changed = True

    final_widths = [float(c.attrib.get("SingleColumnWidth", 0)) for c in cols]
    for cell in table.iter():
        if cell.tag.endswith("Cell"):
            if cell.attrib.get("ClipContentToTextCell") != "false":
                cell.set("ClipContentToTextCell", "false")
                changed = True
            cname = cell.attrib.get("Name", "")
            col_w = 40.0
            if ":" in cname:
                try:
                    cidx = int(cname.split(":", 1)[0])
                    if 0 <= cidx < len(final_widths):
                        col_w = final_widths[cidx]
                except ValueError:
                    pass
            max_h_inset = 1.5 if col_w < 38.0 else 2.0
            min_h_inset = 1.5 if col_w >= 18.0 else 1.0
            for attr in ("TextLeftInset", "LeftInset", "TextRightInset", "RightInset",
                         "TextTopInset", "TopInset", "TextBottomInset", "BottomInset"):
                cur_val = cell.attrib.get(attr)
                is_h = "Left" in attr or "Right" in attr
                cap = max_h_inset if is_h else 2.0
                floor_v = min_h_inset if is_h else 1.0
                need_update = False
                if cur_val is None:
                    new_v = cap
                    need_update = True
                else:
                    try:
                        fv = float(cur_val)
                        if fv > cap + 1e-6:
                            new_v = cap
                            need_update = True
                        elif fv < floor_v - 1e-6:
                            new_v = floor_v
                            need_update = True
                    except ValueError:
                        new_v = cap
                        need_update = True
                if need_update:
                    cell.set(attr, str(int(new_v) if float(new_v).is_integer() else new_v))
                    changed = True

    for row in rows:
        if row.attrib.get("AutoGrow") != "true":
            row.set("AutoGrow", "true")
            changed = True

    return changed


def process_story_tables(root, max_table_width=324.0):
    changed = False
    for table in root.iter():
        if table.tag.endswith("Table"):
            if balance_table(table, max_table_width):
                changed = True
    return changed


def balance_idml_tables(idml_path, max_table_width=324.0):
    idml_path = str(idml_path)
    tmpd = tempfile.mkdtemp(prefix="idml_tbl_balance_")
    try:
        with zipfile.ZipFile(idml_path, "r") as z:
            names = z.namelist()
            z.extractall(tmpd)

        any_changed = False
        stories_dir = os.path.join(tmpd, "Stories")
        if os.path.isdir(stories_dir):
            for fn in os.listdir(stories_dir):
                if not fn.lower().endswith(".xml"):
                    continue
                fp = os.path.join(stories_dir, fn)
                try:
                    tree = ET.parse(fp)
                except ET.ParseError:
                    continue
                root = tree.getroot()
                if process_story_tables(root, max_table_width):
                    tree.write(fp, xml_declaration=True, encoding="UTF-8")
                    any_changed = True

        if any_changed:
            tmp_zip = os.path.join(tmpd, "repacked.idml")
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zout:
                first = "mimetype"
                if first in names:
                    zout.write(os.path.join(tmpd, first), first, compress_type=zipfile.ZIP_STORED)
                for nm in names:
                    if nm == first:
                        continue
                    fp = os.path.join(tmpd, nm)
                    if os.path.isfile(fp):
                        zout.write(fp, nm, compress_type=zipfile.ZIP_DEFLATED)
            shutil.move(tmp_zip, idml_path)
        return any_changed
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target = sys.argv[1]
        if os.path.isfile(target):
            res = balance_idml_tables(target)
            print(f"{target}: tables balanced={res}")
        elif os.path.isdir(target):
            for p in Path(target).glob("*.idml"):
                if not p.name.endswith(".tmp"):
                    res = balance_idml_tables(p)
                    print(f"{p.name}: tables balanced={res}")
    else:
        print("Usage: python table_column_balancer.py <idml_path_or_dir>")
