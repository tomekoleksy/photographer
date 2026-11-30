"""Atrapa encodera do testów i dry-runów bez wag modelu.

Wektor jest deterministyczny i zależy wyłącznie od bajtów obrazu (hash SHA-256 jako ziarno
generatora), więc ten sam obraz zawsze daje ten sam, L2-znormalizowany wektor.
"""

import hashlib
from collections.abc import Sequence

import numpy as np
from PIL import Image


class FakeEncoder:
    def __init__(self, model_name: str = "fake:hash-v1", dim: int = 16) -> None:
        if dim < 1:
            raise ValueError("dim musi być >= 1")
        self._model_name = model_name
        self._dim = dim

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dim(self) -> int:
        return self._dim

    def encode(self, images: Sequence[Image.Image]) -> np.ndarray:
        rows = [self._vector_for(img) for img in images]
        if not rows:
            return np.zeros((0, self._dim), dtype=np.float32)
        return np.stack(rows).astype(np.float32)

    def _vector_for(self, img: Image.Image) -> np.ndarray:
        digest = hashlib.sha256(img.convert("RGB").tobytes()).digest()
        seed = int.from_bytes(digest[:8], "little")
        vec = np.random.default_rng(seed).standard_normal(self._dim)
        return (vec / np.linalg.norm(vec)).astype(np.float32)
