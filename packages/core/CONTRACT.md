# Kontrakt `photo_core` (v3.0)

Wersja v3.0 **dodaje** model zasobów (sekcja poniżej) i niczego nie usuwa. Tabela `photos` i jej
funkcje (v2) działają bez zmian, dopóki korzystają z nich `embeddings` i `classifier_vlm`.
Nowy kod używa wyłącznie zasobów.

## Zasoby (v3)

Zasób (`assets`) to jedno zdjęcie złożone z jednego lub wielu plików (`asset_files`): RAF + JPG,
HEIC + MOV, sidecary. Rewizje: `003_assets`, `004_content_hash_and_missing`.

- **Ścieżki** w bazie są względne. Korzeń to `PHOTO_LIBRARY_ROOT` danej maszyny. Zamiana:
  `to_relative(root, path)`, `resolve_in_library(root, rel_path)` (odrzuca wyjście poza korzeń).
- **Kosz** to katalog `PHOTO_TRASH_DIR` (domyślnie `_kosz`) w korzeniu biblioteki.
  `asset_files.rel_path` zawsze wskazuje bieżące położenie pliku, także w koszu.
- **Dwa hasze:** `sha256` to cały plik (kontrola przy przenoszeniu), `content_hash` pomija tagi
  (porównywanie duplikatów). Liczy je skaner.
- **Pliki, których nie ma na dysku,** skaner oznacza przez `mark_files_missing`. Odczyty ich nie zwracają.
- **Klucze:** zasób `(library_id, group_key)` poza zasobami w koszu; plik `(library_id, rel_path)`.
  `group_key` nadaje skaner. Core nie parsuje nazw plików.

| funkcja | semantyka |
|---|---|
| `ensure_library(conn, name)` | `id` biblioteki, tworzy przy pierwszym użyciu |
| `upsert_asset(conn, library_id, group_key, files)` | zapis zasobu; `AssetBusyError`, gdy nie jest `active` |
| `get_asset`, `list_active_assets`, `list_assets_in_transit` | odczyt |
| `mark_files_missing(conn, file_ids)` | pliki zniknęły z dysku poza aplikacją |
| `list_exact_duplicates(conn, library_id)` | grupy: `complete` (wolno zachować) i `partial` (podzbiór plików) |
| `begin_trash`, `begin_restore` | zapis zamiaru dla całego zasobu |
| `finish_operation`, `fail_operation` | wynik dla jednego pliku |
| `list_unfinished_operations`, `list_operations` | uzgadnianie po awarii, historia |

Funkcje zapisujące wiele wierszy wymagają `transaction()` i odrzucają AUTOCOMMIT.

**Duplikaty `exact`:** porównywany jest zbiór `content_hash` plików zasobu. Różnica w samych
tagach nie ma znaczenia (także pliki `.xmp`), ale różne edycje z iPhone'a (`.AAE`) już tak. Sam JPG przy parze
RAF+JPG jest `partial`. W grupie musi zostać co najmniej jeden `complete`; pilnuje tego moduł kosza.

**Przenoszenie:** `begin_trash` (zatwierdzona transakcja) → `rename` → `finish_operation` albo
`fail_operation`. Stan zasobu wynika z operacji: `active`, `in_transit`, `trashed`. Zasób przeniesiony
częściowo zostaje `in_transit` do czasu cofnięcia i nie pojawia się wśród duplikatów.

**Moduł kosza** musi przed przeniesieniem sprawdzić na dysku plik oraz egzemplarz, który zostaje:
baza zna tylko stan z ostatniego skanu.

---

# Część v2 (bez zmian)

Wersja v2.0: **ZŁAMANIE kontraktu**. Warstwa bazy przeszła z psycopg (surowy SQL z `%s`) na
SQLAlchemy Core, a runner migracji SQL zastąpiono Alembikiem. Zmieniły się typ połączenia
i identyfikatory zwracane przez migracje. Nazwy, sygnatury (poza typem połączenia) i semantyka
funkcji repozytorium są zachowane. Serwisy (`scanner`, `embeddings`, `classifier_vlm`,
`quarantine`) jeszcze nie są dostosowane, patrz sekcja „Wpływ na serwisy”.

Poprzednio: v1.1 (`confidence_reason`, `list_analyses_for_photos`).

Publiczne API pakietu `photo_core` (dist `photo-core`). Moduły T2–T5 korzystają wyłącznie z tego API.
Zmiana sygnatury, nazwy kolumny lub semantyki upsertu wymaga zadania poprawkowego T1.x.
Core nie skanuje dysku, nie uruchamia modeli ML i nie przenosi plików.

## Konfiguracja

```python
from photo_core import CoreSettings, load_settings

settings = load_settings()  # CoreSettings; rzuca pydantic.ValidationError bez PHOTO_DB_URL
settings.photo_db_url  # str, wymagane, musi zaczynać się od postgresql:// lub postgres://
settings.ollama_host  # str | None, opcjonalne (OLLAMA_HOST)
```

- Źródła: zmienne środowiskowe, a potem plik `.env` w bieżącym katalogu (env ma pierwszeństwo).
- Inne klucze w `.env` są ignorowane (np. `POSTGRES_*`).
- Adres w `PHOTO_DB_URL` zostaje `postgresql://` lub `postgres://`. Core sam zamienia go na
  `postgresql+psycopg://` (driver psycopg v3, `psycopg[binary]`).

## Połączenie i transakcje (BREAKING)

```python
from photo_core import connect, make_engine, transaction, apply_migrations

conn = connect(url=None)  # sqlalchemy.Connection w trybie AUTOCOMMIT (url=None -> PHOTO_DB_URL)
with transaction() as tx:  # sqlalchemy.Connection w transakcji: commit przy wyjściu, rollback przy wyjątku
    ...
engine = make_engine(url=None)  # sqlalchemy.Engine (NullPool: każde połączenie to nowa sesja)
```

- Typ połączenia: `sqlalchemy.Connection`. Wcześniej `psycopg.Connection[dict]`.
- `connect()` zwraca AUTOCOMMIT: każda instrukcja jest zatwierdzana od razu. UWAGA: `conn.begin()`
  na takim połączeniu NIE tworzy transakcji po stronie bazy. Wiele zapisów naraz użyj `transaction()`
  albo `make_engine().begin()`.
- Wiersze są mapowane przez modele pydantic (wewnętrznie `RowMapping`), a nie jako `dict`.
- Surowy SQL: `conn.exec_driver_sql("... %s", (x,))` (paramstyle psycopg) albo `sqlalchemy.text()`.

### Migracje (Alembic)

```python
from photo_core import apply_migrations, list_migrations

list_migrations()  # ["001_init", "002_analysis_confidence_reason"], identyfikatory rewizji
with engine.begin() as tx:
    applied: list[str] = apply_migrations(tx)  # albo apply_migrations(engine)
```

- `apply_migrations(target: Engine | Connection) -> list[str]`. Zwraca identyfikatory rewizji
  **faktycznie zastosowanych** w tym wywołaniu (drugie wywołanie zwraca `[]`). Wcześniej zwracało
  nazwy plików `001_init.sql`. Zmiana formatu jest częścią złamania.
  - `Engine`: migracje w osobnej transakcji, zatwierdzanej na końcu.
  - `Connection` w transakcji: migracje dołączają do niej, zatwierdza wywołujący.
  - `Connection` w AUTOCOMMIT (z `connect()`): `ValueError`. Bez transakcji migracje nie byłyby atomowe.
- Wszystkie oczekujące rewizje idą w jednej transakcji pod blokadą `pg_advisory_xact_lock`
  (ten sam klucz co w v1.x). Równoległe uruchomienia czekają na siebie. Błąd cofa całość.
- Rewizje są w pakiecie: `photo_core/migrations/versions/` (`001_init.py`,
  `002_analysis_confidence_reason.py`), `env.py` w `photo_core/migrations/`. Konfiguracja Alemba
  jest programowa (bez `alembic.ini`), ścieżka liczona z `__file__`, więc działa z wheela i w obrazie.
- Rewizje są jednokierunkowe: `downgrade` rzuca `NotImplementedError`.

#### Przejście ze starej bazy (v1.x, runner SQL)

Stara baza ma tabelę `schema_migrations` z wpisami `001_init.sql` i `002_analysis_confidence_reason.sql`
oraz nie ma `alembic_version`. Przy pierwszym `apply_migrations` (jednorazowo, pod blokadą):

- jeśli `alembic_version` nie istnieje, a `schema_migrations` istnieje, wykonywany jest `stamp` na
  najnowszą rewizję, której nazwa jest w `schema_migrations` (zwykle `002_analysis_confidence_reason`;
  gdy jest tylko `001_init.sql`, stamp idzie na `001_init` i 002 zostaje zastosowana normalnie),
- tabele nie są tworzone ponownie, a stamp nie jest wliczany do zwróconej listy,
- tabela `schema_migrations` zostaje nietknięta i nie jest już zapisywana (nic nie jest kasowane).

Pusta baza: stosowane są wszystkie rewizje. Baza z już zapisanym `alembic_version`: normalny `upgrade head`.

## Modele (pydantic v2)

Enumy (`StrEnum`, wartości zapisane w bazie jako tekst):

- `ProcessingStatus`: `SCANNED="scanned"`, `EMBEDDED="embedded"`, `ANALYZED="analyzed"`, `ERROR="error"`.
  Kolumna `photos.status` ma CHECK ograniczający do tych czterech wartości.
- `PhotoCategory` (robocza lista, rozszerzalna bez migracji): `receipt`, `greeting_card`, `gif`,
  `screenshot`, `uniform`, `blurred`, `meme`, `document`, `other`.
- `KeepHint`: `keep`, `review`, `discard`. Wskazówka dla człowieka, bez skutków w core. Kolumna ma CHECK.

`PhotoRecord` (tabela `photos`):

| pole | typ | uwagi |
|---|---|---|
| `id` | `int \| None` | nadaje baza, stabilne przy upsercie |
| `path` | `str` | klucz naturalny, unikalny; przyjmuje też `pathlib.Path` |
| `sha256` | `str \| None` | 64 znaki hex, małe litery |
| `phash`, `dhash` | `str \| None` | hex, małe litery |
| `size_bytes` | `int` | >= 0 |
| `mtime` | `datetime` | **wymagana strefa czasowa** |
| `width`, `height` | `int \| None` | >= 0 |
| `is_animated` | `bool` | domyślnie `False` |
| `brightness`, `contrast`, `sharpness` | `float \| None` | |
| `origin_hints` | `list[str]` | domyślnie `[]`, np. `["WA", "no_exif"]` |
| `status` | `ProcessingStatus` | domyślnie `SCANNED` |
| `error` | `str \| None` | treść błędu dla `status=ERROR` |
| `created_at`, `updated_at` | `datetime \| None` | ustawia baza; przy zapisie ignorowane |

`PhotoAnalysis` (tabela `photo_analysis`, cache po `(sha256, model)`):
`sha256: str`, `model: str` (niepuste; zalecany format `"nazwa@prompt-vN"`), `category: PhotoCategory`,
`confidence: float` (0..1), `confidence_reason: str | None = None` (krótkie uzasadnienie pewności; obcinane ze spacji,
pusty po obcięciu = `None`, najwyżej 300 znaków, dłuższy tekst odrzucany, nie obcinany),
`keep_hint: KeepHint` (domyślnie `review`), `summary: str = ""`,
`tags: list[str] = []`, `ocr_excerpt: str | None`, `analyzed_at: datetime` (domyślnie teraz w UTC, z strefą).

`EmbeddingRecord` (tabela `photo_embeddings`): `photo_id: int`, `vector: list[float]` (niepusty),
`model_name: str`, `dim: int` (>= 1, musi równać się `len(vector)`), `created_at: datetime | None`.

Raporty:

- `DuplicateGroup`: `sha256: str`, `size_bytes: int`, `photos: list[PhotoRecord]` (min. 2). Właściwość `paths -> list[str]`.
- `DuplicatePair`: `left_id`, `right_id: int`, `left_path`, `right_path: str`, `hamming_distance: int` (>= 0).
  Liczone w warstwie raportów (T3), nie w bazie.

## Repozytorium

Wszystkie funkcje przyjmują `conn: sqlalchemy.Connection` (z `connect()` albo `transaction()`).
Sygnatury i zwracane typy są bez zmian względem v1.1. Zmienił się tylko typ `conn`.
Funkcje nie robią `commit` (poza AUTOCOMMIT z `connect()`). Wiele zapisów owiń w `transaction()`.

| funkcja | zwraca | semantyka |
|---|---|---|
| `upsert_photo(conn, record: PhotoRecord) -> int` | `id` | `INSERT ... ON CONFLICT (path) DO UPDATE` (wszystkie pola, `updated_at=now()`). |
| `get_photo_by_path(conn, path: str) -> PhotoRecord \| None` | | |
| `get_photos_by_sha256(conn, sha256: str) -> list[PhotoRecord]` | | posortowane po `path` |
| `list_sha256_groups(conn) -> list[DuplicateGroup]` | | tylko `sha256` występujący >1 raz |
| `list_photos_by_status(conn, status: ProcessingStatus) -> list[PhotoRecord]` | | posortowane po `path` |
| `update_status(conn, path: str, status: ProcessingStatus, error: str \| None = None) -> bool` | `True` jeśli wiersz istnieje | zmienia tylko status i `error` |
| `upsert_embedding(conn, record: EmbeddingRecord) -> None` | | `ON CONFLICT (photo_id, model_name) DO UPDATE` |
| `get_embedding(conn, photo_id: int, model_name: str) -> EmbeddingRecord \| None` | | |
| `list_photos_without_embedding(conn, model_name: str) -> list[PhotoRecord]` | | zdjęcia bez wektora z tym modelem (wejście T4) |
| `upsert_analysis(conn, analysis: PhotoAnalysis, photo_id: int) -> None` | | `ON CONFLICT (sha256, model) DO UPDATE` (zapisuje też `confidence_reason`); `photo_id` przechodzi na nowe zdjęcie |
| `get_analysis(conn, sha256: str, model: str) -> PhotoAnalysis \| None` | | cache: sprawdź przed analizą (T5) |
| `list_analyses_for_photos(conn, photo_ids: Sequence[int], model: str) -> dict[int, PhotoAnalysis]` | słownik `photos.id -> analiza` | analizy jednego modelu dla wielu zdjęć naraz (wejście quarantine, T3.x). Dopasowanie po `sha256` zdjęcia, więc duplikaty dostają ten sam wynik. Zdjęcia bez analizy nie występują w słowniku. Pusta lista daje `{}` bez zapytania. |

### Semantyka upsertu

- Klucze: `photos.path`; `photo_embeddings(photo_id, model_name)`; `photo_analysis(sha256, model)`.
- Ponowny zapis tego samego klucza aktualizuje wiersz i nie tworzy duplikatu. `id` zdjęcia się nie zmienia.
- Zapis nadpisuje **wszystkie** pola przekazanego modelu. Wywołujący przekazuje pełny rekord
  (np. ponowny skan rekordu `analyzed` ustawia `status=SCANNED`, jeśli tak go zbudujesz).
  Zmianę samego statusu rób przez `update_status`.
- `upsert_analysis` usuwa się razem ze zdjęciem (`ON DELETE CASCADE` na `photo_id`). Dwa pliki o tym samym
  `sha256` współdzielą jeden wpis cache.

## Schemat (skrót, rewizja `001_init`)

- `photos`: `id BIGSERIAL PK`, `path TEXT UNIQUE NOT NULL`, `sha256`, `phash`, `dhash`, `size_bytes BIGINT`,
  `mtime TIMESTAMPTZ`, `width`, `height`, `is_animated`, `brightness`, `contrast`, `sharpness`,
  `origin_hints TEXT[]`, `status TEXT` (CHECK), `error`, `created_at`, `updated_at`.
  Indeksy: `sha256`, `phash`, `status`.
- `photo_embeddings`: PK `(photo_id, model_name)`, FK `photo_id -> photos.id ON DELETE CASCADE`,
  `dim INT`, `vector DOUBLE PRECISION[]` (CHECK `cardinality(vector) = dim`), `created_at`.
- `photo_analysis`: `id BIGSERIAL PK`, FK `photo_id -> photos.id ON DELETE CASCADE`, `sha256`, `model`,
  `category TEXT`, `confidence`, `confidence_reason` (rewizja `002_analysis_confidence_reason`, CHECK długości <= 300),
  `keep_hint` (CHECK), `summary`, `tags TEXT[]`, `ocr_excerpt`, `analyzed_at`.
  UNIQUE `(sha256, model)`.

Definicje tabel w kodzie: `photo_core/tables.py` (SQLAlchemy `MetaData`). Źródłem prawdy o schemacie
są rewizje Alembic. Test `test_metadata_matches_migrated_schema` pilnuje zgodności obu.
Schemat po rewizjach jest identyczny jak w v1.1 (sprawdzone porównaniem katalogu `pg_catalog`).

## Ograniczenia

- Brak pgvector w T1. Wektor to `double precision[]`. Podobieństwo liczy się w Pythonie.
- Core nie zawiera operacji na plikach, skanowania ani modeli ML.

## Wpływ na serwisy (do zrobienia poza core)

Serwisy nie zostały zmienione w tym zadaniu i na razie używają API v1.x. Z v2.0 każdy z nich
przestanie działać, dopóki nie zostanie przepisany:

- `scanner` (`src/photo_scanner/scan.py`, `cli.py`, testy): `CoreStore` przekazuje do repozytorium
  połączenie psycopg. `cli.py` wywołuje `apply_migrations(conn)` na połączeniu AUTOCOMMIT. Zmiana:
  `make_engine()` do migracji, `connect()`/`transaction()` do zapisów (typ `sqlalchemy.Connection`).
- `embeddings` (`src/photo_embeddings/service.py`, `search.py`): surowy SQL z `%s` przez psycopg.
  Do przepisania na `exec_driver_sql` albo `text()`. `with connect() as conn:` w `cli.py` działa bez zmian.
- `classifier_vlm` (`src/photo_classifier/repository.py`, `cache.py`, `batch.py`, testy): własny SQL
  z `%s` i `status = ANY(%(statuses)s)`, zależny od psycopg. Do przepisania.
- `quarantine` (`src/photo_quarantine/records.py`, `review.py`, `cli.py`): `load_active_records(conn: psycopg.Connection)`
  i `SELECT ... = ANY(%s)`. Do przepisania na `sqlalchemy.Connection`. `except psycopg.Error`
  w `cli.py` nie złapie błędów SQLAlchemy (opakowane w `sqlalchemy.exc.DBAPIError`), więc obsługę trzeba rozszerzyć.
- Testy `services/*/tests/conftest.py` (`scanner`, `embeddings`, `classifier_vlm`, `quarantine`) używają
  `connect(pg_url)` + `apply_migrations(conn)` na AUTOCOMMIT, więc też wymagają `make_engine` i `transaction`.
