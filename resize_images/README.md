# 🔍 `resize_images/` — image fit pipeline (step 1 → step 4)

A four-step, InDesign-driven pipeline that takes the injected book IDML and makes every oversize
anchored image fit cleanly, so no image is pushed to the next page leaving a blank gap on the page
before it. Each step is a standalone script driven over COM (`win32com` + ExtendScript). Run them in
order; each step reads the previous step's output.

```
final_output_files/idml_files/<book>.idml
        │
        ▼  step 1  (first-guess resize of oversize images)
resize_images/output/<book>/<book>.idml
        │
        ▼  step 2  (measure the previous-page gaps — diagnostic log only)
resize_images/output/<book>/<book>_prev_page_gap_log.txt
        │
        ▼  step 3  (resize images within a ±13% band to fit their gap)
resize_images/step3_output/<book>/<book>.idml
        │
        ▼  step 4  (move ABOVE paragraphs to fit the rest — no resizing)
resize_images/step4_output/<book>/<book>.idml  +  <book>.pdf
```

> ℹ️ A "previous-page gap" is blank space at the bottom of page *N-1* left because a tall image was
> bumped to the top of page *N*. An image only counts when **it starts its own page** (no body text
> above it on that page) — a normal page's last line already leaves ~20 pt of harmless space.

---

## ▶️ Commands

All commands are run from the repo root with the virtualenv active, and **InDesign must be open**
(or launchable). A `<book_id>` is the ISBN, e.g. `9789361422768`. Omit the id to process every book
found for that step.

### Step 1 — first-guess resize
```powershell
python resize_images/step1_resize.py 9789361422768
```
Scales down oversize anchored images and re-centers them. Reads `final_output_files/idml_files/`,
writes `resize_images/output/<book>/<book>.idml`. No id = every IDML in the input folder.

### Step 2 — measure previous-page gaps (diagnostic)
```powershell
python resize_images/step2_measure_prev_gap.py 9789361422768
```
Measures, for each image bumped to the top of its page, the blank gap left on the previous page and
writes `resize_images/output/<book>/<book>_prev_page_gap_log.txt`. This is a measurement pass — it
does not change the document.

### Step 3 — gap-fit resize (±13% band)
```powershell
python resize_images/step3_gap_fit.py 9789361422768
```
Resizes each image that exceeds its previous-page gap by up to **±13 %** so it drops into that gap.
Reads `resize_images/output/<book>/`, writes `resize_images/step3_output/<book>/<book>.idml` plus a
post-resize gap log in the same format as step 2.

### Step 4 — paragraph reflow to fit (no resizing)
```powershell
python resize_images/step4_reflow_fit.py 9789361422768
```
For every image that **still** causes a previous-page gap, moves the paragraphs **above** the image
down below it — nearest-first (ABOVE-1 → 2 → 3) — until the image drops into the gap. No image is
ever resized; one that still will not fit is left at its original size. Reads
`resize_images/step3_output/<book>/`, writes `resize_images/step4_output/<book>/` (`<book>.idml`,
`<book>.pdf`, `<book>_step4_log.txt`). See **[README_step4.md](README_step4.md)** for the full detail.

Step 4 keywords (only step 4 takes these):

```powershell
python resize_images/step4_reflow_fit.py 9789361422768          # first 10 images, export IDML + PDF
python resize_images/step4_reflow_fit.py 9789361422768 all      # every image
python resize_images/step4_reflow_fit.py 9789361422768 limit=20 # a different cap
python resize_images/step4_reflow_fit.py 9789361422768 log      # no files, write the log only
```

---

## 🗂️ Inputs & outputs at a glance

| Step | Script | Reads | Writes |
|------|--------|-------|--------|
| 1 | `step1_resize.py` | `final_output_files/idml_files/<book>.idml` | `output/<book>/<book>.idml` |
| 2 | `step2_measure_prev_gap.py` | `output/<book>/` (else `idml_files/`) | `output/<book>/<book>_prev_page_gap_log.txt` |
| 3 | `step3_gap_fit.py` | `output/<book>/<book>.idml` | `step3_output/<book>/<book>.idml` + log |
| 4 | `step4_reflow_fit.py` | `step3_output/<book>/<book>.idml` | `step4_output/<book>/` (idml + pdf + log) |

---

## 🧩 Supporting modules

| File | Role |
|------|------|
| `indesign_jobs.py` | COM connect (with retry/relaunch), open / export IDML / export PDF / close |
| `geometry.py` | Frame / image geometry math shared by the resize steps |
| `sequential_cascade_resize.py` | Scales down oversize images and re-centers (`fit(CENTER_CONTENT)`) |
| `measure_gap_shrink.py` | Measures vertical gaps so cascading shrink targets the worst offenders first |
| `measure_image_frame.py` | Reads image frame geometry for diagnostics |

---

## 🧰 Troubleshooting

- **Stuck at "connecting to InDesign…"** — InDesign is launching cold (can take 30–90 s) or has a
  modal dialog open. Open InDesign manually, dismiss any recovery dialog, then re-run.
- **"no Step 3 IDML for <book>"** (step 4) — run step 3 for that book first; step 4 reads only from
  `step3_output/`.
- **An image with a visible gap is not picked up** — check its `top-of-page +Npt` value in the step 4
  log. A large number means body text sits above the image on its page, so the gap is not caused by
  the image. A real small gap under 20 pt can be caught by lowering `min_gap_pt` in `Step4Config`.
- **PDF export skipped** — the target `<book>.pdf` is open in a viewer; close it and re-run.
