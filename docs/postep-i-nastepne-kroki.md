# Postęp prac i następne kroki

Written for: właściciela projektu (Ty), jako stan prac na dziś i lista tego, co zostało.
Szczegóły zadań: [plan-implementacji.md](plan-implementacji.md). Zakres funkcjonalny: [plan-pracy.md](plan-pracy.md).

## 1. Stan ogólny

| Zadanie | Zakres | Status | Uwagi |
|---|---|---|---|
| T0 | Środowisko, uv workspace, compose PostgreSQL, generator obrazów testowych | Zrobione | Repo bez commitów |
| T1 | `packages/core`: modele, migracje, repozytorium, konfiguracja | Zrobione | Kontrakt w `packages/core/CONTRACT.md` |
| T1.x | `core`: pole `confidence_reason`, migracja 002, odczyt wsadowy | Zrobione | |
| T1.y | `core` na SQLAlchemy Core + Alembic (zamiast ręcznego SQL i własnego runnera) | Zrobione | Złamanie kontraktu: v2.0; przejście ze starej `schema_migrations` |
| T1.z | Dostosowanie serwisów do core v2 (scanner, embeddings, classifier_vlm, quarantine) | Zrobione | Pełna weryfikacja: ruff OK, 210 testów bez bazy, 55 z bazą |
| T2 | `services/scanner`: hashe, pHash/dHash, statystyki, idempotentny skan, CLI | Zrobione | HEIC/HEIF dodane (`pillow-heif`) |
| T2d | Dockerfile skanera i `compose/scanner.yml` (`:ro`) | Zrobione | Obraz amd64 zbudowany, testowany na Macu |
| T3 | `services/quarantine`: raporty, dry-run, `move --apply`, `undo` | Zrobione | Bez zmian w bazie po przeniesieniu |
| T3.x | `quarantine`: sekcja „do przejrzenia” z podpowiedzią od sąsiadów | Zrobione | Wymaga konfiguracji modelu (patrz sekcja 4) |
| T3.y | `quarantine`: wydajność podpowiedzi i deduplikacja | Zrobione | Wektory wczytywane raz; kopie tego samego sha256 liczone raz |
| T4 | `services/embeddings`: encoder (open_clip, extra `models`), podobieństwo, grupowanie | Zrobione z zastrzeżeniem | Model nie zweryfikowany na wagach |
| T4b | Dobór progów podobieństwa na Twoich zdjęciach | Nie zlecone | Wymaga zdjęć testowych |
| T5a | `classifier_vlm`: schemat, interfejs, cache, obsługa błędów | Zrobione | |
| T5a.x | `classifier_vlm`: `confidence_reason`, `prompt-v2`, `keep_hint = review` | Zrobione | |
| T5b | Backend Ollama (i ewentualnie Claude API) | Nie zlecone | Czeka na decyzję o modelu |
| T6 | Wdrożenie: NAS, harmonogram, dzienny obieg | Nie zlecone | |
| T7 | Przegląd końcowy względem „Definition of Done” | Nie zlecone | |

## 2. Co zostało zrobione (w skrócie)

- **Środowisko:** uv workspace z pakietami `packages/core` i `services/{scanner,embeddings,classifier_vlm,quarantine}`. `uv sync`, `ruff` i `pytest` działają.
- **Baza:** PostgreSQL w compose. Testy bazy używają testcontainers (`postgres:16`), a nie żywej bazy. Testy z markerem `docker` wymagają działającego Dockera.
- **Skaner:** SHA-256, pHash/dHash po normalizacji EXIF, wymiary, animacja, jasność/kontrast/ostrość, wskazówki pochodzenia (`WA`, `no_exif`). Idempotentny: niezmienione pliki są pomijane. Uszkodzone pliki dostają status `error` i nie przerywają skanu. HEIC/HEIF obsługiwane.
- **Kwarantanna:** raport (konsola, JSON, CSV), grupy duplikatów (sha256), bliskie kopie (pHash, próg 10), kandydaci jakościowi (GIF, jednolite, rozmazane). Domyślnie dry-run. `move --apply` przenosi do katalogu do przeglądu z logiem JSONL, `undo` cofa. Nic nie jest kasowane.
- **Klasyfikator:** wynik zgodny ze schematem (kategoria, pewność, `keep_hint`, opis, tagi, OCR, `confidence_reason`). Cache po `sha256` i `model@prompt-v2`. Reguła przeglądu: kategoria `other` albo pewność poniżej progu (domyślnie 0.7, env `CLASSIFIER_REVIEW_CONFIDENCE`) daje `keep_hint = review`. Brak drugiej opinii (decyzja).
- **Embeddingi:** interfejs encodera, implementacja open_clip (ładowana leniwie, extra `models`), wyszukiwanie kosinusowe, grupowanie po progu, benchmark w `services/embeddings/scripts/bench.py`.

Liczby testów z ostatnich przebiegów (bez bazy / z bazą): core 38 / 25, scanner 16 / 2, embeddings 125 / 5, classifier 54 / 6, quarantine 48 / 8. Ruff przechodzi na całym repo.

## 3. Decyzje podjęte

1. **Testy bazy:** testcontainers, nie żywy Postgres.
2. **Ollama** jako pierwszy backend VLM. Claude API, jeśli w ogóle, dopiero później.
3. **Przegląd zamiast drugiej opinii:** `other` albo pewność poniżej progu idzie od razu do przeglądu.
4. **Podpowiedź od sąsiadów** tylko w raporcie. Nic nie jest zapisywane do bazy.
5. **Migracje SQL** w pakiecie `core`, zapis zastosowanych w `schema_migrations`.
6. **Wektory** jako `double precision[]`, bez pgvector.
7. **Ścieżki w bazie są absolutne**, a zdjęcia muszą być montowane pod tą samą ścieżką w hoście i kontenerze (`PHOTOS_DIR`).
8. **Uruchamianie skanu:** zadanie jednorazowe (`docker compose ... run --rm`), cykliczność przez harmonogram zadań na NAS, nie przez demona w compose.
9. **Kontener quarantine działa jako root**, bo wolumen zdjęć musi być zapisywalny na NAS. Świadomy kompromis.

## 4. Otwarte decyzje (potrzebne od Ciebie)

1. **Selektor klasyfikatora.** Obecnie wybiera tylko zdjęcia `scanned` lub `embedded`. Po analizie zdjęcie dostaje `analyzed` i nie wraca do kolejki. Proponowane rozwiązanie: wybór po braku analizy dla aktualnego klucza `model@prompt-v2`, bez polegania na statusie. Zgoda?
2. **Zmiana progu przeglądu nie unieważnia cache.** Wynik zapisany z progiem 0.7 zachowa `keep_hint` po zmianie progu. Czy podbijać wersję klucza przy zmianie progu, czy przeliczać ręcznie?
3. **Wyniki `prompt-v1`** nie mają reguły przeglądu i nie są przeliczane. Quarantine czyta tylko klucz `@prompt-v2`. Czy przeliczyć stare wyniki, czy je zignorować?
4. **Status i ścieżki po przeniesieniu** (quarantine). Po `move --apply` wiersze w `photos` wskazują stare ścieżki, a status się nie zmienia. Proponowane: aktualizować `photos.path` po przeniesieniu i przywracać po `undo`.
5. **Model klasyfikatora w konfiguracji.** Quarantine potrzebuje nazwy modelu w formacie `model@prompt-v2`, a nie ma jeszcze miejsca, w którym klasyfikator ją zapisuje. Do ustalenia przy T5b. Tymczasowo: `QUARANTINE_REVIEW_MODEL` w `.env`.
6. **Model VLM** do T5b, np. wynik `ollama list` na Twoim Macu.
7. **Zdjęcia testowe** (100–300) do T4b, w tym duplikaty, zmienione rozmiary, GIF-y, zrzuty ekranu, paragony, zdjęcia z komunikatorów. Bez nich progi zostają domyślne.
8. **Commit repozytorium.** Repo ma `git init`, ale bez commitów. Kiedy zrobić pierwszy commit?
9. ~~Kopia przeglądanego zdjęcia w podpowiedzi.~~ **Rozwiązane:** kopie zdjęcia przeglądanego (ten sam `sha256`) są wykluczone z podpowiedzi. Kopie innych zdjęć nadal liczą się raz.

## 5. Do zrobienia (kolejność)

**Po decyzjach z sekcji 4:**
1. **Selektor klasyfikatora** (punkt 4.1) i zmiana progu z unieważnianiem cache (4.2). Zmiana w `classifier_vlm`, bez zmian w core.
2. **Aktualizacja ścieżek po przeniesieniu** (4.4). Zmiana w `quarantine` (i ewentualnie w `core` dla funkcji aktualizacji). Wymaga przeglądu, bo dotyka danych.
3. **T5b:** backend Ollama (`OllamaBackend`), konfiguracja modelu, zapis nazwy modelu do miejsca czytanego przez quarantine (4.5). Test na próbce 20–50 zdjęć, wynik do oceny ręcznej.
4. **T4 weryfikacja:** pierwsze uruchomienie `RUN_MODEL_TESTS=1 uv run pytest -m models` po `uv sync --extra models`, czyli potwierdzenie API open_clip. Pomiar czasu i pamięci na M1 na 50–100 zdjęciach.
5. **T4b:** progi pHash i kosinusowy na Twoich zdjęciach, wynik jako wartości domyślne w konfiguracji.
6. **T6 — wdrożenie:**
   - `.env` z `PHOTOS_DIR`, `PHOTO_DB_URL`, `POSTGRES_*`, `QUARANTINE_REVIEW_MODEL`, `CLASSIFIER_REVIEW_CONFIDENCE` (dopisać do `.env.example`, bo brakuje ich tam dziś).
   - Baza: `docker compose --project-directory . --env-file .env -f compose/postgres.yml up -d`.
   - Build obrazu skanera na `linux/amd64` i uruchomienie na NAS. Sprawdzić uprawnienia plików dla UID 10001.
   - Zadanie cykliczne w Zadaniach DSM: `docker compose ... -f compose/scanner.yml run --rm scanner`.
   - Ręczny dzienny obieg: raport kwarantanny, przegląd, dopiero potem `move --apply`.
7. **T7 — przegląd końcowy:** świeży agent sprawdza kod względem „Definition of Done” z `plan-pracy.md`, sekcja 4.
8. **Commit** stanu repo, po ustaleniu z Tobą (punkt 4.8).

## 6. Ryzyka i ograniczenia znane dziś

- **Wiarygodność pewności modelu:** `confidence` to liczba podana przez model, nie skalibrowane prawdopodobieństwo. Próg 0.7 jest startowy i wymaga sprawdzenia na próbce.
- **Embeddingi CLIP** oceniają podobieństwo wizualne, nie znaczeniowe. Podpowiedź od sąsiadów to wskazówka, nie wynik.
- **Wydajność porównań pHash** w quarantine jest O(n²) w Pythonie. Dla bardzo dużych bibliotek (dziesiątki tysięcy zdjęć) trzeba będzie BK-tree albo pgvector.
- **Model open_clip** nie został zweryfikowany na prawdziwych wagach. Pierwsze uruchomienie może ujawnić błędy w wywołaniach API.
- **Obraz skanera ma ok. 568 MB**, głównie przez `scipy` (zależność `imagehash`). Do rozważenia później.
- **Testy na NAS** nie były wykonywane. Test obrazu odbył się na emulacji amd64 na Macu.
- **Ścieżki w bazie** zależą od punktu montowania. Ten sam katalog zeskanowany natywnie i w kontenerze da dwa zestawy rekordów.
- **Symlinki:** skaner nie podąża za dowiązaniami wskazującymi poza `PHOTOS_DIR`.
- **Stan repozytorium:** brak commitów; zmiany w `uv.lock` pochodzą z kilku `uv add`.

## 7. Następne kroki (najbliższe)

1. Przeczytać raport T3.y, gdy przyjdzie, i ocenić zmianę.
2. Podjąć decyzje z sekcji 4 (przynajmniej 4.1, 4.2 i 4.5), bo blokują kolejne prace.
3. Dostarczyć zdjęcia testowe (4.7), żeby ruszyć T4b.
4. Zlecić T5b, gdy znasz model VLM (4.6).
