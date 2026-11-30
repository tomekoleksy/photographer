"""Pomiar czasu i pamięci dla przebiegu kodowania (bez zapisu do bazy i do plików)."""

import resource
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Measurement:
    seconds: float
    items: int
    peak_rss_mb: float  # szczytowe RSS całego procesu, łącznie z importami i wagami modelu

    @property
    def seconds_per_item(self) -> float:
        return self.seconds / self.items if self.items else 0.0


def max_rss_mb(ru_maxrss: int, platform: str) -> float:
    """Zamienia `ru_maxrss` na MB. macOS (darwin) podaje bajty, Linux podaje kilobajty."""
    if platform == "darwin":
        return ru_maxrss / (1024 * 1024)
    return ru_maxrss / 1024


def _current_peak_rss_mb() -> float:
    return max_rss_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, sys.platform)


def measure(fn: Callable[[], int]) -> Measurement:
    """Uruchamia `fn`, która zwraca liczbę przetworzonych elementów, i mierzy czas oraz RSS."""
    start = time.perf_counter()
    items = fn()
    seconds = time.perf_counter() - start
    return Measurement(seconds=seconds, items=items, peak_rss_mb=_current_peak_rss_mb())
