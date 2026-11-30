"""Interfejs encodera obrazów i implementacja oparta o open_clip.

Wektory są normalizowane do długości 1 (L2), więc podobieństwo kosinusowe to iloczyn skalarny.
Biblioteki ML (`torch`, `open_clip`) są importowane leniwie; bez extra `models` moduł się
importuje, ale próba utworzenia encodera kończy się czytelnym błędem.
"""

from collections.abc import Sequence
from typing import Protocol

import numpy as np
from PIL import Image

from photo_embeddings.config import DEFAULT_MODEL

OPENCLIP_PREFIX = "openclip:"
INSTALL_HINT = "Brak bibliotek modeli. Zainstaluj extra: `uv sync --extra models`."


class ImageEncoder(Protocol):
    """Kontrakt encodera: `encode` zwraca macierz (len(images), dim), wiersze L2-znormalizowane."""

    @property
    def model_name(self) -> str: ...

    @property
    def dim(self) -> int: ...

    def encode(self, images: Sequence[Image.Image]) -> np.ndarray: ...


def check_output(vectors: np.ndarray, n_images: int, dim: int) -> np.ndarray:
    """Waliduje kształt wyniku encodera. Rzuca `ValueError`, gdy się nie zgadza."""
    if vectors.shape != (n_images, dim):
        raise ValueError(f"encoder zwrócił kształt {vectors.shape}, oczekiwano ({n_images}, {dim})")
    return vectors.astype(np.float32, copy=False)


def select_device(preference: str) -> str:
    """Wybiera urządzenie: `mps` gdy dostępne (Apple Silicon), w przeciwnym razie `cpu`.

    `preference="cpu"` wymusza CPU. `preference="mps"` bez dostępnego MPS daje ostrzeżenie
    i fallback na CPU. Importuje torch leniwie.
    """
    if preference == "cpu":
        return "cpu"
    try:
        import torch
    except ImportError:
        return "cpu"
    if torch.backends.mps.is_available():
        return "mps"
    if preference == "mps":
        import logging

        logging.getLogger(__name__).warning("MPS niedostępne, używam CPU")
    return "cpu"


class OpenClipEncoder:
    """Encoder obrazów CLIP/SigLIP z `open_clip`. Nazwa modelu: `openclip:<arch>/<pretrained>`."""

    def __init__(self, model_name: str = DEFAULT_MODEL, device: str = "auto") -> None:
        if not model_name.startswith(OPENCLIP_PREFIX):
            raise ValueError(f"oczekiwano nazwy z prefiksem {OPENCLIP_PREFIX!r}: {model_name}")
        arch, sep, pretrained = model_name.removeprefix(OPENCLIP_PREFIX).partition("/")
        if not sep or not arch or not pretrained:
            raise ValueError(
                f"nazwa modelu musi mieć postać openclip:<arch>/<pretrained>: {model_name}"
            )
        try:
            import open_clip
            import torch
        except ImportError as exc:
            raise RuntimeError(INSTALL_HINT) from exc

        self._model_name = model_name
        self._device = select_device(device)
        self._torch = torch
        self._model, _, self._preprocess = open_clip.create_model_and_transforms(
            arch, pretrained=pretrained, device=self._device
        )
        self._model.eval()
        self._dim = int(self._model.visual.output_dim)

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def device(self) -> str:
        return self._device

    def encode(self, images: Sequence[Image.Image]) -> np.ndarray:
        torch = self._torch
        batch = torch.stack([self._preprocess(img.convert("RGB")) for img in images])
        with torch.inference_mode():
            feats = self._model.encode_image(batch.to(self._device))
            feats = feats / feats.norm(dim=-1, keepdim=True)
        vectors = feats.float().cpu().numpy()
        return check_output(vectors, len(images), self._dim)


def create_encoder(model_name: str, device: str = "auto") -> ImageEncoder:
    """Fabryka po prefiksie nazwy modelu. Obecnie obsługiwany tylko `openclip:`."""
    if model_name.startswith(OPENCLIP_PREFIX):
        return OpenClipEncoder(model_name, device=device)
    raise ValueError(f"nieznany model: {model_name} (oczekiwano prefiksu {OPENCLIP_PREFIX!r})")
