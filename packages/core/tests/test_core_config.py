from pathlib import Path

import pytest
from photo_core import CoreSettings, load_settings
from pydantic import ValidationError

DB_URL = "postgresql://photo:secret@localhost:5432/photos"


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Pusty katalog bez .env, żeby testy nie czytały pliku z repozytorium.
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHOTO_DB_URL", raising=False)
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    return tmp_path


def test_settings_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHOTO_DB_URL", DB_URL)
    monkeypatch.setenv("OLLAMA_HOST", "http://localhost:11434")

    settings = load_settings()

    assert settings.photo_db_url == DB_URL
    assert settings.ollama_host == "http://localhost:11434"


def test_ollama_host_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHOTO_DB_URL", DB_URL)
    assert load_settings().ollama_host is None


def test_missing_db_url_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        load_settings()


def test_db_url_must_be_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHOTO_DB_URL", "mysql://x@localhost/db")
    with pytest.raises(ValidationError):
        load_settings()


def test_settings_read_from_dotenv_file(
    _isolated_cwd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (_isolated_cwd / ".env").write_text(
        f"PHOTO_DB_URL={DB_URL}\nOLLAMA_HOST=http://ollama:11434\nPOSTGRES_USER=photo\n",
        encoding="utf-8",
    )

    settings = CoreSettings()

    assert settings.photo_db_url == DB_URL
    assert settings.ollama_host == "http://ollama:11434"


def test_env_overrides_dotenv(_isolated_cwd: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (_isolated_cwd / ".env").write_text(
        "PHOTO_DB_URL=postgresql://from-file/db\n", encoding="utf-8"
    )
    monkeypatch.setenv("PHOTO_DB_URL", DB_URL)

    assert CoreSettings().photo_db_url == DB_URL


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgresql://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        ("postgres://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ],
)
def test_db_url_is_converted_to_psycopg_driver(url: str, expected: str) -> None:
    from photo_core.db import to_sqlalchemy_url

    assert to_sqlalchemy_url(url) == expected


def test_db_url_conversion_rejects_other_schemes() -> None:
    from photo_core.db import to_sqlalchemy_url

    with pytest.raises(ValueError, match="postgresql://"):
        to_sqlalchemy_url("mysql://x@localhost/db")
