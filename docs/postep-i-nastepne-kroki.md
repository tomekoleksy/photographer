# Postęp prac i następne kroki

Written for: właściciela projektu (Ty), jako stan prac na dziś i lista tego, co zostało.
Szczegóły zadań: [plan-implementacji.md](plan-implementacji.md). Zakres funkcjonalny: [plan-pracy.md](plan-pracy.md).

**Ważne:** dotychczasowy kod powstał według wcześniejszej, terminalowej wersji planu. Nowy plan (GUI w przeglądarce, `worker` z kolejką zadań, `api`, klient AI na Macu z outboxem, `pgvector`, ścieżki względne, kosz) zmienia część wcześniejszych decyzji. Sekcja 3 pokazuje, co przestaje obowiązywać, a sekcja 5, jakie zadania dochodzą.

## 1. Stan ogólny

### Zrealizowane (wersja terminalowa, fundament)

| Zadanie | Zakres | Status | Uwagi |
|---|---|---|---|
| T0 | Środowisko, uv workspace, compose PostgreSQL, generator obrazów testowych | Zrobione | Repo bez commitów |
| T1 | `packages/core`: modele, migracje, repozytorium, konfiguracja | Zrobione | Kontrakt v2 w `packages/core/CONTRACT.md` |
| T1.x | `core`: pole `confidence_reason`, migracja 002, odczyt wsadowy | Zrobione | |
| T1.y | `core` na SQLAlchemy Core + Alembic | Zrobione | Złamanie kontraktu: v2.0 |
| T1.z | Dostosowanie serwisów do core v2 | Zrobione | ruff OK, 210 testów bez bazy, 55 z bazą |
| T2 | `services/scanner`: hashe, pHash/dHash, statystyki, idempotentny skan, CLI | Zrobione | HEIC/HEIF dodane (`pillow-heif`) |
| T2d | Dockerfile skanera i `compose/scanner.yml` (`:ro`) | Zrobione | **Zastąpione przez T9/T6** (`worker`, `compose/app.yml`) |
| T3 | `services/quarantine`: raporty, dry-run, `move --apply`, `undo` | Zrobione | Przejdzie w bibliotekę kosza (T3.v) |
| T3.x | `quarantine`: sekcja „do przejrzenia” z podpowiedzią od sąsiadów | Zrobione | Wymaga konfiguracji modelu |
| T3.y | `quarantine`: wydajność podpowiedzi i deduplikacja | Zrobione | |
| T4 | `services/embeddings`: encoder (open_clip, extra `models`), podobieństwo, grupowanie | Zrobione z zastrzeżeniem | Model nie zweryfikowany na wagach |
| T5a | `classifier_vlm`: schemat, interfejs, cache, obsługa błędów | Zrobione | |
| T5a.x | `classifier_vlm`: `confidence_reason`, `prompt-v2`, `keep_hint = review` | Zrobione | |

### Do wykonania (nowy plan)

| Zadanie | Zakres | Status | Zależności |
|---|---|---|---|
| T1.v | `core` v3: `pgvector`, ścieżki względne, tabele `libraries`, `photo_metadata`, `duplicate_*`, `jobs`, `job_items`, `photo_labels`, `file_operations`, kolejka; migracja danych | Nie zlecone | T1.z |
| T8 | `packages/contracts`: modele API (`lease`, `results`, …) | Nie zlecone | T1.v |
| T2.v | `scanner` jako biblioteka fal 1–3, EXIF do bazy, grupowanie `exact`/`near`, reguły kategorii | Nie zlecone | T1.v |
| T3.v | `quarantine` jako biblioteka kosza: `file_operations`, cofanie, ochrona ostatniego egzemplarza | Nie zlecone | T1.v |
| T4.v | `embeddings`: sam encoder, bez dostępu do bazy; *zero-shot* | Nie zlecone | T8 |
| T5.v | `classifier_vlm`: sam backend i schemat, bez bazy i bez cache lokalnego | Nie zlecone | T8 |
| T9 | `worker`: kolejka, fale 1–3, Dockerfile | Nie zlecone | T1.v, T2.v |
| T10a | `api`: biblioteki, przeglądarka katalogów, zadania, odczyt, miniatury na żądanie | Nie zlecone | T1.v, T2.v |
| T10b | `api`: akcje przeniesienia i cofania, CSRF | Nie zlecone | T3.v, T10a |
| T10c | `api`: `/worker/v1/*` (lease, heartbeat, results, failures) | Nie zlecone | T1.v, T8, T10a |
| T11 | GUI (Jinja2 + HTMX): duplikaty, porównywarka, kategorie, historia | Nie zlecone | T10a, T10b |
| T12 | `ai_client` z outboxem | Nie zlecone | T8, T10c, T4.v, T5.v |
| T5b | Backend Ollama w `ai_client`, ocena modeli na próbce | Nie zlecone | T12; czeka na decyzję o modelu |
| T4b | Dobór progów (pHash, kosinus, reguły kategorii) | Nie zlecone | T2.v, T4.v; wymaga zdjęć testowych |
| T6 | Wdrożenie na NAS: `compose/app.yml`, instrukcja, harmonogram | Nie zlecone | T9–T12 |
| T7 | Przegląd końcowy względem „Definition of Done” (sekcja 6 planu) | Nie zlecone | wszystkie |

## 2. Co zostało zrobione (w skrócie)

- **Środowisko:** uv workspace z pakietami `packages/core` i `services/{scanner,embeddings,classifier_vlm,quarantine}`. `uv sync`, `ruff` i `pytest` działają.
- **Baza:** PostgreSQL w compose. Testy bazy używają testcontainers (`postgres:16`; do zmiany na obraz z `pgvector`). Testy z markerem `docker` wymagają działającego Dockera.
- **Skaner:** SHA-256, pHash/dHash po normalizacji EXIF, wymiary, animacja, jasność/kontrast/ostrość, wskazówki pochodzenia (`WA`, `no_exif`). Idempotentny. Uszkodzone pliki dostają status `error` i nie przerywają skanu. HEIC/HEIF obsługiwane.
- **Kwarantanna:** raport (konsola, JSON, CSV), grupy duplikatów (sha256), bliskie kopie (pHash, próg 10), kandydaci jakościowi. Domyślnie dry-run. `move --apply` z logiem JSONL, `undo` cofa. Nic nie jest kasowane.
- **Klasyfikator:** wynik zgodny ze schematem (kategoria, pewność, `keep_hint`, opis, tagi, OCR, `confidence_reason`). Cache po `sha256` i `model@prompt-v2`. Reguła przeglądu: `other` albo pewność poniżej progu (0.7, env `CLASSIFIER_REVIEW_CONFIDENCE`) daje `keep_hint = review`.
- **Embeddingi:** interfejs encodera, implementacja open_clip (leniwie, extra `models`), wyszukiwanie kosinusowe, grupowanie po progu, benchmark `services/embeddings/scripts/bench.py`.

Liczby testów z ostatnich przebiegów (bez bazy / z bazą): core 38 / 25, scanner 16 / 2, embeddings 125 / 5, classifier 54 / 6, quarantine 48 / 8. Ruff przechodzi na całym repo.

## 3. Decyzje: co obowiązuje, a co zmienia nowy plan

| # | Dotychczasowa decyzja | Status wg nowego planu |
|---|---|---|
| 1 | Testy bazy przez testcontainers | **Obowiązuje**, ale obraz zmienia się na `pgvector/pgvector:pg16` |
| 2 | Ollama jako pierwszy backend VLM, Claude API później | **Zawężona:** wyłącznie lokalne modele (Ollama); Claude API wypada z zakresu |
| 3 | Przegląd zamiast drugiej opinii (`other` lub pewność < progu → przegląd) | **Obowiązuje** |
| 4 | Podpowiedź od sąsiadów tylko w raporcie, bez zapisu do bazy | **Obowiązuje**; w GUI dojdzie jako źródło etykiety, jeśli zdecydujesz |
| 5 | Migracje SQL w `core` | **Obowiązuje** (Alembic); dochodzą migracje v3 |
| 6 | Wektory jako `double precision[]`, bez pgvector | **Zastąpiona:** `pgvector`, kolumna `vector(N)` z zapisem modelu i wymiarowości; wymaga migracji (T1.v) |
| 7 | Ścieżki w bazie absolutne, `PHOTOS_DIR` taki sam na hoście i w kontenerze | **Zastąpiona:** ścieżka względna wobec `libraries.root_path`; znika problem dwóch zestawów rekordów dla tego samego katalogu |
| 8 | Skan jako zadanie jednorazowe (`compose run --rm`) i harmonogram DSM | **Zastąpiona:** stały `worker` z kolejką zadań sterowaną z GUI; cykliczność opcjonalnie z GUI |
| 9 | Kontener quarantine jako root | **Zastąpiona:** `api` działa jako dedykowany użytkownik DSM (UID/GID), tylko `api` ma `:rw` |

Nowe decyzje z planu pracy, które obowiązują od teraz:
- GUI w przeglądarce (FastAPI + Jinja2 + HTMX, bez Node.js), dostęp tylko z sieci wewnętrznej, bez logowania; CSRF dla akcji zapisu.
- Dostęp do bazy tylko z kontenerów NAS-a (`api`, `worker`); `ai-client` na Macu rozmawia wyłącznie z API (`/worker/v1/*`, `WORKER_TOKEN`).
- Outbox po stronie klienta AI (SQLite): wynik najpierw na dysk, potem wysyłka; `api` przyjmuje wyniki po wygaśnięciu dzierżawy, jeśli `sha256` się zgadza.
- „Usunięcie” = przeniesienie do `_kosz/` w tym samym folderze głównym co zdjęcia (jeden punkt montowania), odwracalne dzięki `file_operations`.
- Miniatury tylko na żądanie z cache o limicie rozmiaru; rozmiary `ai`/`vlm` w locie, bez cache.
- Kategorie do przeglądu (jeden kolor, rozmyte, GIF-y, komunikatory, screenshoty, tekst/dokumenty, paragony, memy, …) z etykietami o źródle `rule`/`embedding`/`vlm`/`manual`.

## 4. Otwarte decyzje (potrzebne od Ciebie)

**Nowe, wynikające ze zmiany planu**
1. **Migracja istniejących danych (T1.v).** Czy przenosić dotychczasowe rekordy (ścieżki absolutne → biblioteka + ścieżka względna, wektory → `vector(N)`), czy po prostu przeskanować od zera na kopii testowej? Przy tak wczesnym etapie proponuję przeskanowanie od zera i pominięcie skryptu migracji danych, ale **schemat migrujemy** w Alembicu.
2. **Model embeddingów i wymiarowość.** Kolumna `vector(N)` potrzebuje stałego N, więc model trzeba wybrać przed T1.v (np. wynik T4 po weryfikacji na wagach). Czy zostajemy przy obecnym modelu `open_clip`?
3. **Układ katalogów na NAS-ie.** Ścieżka folderu głównego (np. `/volume1/zdjecia`) z podfolderami `biblioteka/` i `_kosz/`; czy jest on źródłem Synology Photos? (wpływa na widoczność `_kosz`.)
4. **Użytkownik DSM** (UID/GID) dla aplikacji z prawem zapisu do folderu głównego.
5. **Token `WORKER_TOKEN`:** zostaje jako jedyny element uwierzytelniania (zalecane), czy rezygnujemy?

**Z poprzedniej listy (nadal aktualne lub przeformułowane)**
6. **Selektor klasyfikatora (dawne 4.1).** *Rozwiązane planem:* `lease` wybiera zdjęcia bez wyniku dla `model@prompt-version`, bez polegania na statusie. Do potwierdzenia: zgoda na takie rozwiązanie w T10c.
7. **Zmiana progu przeglądu a cache (dawne 4.2).** Propozycja dopasowana do nowej architektury: przechowywać surową `confidence` i obliczać `keep_hint = review` przy odczycie z bieżącego progu, zamiast zapisywać go w cache. Wtedy zmiana progu nie wymaga unieważniania ani ponownej analizy. Zgoda?
8. **Wyniki `prompt-v1` (dawne 4.3).** Czy przeliczyć, czy zignorować? Po zmianie planu proponuję zignorować (analiza VLM i tak ruszy od nowa w `ai-client`).
9. **Status i ścieżki po przeniesieniu (dawne 4.4).** *Zastąpione planem:* operacje zapisuje tabela `file_operations`; po przeniesieniu aktualizujemy `photos` (stan `moved` i nowa ścieżka), po cofnięciu przywracamy. Do potwierdzenia przy T3.v.
10. **Model klasyfikatora w konfiguracji (dawne 4.5).** *Zastąpione planem:* klient zgłasza `model@prompt-version` przy `results`, więc `QUARANTINE_REVIEW_MODEL` nie jest już potrzebny; raport i GUI czytają wersję z bazy.
11. **Model VLM do T5b (dawne 4.6),** np. wynik `ollama list` na Twoim Macu. Plan zakłada porównanie 2–3 lokalnych modeli na próbce.
12. **Zdjęcia testowe (dawne 4.7)** (100–300) do T4b i do testów całości: duplikaty, zmienione rozmiary, GIF-y, zrzuty ekranu, paragony, zdjęcia z komunikatorów.
13. **Commit repozytorium (dawne 4.8).** Repo ma `git init`, ale bez commitów. Proponuję zrobić commit obecnego stanu **przed** T1.v, żeby mieć punkt powrotu przed przebudową.

## 5. Do zrobienia (kolejność)

0. **Commit stanu terminalowego** (punkt 4.13) jako punkt odniesienia.
1. **Decyzje 4.1–4.5** (migracja danych, model embeddingów, układ NAS, UID/GID, token).
2. **Fala A:** T1.v (core v3: `pgvector`, ścieżki względne, nowe tabele, kolejka), potem T8 (`contracts`).
3. **Fala B (równolegle):** T2.v scanner jako biblioteka fal i reguł kategorii, T3.v kosz i `file_operations`, T4.v encoder bez bazy, T5.v backend bez bazy.
4. **Fala C:** T9 `worker`; T10a `api` (odczyt, miniatury, zadania), następnie T10b (akcje) i T10c (`/worker/v1/*`).
5. **Fala D:** T11 GUI; T12 `ai_client` z outboxem; T5b backend Ollama i test na próbce 20–50 zdjęć.
6. **T4 weryfikacja:** `RUN_MODEL_TESTS=1 uv run pytest -m models` po `uv sync --extra models`; pomiar czasu i pamięci na M1 na 50–100 zdjęciach (można wykonać już teraz, niezależnie od przebudowy; potrzebne do decyzji 4.2).
7. **T4b:** progi pHash, kosinusowy i reguł kategorii na Twoich zdjęciach.
8. **T6 — wdrożenie** według `docs/wdrozenie-nas.md` (powstaje w T6) i sekcji „Instalacja na Synology” w planie pracy: `.env` z `PHOTO_ROOT`, `PHOTO_ALLOWED_ROOTS`, `WORKER_TOKEN`, `APP_UID`/`APP_GID`, `THUMB_CACHE_MAX_GB`, `POSTGRES_*`; projekt `compose/app.yml` w Container Manager; zapora DSM; `pg_dump` w Hyper Backup; test na kopii, w tym zachowanie Synology Photos wobec `_kosz`.
9. **T7 — przegląd końcowy** względem „Definition of Done” (sekcja 6 planu pracy).

## 6. Ryzyka i ograniczenia znane dziś

- **Przebudowa łamie kontrakt `core` (v2 → v3).** Wszystkie moduły trzeba dostosować; dlatego commit przed T1.v i mała fala A.
- **Wiarygodność pewności modelu:** `confidence` to liczba podana przez model, nie skalibrowane prawdopodobieństwo. Próg 0.7 jest startowy.
- **Embeddingi CLIP** oceniają podobieństwo wizualne, nie znaczeniowe. Podpowiedź od sąsiadów to wskazówka.
- **Model `open_clip` nie został zweryfikowany na prawdziwych wagach.** Pierwsze uruchomienie może ujawnić błędy w wywołaniach API.
- **Reguły dla `text_document`, `receipt`, `meme`** dają we wstępnej warstwie sporo fałszywych trafień; wiarygodne wyniki dopiero po embeddingach i VLM.
- **Wydajność porównań pHash:** obecne O(n²) w Pythonie ma zniknąć w T2.v (indeks/bucketing).
- **Obraz skanera ok. 568 MB** (głównie `scipy` z `imagehash`); po zmianie obraz `photo-app` obejmuje `api` i `worker`, więc rozmiar warto ponownie ocenić.
- **Testy na NAS** nie były wykonywane (obraz testowany na emulacji amd64 na Macu).
- **Synology Photos a `_kosz`:** nie wiadomo, czy zignoruje katalog; do sprawdzenia na kopii.
- **Symlinki:** skaner nie podąża za dowiązaniami wskazującymi poza korzeń biblioteki.
- **Pierwsze oglądanie galerii** generuje miniatury na żądanie, więc pierwsze wejście w dużą kategorię jest wolniejsze (limit równoległości i rozgrzewanie następnej strony łagodzą to).
- **Stan repozytorium:** brak commitów; zmiany w `uv.lock` pochodzą z kilku `uv add`.

## 7. Następne kroki (najbliższe)

1. Zrobić commit obecnego stanu (4.13).
2. Podjąć decyzje 4.1–4.5 (blokują T1.v) oraz 4.7 i 4.9.
3. Zlecić T1.v, a po jego zamrożeniu T8 i równolegle T2.v, T3.v, T4.v, T5.v.
4. Dostarczyć zdjęcia testowe (4.12) i nazwę modelu VLM (4.11), żeby ruszyć T4b i T5b.
