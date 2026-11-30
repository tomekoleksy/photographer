from pathlib import Path

import pytest
from photo_embeddings.images import load_image
from PIL import Image


def test_load_image_applies_exif_orientation(tmp_path: Path) -> None:
    # Szerokość 40, wysokość 20, orientacja 6 (obrót o 90 stopni): po transpozycji 20 x 40.
    path = tmp_path / "rotated.jpg"
    img = Image.new("RGB", (40, 20), (255, 0, 0))
    exif = img.getexif()
    exif[0x0112] = 6
    img.save(path, exif=exif.tobytes())

    loaded = load_image(path)
    assert loaded.mode == "RGB"
    assert loaded.size == (20, 40)


def test_load_image_without_exif_keeps_size(tmp_path: Path) -> None:
    path = tmp_path / "plain.png"
    Image.new("RGBA", (30, 10), (0, 255, 0, 128)).save(path)
    loaded = load_image(path)
    assert loaded.mode == "RGB"
    assert loaded.size == (30, 10)


def test_load_image_returns_detached_copy(tmp_path: Path) -> None:
    path = tmp_path / "x.png"
    Image.new("RGB", (4, 4), (1, 2, 3)).save(path)
    loaded = load_image(path)
    path.unlink()  # obraz w pamięci musi przeżyć usunięcie pliku
    assert loaded.getpixel((0, 0)) == (1, 2, 3)


def test_load_image_raises_on_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"not an image at all")
    with pytest.raises(Exception):
        load_image(path)
