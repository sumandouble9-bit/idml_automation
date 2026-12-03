# Step 4 — live above-paragraph reflow to fit images (`step4_reflow_fit.py`)

Step 4 runs as a **live loop on the open InDesign document**: it scans for every image that currently
causes a previous-page gap and, for each one, moves the **paragraphs ABOVE the image** down below it —
**nearest-first** — until the image drops into the previous page's gap. It then **re-scans and
repeats**, because shifting paragraphs repaginates the book and can push other images into new gaps.

**No image is ever resized.** If moving the available above paragraphs does not make an image fit, it
is skipped and left at its **original size**.

It does **not** rely on the Step 3 / classifier log file, exactly because that list goes stale as
soon as the first image is shifted.

```
step1_resize -> step2_measure_prev_gap -> step3_gap_fit -> step4_reflow_fit
   (resize)         (measure gaps)          (fit/flow)       (live above-reflow loop: scan + move, repeat)
```

## How it works (each pass)

1. **Scan live** — `ReflowEngine.scan_gaps()` walks the open document and returns every anchored image
   whose previous page still has a real gap (≥ 20 pt) and whose block exceeds it, together with the
   body paragraphs **above** it (nearest-first).
2. **Reflow above, nearest-first** — move `ABOVE-1` below the image and check: if the image now fits
   its previous-page gap (or has dropped onto that page) → **stop, go to the next image**. If not,
   move `ABOVE-2`, check; then `ABOVE-3`, check.
3. **Skip if it still doesn't fit** — after the available above paragraphs, if the image still exceeds
   its gap it is **skipped and left at its original size** (never resized).
4. **Re-scan and repeat** — after a pass, it scans again. Images pushed into new gaps by the shifting
   are now picked up. It loops up to `max_passes` times, stopping early when no image still has a gap
   or no image improved in a pass (`max_attempts` per image guards against oscillation).

## Command

```bash
python resize_images/step4_reflow_fit.py <book_id>            # first 10 images, export IDML + PDF
python resize_images/step4_reflow_fit.py <book_id> all        # every image
python resize_images/step4_reflow_fit.py <book_id> limit=20   # a different cap
python resize_images/step4_reflow_fit.py <book_id> log        # no files, log only
```

Book ids may be all-numeric ISBNs; only the keywords `all`, `limit=N`, `log` are treated specially.

**Input:** `resize_images/step3_output/<book>/<book>.idml` (the Step 3 document). Neighbours and gaps
are read from the **live document**, not from any log.
**Output:** `resize_images/step4_output/<book>/` — the reflowed `<book>.idml`, `<book>.pdf`, and
`<book>_step4_log.txt`.

## Classes

| Class | Purpose |
|-------|---------|
| `Step4Config` | Min gap, above-context size, limit/export, `max_passes`/`max_attempts` |
| `GapImage` | One live gap image: name, file path, prev-page, gap, diff, and raw above neighbours |
| `ReflowEngine` | ExtendScript: `scan_gaps` (live gap + above-neighbour scan), `move`, `measure` |
| `Step4Runner` | The live loop: open, scan → move above nearest-first → re-scan, then export + log |
| `Step4Report` | Writes the Step 4 log |

## Notes / limitations

- Moving a paragraph **changes reading order**: the above paragraph that is moved ends up directly
  below the image.
- Needs **InDesign** (drives it over COM). No model is run and no image is resized, so Step 4 is fast.
- Some images cannot be made to fit (taller than any achievable gap, or too few above paragraphs to
  move); those are left exactly as Step 3 produced them.
