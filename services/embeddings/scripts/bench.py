"""Benchmark kodowania na próbce obrazów: czas, s/zdjęcie i szczytowe RSS.

Nie zapisuje niczego do bazy ani do plików. Przykład (macOS, M1):

    uv sync --extra models
    uv run python services/embeddings/scripts/bench.py --dir ~/Pictures/proba --limit 100 \
        --model openclip:ViT-B-32/laion2b_s34b_b79k --batch-size 32 --device mps

Pierwszy przebieg pobiera wagi modelu (poza czasem kodowania, ale w RSS procesu).
"""

import argparse
import sys
from pathlib import Path

from photo_embeddings.bench import measure
from photo_embeddings.config import DEFAULT_MODEL
from photo_embeddings.encoder import create_encoder
from photo_embeddings.images import load_image

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def _collect(root: Path, limit: int) -> list[Path]:
    files = sorted(p for p in root.rglob("*") if p.suffix.lower() in EXTENSIONS and p.is_file())
    return files[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dir", type=Path, required=True, help="katalog z próbką zdjęć")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--device", choices=["auto", "mps", "cpu"], default="auto")
    args = parser.parse_args()

    files = _collect(args.dir, args.limit)
    if not files:
        print(f"Brak obrazów w {args.dir}", file=sys.stderr)
        return 1

    encoder = create_encoder(args.model, device=args.device)

    def run() -> int:
        done = 0
        for start in range(0, len(files), args.batch_size):
            images = [load_image(p) for p in files[start : start + args.batch_size]]
            encoder.encode(images)
            done += len(images)
        return done

    result = measure(run)
    print(f"Model: {encoder.model_name} dim={encoder.dim} device={getattr(encoder, 'device', '?')}")
    print(f"Zdjęcia: {result.items}, batch={args.batch_size}")
    print(f"Czas całkowity: {result.seconds:.2f} s ({result.seconds_per_item:.3f} s/zdjęcie)")
    print(f"Szczytowe RSS procesu: {result.peak_rss_mb:.0f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
