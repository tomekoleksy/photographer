from pathlib import Path

import pytest
from photo_core import PathOutsideLibraryError, check_rel_path, resolve_in_library, to_relative


@pytest.mark.parametrize(
    "bad", ["", ".", "/etc/passwd", "../x.jpg", "a/../../x.jpg", "a/..", "a//b.jpg", "./a", "a\0b"]
)
def test_check_rel_path_rejects(bad: str) -> None:
    with pytest.raises(PathOutsideLibraryError):
        check_rel_path(bad)


def test_roundtrip_keeps_names_exactly(tmp_path: Path) -> None:
    for name in ("2024/Święta u mamy/IMG 1.HEIC", "2024/S\u0301nieg.jpg", "a..b/..c.jpg"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        rel = to_relative(tmp_path, target)
        assert rel == name
        assert resolve_in_library(tmp_path, rel) == Path(tmp_path).resolve() / name


def test_to_relative_rejects_outside(tmp_path: Path) -> None:
    with pytest.raises(PathOutsideLibraryError):
        to_relative(tmp_path / "lib", tmp_path / "library2" / "a.jpg")


def test_resolve_rejects_symlink_leaving_library(tmp_path: Path) -> None:
    (tmp_path / "lib").mkdir()
    (tmp_path / "poza").mkdir()
    (tmp_path / "lib" / "link").symlink_to(tmp_path / "poza")
    with pytest.raises(PathOutsideLibraryError):
        resolve_in_library(tmp_path / "lib", "link/a.jpg")
