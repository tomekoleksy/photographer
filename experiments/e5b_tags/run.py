"""Eksperyment E5b: czy Synology Photos wczytuje tagi zapisane w plikach podczas indeksacji.

Podkomendy (z korzenia repo, wymagany ``exiftool``):
    python experiments/e5b_tags/run.py make     # generuje pliki testowe w out/faza1
    python experiments/e5b_tags/run.py verify   # sprawdza lokalnie, czy tagi są w plikach
    python experiments/e5b_tags/run.py phase2   # zmienia tagi w jednym pliku (reindeksacja)

Pliki są syntetyczne; nie dotykamy prawdziwej biblioteki.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
from vocab import validate_all  # noqa: E402

HERE = Path(__file__).parent
OUT = HERE / "out"
PHASE1 = OUT / "faza1"
PHASE2 = OUT / "faza2"


_NOW = datetime.now().replace(microsecond=0)


def _ts(minutes_ago: int) -> str:
    """Dzisiejsza data (z godziną sprzed ``minutes_ago`` minut) w formacie EXIF."""
    return (_NOW - timedelta(minutes=minutes_ago)).strftime("%Y:%m:%d %H:%M:%S")


@dataclass(frozen=True)
class Case:
    """Jeden plik testowy: ``method`` mówi, którędy zapisujemy tagi."""

    name: str
    method: str  # dc | iptc | lightroom | sidecar_base | sidecar_full | dc_iptc | none
    tags: list[str]
    date: str  # DateTimeOriginal i CreateDate (dzisiejsza data)
    ext: str = "jpg"
    hier: list[str] = field(default_factory=list)


CASES: list[Case] = [
    Case("T01_dc-subject", "dc", ["moje:urodziny", "auto:tort"], _ts(5)),
    Case("T02_iptc-keywords", "iptc", ["moje:swieta"], _ts(10)),
    Case(
        "T03_lightroom-style",
        "lightroom",
        ["moje:wakacje"],
        _ts(15),
        hier=["moje|wakacje"],
    ),
    Case("T04_sidecar-base", "sidecar_base", ["moje:gory"], _ts(20)),
    Case("T05_sidecar-full", "sidecar_full", ["moje:spacer"], _ts(25)),
    Case("T06_diakrytyki", "dc_iptc", ["moje:święta"], _ts(30)),
    Case("T07_heic", "dc", ["moje:zwierzeta"], _ts(35), ext="heic"),
    Case("T08_faza", "dc", ["moje:rodzina"], _ts(40)),
    Case("T09_wykluczenie", "dc", ["moje:urodziny", "moje:prywatne"], _ts(45)),
    Case("T10_kontrola", "none", [], _ts(50)),
]

PHASE2_TAGS = ["moje:gory"]  # T08_faza: rodzina -> gory


def _exiftool(*args: str) -> str:
    if shutil.which("exiftool") is None:
        sys.exit("Brak exiftool (brew install exiftool).")
    res = subprocess.run(["exiftool", *args], capture_output=True, text=True, check=True)
    return res.stdout


def _date_args(date: str) -> list[str]:
    return [
        f"-DateTimeOriginal={date}",
        f"-CreateDate={date}",
        f"-FileCreateDate={date}",
        f"-FileModifyDate={date}",
    ]


def _make_image(path: Path, label: str, hue: int) -> None:
    img = Image.new("RGB", (1600, 1200))
    px = img.load()
    for y in range(1200):
        for x in range(0, 1600, 4):
            c = ((x * 255 // 1600 + hue) % 256, (y * 255 // 1200 + hue * 3) % 256, (hue * 17) % 256)
            for dx in range(4):
                px[x + dx, y] = c
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 90)
    except OSError:
        font = ImageFont.load_default()
    draw.rectangle((60, 60, 1540, 260), fill=(0, 0, 0))
    draw.text((90, 90), label, fill=(255, 255, 255), font=font)
    if path.suffix == ".heic":
        import pillow_heif

        pillow_heif.register_heif_opener()
        img.save(path, format="HEIF", quality=85)
    else:
        img.save(path, quality=90)


def _write_embedded(path: Path, case: Case) -> None:
    args = [*_date_args(case.date), "-overwrite_original"]
    if case.method in ("dc", "dc_iptc", "lightroom"):
        args += [f"-XMP-dc:Subject+={t}" for t in case.tags]
    if case.method in ("iptc", "dc_iptc", "lightroom"):
        args += ["-IPTC:CodedCharacterSet=UTF8"]
        args += [f"-IPTC:Keywords+={t}" for t in case.tags]
    if case.method == "lightroom":
        args += [f"-XMP-lr:HierarchicalSubject+={h}" for h in case.hier]
    _exiftool(*args, str(path))


def _write_sidecar(jpg: Path, sidecar: Path, tags: list[str]) -> None:
    sidecar.unlink(missing_ok=True)
    _exiftool("-overwrite_original", *[f"-XMP-dc:Subject+={t}" for t in tags], str(sidecar))


def make() -> None:
    shutil.rmtree(PHASE1, ignore_errors=True)
    PHASE1.mkdir(parents=True)
    for i, case in enumerate(CASES, start=1):
        validate_all(case.tags)  # zasady słownika dotyczą także eksperymentu
        path = PHASE1 / f"{case.name}.{case.ext}"
        _make_image(path, case.name, hue=i * 23)
        _exiftool(*_date_args(case.date), "-overwrite_original", str(path))
        if case.method == "sidecar_base":
            _write_sidecar(path, path.with_suffix(".xmp"), case.tags)
        elif case.method == "sidecar_full":
            _write_sidecar(path, path.with_name(path.name + ".xmp"), case.tags)
        elif case.method != "none":
            _write_embedded(path, case)
    print(f"Wygenerowano {len(list(PHASE1.iterdir()))} plików w {PHASE1}")


def phase2() -> None:
    validate_all(PHASE2_TAGS)
    src = PHASE1 / "T08_faza.jpg"
    if not src.exists():
        sys.exit("Najpierw uruchom 'make'.")
    shutil.rmtree(PHASE2, ignore_errors=True)
    PHASE2.mkdir(parents=True)
    dst = PHASE2 / src.name
    shutil.copy2(src, dst)
    # Czyszczenie i dopisywanie w jednym wywołaniu nie zastępuje listy, więc dwa kroki.
    _exiftool("-overwrite_original", "-XMP-dc:Subject=", str(dst))
    _exiftool("-overwrite_original", *[f"-XMP-dc:Subject+={t}" for t in PHASE2_TAGS], str(dst))
    print(f"Faza 2: {dst} (tag zmieniony na {PHASE2_TAGS}). Nadpisz nim plik na NAS-ie.")


def _read(path: Path) -> dict:
    out = _exiftool(
        "-j",
        "-charset",
        "utf8",
        "-XMP-dc:Subject",
        "-IPTC:Keywords",
        "-XMP-lr:HierarchicalSubject",
        "-DateTimeOriginal",
        str(path),
    )
    return json.loads(out)[0]


def _as_list(v) -> list[str]:
    if v is None:
        return []
    return v if isinstance(v, list) else [str(v)]


def verify() -> int:
    bad = 0
    print(f"{'plik':<28}{'dc:Subject':<34}{'IPTC:Keywords':<20}{'oczekiwane':<24}wynik")
    for case in CASES:
        path = PHASE1 / f"{case.name}.{case.ext}"
        if case.method == "sidecar_base":
            data = _read(path.with_suffix(".xmp"))
        elif case.method == "sidecar_full":
            data = _read(path.with_name(path.name + ".xmp"))
        else:
            data = _read(path)
        dc, iptc = _as_list(data.get("Subject")), _as_list(data.get("Keywords"))
        dc_methods = ("dc", "dc_iptc", "lightroom", "sidecar_base", "sidecar_full")
        want_dc = case.tags if case.method in dc_methods else []
        want_iptc = case.tags if case.method in ("iptc", "dc_iptc", "lightroom") else []
        ok = sorted(dc) == sorted(want_dc) and sorted(iptc) == sorted(want_iptc)
        bad += not ok
        print(
            f"{case.name:<28}{','.join(dc) or '-':<34}{','.join(iptc) or '-':<20}"
            f"{','.join(case.tags) or '-':<24}{'OK' if ok else 'BŁĄD'}"
        )
    return 1 if bad else 0


HEIC_OUT = OUT / "faza_heic"

# (nazwa, tagi, argumenty exiftool). Każdy wariant zapisuje tagi inną drogą.
HEIC_VARIANTS: list[tuple[str, list[str], list[str]]] = [
    ("H0_kontrola", [], []),
    ("H1_dc-subject", ["moje:gory"], ["-XMP-dc:Subject+=moje:gory"]),
    (
        "H2_dc-lr-digikam",
        ["moje:spacer"],
        [
            "-XMP-dc:Subject+=moje:spacer",
            "-XMP-lr:HierarchicalSubject+=moje|spacer",
            "-XMP-digiKam:TagsList+=moje/spacer",
        ],
    ),
    (
        "H3_iptc",
        ["moje:zwierzeta"],
        ["-IPTC:CodedCharacterSet=UTF8", "-IPTC:Keywords+=moje:zwierzeta"],
    ),
]


def _pixel_hash(path: Path) -> str:
    import hashlib

    import pillow_heif

    pillow_heif.register_heif_opener()
    with Image.open(path) as im:
        return hashlib.sha256(im.convert("RGB").tobytes()).hexdigest()


def _aux_items(path: Path) -> list[str]:
    out = _exiftool("-a", "-s3", "-AuxiliaryImageType", str(path))
    return sorted(out.split())


def heic(src: Path) -> int:
    """Warianty zapisu tagów w KOPIACH prawdziwego HEIC; oryginał pozostaje nietknięty."""
    if not src.exists():
        sys.exit(f"Brak pliku {src}")
    shutil.rmtree(HEIC_OUT, ignore_errors=True)
    HEIC_OUT.mkdir(parents=True)
    ref_pixels, ref_aux, ref_size = _pixel_hash(src), _aux_items(src), src.stat().st_size
    bad = 0
    print(f"{'plik':<24}{'tagi po zapisie':<38}{'piksele':<10}{'HDR/aux':<9}rozmiar")
    for name, tags, args in HEIC_VARIANTS:
        validate_all(tags)
        dst = HEIC_OUT / f"{name}{src.suffix}"
        shutil.copy2(src, dst)
        if args:
            try:
                _exiftool("-overwrite_original", *args, str(dst))
            except subprocess.CalledProcessError as exc:
                print(f"{name:<24}ZAPIS NIEUDANY: {exc.stderr.strip() or exc.stdout.strip()}")
                dst.unlink()
                continue
        data = _read(dst)
        got = _as_list(data.get("Subject")) + _as_list(data.get("Keywords"))
        same_px = _pixel_hash(dst) == ref_pixels
        same_aux = _aux_items(dst) == ref_aux
        bad += not (same_px and same_aux)
        print(
            f"{name:<24}{','.join(got) or '-':<38}{'OK' if same_px else 'ZMIENIONE':<10}"
            f"{'OK' if same_aux else 'ZMIENIONE':<9}{dst.stat().st_size - ref_size:+d} B"
        )
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("cmd", choices=["make", "verify", "phase2", "heic"])
    ap.add_argument("path", nargs="?", type=Path, help="dla 'heic': prawdziwy plik HEIC (kopia)")
    args = ap.parse_args()
    if args.cmd == "make":
        make()
    elif args.cmd == "phase2":
        phase2()
    elif args.cmd == "heic":
        sys.exit(heic(args.path or OUT / "IMG_1139.HEIC"))
    else:
        sys.exit(verify())
