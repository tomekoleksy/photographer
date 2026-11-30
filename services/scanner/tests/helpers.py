"""Pomocnicze fabryki obrazów i atrapa repozytorium (importowane przez testy jako `helpers`)."""

from __future__ import annotations

import random

from photo_core import PhotoRecord
from PIL import Image, ImageDraw


def base_image(seed: int = 7, size: tuple[int, int] = (640, 480)) -> Image.Image:
    """Deterministyczny obraz z kształtami (ma krawędzie, więc ma sensowny pHash i ostrość)."""
    rng = random.Random(seed)
    width, height = size
    img = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(img)
    for _ in range(40):
        color = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        x0 = rng.randrange(width - 1)
        y0 = rng.randrange(height - 1)
        x1 = rng.randrange(x0 + 1, width)
        y1 = rng.randrange(y0 + 1, height)
        if rng.random() < 0.5:
            draw.rectangle((x0, y0, x1, y1), fill=color)
        else:
            draw.ellipse((x0, y0, x1, y1), fill=color)
    return img


class FakeStore:
    """Atrapa repozytorium w pamięci: implementuje `PhotoStore` bez bazy."""

    def __init__(self) -> None:
        self.records: dict[str, PhotoRecord] = {}
        self.upserts = 0
        self._ids: dict[str, int] = {}

    def get_photo_by_path(self, path: str) -> PhotoRecord | None:
        return self.records.get(path)

    def upsert_photo(self, record: PhotoRecord) -> int:
        self.upserts += 1
        key = str(record.path)
        self.records[key] = record
        return self._ids.setdefault(key, len(self._ids) + 1)
