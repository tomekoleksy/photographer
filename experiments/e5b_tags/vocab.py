"""Kontrolowany słownik tagów i walidator (zasady z planu v2, sekcja o tagach).

Zasady:
1. Tylko tagi ze słownika trafiają do plików/Synology Photos (żadnych surowych tagów z LLM).
2. Przestrzenie nazw przez prefiks: ``moje:`` (ręczne, zatwierdzone) i ``auto:`` (propozycje AI).
3. Brak tagów per wydarzenie: tag opisuje typ lub temat, a konkretne wydarzenie
   wyznacza zakres dat/miejsce w albumie warunkowym. Dlatego odrzucamy tagi z datą.
4. Kategorie „do sprzątania” (rozmazane, zrzuty ekranu itd.) to etykiety wewnętrzne
   i NIE są wypychane jako tagi: kosz to osobny mechanizm, a nie tag.
"""

from __future__ import annotations

import re

ALLOWED: dict[str, frozenset[str]] = {
    "moje": frozenset(
        {
            "urodziny",
            "swieta",
            "wakacje",
            "gory",
            "rodzina",
            "zwierzeta",
            "spacer",
            "prywatne",
            # Tylko do testu diakrytyków w E5b; po wyniku zostaje jedna forma.
            "święta",
        }
    ),
    "auto": frozenset({"tort", "plaza", "choinka"}),
}

# Etykiety wewnętrzne (kategorie do przeglądu): nigdy nie wypychamy ich jako tagów.
INTERNAL_ONLY = frozenset(
    {
        "solid_color",
        "dark",
        "blurry",
        "animated",
        "messenger",
        "screenshot",
        "text_document",
        "receipt",
        "meme",
        "low_res",
        "overexposed",
        "no_exif",
    }
)

_DATE_LIKE = re.compile(r"(?:19|20)\d{2}")


class TagError(ValueError):
    """Tag narusza słownik lub zasady nazewnictwa."""


def validate(tag: str) -> str:
    """Zwraca tag, jeśli jest dozwolony, w przeciwnym razie zgłasza ``TagError``."""
    prefix, sep, name = tag.partition(":")
    if not sep:
        raise TagError(f"{tag!r}: brak prefiksu przestrzeni nazw (moje:/auto:)")
    if prefix not in ALLOWED:
        raise TagError(f"{tag!r}: nieznana przestrzeń nazw {prefix!r}")
    if name in INTERNAL_ONLY:
        raise TagError(f"{tag!r}: kategoria wewnętrzna, nie wypychamy jej jako tagu")
    if _DATE_LIKE.search(name):
        raise TagError(
            f"{tag!r}: tag z datą (tag per wydarzenie); użyj albumu warunkowego z zakresem dat"
        )
    if name not in ALLOWED[prefix]:
        raise TagError(f"{tag!r}: spoza słownika")
    return tag


def validate_all(tags: list[str]) -> list[str]:
    return [validate(t) for t in tags]
