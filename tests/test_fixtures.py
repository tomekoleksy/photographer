from pathlib import Path

import pytest
from fixtures.make_images import (
    ANIMATED,
    BLURRED,
    CORRUPT,
    DUPLICATE,
    EXIF_ORIENTATION,
    EXPECTED_FILES,
    ORIGINAL,
    RESCALED,
    UNIFORM,
    generate,
)
from PIL import Image, ImageFilter, ImageStat


def test_generator_creates_expected_files(tmp_path: Path) -> None:
    out = tmp_path / "imgs"
    paths = generate(out)

    assert {p.name for p in paths} == set(EXPECTED_FILES)
    for path in paths:
        assert path.is_file()
        assert path.stat().st_size > 0


def test_duplicate_is_byte_identical(tmp_path: Path) -> None:
    generate(tmp_path)
    assert (tmp_path / ORIGINAL).read_bytes() == (tmp_path / DUPLICATE).read_bytes()


def test_rescaled_copy_has_smaller_dimensions(tmp_path: Path) -> None:
    generate(tmp_path)
    with Image.open(tmp_path / ORIGINAL) as orig, Image.open(tmp_path / RESCALED) as small:
        assert small.size == (orig.width // 2, orig.height // 2)


def test_animated_gif_has_at_least_two_frames(tmp_path: Path) -> None:
    generate(tmp_path)
    with Image.open(tmp_path / ANIMATED) as gif:
        assert gif.is_animated
        assert gif.n_frames >= 2


def test_uniform_image_has_single_color(tmp_path: Path) -> None:
    generate(tmp_path)
    with Image.open(tmp_path / UNIFORM) as img:
        extrema = img.convert("RGB").getextrema()
        assert all(lo == hi for lo, hi in extrema)


def test_blurred_image_has_lower_contrast_detail(tmp_path: Path) -> None:
    generate(tmp_path)
    with Image.open(tmp_path / ORIGINAL) as orig, Image.open(tmp_path / BLURRED) as blur:
        orig_std = ImageStat.Stat(orig.convert("L").filter(ImageFilter.FIND_EDGES)).stddev[0]
        blur_std = ImageStat.Stat(blur.convert("L").filter(ImageFilter.FIND_EDGES)).stddev[0]
        assert blur_std < orig_std


def test_exif_orientation_tag_is_6(tmp_path: Path) -> None:
    generate(tmp_path)
    with Image.open(tmp_path / EXIF_ORIENTATION) as img:
        assert img.getexif().get(0x0112) == 6


def test_corrupt_file_cannot_be_decoded(tmp_path: Path) -> None:
    generate(tmp_path)
    with pytest.raises((OSError, SyntaxError, ValueError)):
        with Image.open(tmp_path / CORRUPT) as img:
            img.load()


def test_generator_is_deterministic(tmp_path: Path) -> None:
    first = generate(tmp_path / "a")
    second = generate(tmp_path / "b")
    for p1, p2 in zip(first, second, strict=True):
        assert p1.read_bytes() == p2.read_bytes(), p1.name
