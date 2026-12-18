from __future__ import annotations

import os
import struct
import threading
from typing import Iterable, List

import numpy as np
from fastembed import TextEmbedding

MODEL_NAME = os.getenv("MEMBOX_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
EMBED_DIM = 384

_lock = threading.Lock()
_model: TextEmbedding | None = None


def get_model() -> TextEmbedding:
    """Lazy-load the ONNX embedding model once per process."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                _model = TextEmbedding(model_name=MODEL_NAME)
    return _model


def embed_texts(texts: Iterable[str]) -> List[np.ndarray]:
    """Return L2-normalized float32 embeddings."""
    items = list(texts)
    if not items:
        return []
    model = get_model()
    vectors: List[np.ndarray] = []
    for vec in model.embed(items):
        arr = np.asarray(vec, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        if norm > 0.0:
            arr = arr / norm
        vectors.append(arr)
    return vectors


def embed_text(text: str) -> np.ndarray:
    return embed_texts([text])[0]


def serialize_f32(vec: np.ndarray) -> bytes:
    """Pack a float32 vector into the binary format sqlite-vec expects."""
    arr = np.asarray(vec, dtype=np.float32)
    return struct.pack(f"{len(arr)}f", *arr.tolist())


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Compute cosine similarity between two L2-normalized vectors."""
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)