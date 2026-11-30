import pytest
from photo_embeddings.bench import Measurement, max_rss_mb, measure


def test_max_rss_on_macos_is_in_bytes() -> None:
    assert max_rss_mb(2 * 1024 * 1024 * 1024, "darwin") == pytest.approx(2048.0)


def test_max_rss_on_linux_is_in_kilobytes() -> None:
    assert max_rss_mb(2048 * 1024, "linux") == pytest.approx(2048.0)


def test_measure_counts_items_and_time() -> None:
    result = measure(lambda: 7)
    assert isinstance(result, Measurement)
    assert result.items == 7
    assert result.seconds >= 0.0
    assert result.peak_rss_mb > 0.0
    assert result.seconds_per_item == result.seconds / 7


def test_seconds_per_item_is_zero_for_no_items() -> None:
    assert Measurement(seconds=1.0, items=0, peak_rss_mb=1.0).seconds_per_item == 0.0
