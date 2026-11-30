"""Ładowanie obrazów do encodera: EXIF transpose, RGB, pełne wczytanie pliku."""

from pathlib import Path

from PIL import Image, ImageOps


def load_image(path: str | Path) -> Image.Image:
    """Otwiera obraz, stosuje orientację z EXIF i zwraca RGB niezależny od pliku.

    Dla GIF-ów zwracana jest pierwsza klatka. Rzuca wyjątek dla uszkodzonego lub brakującego
    pliku; obsługę (log i pominięcie) robi warstwa serwisu.
    """
    with Image.open(path) as src:
        src.load()
        image = ImageOps.exif_transpose(src).convert("RGB")
    return image
