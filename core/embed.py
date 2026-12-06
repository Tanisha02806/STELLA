"""Turn text into vectors that capture meaning, using Gemini embeddings."""
import os

import numpy as np

DIM = 768  # gemini-embedding-001 can give 3072, but 768 is plenty and four times smaller
BATCH = 50
_client = None


def model_name() -> str:
    return os.getenv("STELLA_EMBED_MODEL", "gemini-embedding-001")


def _get_client():
    global _client
    if _client is None:
        from google import genai
        from google.genai import types

        # a stalled request must not hold up a reply for long
        _client = genai.Client(http_options=types.HttpOptions(timeout=8000))
    return _client


def embed(texts, query: bool = False) -> np.ndarray:
    """Return one unit-length vector per text, shape (len(texts), DIM). Raises if Gemini can't be reached.

    query=True is for a search question, False is for a fact being stored."""
    from google.genai import types

    texts = list(texts)
    if not texts:
        return np.zeros((0, DIM), dtype=np.float32)
    config = types.EmbedContentConfig(
        task_type="RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT",
        output_dimensionality=DIM,
    )
    rows = []
    for start in range(0, len(texts), BATCH):
        result = _get_client().models.embed_content(
            model=model_name(), contents=texts[start:start + BATCH], config=config
        )
        rows.extend(e.values for e in result.embeddings)
    vectors = np.array(rows, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms