EMBED_MODEL = "all-MiniLM-L6-v2"


class CaptionMatcher:

    def __init__(self, embed_model=EMBED_MODEL):
        self.embed_model = embed_model
        self.model_id = "caption-matcher"
        self.last_caption = ""
        self._embedder = None

    def _load_embedder(self):
        """Load the sentence embedder once."""
        if self._embedder is None:
            from sentence_transformers import SentenceTransformer
            self._embedder = SentenceTransformer(self.embed_model)

    def load(self):
        """Load the image captioner (subclasses implement; must be idempotent)."""
        raise NotImplementedError

    def caption(self, image_path):
        """Return a text caption describing the image (subclasses implement)."""
        raise NotImplementedError

    def score(self, image_path, texts):
        """Caption the image, then return cosine similarity (0-100) of the caption to each text."""
        if not texts:
            return []
        self.load()
        self._load_embedder()
        from sentence_transformers import util
        self.last_caption = self.caption(image_path)
        emb = self._embedder.encode([self.last_caption] + list(texts),
                                    convert_to_tensor=True, normalize_embeddings=True)
        sims = util.cos_sim(emb[0:1], emb[1:])[0]
        return [max(0.0, float(s)) * 100.0 for s in sims]
