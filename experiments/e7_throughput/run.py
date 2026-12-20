# /// script
# requires-python = ">=3.12"
# dependencies = ["imagehash>=4.3.2", "pillow>=12", "pillow-heif>=1.1", "rawpy>=0.24"]
# ///
"""E7: czy Mac może analizować zdjęcia czytane z NAS-a (decyzja D10).

    uv run experiments/e7_throughput/run.py /Volumes/photo/<folder-testowy>

Tylko czyta wskazany folder. Pliki kopiuje do katalogu tymczasowego na Macu, mierząc sam odczyt,
a potem mierzy dekodowanie z dysku lokalnego. Kopie są usuwane na końcu. Nie wypisuje nazw zdjęć.

Uruchamiaj raz: przy drugim przebiegu macOS może oddać pliki z pamięci i zawyżyć wynik odczytu.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

KINDS = {
    ".jpg": "JPEG", ".jpeg": "JPEG", ".heic": "HEIC", ".heif": "HEIC",
    ".raf": "RAW", ".dng": "RAW", ".png": "inne", ".gif": "inne", ".webp": "inne",
}  # fmt: skip
SKIP_DIRS = {"@eaDir", "#recycle", "_kosz"}
MB = 1_000_000


def find_photos(root: Path) -> list[Path]:
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            if not name.startswith("._") and Path(name).suffix.lower() in KINDS:
                found.append(Path(folder) / name)
    return found


def fs_type(path: Path) -> str:
    """Typ systemu plików z `mount` (macOS); smbfs oznacza udział sieciowy."""
    best = ("", "nieznany")
    out = subprocess.run(["mount"], capture_output=True, text=True, check=False).stdout
    for line in out.splitlines():
        _, _, rest = line.partition(" on ")
        point, _, options = rest.rpartition(" (")
        inside = point == "/" or path == Path(point) or Path(point) in path.parents
        if inside and len(point) > len(best[0]):
            best = (point, options.split(",")[0].rstrip(")"))
    return best[1]


def copy_one(job: tuple[Path, Path]) -> tuple[int, str | None]:
    """Czyta cały plik, liczy SHA-256 i zapisuje kopię lokalną."""
    src, dst = job
    try:
        data = src.read_bytes()
    except OSError as exc:
        return 0, type(exc).__name__
    hashlib.sha256(data).digest()
    dst.write_bytes(data)
    return len(data), None


def analyze_one(path: Path) -> tuple[str, float, str | None]:
    """To samo, co zrobi skaner: dekodowanie, pHash i miniatura 512 px."""
    import imagehash
    import rawpy
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener

    register_heif_opener()
    kind = KINDS[path.suffix.lower()]
    start = time.perf_counter()
    try:
        source: object = path
        if kind == "RAW":
            with rawpy.imread(str(path)) as raw:
                thumb = raw.extract_thumb()
            if thumb.format != rawpy.ThumbFormat.JPEG:
                return kind, 0.0, "podgląd RAW nie jest JPEG-iem"
            source = io.BytesIO(thumb.data)
        with Image.open(source) as img:
            img.load()
            rgb = ImageOps.exif_transpose(img).convert("RGB")
        imagehash.phash(rgb)
        rgb.thumbnail((512, 512))
        rgb.save(io.BytesIO(), "JPEG", quality=85)
    except Exception as exc:  # pojedynczy zły plik nie przerywa pomiaru
        return kind, 0.0, type(exc).__name__
    return kind, time.perf_counter() - start, None


def measure_read(files: list[Path], target: Path, offset: int, threads: int) -> tuple[float, int]:
    jobs = [(f, target / f"{offset + i:06d}{f.suffix.lower()}") for i, f in enumerate(files)]
    start = time.perf_counter()
    with ThreadPoolExecutor(threads) as pool:
        results = list(pool.map(copy_one, jobs))
    seconds = time.perf_counter() - start
    total = sum(size for size, _ in results)
    errors = Counter(err for _, err in results if err)
    print(f"  wątki: {threads}  {total / MB / seconds:6.0f} MB/s  ({total / MB:.0f} MB)")
    if errors:
        print(f"    błędy odczytu: {dict(errors)}")
    return seconds, total


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--library-gb", type=float, default=300, help="wielkość całej biblioteki")
    args = ap.parse_args()
    root = args.folder.expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"Nie ma katalogu: {root}")
    files = find_photos(root)
    if len(files) < 2:
        sys.exit("Za mało zdjęć albo terminal nie ma dostępu do tego wolumenu.")

    kind_of_fs = fs_type(root)
    print(f"{len(files)} zdjęć, system plików: {kind_of_fs}, procesy: {args.workers}")
    for kind, count in Counter(KINDS[f.suffix.lower()] for f in files).most_common():
        print(f"  {kind}: {count}")
    if kind_of_fs != "smbfs":
        print("UWAGA: to nie jest udział SMB, więc wynik odczytu nic nie mówi o NAS-ie.")

    with tempfile.TemporaryDirectory(prefix="e7_") as tmp:
        target = Path(tmp)
        print("\nOdczyt (każdy plik tylko raz, połowa na wariant):")
        one, four = files[::2], files[1::2]
        sec1, bytes1 = measure_read(one, target, 0, 1)
        sec4, bytes4 = measure_read(four, target, len(one), 4)
        read_rate = max(bytes1 / sec1, bytes4 / sec4)

        copies = sorted(target.iterdir())
        print(f"\nDekodowanie + pHash + miniatura ({args.workers} procesów):")
        with ProcessPoolExecutor(args.workers) as pool:
            list(pool.map(analyze_one, copies[: args.workers]))  # rozgrzewka: importy
            start = time.perf_counter()
            results = list(pool.map(analyze_one, copies, chunksize=4))
            decode_seconds = time.perf_counter() - start

    times: dict[str, list[float]] = defaultdict(list)
    errors: Counter[tuple[str, str]] = Counter()
    for kind, seconds, error in results:
        if error:
            errors[kind, error] += 1
        else:
            times[kind].append(seconds)
    for kind, values in times.items():
        print(f"  {kind}: średnio {sum(values) / len(values) * 1000:.0f} ms na zdjęcie w procesie")
    for (kind, error), count in errors.items():
        print(f"  błędy {kind}: {count} x {error}")
    print(f"  razem: {len(copies) / decode_seconds:.1f} zdjęć/s")

    total = bytes1 + bytes4
    scale = args.library_gb * 1000 * MB / total
    read_h = total * scale / read_rate / 3600
    decode_h = decode_seconds * scale / 3600
    slower = max(read_h, decode_h)
    print(f"\nSzacunek dla {args.library_gb:.0f} GB, jeśli proporcje są jak w próbce:")
    print(f"  odczyt {read_h:.1f} h, dekodowanie {decode_h:.1f} h, równolegle ok. {slower:.1f} h")
    print("  Wąskie gardło: " + ("odczyt z dysku/sieci" if read_h > decode_h else "dekodowanie"))
    verdict = "mieści się w jednej nocy (8 h)" if slower <= 8 else "NIE mieści się w jednej nocy"
    print(f"  Pierwszy skan {verdict}.")


if __name__ == "__main__":
    main()
