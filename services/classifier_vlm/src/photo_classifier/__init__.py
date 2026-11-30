"""Klasyfikacja i opis zdjęć przez Vision LLM (T5a: schemat, interfejs, cache, partie).

Backendy (Ollama, Claude API) dochodzą w T5b i implementują `VisionBackend`.

Przegląd ręczny (`review.decide_keep_hint`): kategoria `other` zawsze dostaje
`keep_hint=review`, a pewność poniżej progu `CLASSIFIER_REVIEW_CONFIDENCE`
(domyślnie 0.7) też. Nie ma drugiej opinii ani eskalacji backendu. Próg dokładnie
równy wartości progu nie idzie do przeglądu. `DISCARD` nie jest ustawiany automatycznie.
"""

from photo_classifier.backend import VisionBackend, cache_model_key
from photo_classifier.batch import BatchSummary, run_batch
from photo_classifier.cache import AnalysisStore, PgAnalysisStore
from photo_classifier.config import ClassifierSettings, load_classifier_settings
from photo_classifier.prompts import PROMPT_VERSION, render_prompt
from photo_classifier.repository import SelectionCriteria, select_for_analysis
from photo_classifier.review import decide_keep_hint
from photo_classifier.schema import VisionResult, parse_vision_json

__version__ = "0.0.0"

__all__ = [
    "PROMPT_VERSION",
    "AnalysisStore",
    "BatchSummary",
    "ClassifierSettings",
    "PgAnalysisStore",
    "SelectionCriteria",
    "VisionBackend",
    "VisionResult",
    "__version__",
    "cache_model_key",
    "decide_keep_hint",
    "load_classifier_settings",
    "parse_vision_json",
    "render_prompt",
    "run_batch",
    "select_for_analysis",
]
