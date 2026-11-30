"""Generator syntetycznych obrazów testowych.

Deterministyczny (stałe ziarno), działa bez sieci i nie używa prawdziwych zdjęć.

Użycie z korzenia repo:
    uv run python tests/fixtures/make_images.py <katalog_docelowy>
"""

from __future__ import annotations

import argparse
import random
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SEED = 20240601
BASE_SIZE = (640, 480)

ORIGINAL = "original.jpg"
DUPLICATE = "duplicate_exact.jpg"
RESCALED = "rescaled_recompressed.jpg"
ANIMATED = "animated.gif"
UNIFORM = "uniform_gray.jpg"
BLURRED = "blurred.jpg"
EXIF_ORIENTATION = "exif_orientation6.jpg"
CORRUPT = "corrupt.jpg"

EXPECTED_FILES: tuple[str, ...] = (
    ORIGINAL,
    DUPLICATE,
    RESCALED,
    ANIMATED,
    UNIFORM,
    BLURRED,
    EXIF_ORIENTATION,
    CORRUPT,
)

EXIF_ORIENTATION_TAG = 0x0112
EXIF_ORIENTATION_ROTATE_90_CW = 6


def _base_image(rng: random.Random) -> Image.Image:
    """Losowe (ale deterministyczne) kolorowe kształty na czarnym tle."""
    width, height = BASE_SIZE
    img = Image.new("RGB", BASE_SIZE, (0, 0, 0))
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


def generate(out_dir: Path) -> list[Path]:
    """Tworzy komplet obrazów testowych w `out_dir` i zwraca ścieżki plików."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    base = _base_image(rng)

    original = out_dir / ORIGINAL
    base.save(original, "JPEG", quality=95)

    # Duplikat bajt-w-bajt (identyczny SHA-256).
    shutil.copyfile(original, out_dir / DUPLICATE)

    # Przeskalowana i rekompresowana kopia (podobny pHash, inny SHA-256).
    base.resize((320, 240), Image.Resampling.LANCZOS).save(out_dir / RESCALED, "JPEG", quality=60)

    # Animowany GIF z trzema klatkami.
    small = base.resize((320, 240), Image.Resampling.LANCZOS)
    frames = [
        small,
        small.point(lambda v: 255 - v),
        small.filter(ImageFilter.GaussianBlur(radius=3)),
    ]
    frames[0].save(
        out_dir / ANIMATED,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )

    # Obraz jednolity (praktycznie bez informacji).
    Image.new("RGB", BASE_SIZE, (128, 128, 128)).save(out_dir / UNIFORM, "JPEG", quality=95)

    # Mocno rozmyty obraz (brak ostrych krawędzi).
    base.filter(ImageFilter.GaussianBlur(radius=20)).save(out_dir / BLURRED, "JPEG", quality=90)

    # Obraz z tagiem EXIF Orientation=6 (piksele zapisane poziomo, po obrocie pionowo).
    exif = Image.Exif()
    exif[EXIF_ORIENTATION_TAG] = EXIF_ORIENTATION_ROTATE_90_CW
    base.save(out_dir / EXIF_ORIENTATION, "JPEG", quality=95, exif=exif.tobytes())

    # Celowo uszkodzony plik JPEG: losowe bajty bez nagłówka JPEG.
    data = rng.randbytes(4096)
    if data[:2] == b"\xff\xd8":
        data = b"\x00\x00" + data[2:]
    (out_dir / CORRUPT).write_bytes(data)

    return [out_dir / name for name in EXPECTED_FILES]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generuje syntetyczne obrazy testowe.")
    parser.add_argument("out_dir", type=Path, help="katalog docelowy")
    args = parser.parse_args(argv)
    paths = generate(args.out_dir)
    for path in paths:
        print(f"utworzono: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
