# image_classifier

Finds, for every image that **still does not fit its previous-page gap after Step 3**, the body
paragraph(s) it belongs to, and gives a **match accuracy %** against the 1–3 paragraphs above and
below it (fig captions excluded).

It does **not** use InDesign — it reads the Step 3 outputs and the IDML directly.

---

## Where it sits in the pipeline

```
step1_resize.py  ->  step2_measure_prev_gap.py  ->  step3_gap_fit.py  ->  image_classifier/classify.py
   (resize)              (measure gaps)              (fit/flow images)       (match image <-> paragraphs)
```

It depends on Step 3 having run, because it reads the Step 3 remaining-gap log and the Step 3 IDML.

---

## What it does (per book)

1. **Pick the images** — read `resize_images/step3_output/<book>/<book>_step3_log.txt` and keep only
   the rows marked **"Exceeds"** (the images that don't fit their previous-page gap). Fitting images
   are ignored.
2. **Get the paragraphs** — parse `resize_images/step3_output/<book>/<book>.idml`. Paragraphs are
   split on `<Br/>` (one IDML style-range can hold many paragraphs) and the image anchor is its own
   unit. For each image, take up to **3 real body paragraphs above and below** it, skipping fig
   captions, chapter headings, tables of contents and index text.
3. **Caption the image** — a vision-language model (Qwen2-VL) describes the picture in detail,
   including any words, titles or labels written inside the illustration.
4. **Match** — a sentence-embedding model compares that caption to each paragraph; cosine similarity
   becomes the **match % (0–100)**. The paragraphs are ranked; the best one is the image's "accuracy".
5. **Write the report** — one block per image with the caption, the best match, the matched 1–3
   paragraphs (score ≥ threshold), and all scored candidates.

---

## Command

```bash
python image_classifier/classify.py <book_id>      # e.g. 9789361422768
python image_classifier/classify.py                # every book in resize_images/step3_output/
python image_classifier/classify.py path/to/book.idml
```

**Output:** `image_classifier/output/<book>/<book>_image_paragraph_match.txt`

---

## Models used

| Role | Model | Notes |
|------|-------|-------|
| Image caption | `Qwen/Qwen2-VL-2B-Instruct` | Vision-language model; describes the scene and reads text/labels inside the illustration |
| Text similarity | `all-MiniLM-L6-v2` (sentence-transformers) | Caption ↔ paragraph cosine similarity |

Models download on first run to the Hugging Face cache (`~/.cache/huggingface`). Runs on **CPU**
(no GPU required). Expect **~34 s per image** on CPU for the VLM caption.

---

## Dependencies

Installed in the project venv:

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install transformers sentence-transformers qwen-vl-utils accelerate pillow
```

- `torch`, `torchvision` (CPU build)
- `transformers` — runs Qwen2-VL
- `qwen-vl-utils` — Qwen2-VL image pre-processing
- `accelerate` — model loading
- `sentence-transformers` — the text embedder
- `pillow` — image loading
- `numpy` — already present

---

## Files and classes

| File | Classes | Purpose |
|------|---------|---------|
| `classify.py` | `ImageParagraphClassifier`, `Match`, `main()` | Orchestrates the whole step and writes the report |
| `gap_log.py` | `GapLogReader`, `PushedImage` | Reads the Step 3 log, keeps only non-fitting ("Exceeds") images |
| `idml_paragraphs.py` | `IdmlParagraphExtractor`, `Paragraph`, `ImageContext` | Parses the IDML, returns the body paragraphs above/below each image + the image file path |
| `base_matcher.py` | `CaptionMatcher` | Base class: caption -> embed caption + paragraphs -> cosine similarity % |
| `vlm_matcher.py` | `VlmCaptionMatcher` | Captions the image with Qwen2-VL, then scores it against the paragraphs |

---

## Inputs

- `resize_images/step3_output/<book>/<book>_step3_log.txt` — the non-fitting images (Step 3)
- `resize_images/step3_output/<book>/<book>.idml` — for the surrounding paragraphs
- Image files — resolved from each image's `LinkResourceURI` in the IDML, with a fallback to
  `final_output_files/_resized/<book>/<name>`

## Output format

```
image008.jpg  (p.32, prevGap 201pt)
  image: <path to the image file>
  caption: "<Qwen2-VL description of the picture>"
  ACCURACY: 31.4%   BEST MATCH: BELOW-1
  matched: BELOW-1 (31.4%)
    BELOW-1    31.4%  "<paragraph text ...>"
    ABOVE-1     9.0%  "<paragraph text ...>"
    ...
```

- **ACCURACY** = the best matching paragraph's score.
- **matched** = paragraphs scoring ≥ the threshold (default 25%), up to 3.
- **ABOVE-n / BELOW-n** = n-th paragraph above / below the image (1 = nearest).

---

## Configuration (`ImageParagraphClassifier.__init__`)

| Setting | Default | Meaning |
|---------|---------|---------|
| `n_context` | 3 | How many paragraphs above and below to consider |
| `threshold` | 25.0 | Minimum % to count a paragraph as a match |
| `matcher` | `VlmCaptionMatcher()` | The Qwen2-VL captioner + embedder |

---

## Known limitations

- **CPU only** here — Qwen2-VL takes ~34 s per image, so a full book (~45 images) is ~25-30 min
  (the model downloads once, ~4.5 GB, then is cached).
- The match % is a **caption-to-paragraph** similarity, not a direct image-to-text score, so it
  depends on the caption naming the same things the paragraph does; it ranks the neighbours well but
  the absolute % stays modest for abstract or symbolic illustrations.
