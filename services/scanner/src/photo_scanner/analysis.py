"""Wyliczanie cech pojedynczego pliku: hashe, wymiary, animacja, statystyki, wskazówki pochodzenia.

Funkcje tylko czytają plik. Brak modeli AI.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

# Rejestracja otwieracza HEIC/HEIF w Pillow (wykonywana raz, przy imporcie modułu).
register_heif_opener()

HASH_CHUNK_BYTES = 1024 * 1024

# "WA" jako osobny token w nazwie (np. IMG-20240101-WA0001.jpg) albo słowo WhatsApp.
_WA_TOKEN_RE = re.compile(r"(?<![A-Za-z])WA\d*(?![A-Za-z])")
_WHATSAPP_RE = re.compile(r"whatsapp", re.IGNORECASE)

HINT_WHATSAPP = "WA"
HINT_NO_EXIF = "no_exif"


@dataclass(slots=True)
class FileFacts:
    """Wynik analizy jednego pliku. Pola opcjonalne są None, gdy etap się nie powiódł."""

    path: Path
    size_bytes: int
    mtime: datetime
    sha256: str | None = None
    phash: str | None = None
    dhash: str | None = None
    width: int | None = None
    height: int | None = None
    is_animated: bool = False
    brightness: float | None = None
    contrast: float | None = None
    sharpness: float | None = None
    origin_hints: list[str] = field(default_factory=list)


def mtime_from_stat(st: os.stat_result) -> datetime:
    """mtime jako datetime ze strefą UTC (wymagane przez kontrakt core)."""
    return datetime.fromtimestamp(st.st_mtime, tz=UTC)


def sha256_file(path: Path) -> str:
    """SHA-256 liczony strumieniowo, bez wczytywania całego pliku do pamięci."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def origin_hints_for(path: Path, has_exif: bool) -> list[str]:
    """Wskazówki pochodzenia: `WA` (plik z komunikatora) i `no_exif` (brak metadanych EXIF)."""
    hints: list[str] = []
    stem = path.stem
    if _WA_TOKEN_RE.search(stem) or _WHATSAPP_RE.search(stem):
        hints.append(HINT_WHATSAPP)
    if not has_exif:
        hints.append(HINT_NO_EXIF)
    return hints


def laplacian_variance(gray: np.ndarray) -> float:
    """Ostrość: wariancja odpowiedzi filtra Laplasjanu (jądro 4-sąsiedztwa)."""
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    g = gray.astype(np.float32, copy=False)
    lap = (
        -4.0 * g[1:-1, 1:-1]
        + g[:-2, 1:-1]
        + g[2:, 1:-1]
        + g[1:-1, :-2]
        + g[1:-1, 2:]
    )
    return float(lap.var())


def is_animated_image(img: Image.Image) -> bool:
    """True dla GIF/APNG/animowanego WebP z więcej niż jedną klatką.

    Inne formaty też miewają wiele obrazów (MPO z mapą głębi, HEIC, TIFF), ale to nie animacje.
    """
    return img.format in {"GIF", "PNG", "WEBP"} and getattr(img, "n_frames", 1) > 1


def analyze_image(path: Path, facts: FileFacts) -> None:
    """Uzupełnia `facts` o cechy obrazu. Rzuca wyjątek przy uszkodzonym pliku.

    Kolejność: odczyt EXIF przed normalizacją, potem `exif_transpose`, potem hashe i statystyki
    na obrazie już obróconym do właściwej orientacji.
    """
    with Image.open(path) as raw:
        measure_image(raw, path, facts).close()


def measure_image(raw: Image.Image, path: Path, facts: FileFacts) -> Image.Image:
    """Jak `analyze_image`, dla otwartego obrazu. Zwraca go w RGB i właściwej orientacji."""
    facts.is_animated = is_animated_image(raw)
    if facts.is_animated:
        raw.seek(0)
    has_exif = len(raw.getexif()) > 0
    facts.origin_hints = origin_hints_for(path, has_exif)
    raw.load()  # wymusza pełne dekodowanie: obcięty plik zgłosi błąd tutaj
    with ImageOps.exif_transpose(raw) as img:
        rgb = img.convert("RGB")
    facts.width, facts.height = rgb.size
    facts.phash = str(imagehash.phash(rgb))
    facts.dhash = str(imagehash.dhash(rgb))
    gray = np.asarray(rgb.convert("L"), dtype=np.float32)
    facts.brightness = float(gray.mean())
    facts.contrast = float(gray.std())
    facts.sharpness = laplacian_variance(gray)
    return rgb
