"""Embeddingi wizyjne i wyszukiwanie podobnych ujęć (T4).

Kontrakt wejścia/wyjścia z bazą: `packages/core/CONTRACT.md`.
"""

from photo_embeddings.encoder import ImageEncoder, OpenClipEncoder, create_encoder
from photo_embeddings.fake import FakeEncoder
from photo_embeddings.search import Neighbor, PhotoRef, group_similar, most_similar
from photo_embeddings.service import EmbedReport, embed_pending

__version__ = "0.0.0"

__all__ = [
    "EmbedReport",
    "FakeEncoder",
    "ImageEncoder",
    "Neighbor",
    "OpenClipEncoder",
    "PhotoRef",
    "__version__",
    "create_encoder",
    "embed_pending",
    "group_similar",
    "most_similar",
]
