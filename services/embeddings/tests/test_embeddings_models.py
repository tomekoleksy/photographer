"""Testy z prawdziwym modelem open_clip. Pomijane domyślnie; wymagają extra `models` i wag.

Uruchomienie: `RUN_MODEL_TESTS=1 uv run pytest -m models` (po `uv sync --extra models`).
"""

import numpy as np
import pytest
from photo_embeddings.config import DEFAULT_MODEL
from photo_embeddings.encoder import OpenClipEncoder
from PIL import Image

pytestmark = pytest.mark.models


def test_openclip_encoder_shape_and_normalization() -> None:
    pytest.importorskip("open_clip")
    enc = OpenClipEncoder(DEFAULT_MODEL, device="cpu")
    images = [Image.new("RGB", (64, 48), (200, 30, 30)), Image.new("RGB", (32, 32), (10, 10, 240))]
    vectors = enc.encode(images)
    assert vectors.shape == (2, enc.dim)
    assert vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-3)
