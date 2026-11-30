import importlib.util

import numpy as np
import pytest
from photo_embeddings.encoder import (
    check_output,
    create_encoder,
    select_device,
)
from photo_embeddings.fake import FakeEncoder
from PIL import Image


def _img(color: tuple[int, int, int], size: tuple[int, int] = (8, 8)) -> Image.Image:
    return Image.new("RGB", size, color)


def test_fake_encoder_is_deterministic_and_normalized() -> None:
    enc = FakeEncoder(dim=12)
    a = enc.encode([_img((1, 2, 3)), _img((200, 10, 10))])
    b = enc.encode([_img((1, 2, 3)), _img((200, 10, 10))])
    assert a.shape == (2, 12)
    assert a.dtype == np.float32
    assert np.array_equal(a, b)
    assert np.allclose(np.linalg.norm(a, axis=1), 1.0, atol=1e-5)


def test_fake_encoder_different_images_give_different_vectors() -> None:
    enc = FakeEncoder(dim=8)
    v = enc.encode([_img((1, 2, 3)), _img((4, 5, 6))])
    assert not np.allclose(v[0], v[1])


def test_fake_encoder_properties_and_empty_batch() -> None:
    enc = FakeEncoder(model_name="fake:x", dim=5)
    assert enc.model_name == "fake:x"
    assert enc.dim == 5
    assert enc.encode([]).shape == (0, 5)
    with pytest.raises(ValueError):
        FakeEncoder(dim=0)


def test_check_output_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="kształt"):
        check_output(np.zeros((2, 4)), n_images=2, dim=5)
    out = check_output(np.zeros((2, 4), dtype=np.float64), n_images=2, dim=4)
    assert out.dtype == np.float32


def test_select_device_cpu_is_forced() -> None:
    assert select_device("cpu") == "cpu"


def test_create_encoder_rejects_unknown_prefix() -> None:
    with pytest.raises(ValueError, match="nieznany model"):
        create_encoder("sbert:all-MiniLM")


def test_openclip_name_must_have_arch_and_pretrained() -> None:
    from photo_embeddings.encoder import OpenClipEncoder

    with pytest.raises(ValueError):
        OpenClipEncoder("openclip:ViT-B-32")  # brak /pretrained
    with pytest.raises(ValueError):
        OpenClipEncoder("ViT-B-32/laion2b")  # brak prefiksu


@pytest.mark.skipif(
    importlib.util.find_spec("open_clip") is not None,
    reason="open_clip zainstalowany, test dotyczy braku extra",
)
def test_openclip_without_extra_gives_install_hint() -> None:
    from photo_embeddings.encoder import OpenClipEncoder

    with pytest.raises(RuntimeError, match="uv sync --extra models"):
        OpenClipEncoder("openclip:ViT-B-32/laion2b_s34b_b79k")
