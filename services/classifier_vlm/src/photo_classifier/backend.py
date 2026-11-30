"""Wspólny interfejs backendów VLM.

Implementacje (T5b: Ollama, Claude API) i `FakeBackend` (testy) muszą mieć:
- atrybuty `model_name` (np. `"llava:13b"`) i `prompt_version` (= `prompts.PROMPT_VERSION`),
- synchroniczną metodę `analyze(image_bytes, prompt) -> VisionResult`.

Błędy transportu (timeout, HTTP) i walidacji mogą wylecieć z `analyze`; orkiestrator
(`batch.run_batch`) traktuje je jako błąd pojedynczego zdjęcia.
"""

from typing import Protocol

from photo_classifier.schema import VisionResult


class VisionBackend(Protocol):
    model_name: str
    prompt_version: str

    def analyze(self, image_bytes: bytes, prompt: str) -> VisionResult: ...


def cache_model_key(backend: VisionBackend) -> str:
    """Wartość kolumny `photo_analysis.model`: `"<model_name>@<prompt_version>"`."""
    return f"{backend.model_name}@{backend.prompt_version}"
