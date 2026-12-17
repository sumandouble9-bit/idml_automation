# `resize_images/` — Image Resize, Spacing, 300 DPI & Fit Pipeline

Post-workflow Adobe InDesign (`win32com` + ExtendScript) toolchain that takes finalized injected books from the main production workflow, resizes and balances anchored images by height bands and column width percentages, normalizes vertical spacing around single/captioned/side-by-side images, trims trailing blank pages from exported PDFs, measures side gaps, and retags linked images to **300 DPI** without resampling pixels.

---

## 🔄 Where It Fits in the Workflow

Run `resize_images/` **after** the main book pipeline finishes:

```text
1. python vertical_bottom_align.py                 # Optional vertical bottom-align pass
2. python run_book_pipeline.py                     # book_workflow: format -> normalize -> inject -> export
       │
       ▼  produces final_output_files/idml_files/<book>.idml
3. python resize_images/run_resize.py <book_id>    # Runs Step 1 -> Step 2 -> Step 3 (+ High Quality Display)
       │
       ├──▶ resize_images/output/<book>/<book>.idml          (resized, gap-fitted, 300 DPI Links/)
       ├──▶ resize_images/output/<book>/<book>.pdf           (exported + trailing blank pages trimmed)
       ├──▶ resize_images/output/<book>/<book>_step1_log.txt
       ├──▶ resize_images/output/<book>/<book>_dpi_log.txt
       └──▶ resize_images/step2_output/<book>/<book>_step2_width_log.txt
```

> **Prerequisites:** Run from the repository root (`D:\idml_automation`) with the virtual environment active. **Adobe InDesign must be installed/open** (COM scripts launch or attach automatically).

---

## ▶️ CLI Commands

Omit `<book_id>` to process all books found in that script's input directory.

### Recommended Main Pipeline (`run_resize.py`)
Runs **DisplayQuality → Step 1 → Step 2 → Step 3** over a single InDesign COM connection:

```powershell
python resize_images/run_resize.py 9789361422768
python resize_images/run_resize.py 9789361422768 18692    # multiple books
python resize_images/run_resize.py                        # all books in final_output_files/idml_files/
```

### Individual Steps

```powershell
# Step 1 only: band height resize + width boost + gap normalization + PDF export & blank-page trim
python resize_images/step1_resize.py 9789361422768

# Step 2 only: measure image widths & left/right column side gaps (read-only measurement log)
python resize_images/step2_width_log.py 9789361422768

# Step 3 only: retag linked images in output/<book>/ to 300 DPI (metadata only, pixels unchanged)
python resize_images/dpi_boost.py 9789361422768

# Set InDesign Default View to High Quality Display (persistent machine preference)
python resize_images/display_quality.py

# Standalone PDF utility: strip trailing empty pages from an exported PDF
python resize_images/trim_blank_pages.py resize_images/output/9789361422768/9789361422768.pdf
```

### Optional / Legacy Step 4 Reflow & Alternative Engine

```powershell
# Step 4 (requires resize_images/step3_output/<book>/<book>.idml): live above-paragraph reflow, no resizing
python resize_images/step4_reflow_fit.py 9789361422768           # first 10 images, export IDML + PDF
python resize_images/step4_reflow_fit.py 9789361422768 all       # all gap images
python resize_images/step4_reflow_fit.py 9789361422768 limit=20  # custom cap
python resize_images/step4_reflow_fit.py 9789361422768 log       # log only (no IDML/PDF export)

# Alternative standalone EPUB-to-IDML inject/place/refine engine (reads idml_input_files/ + epub_input_files/)
python resize_images/run_engine.py 9789361422768

# Sequential cascade resize (alternative height-cascade pass reading final_output_files/idml_files/)
python resize_images/sequential_cascade_resize.py 9789361422768
```

### Diagnostics (Read-Only)

```powershell
python resize_images/measure_gaps.py 9789361422768         # real rendered gaps (mm) -> gap_measure_output/
python resize_images/measure_image_frame.py 9789361422768  # image frame & previous-page gap report
python resize_images/measure_gap_shrink.py 9789361422768   # required shrink % for pushed images
python resize_images/inspect_anchor.py 9789361422768       # dump anchored-object settings & surrounding geometry
```

---

## ⚙️ Implemented Logic (How It Works)

### 1. Step 1 — Resize & Spacing (`step1_resize.py`)
Reads `final_output_files/idml_files/<book>.idml` (skipping `_injected.idml`, logo graphics matching `LEAF-BOUND`/`LOGO`, table-cell graphics, and non-anchored floating/master graphics) and runs six live ExtendScript passes in sequence:

1. **Caption-Aware Band Height Resize (`Step1BandResizer`):**
   - Computes `originH = imgH + capH` (where `capH` detects the caption paragraph via style `caption`/`fig`/`illus` or text prefixes `[Illustration`, `Illustration`, `Figure`, `Fig.`) and evaluates `pct = (originH / frameBoxH) * 100`.
   - For `30–40%` height images, enforces at least **15%** blank side gap on each side of the column (`colW * 0.70` max width) before band evaluation.
   - Applies height-band targets (preserving aspect ratio, centering content, minimum image height `36 pt`):

   | Height Band (% of Frame) | Action | Side-Gap Condition |
   |---|---|---|
   | `90–100%` | Shrink by **45%** | Always |
   | `80–90%` | Shrink by **45%** | Always |
   | `70–80%` | Shrink by **40%** | Always |
   | `60–70%` | Shrink by **35%** | Always |
   | `50–60%` | Shrink by **30%** | Always |
   | `40–50%` | Shrink by **35%** | Only when side gap `<= 10%` |
   | `35–40%` | Shrink **to 30%** of frame | Only when side gap `<= 10%` |
   | `30–35%` | **Grow to 40%** of frame | Always |
   | `25–30%` | **Grow to 30%** of frame | Always |
   | `20–25%` | **Grow to 25%** of frame | Always |
   | `< 20%` | Not resized | Deferred |

2. **Width Boost & Margin Shrink (`width_boost.py` / `WidthBoost`):**
   - Groups vertically overlapping images on the same page (side-by-side layouts count as one combined span).
   - If side gap `<= 10%` of column width, shrinks horizontally so each side gets **15%** blank gap.
   - If combined width is `< 20%` of column, leaves untouched; otherwise widens horizontally (`20–25% -> 45%`, `25–30% -> 40%`, `30–35% -> 45%`, `35–40% -> 50%`, `40–45% -> 55%`, `45–50% -> 50%`).

3. **Image & Paragraph Gap Passes:**
   - **`gap_normalizer.py` (`GapNormalizer`):** Sets paragraph → image (`2 mm`), image → caption (`1 mm`), and caption/image → next paragraph (`2 mm`).
   - **`table_gap_fit.py` (`TableGapFit`):** Adjusts side-by-side twin image-table spacing above and below to **3 mm** (up to `10` iterative passes).
   - **`caption_gap_fit.py` (`CaptionGapFit`):** Enforces `paragraph - 3 mm - image - 2 mm - caption - 3 mm - paragraph` (up to `12` passes).
   - **`body_gap_fit.py` (`BodyGapFit`):** Enforces `3 mm` above and below caption-less single anchored images (up to `12` passes).

4. **Reopen Export & Blank-Page Trimming (`trim_blank_pages.py`):**
   - Exports `resize_images/output/<book>/<book>.idml`, closes and freshly reopens it to stabilize composition, exports High Quality Print PDF, and trims trailing empty pages (pages with no image and no text inside the body area outside `EDGE_BAND_PT = 40 pt`). Mid-book and front-matter blank pages are preserved.

### 2. Step 2 — Width & Side-Gap Logging (`step2_width_log.py`)
Read-only measurement pass on `resize_images/output/<book>/<book>.idml`. Groups side-by-side images on the same vertical line and writes `resize_images/step2_output/<book>/<book>_step2_width_log.txt` reporting `IMAGE | PAGE NO. | WIDTH | LEFT GAP | RIGHT GAP` in both points and column percentages.

### 3. Step 3 — 300 DPI Retagging (`dpi_boost.py`)
Uses Pillow (`DpiBoost`) and `IdmlArchive` to copy every non-logo raster image into `resize_images/output/<book>/Links/` with resolution metadata set to **300 DPI** (no pixel resampling; JPEG saved at `quality=95`), rewrites `file:` link URIs across the IDML XML in place, and logs old vs. new DPI in `<book>_dpi_log.txt`.

### 4. View Preference (`display_quality.py`)
Sets InDesign's `defaultDisplaySettings = ViewDisplaySettings.HIGH_QUALITY` and `persistLocalSettings = true` so images preview sharply in the UI (does not alter exported PDFs or image data).

### 5. Optional / Legacy Step 4 & Alternative Engine
- **`step4_reflow_fit.py`** *(see [`README_step4.md`](README_step4.md))*: Reads `step3_output/<book>/<book>.idml`, scans live for remaining previous-page gaps (`>= 20 pt`), and moves `ABOVE-1/2/3` body paragraphs below the image without resizing (`max_passes=6`, `max_attempts=2`).
- **`run_engine.py`**: Self-contained alternative placement engine (`size_range.py`, `text_picture.py`, `first_guess.py`, `placement.py`, `refine.py`, `geometry.py`) that extracts images from `epub_input_files/` into `idml_input_files/`, avoids over-shrinking scanned text pictures (`TextPictureDetector`), pre-computes page fit heights, places images at `72 dpi`, resolves overset, and runs `GapRefiner`.

---

## 📁 Folder Summary

| File | Category | Role |
|---|---|---|
| `run_resize.py` | Main Pipeline | Orchestrates `DisplayQuality` + Step 1 + Step 2 + Step 3 over one InDesign COM session |
| `step1_resize.py` | Main Pipeline (Step 1) | Band height resize, caption detection, width rule, gap pass orchestration, IDML/PDF export & log |
| `width_boost.py` | Main Pipeline (Step 1) | Combined side-by-side width boost (`20–50%` bands) and near-margin shrink (`<= 10% -> 15%`) |
| `gap_normalizer.py` | Main Pipeline (Step 1) | Normalizes spacing around anchored images (`2 mm` / `1 mm` / `2 mm`) |
| `table_gap_fit.py` | Main Pipeline (Step 1) | Normalizes twin side-by-side image-table spacing to `3 mm` |
| `caption_gap_fit.py` | Main Pipeline (Step 1) | Enforces `3 mm / 2 mm / 3 mm` spacing on captioned images |
| `body_gap_fit.py` | Main Pipeline (Step 1) | Enforces `3 mm / 3 mm` spacing on caption-less single images |
| `trim_blank_pages.py` | Main Pipeline (Step 1) | Strips trailing blank pages from exported PDFs via PyMuPDF |
| `step2_width_log.py` | Main Pipeline (Step 2) | Logs placed image span widths and left/right margin gaps to `step2_output/` |
| `dpi_boost.py` | Main Pipeline (Step 3) | Retags non-logo images to 300 DPI in `output/<book>/Links/` and updates IDML link URIs |
| `display_quality.py` | View Setup | Enables persistent InDesign `HIGH_QUALITY` preview setting |
| `indesign_jobs.py` | Shared Infra | Resilient COM connect/retry, open IDML, export IDML/PDF, close document |
| `idml_archive.py` | Shared Infra | Zip unpack/repack context manager preserving IDML `mimetype` storage rules |
| `step4_reflow_fit.py` | Optional Stage 4 | Live above-paragraph reflow loop (`step3_output/` -> `step4_output/`, no resizing) |
| `run_engine.py` | Alt. Engine | End-to-end EPUB extract → size plan → place → overset reflow → `GapRefiner` audit |
| `size_range.py` | Alt. Engine | Computes `ImagePlan` min/max allowed heights using DPI and `TextPictureDetector` |
| `text_picture.py` | Alt. Engine | Heuristic PIL detector for scanned text-heavy figures |
| `first_guess.py` | Alt. Engine | Sequential page-budget pre-sizing planner (`FirstGuessPlacer`) |
| `placement.py` | Alt. Engine | Resizes images to 72 DPI and places them at `###Insert ... here###` markers |
| `refine.py` | Alt. Engine | Live InDesign post-placement `GapRefiner` loop (`keepImageCaptionTogether` + shrink-to-fit) |
| `geometry.py` | Alt. Engine | Page/frame height constants (`FRAME_HEIGHT_PT = 522.0`) and `mm_to_pt()` helper |
| `sequential_cascade_resize.py` | Alt. Resizer | Sequential document-order cascade shrink (`OVERSIZE_PCT = 55%`, `MIN_IMG_H_PT = 72 pt`) |
| `measure_gaps.py` | Diagnostics | Measures live rendered vertical gaps in `mm` -> `gap_measure_output/` |
| `measure_gap_shrink.py` | Diagnostics | Reports required shrink % for images pushed off previous pages |
| `measure_image_frame.py` | Diagnostics | Reports placed image frame bounds and previous-page gap statistics |
| `inspect_anchor.py` | Diagnostics | Dumps ExtendScript anchored-object settings and surrounding paragraph geometry |
| `README_step4.md` | Documentation | Detailed notes on Step 4 live above-paragraph reflow behavior and classes |

---

## 🧰 Troubleshooting

- **Stuck at `"connecting to InDesign..."`**: InDesign may be cold-starting (10–30+ s) or blocked by a recovery/missing-font modal dialog. Open InDesign manually, dismiss any dialog, then re-run.
- **PDF written as `<book>_new.pdf` (Step 1) or PDF export skipped (Step 4)**: `<book>.pdf` is locked open in a PDF viewer. Close the viewer and re-run.
- **`No IDML for <book>` in `run_resize.py` / `step1_resize.py`**: Run `python run_book_pipeline.py <book_id>` first so `final_output_files/idml_files/<book>.idml` exists.
- **Step 4 says `no Step 3 IDML for <book>`**: `step4_reflow_fit.py` reads exclusively from `resize_images/step3_output/<book>/<book>.idml`.
