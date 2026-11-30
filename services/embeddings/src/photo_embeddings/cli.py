"""CLI: `photo-embeddings embed | similar | group`.

Wynik jest wypisywany tekstem na stdout, logi na stderr.
"""

import argparse
import logging
import sys
from collections.abc import Sequence

from photo_core.db import connect, make_engine

from photo_embeddings.config import load_embed_settings
from photo_embeddings.encoder import create_encoder
from photo_embeddings.search import group_similar, most_similar
from photo_embeddings.service import embed_pending


def _build_parser() -> argparse.ArgumentParser:
    settings = load_embed_settings()
    parser = argparse.ArgumentParser(prog="photo-embeddings", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_embed = sub.add_parser("embed", help="policz embeddingi dla zdjęć bez wektora")
    p_embed.add_argument("--model", default=settings.photo_embed_model)
    p_embed.add_argument("--batch-size", type=int, default=settings.photo_embed_batch_size)
    p_embed.add_argument(
        "--device", choices=["auto", "mps", "cpu"], default=settings.photo_embed_device
    )

    p_similar = sub.add_parser("similar", help="najbardziej podobne zdjęcia do podanego id")
    p_similar.add_argument("photo_id", type=int)
    p_similar.add_argument("-k", type=int, default=10)
    p_similar.add_argument("--model", default=settings.photo_embed_model)

    p_group = sub.add_parser("group", help="grupy zdjęć o podobieństwie >= próg")
    p_group.add_argument("--threshold", type=float, required=True)
    p_group.add_argument("--model", default=settings.photo_embed_model)
    return parser


def _cmd_embed(args: argparse.Namespace) -> int:
    encoder = create_encoder(args.model, device=args.device)
    print(f"Model: {encoder.model_name} (dim={encoder.dim})")
    # Engine, nie connect(): każdy batch zapisuje w osobnej transakcji (patrz service.py).
    report = embed_pending(make_engine(), encoder, batch_size=args.batch_size)
    print(f"Kandydaci: {report.candidates}")
    print(f"Zapisano embeddingów: {report.embedded}")
    print(f"Pominięte z błędem: {len(report.failed_paths)}")
    for path in report.failed_paths:
        print(f"  - {path}")
    if report.other_models:
        print(f"Uwaga: w bazie są inne modele: {report.other_models}")
    return 0


def _cmd_similar(args: argparse.Namespace) -> int:
    with connect() as conn:
        try:
            hits = most_similar(conn, args.photo_id, args.model, k=args.k)
        except LookupError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    if not hits:
        print("Brak innych zdjęć z embeddingiem tego modelu.")
        return 0
    for rank, hit in enumerate(hits, start=1):
        print(f"{rank:>3}. id={hit.photo.photo_id} score={hit.score:.4f} {hit.photo.path}")
    return 0


def _cmd_group(args: argparse.Namespace) -> int:
    with connect() as conn:
        groups = group_similar(conn, args.model, args.threshold)
    if not groups:
        print(f"Brak grup przy progu {args.threshold}.")
        return 0
    for number, group in enumerate(groups, start=1):
        print(f"Grupa {number} ({len(group)} zdjęć):")
        for ref in group:
            print(f"  id={ref.photo_id} {ref.path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _build_parser().parse_args(argv)
    if args.command == "embed":
        return _cmd_embed(args)
    if args.command == "similar":
        return _cmd_similar(args)
    return _cmd_group(args)


if __name__ == "__main__":
    raise SystemExit(main())
