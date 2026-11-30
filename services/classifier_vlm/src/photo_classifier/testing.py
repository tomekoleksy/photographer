"""Atrapy do testów: deterministyczny backend VLM i magazyn cache w pamięci.

Nie są używane przez produkcyjne ścieżki kodu.
"""

import hashlib
from collections.abc import Collection

from photo_core import KeepHint, PhotoAnalysis, PhotoCategory, PhotoRecord

from photo_classifier.prompts import PROMPT_VERSION
from photo_classifier.schema import VisionResult


class FakeBackend:
    """Deterministyczny backend: wynik zależy tylko od bajtów obrazu.

    - `fail_for`: obrazy (bajty), dla których `analyze` rzuca `TimeoutError`.
    - `result`: stały wynik; `None` oznacza wynik wyliczony z hasha obrazu.
    - `calls`: bajty obrazów przekazane do `analyze` (także te, które rzuciły wyjątek).
    """

    def __init__(
        self,
        *,
        model_name: str = "fake-vlm",
        fail_for: Collection[bytes] = (),
        result: VisionResult | None = None,
    ) -> None:
        self.model_name = model_name
        self.prompt_version = PROMPT_VERSION
        self._fail_for = frozenset(fail_for)
        self._result = result
        self.calls: list[bytes] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def analyze(self, image_bytes: bytes, prompt: str) -> VisionResult:
        self.calls.append(image_bytes)
        if image_bytes in self._fail_for:
            raise TimeoutError("fake: przekroczono czas odpowiedzi")
        if self._result is not None:
            return self._result
        digest = hashlib.sha256(image_bytes).digest()
        categories = list(PhotoCategory)
        return VisionResult(
            category=categories[digest[0] % len(categories)],
            confidence=round(digest[1] / 255, 3),
            keep_hint=KeepHint.REVIEW,
            summary=f"fake {digest.hex()[:8]}",
            tags=["fake"],
            ocr_excerpt=None,
        )


class InMemoryStore:
    """Magazyn cache w pamięci, zgodny z `cache.AnalysisStore`."""

    def __init__(self) -> None:
        self.analyses: dict[tuple[str, str], PhotoAnalysis] = {}
        self.analyzed_paths: set[str] = set()

    def get(self, sha256: str, model: str) -> PhotoAnalysis | None:
        return self.analyses.get((sha256, model))

    def save(self, record: PhotoRecord, analysis: PhotoAnalysis) -> None:
        self.analyses[(analysis.sha256, analysis.model)] = analysis
        self.analyzed_paths.add(record.path)

    def mark_analyzed(self, record: PhotoRecord) -> None:
        self.analyzed_paths.add(record.path)
