"""CLI `photo-quarantine`: raport (tylko odczyt), przenoszenie do przeglądu i cofanie z logu.

Komendy:
- `report` — raport na konsolę, JSON lub CSV (z sekcją „do przejrzenia”). Nic nie zmienia.
- `move` — plan przeniesień. Bez `--apply` tylko wypisuje plan (dry-run).
- `undo` — cofa przeniesienia zapisane w logu. Bez `--apply` tylko wypisuje plan.

Nic nie kasuje. Automatycznego uruchamiania `--apply` nie ma.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from photo_core import PhotoRecord, connect
from photo_embeddings.config import load_embed_settings
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from photo_quarantine.analysis import (
    DEFAULT_MIN_CONTRAST,
    DEFAULT_MIN_SHARPNESS,
    DEFAULT_PHASH_MAX_DISTANCE,
    analyze,
)
from photo_quarantine.config import ThresholdOverrides, load_thresholds, resolve_review_model
from photo_quarantine.fileops import (
    DEFAULT_LOG_NAME,
    OP_MOVE,
    OP_UNDO,
    Outcome,
    Transfer,
    execute_transfers,
    plan_moves,
    plan_undo,
    read_log,
)
from photo_quarantine.plan import build_move_requests
from photo_quarantine.records import load_active_records
from photo_quarantine.report import to_console, to_csv, to_json
from photo_quarantine.review import DEFAULT_NEIGHBORS, ReviewSection, build_review

MOVE_HELP = f"""\
Zasada wyboru pliku kanonicznego w grupie identycznych plików (sha256):
  zostaje plik z najstarszym mtime; przy remisie najkrótsza ścieżka; dalej porządek leksykalny.
  Pozostałe kopie są przenoszone do <target>/duplicate_sha256/.
Bliskie kopie (pHash) są łączone w składowe; w każdej zostaje kanoniczny, reszta idzie do
  <target>/near_duplicate_phash/. Pliki przeniesione jako duplikaty nie wchodzą ponownie.
Kandydaci jakościowi (animated, uniform, blurred) trafiają do <target>/<powód>/ tylko wtedy,
  gdy nie należą do żadnej grupy duplikatów (kopia kanoniczna zostaje na miejscu).
Bez --apply: tylko plan (dry-run), zero zmian w systemie plików i brak logu.
Z --apply: wymagany --target. Log domyślnie <target>/{DEFAULT_LOG_NAME}.
Nazwy kolizyjne dostają sufiks _1, _2 itd. Źródło musi istnieć i mieć sha256 zgodny z bazą.
Nigdy nie kasuje plików; przenoszenie wymaga tego samego systemu plików co źródło.
"""


def _add_threshold_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group(
        "progi (domyślnie z env QUARANTINE_* albo wartości wbudowane)"
    )
    group.add_argument(
        "--phash-max-distance",
        type=int,
        default=None,
        help=(
            "największa odległość Hamminga pHash dla bliskich kopii "
            f"(domyślnie {DEFAULT_PHASH_MAX_DISTANCE})"
        ),
    )
    group.add_argument(
        "--min-contrast",
        type=float,
        default=None,
        help=(
            "poniżej tej wartości kontrastu plik jest „jednolity” "
            f"(domyślnie {DEFAULT_MIN_CONTRAST:g})"
        ),
    )
    group.add_argument(
        "--min-sharpness",
        type=float,
        default=None,
        help=f"poniżej tej ostrości plik jest „rozmazany” (domyślnie {DEFAULT_MIN_SHARPNESS:g})",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="photo-quarantine",
        description=(
            "Raporty duplikatów i kandydatów do przeglądu oraz bezpieczne przenoszenie "
            "(bez kasowania)."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="KOMENDA")

    report = sub.add_parser("report", help="raport duplikatów i kandydatów (tylko odczyt)")
    _add_threshold_args(report)
    report.add_argument(
        "--format",
        choices=["console", "json", "csv"],
        default="console",
        help="format raportu (domyślnie: console)",
    )
    report.add_argument(
        "--output", type=Path, default=None, help="zapisz raport do pliku zamiast na stdout"
    )
    report.add_argument(
        "--review-model",
        default=None,
        metavar="MODEL@PROMPT",
        help=(
            "model analizy dla sekcji „do przejrzenia” (zdjęcia z keep_hint=review), np. "
            "„llava:13b@prompt-v1” (domyślnie z env QUARANTINE_REVIEW_MODEL; "
            "bez niego sekcja jest pominięta)"
        ),
    )
    report.add_argument(
        "--neighbors",
        type=_positive_int,
        default=DEFAULT_NEIGHBORS,
        metavar="K",
        help=(
            "ile najbliższych sąsiadów z embeddingów brać do podpowiedzi w sekcji "
            f"„do przejrzenia” (domyślnie {DEFAULT_NEIGHBORS}); tylko podpowiedź, nic nie zapisuje"
        ),
    )

    move = sub.add_parser(
        "move",
        help="plan przeniesienia do przeglądu (dry-run; --apply wykonuje)",
        description="Przenosi kandydatów do katalogu --target. Domyślnie tylko pokazuje plan.",
        epilog=MOVE_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_threshold_args(move)
    move.add_argument(
        "--target",
        type=Path,
        default=None,
        help=("katalog „do przejrzenia” (wymagany z --apply); na tym samym wolumenie co zdjęcia"),
    )
    move.add_argument(
        "--apply", action="store_true", help="wykonaj przeniesienia (bez tej flagi tylko plan)"
    )
    move.add_argument(
        "--log",
        type=Path,
        default=None,
        help=f"plik logu JSONL (domyślnie <target>/{DEFAULT_LOG_NAME})",
    )

    undo = sub.add_parser(
        "undo",
        help="cofa przeniesienia zapisane w logu (bez --apply tylko plan)",
    )
    undo.add_argument("--log", type=Path, required=True, help="plik logu JSONL z komendy move")
    undo.add_argument(
        "--apply", action="store_true", help="przywróć pliki (bez tej flagi tylko plan)"
    )
    return parser


def _overrides(args: argparse.Namespace) -> ThresholdOverrides:
    return ThresholdOverrides(
        phash_max_distance=args.phash_max_distance,
        min_contrast=args.min_contrast,
        min_sharpness=args.min_sharpness,
    )


def _load_records() -> list[PhotoRecord]:
    with connect() as conn:
        return load_active_records(conn)


def _load_report_inputs(
    review_model: str | None, neighbors: int
) -> tuple[list[PhotoRecord], ReviewSection | None]:
    """Rekordy i sekcja „do przejrzenia” jednym połączeniem (tylko SELECT).

    Bez modelu do przeglądu sekcja nie jest liczona (zwracamy None).
    """
    with connect() as conn:
        records = load_active_records(conn)
        if review_model is None:
            return records, None
        embedding_model = load_embed_settings().photo_embed_model
        review = build_review(conn, records, review_model, embedding_model, neighbors)
        return records, review


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"oczekiwano liczby całkowitej, jest: {raw!r}") from exc
    if value < 1:
        raise argparse.ArgumentTypeError("liczba sąsiadów musi być >= 1")
    return value


def _print_plan(transfers: Sequence[Transfer], target: Path | None) -> None:
    ready = [t for t in transfers if t.problem is None]
    for transfer in ready:
        where = (
            transfer.dst if transfer.dst is not None else f"{transfer.reason}/{transfer.src.name}"
        )
        print(f"  {transfer.src}  ->  {where}  [{transfer.reason}]")
    for transfer in transfers:
        if transfer.problem is not None:
            print(f"  POMIJAM {transfer.src}: {transfer.problem}", file=sys.stderr)
    skipped = len(transfers) - len(ready)
    print(f"Gotowe: {len(ready)}, pominięte: {skipped}")
    if target is None:
        print("Brak --target: pokazano ścieżki względne; podaj --target, aby zobaczyć cele.")


def _print_outcomes(outcomes: Sequence[Outcome]) -> int:
    moved = sum(1 for o in outcomes if o.status == "moved")
    skipped = sum(1 for o in outcomes if o.status == "skipped")
    errors = [o for o in outcomes if o.status == "error"]
    for outcome in outcomes:
        if outcome.status == "moved":
            print(f"  przeniesiono {outcome.transfer.src} -> {outcome.transfer.dst}")
        elif outcome.status == "skipped":
            print(f"  POMINIĘTO {outcome.transfer.src}: {outcome.message}", file=sys.stderr)
        else:
            print(f"  BŁĄD {outcome.transfer.src}: {outcome.message}", file=sys.stderr)
    print(f"Przeniesiono: {moved}, pominięto: {skipped}, błędy: {len(errors)}")
    return 1 if errors else 0


def cmd_report(args: argparse.Namespace) -> int:
    thresholds = load_thresholds(os.environ, _overrides(args))
    review_model = resolve_review_model(os.environ, args.review_model)
    records, review = _load_report_inputs(review_model, args.neighbors)
    analysis = analyze(records, thresholds)
    renderers = {"console": to_console, "json": to_json, "csv": to_csv}
    text = renderers[args.format](analysis, review)
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(f"Zapisano raport ({args.format}): {args.output}")
    return 0


def cmd_move(args: argparse.Namespace) -> int:
    if args.apply and args.target is None:
        print("Błąd: --apply wymaga --target.", file=sys.stderr)
        return 2
    thresholds = load_thresholds(os.environ, _overrides(args))
    analysis = analyze(_load_records(), thresholds)
    transfers = plan_moves(build_move_requests(analysis), args.target)

    if not args.apply:
        print("Tryb podglądu (dry-run): plan przeniesień, nic nie zmieniono.")
        _print_plan(transfers, args.target)
        print("Aby wykonać przeniesienia, dodaj --apply.")
        return 0

    log_path = args.log if args.log is not None else args.target / DEFAULT_LOG_NAME
    print(f"Wykonuję przeniesienia do {args.target}, log: {log_path}")
    outcomes = execute_transfers([t for t in transfers if t.ready], log_path, OP_MOVE)
    outcomes.extend(
        Outcome(t, "skipped", t.problem or "brak celu") for t in transfers if not t.ready
    )
    return _print_outcomes(outcomes)


def cmd_undo(args: argparse.Namespace) -> int:
    entries = read_log(args.log)
    transfers = plan_undo(entries)
    if not args.apply:
        print("Tryb podglądu (dry-run): plan cofnięcia, nic nie zmieniono.")
        for transfer in transfers:
            if transfer.problem is None:
                print(f"  {transfer.src}  ->  {transfer.dst}")
            else:
                print(f"  POMIJAM {transfer.src}: {transfer.problem}", file=sys.stderr)
        print(f"Do przywrócenia: {sum(1 for t in transfers if t.ready)}")
        print("Aby przywrócić pliki, dodaj --apply.")
        return 0

    outcomes = execute_transfers([t for t in transfers if t.ready], args.log, OP_UNDO)
    for transfer in transfers:
        if not transfer.ready:
            outcomes.append(Outcome(transfer, "skipped", transfer.problem or "brak celu"))
    return _print_outcomes(outcomes)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"report": cmd_report, "move": cmd_move, "undo": cmd_undo}
    try:
        return handlers[args.command](args)
    except ValueError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 2
    except (ValidationError, SQLAlchemyError) as exc:
        print(f"Błąd konfiguracji lub bazy danych: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Błąd pliku: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
