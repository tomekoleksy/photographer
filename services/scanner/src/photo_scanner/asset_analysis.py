"""Analiza jednego pliku zasobu. Działa w osobnym procesie, tylko czyta bibliotekę.

Zdjęcie jest czytane z NAS-a raz: z tych samych bajtów powstają hasze, cechy i miniatura.
"""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rawpy
from photo_core import AssetFile, FileRole
from PIL import Image, ImageOps

from photo_scanner.analysis import HINT_NO_EXIF, FileFacts, measure_image, mtime_from_stat

THUMB_SIZE = 512
MAX_ERROR_LENGTH = 500
_CHUNK = 1024 * 1024
_IMAGE_ROLES = frozenset({FileRole.JPEG, FileRole.HEIC, FileRole.IMAGE, FileRole.RAW})

# Segmenty JPEG z tagami. EXIF (też w APP1) celowo zostaje: inna data lub GPS to inna treść.
_XMP_HEADERS = (b"http://ns.adobe.com/xap/1.0/\0", b"http://ns.adobe.com/xmp/extension/\0")
_IPTC_HEADER = b"Photoshop 3.0\0"


class FileChangedError(OSError):
    """Plik zmienił się w trakcie czytania, np. trwa kopiowanie na NAS."""


@dataclass(frozen=True, slots=True)
class FileJob:
    root: Path
    rel_path: str
    role: FileRole
    thumb_dir: Path


def error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:MAX_ERROR_LENGTH]


def jpeg_content_hash(data: bytes) -> str | None:
    """SHA-256 pliku JPEG bez segmentów XMP i IPTC. `None`, gdy nie da się go przejść.

    Usuwa wyłącznie tagi, więc piksele, EXIF i profil koloru nadal muszą być identyczne.
    """
    if data[:2] != b"\xff\xd8":
        return None
    view = memoryview(data)
    digest = hashlib.sha256(view[:2])
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker == 0xFF:  # bajt wypełnienia
            pos += 1
            continue
        if marker == 0xDA:  # początek danych obrazu: reszta bez zmian
            digest.update(view[pos:])
            return digest.hexdigest()
        end = pos + 2 + int.from_bytes(view[pos + 2 : pos + 4], "big")
        body = data[pos + 4 : min(end, pos + 4 + 40)]
        is_tags = (marker == 0xE1 and body.startswith(_XMP_HEADERS)) or (
            marker == 0xED and body.startswith(_IPTC_HEADER)
        )
        if not is_tags:
            digest.update(view[pos:end])
        pos = end
    return None


def open_image(data: bytes, role: FileRole) -> Image.Image:
    """Otwiera obraz; dla RAW bierze podgląd zapisany przez aparat, bez wywoływania."""
    if role is not FileRole.RAW:
        return Image.open(io.BytesIO(data))
    with rawpy.imread(io.BytesIO(data)) as raw:
        thumb = raw.extract_thumb()
        flip = raw.sizes.flip
    if thumb.format == rawpy.ThumbFormat.JPEG:
        img = Image.open(io.BytesIO(thumb.data))
        if img.getexif().get(0x0112):
            return img  # orientację uwzględni exif_transpose
    else:
        img = Image.fromarray(np.asarray(thumb.data))
    rotate = {
        3: Image.Transpose.ROTATE_180,
        5: Image.Transpose.ROTATE_90,
        6: Image.Transpose.ROTATE_270,
    }.get(flip)
    return img.transpose(rotate) if rotate is not None else img


def raw_size(data: bytes, *, portrait: bool) -> tuple[int, int]:
    """Rozmiar pełnego zdjęcia RAW (podgląd bywa dużo mniejszy), w orientacji podglądu."""
    with rawpy.imread(io.BytesIO(data)) as raw:
        short, long = sorted((raw.sizes.width, raw.sizes.height))
    return (short, long) if portrait else (long, short)


def thumb_path(thumb_dir: Path, sha256: str) -> Path:
    return thumb_dir / sha256[:2] / f"{sha256}.jpg"


def save_thumb(rgb: Image.Image, target: Path) -> None:
    """Zapis przez plik tymczasowy: przerwany skan nie zostawi uciętej miniatury."""
    target.parent.mkdir(parents=True, exist_ok=True)
    small = ImageOps.contain(rgb, (THUMB_SIZE, THUMB_SIZE)) if max(rgb.size) > THUMB_SIZE else rgb
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as tmp:
        try:
            small.save(tmp, "JPEG", quality=85)
            tmp.close()
            os.replace(tmp.name, target)
        except BaseException:
            os.unlink(tmp.name)
            raise


def _read(path: Path, keep: bool) -> tuple[bytes, str, os.stat_result]:
    """Zawartość (tylko gdy `keep`), SHA-256 i stat. Odrzuca plik zmieniony w trakcie."""
    with path.open("rb") as handle:
        before = os.fstat(handle.fileno())
        if keep:
            data = handle.read()
            sha = hashlib.sha256(data).hexdigest()
            size = len(data)
        else:
            data, digest, size = b"", hashlib.sha256(), 0
            while chunk := handle.read(_CHUNK):
                digest.update(chunk)
                size += len(chunk)
            sha = digest.hexdigest()
        after = path.stat()
    if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns) or (
        size != after.st_size
    ):
        raise FileChangedError("plik zmienił się w trakcie czytania")
    return data, sha, after


def analyze_file(job: FileJob) -> AssetFile | str:
    """Rekord pliku albo opis błędu, gdy pliku nie dało się przeczytać.

    Plik przeczytany, ale niedekodowalny, ma hasze i wypełnione `error`.
    """
    path = job.root / job.rel_path
    is_image = job.role in _IMAGE_ROLES
    try:
        data, sha, stat = _read(path, keep=is_image)
    except OSError as exc:
        return error_text(exc)

    facts = FileFacts(path=path, size_bytes=stat.st_size, mtime=mtime_from_stat(stat))
    content_hash = (jpeg_content_hash(data) if job.role is FileRole.JPEG else None) or sha
    error: str | None = None
    if is_image:
        try:
            with open_image(data, job.role) as img:
                rgb = measure_image(img, path, facts)
            if job.role is FileRole.RAW:
                facts.width, facts.height = raw_size(data, portrait=rgb.height > rgb.width)
        except Exception as exc:  # zły plik nie może przerwać skanu
            error = error_text(exc)
            facts = FileFacts(path=path, size_bytes=facts.size_bytes, mtime=facts.mtime)
        else:
            target = thumb_path(job.thumb_dir, sha)
            try:
                if not target.exists():
                    save_thumb(rgb, target)
            except OSError as exc:  # np. pełny dysk Maca: to nie wina zdjęcia, ponów później
                return error_text(exc)
    if job.role is FileRole.RAW:
        # Podgląd nie musi mieć EXIF-u, choć sam RAW go ma.
        facts.origin_hints = [h for h in facts.origin_hints if h != HINT_NO_EXIF]
    return AssetFile(
        rel_path=job.rel_path,
        role=job.role,
        size_bytes=facts.size_bytes,
        mtime=facts.mtime,
        sha256=sha,
        content_hash=content_hash,
        phash=facts.phash,
        dhash=facts.dhash,
        width=facts.width,
        height=facts.height,
        is_animated=facts.is_animated,
        brightness=facts.brightness,
        contrast=facts.contrast,
        sharpness=facts.sharpness,
        origin_hints=facts.origin_hints,
        error=error,
    )
