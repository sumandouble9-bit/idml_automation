import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from gap_log import GapLogReader
from idml_paragraphs import IdmlParagraphExtractor
from vlm_matcher import VlmCaptionMatcher

STEP3_OUTPUT = os.path.join(REPO, "resize_images", "step3_output")
RESIZED_DIR = os.path.join(REPO, "final_output_files", "_resized")
OUTPUT_DIR = os.path.join(HERE, "output")


class Match:

    def __init__(self, label, text, score):
        self.label = label
        self.text = text
        self.score = score


class ImageParagraphClassifier:

    LABEL = "classify"

    def __init__(self, n_context=3, threshold=25.0, matcher=None):
        self.n_context = n_context
        self.threshold = threshold
        self.reader = GapLogReader(STEP3_OUTPUT, "_step3_log.txt")
        self.extractor = IdmlParagraphExtractor(n_context=n_context, resized_dir=RESIZED_DIR)
        self.matcher = matcher or VlmCaptionMatcher()

    def _resolve(self, book):
        """Resolve a book id/path to (idml_path, book_id); the Step 1 output IDML is used."""
        if os.path.isfile(book) and book.lower().endswith(".idml"):
            bid = os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
            return book, bid
        bid = os.path.splitext(os.path.basename(book))[0].replace("_injected", "")
        return os.path.join(STEP3_OUTPUT, bid, bid + ".idml"), bid

    def _matches(self, context):
        """Score the above/below paragraphs for one image; return Match list sorted best first."""
        labels, texts = [], []
        for i, t in enumerate(context.above):
            labels.append(f"ABOVE-{i + 1}")
            texts.append(t)
        for i, t in enumerate(context.below):
            labels.append(f"BELOW-{i + 1}")
            texts.append(t)
        scores = self.matcher.score(context.image_path, texts)
        matches = [Match(lbl, txt, sc) for lbl, txt, sc in zip(labels, texts, scores)]
        matches.sort(key=lambda m: m.score, reverse=True)
        return matches, getattr(self.matcher, "last_caption", "")

    def classify_book(self, book):
        """Classify every pushed image in one book and write the image-paragraph match report."""
        idml, bid = self._resolve(book)
        if not os.path.isfile(idml):
            print(f"[{self.LABEL}] no Step 3 IDML for {bid}: {idml}")
            return
        pushed = self.reader.read(bid)
        if not pushed:
            print(f"[{self.LABEL}] {bid}: no still-unfitting images in the Step 3 log "
                  f"(run step3_gap_fit first).")
            return
        contexts = self.extractor.extract(idml, bid)

        results = []
        for img in pushed:
            ctx = contexts.get(img.name)
            if ctx is None or not ctx.image_path or (not ctx.above and not ctx.below):
                results.append((img, ctx, None, ""))
                continue
            matches, caption = self._matches(ctx)
            results.append((img, ctx, matches, caption))

        book_out = os.path.join(OUTPUT_DIR, bid)
        os.makedirs(book_out, exist_ok=True)
        report = os.path.join(book_out, f"{bid}_image_paragraph_match.txt")
        self._write_report(report, bid, results)
        print(f"[{self.LABEL}] {bid}: {len(pushed)} pushed image(s) -> {report}")

    def _write_report(self, path, bid, results):
        """Write one block per image: best match, the matched 1-3 paragraphs, and all scored candidates."""
        with open(path, "w", encoding="utf-8") as f:
            f.write("=" * 120 + "\n")
            f.write(f"IMAGE <-> PARAGRAPH MATCH (VLM {self.matcher.model_id}) FOR: {bid}\n")
            f.write("=" * 120 + "\n")
            f.write("For each image that still does not fit its previous-page gap after Step 3 (Exceeds rows),\n")
            f.write(f"the {self.n_context} body paragraph(s) above and below it are matched to the image.\n")
            f.write("The model captions the image; score = cosine similarity (%) of that caption to each paragraph.\n")
            f.write("'Accuracy' = the best matching paragraph's score.\n")
            f.write(f"Matched paragraphs = those scoring >= {self.threshold:.0f}% (max 3).\n")
            f.write("=" * 120 + "\n\n")
            for img, ctx, matches, caption in results:
                head = f"{img.name}  (p.{img.page}, prevGap {img.prev_gap_pt:.0f}pt)"
                if matches is None:
                    reason = "image file not found" if (ctx is None or not ctx.image_path) else "no body paragraphs around it"
                    f.write(head + f"  -- SKIPPED ({reason})\n\n")
                    continue
                best = matches[0]
                matched = [m for m in matches if m.score >= self.threshold][:3] or [best]
                f.write(head + "\n")
                f.write(f"  image: {ctx.image_path}\n")
                f.write(f"  caption: \"{caption}\"\n")
                f.write(f"  ACCURACY: {best.score:.1f}%   BEST MATCH: {best.label}\n")
                f.write("  matched: " + ", ".join(f"{m.label} ({m.score:.1f}%)" for m in matched) + "\n")
                for m in matches:
                    f.write(f"    {m.label:<8} {m.score:6.1f}%  \"{self._clip(m.text)}\"\n")
                f.write("\n")

    @staticmethod
    def _clip(text, n=90):
        """Trim paragraph text for one-line display in the report."""
        text = text.strip()
        return text if len(text) <= n else text[:n - 3] + "..."

    def _targets(self, argv):
        """Resolve the requested book(s); no argument means every book folder in resize_images/output."""
        if argv:
            return argv
        if not os.path.isdir(STEP3_OUTPUT):
            return []
        return sorted(d for d in os.listdir(STEP3_OUTPUT) if os.path.isdir(os.path.join(STEP3_OUTPUT, d)))

    def run(self, argv=None):
        """Classify every requested book with per-book error isolation."""
        argv = argv if argv is not None else sys.argv[1:]
        targets = self._targets(argv)
        if not targets:
            print(f"[{self.LABEL}] no books found. Usage: python image_classifier/classify.py <book_id>")
            return
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        for book in targets:
            try:
                self.classify_book(book)
            except Exception as exc:
                print(f"[{self.LABEL}] ERROR on {book}: {exc}")


def main(argv=None):
    """Run the image-paragraph VLM classifier over the requested book(s)."""
    ImageParagraphClassifier().run(argv)


if __name__ == "__main__":
    main()
