"""Reguła oznaczania wyników do ręcznego przeglądu (jedyne miejsce tej decyzji).

Reguła (bez drugiej opinii i bez eskalacji do mocniejszego backendu):
- kategoria `other` ZAWSZE idzie do przeglądu (`keep_hint=review`), nawet przy wysokiej pewności;
- pewność poniżej progu `review_confidence_threshold` idzie do przeglądu;
  dokładnie równa progowi NIE idzie do przeglądu;
- w pozostałych przypadkach zwracana jest wartość `keep_hint` podana przez model;
  jeśli model jej nie podał, przyjmowane jest `KeepHint.KEEP`.

`DISCARD` nigdy nie jest ustawiany automatycznie. Próg pochodzi z konfiguracji
(`CLASSIFIER_REVIEW_CONFIDENCE`, domyślnie 0.7, patrz `config.py`).
"""

from photo_core import KeepHint, PhotoCategory

from photo_classifier.schema import VisionResult


def decide_keep_hint(result: VisionResult, threshold: float) -> KeepHint:
    """Zwraca `keep_hint` zapisywany w `PhotoAnalysis` po regule przeglądu."""
    if result.category is PhotoCategory.OTHER or result.confidence < threshold:
        return KeepHint.REVIEW
    if "keep_hint" in result.model_fields_set:
        return result.keep_hint
    return KeepHint.KEEP
