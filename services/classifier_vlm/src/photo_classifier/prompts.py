"""Jedyne miejsce z wersją i treścią promptu.

`PROMPT_VERSION` wchodzi do klucza cache (`"<model>@<PROMPT_VERSION>"`). Po każdej zmianie
treści promptu podbij wersję, inaczej stare wyniki zostaną zwrócone z cache.
"""

from photo_core import KeepHint, PhotoCategory

PROMPT_VERSION = "prompt-v2"

PROMPT_TEMPLATE = """Analizujesz zdjęcie lub zrzut ekranu z archiwum rodzinnego.
Zwróć WYŁĄCZNIE obiekt JSON, bez komentarzy i bez bloków kodu, z polami:
- "category": jedna z wartości: {categories}
- "confidence": liczba od 0 do 1, pewność kategorii
- "confidence_reason": krótkie uzasadnienie po polsku, co wpłynęło na pewność
  (np. nieczytelny tekst, rozmycie, kilka możliwych kategorii), najwyżej 300 znaków;
  pole wymagane, nie może być puste
- "keep_hint": jedna z wartości: {keep_hints} (wskazówka dla człowieka, nie decyzja)
- "summary": krótki opis po polsku, najwyżej 500 znaków
- "tags": lista do 20 krótkich tagów po polsku
- "ocr_excerpt": najważniejszy czytelny tekst z obrazu lub null
Jeśli nie pasuje żadna kategoria, użyj "other".
"""


def render_prompt() -> str:
    """Zwraca gotowy prompt z aktualną listą kategorii z `photo_core`."""
    return PROMPT_TEMPLATE.format(
        categories=", ".join(c.value for c in PhotoCategory),
        keep_hints=", ".join(k.value for k in KeepHint),
    )
