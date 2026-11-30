# Plan implementacji: Analizator zdjęć (delegowanie do subagentów)

Plan wykonawczy dla zakresu opisanego w [plan-pracy.md](plan-pracy.md). Repozytorium jest na etapie greenfield (brak kodu, brak git).

## Context
`docs/plan-pracy.md` opisuje modułowy pipeline w Pythonie (`uv` workspace, PostgreSQL, Docker): `core` → `scanner` → `quarantine` → `embeddings` → `classifier_vlm` → wdrożenie. Ten plan zamienia fazy 0–6 na zadania, które orkiestrator (główna sesja) deleguje do subagentów. Każdy subagent dostaje samowystarczalny brief i zwraca ustandaryzowany raport (wynik + problemy).

## Zasady orkiestracji
- **Orkiestrator** uruchamia agentów (typ `general-purpose`), czyta raporty, weryfikuje kryteria akceptacji (sam uruchamia `uv run ruff check` i `uv run pytest`), dopiero potem odblokowuje zadania zależne. Deklaracji „zrobione" bez weryfikacji nie przyjmujemy.
- **Kontrakty między modułami** (schemat DB, modele pydantic, API repozytorium) są zamrażane w T1. Późniejsi agenci ich nie zmieniają. Potrzebną zmianę zgłaszają w raporcie jako problem, a decyzję podejmuje orkiestrator.
- **Rozłączne zakresy plików:** agent edytuje tylko swój katalog (`services/<x>/` albo `packages/core/`). Dzięki temu zadania z tej samej fali mogą iść równolegle (opcjonalnie `isolation: worktree`, wymaga `git init` w T0).
- **Bezpieczeństwo:** zero automatycznego kasowania, `dry-run` domyślnie, testy tylko na kopii lub syntetycznych danych, żadnych prawdziwych zdjęć w repo. Klucze API wyłącznie ze zmiennych środowiskowych.
- **Decyzje poza zakresem agentów** (pytamy użytkownika): ścieżka do kopii testowych zdjęć, wybór backendu VLM (Ollama vs Claude API), model embeddingów.

## Szablon briefu dla subagenta
```
Cel: <1–2 zdania>
Kontekst: przeczytaj docs/plan-pracy.md (sekcja Faza N) i docs/plan-implementacji.md (zadanie Tx)
Zakres plików: edytujesz TYLKO <ścieżki>; nie zmieniaj kontraktów z T1
Wejście: <artefakty z poprzednich zadań, ścieżki>
Do zrobienia: <lista kroków>
Kryteria akceptacji: <komendy, które muszą przejść>
Ograniczenia: bez kasowania plików użytkownika, dry-run, bez sekretów w kodzie
Raport: w formacie poniżej
```

## Format raportu subagenta
```
## Raport Tx
Status: DONE | DONE_WITH_CONCERNS | BLOCKED
Wynik: co powstało (lista plików/komend)
Weryfikacja: wynik ruff / pytest / ręcznych testów (fragment outputu)
Decyzje: co wybrano i dlaczego (odchylenia od planu)
Problemy / ryzyka: trudności, obejścia, otwarte pytania
Wpływ na inne zadania: zmiany kontraktów, wymagane poprawki w innych modułach
```

## Graf zależności i fale
```
Fala 0:  T0 (środowisko)
Fala 1:  T1 (core)                                  ← zamraża kontrakty
Fala 2:  T2 (scanner) ∥ T4 (embeddings) ∥ T5a (classifier: schema, interfejs, cache)
Fala 3:  T3 (quarantine) ∥ T2d (Docker scanner)     [T3 wymaga T2]
Fala 4:  T5b (backendy VLM), T4b (progi podobieństwa)
Fala 5:  T6 (integracja, wdrożenie NAS), T7 (przegląd końcowy)
```
Uwaga: T4 i T5a zależą tylko od `core` (tabele `photo_embeddings`, `photo_analysis`), więc mogą ruszyć równolegle ze skanerem. Testy end-to-end wymagają jednak danych ze skanera.

## Zadania

### T0 — Środowisko i szkielet (Faza 0)
- **Zakres:** korzeń repo, `compose/postgres.yml`, `docs/`.
- **Zrobić:** `git init`; `uv` workspace (root `pyproject.toml` z `[tool.uv.workspace] members = ["packages/*", "services/*"]`, `ruff`, `pytest`); puste pakiety `packages/core` oraz `services/{scanner,embeddings,classifier_vlm,quarantine}` z `pyproject.toml` i `src/<pkg>/__init__.py`; `compose/postgres.yml` (PostgreSQL, wolumen, port, zmienne env); `.gitignore`, `.env.example`; generator syntetycznych obrazów w `tests/fixtures` (Pillow: duplikat, przeskalowana kopia, GIF animowany, obraz jednolity, obraz rozmyty, obraz z orientacją EXIF).
- **Akceptacja:** `uv sync` działa; `uv run ruff check .` i `uv run pytest` przechodzą (smoke testy); `docker compose -f compose/postgres.yml up -d` startuje bazę.
- **Zależności:** brak. **Pytanie przed startem:** czy istnieje już folder z kopią 100–300 zdjęć (krok 4 Fazy 0 wykonuje użytkownik).

### T1 — `packages/core` (Faza 1), zamraża kontrakty
- **Zrobić:** statusy (`scanned`, `embedded`, `analyzed`, `error`) i kategorie jako `StrEnum`; modele pydantic (`PhotoRecord`, `PhotoAnalysis`, `EmbeddingRecord`, raporty); schemat SQL i migracje (`photos`, `photo_embeddings`, `photo_analysis`; unikalny klucz po `path`, indeksy po `sha256` i `phash`); repozytorium z idempotentnym upsertem (`INSERT … ON CONFLICT`); konfiguracja z env (`pydantic-settings`); testy pytest na PostgreSQL z T0 (lub testcontainers).
- **Akceptacja:** ruff i pytest zielone; ponowny zapis tego samego rekordu nie duplikuje danych; `packages/core/CONTRACT.md` opisuje publiczne API (wejście dla T2–T5).
- **Zależności:** T0.

### T2 — `services/scanner` (Faza 2)
- **Zrobić:** przechodzenie po katalogach (`pathlib`); filtr rozszerzeń i plików tymczasowych; odporność na uszkodzone pliki (log i status `error`); normalizacja EXIF (`ImageOps.exif_transpose`) przed `pHash`/`dHash` (`imagehash`); `sha256` strumieniowo; wymiary; `is_animated`; statystyki jasności, kontrastu i ostrości (wariancja Laplasjanu); wskazówki pochodzenia (`WA` w nazwie, brak EXIF); idempotencja po `mtime` + `size_bytes` + `sha256`; CLI `uv run photo-scanner <dir>`; zapis przez `core`.
- **Akceptacja:** testy: duplikaty mają równy `sha256`; przeskalowana kopia ma bliski `phash`; uszkodzony plik nie przerywa skanu; drugi przebieg nic nie zmienia; ruff zielony; skan kopii testowej działa tylko do odczytu.
- **Zależności:** T1.

### T2d — Dockerfile scannera
- **Zrobić:** lekki obraz (multi-stage, `uv`); `compose/scanner.yml` z wolumenem `:ro`; build `--platform linux/amd64`.
- **Akceptacja:** kontener skanuje folder testowy w `:ro`; próba zapisu do wolumenu zdjęć kończy się błędem, a skan nie.
- **Zależności:** T2.

### T3 — `services/quarantine` (Faza 3)
- **Zrobić:** zapytania o grupy `sha256` i pary `phash` (próg odległości Hamminga konfigurowalny); kandydaci: GIF, jednolite, rozmazane; raport w konsoli, JSON lub CSV; **dry-run domyślnie**; przenoszenie tylko z flagą `--apply` do katalogu „do przejrzenia” (podział na powód); log operacji JSONL umożliwiający cofnięcie; nigdy nie kasuje; `Dockerfile` i `compose/quarantine.yml` (`:rw`).
- **Akceptacja:** testy na katalogu tymczasowym: dry-run nie zmienia systemu plików; `--apply` przenosi pliki i zapisuje log; cofnięcie z logu przywraca pliki; kolizje nazw obsłużone.
- **Zależności:** T1, T2 (dane w bazie).

### T4 — `services/embeddings` (Faza 4)
- **Zrobić:** wybór modelu (propozycja: CLIP lub SigLIP przez `open_clip` albo `sentence-transformers`; urządzenie `mps` z fallbackiem na CPU); batchowe pobieranie rekordów bez embeddingu; zapis wektora wraz z `model_name` i `dim`; wykrywanie zmiany modelu; wyszukiwanie najbliższych (cosine). **Do decyzji w zadaniu:** `pgvector` wymaga obrazu PostgreSQL z rozszerzeniem, więc agent ocenia opcje (pgvector vs numpy w pamięci) i raportuje; komenda `similar <id>` i grupowanie serii.
- **Akceptacja:** testy z małym lub zamockowanym modelem (bez pobierania wag w CI); pomiar czasu i pamięci na próbce 50–100 zdjęć na M1 zapisany w raporcie; zapis idempotentny.
- **Zależności:** T1 (testy na realnych danych po T2).

### T5a — `services/classifier_vlm`: schemat, interfejs, cache (Faza 5, kroki 1–2 częściowo)
- **Zrobić:** model pydantic wyniku (`category`, `confidence`, `keep_hint`, `summary`, `tags`, `ocr_excerpt`); `Protocol VisionBackend`; selektor rekordów do analizy (niejednoznaczne, wybrane kategorie, limit partii); cache po `sha256`; obsługa błędu pojedynczego zdjęcia bez przerywania partii; `FakeBackend` do testów.
- **Akceptacja:** testy na `FakeBackend`: cache trafia; błąd jednego rekordu nie przerywa partii; walidacja odrzuca niepoprawny JSON.
- **Zależności:** T1.

### T5b — Backendy VLM
- **Zrobić:** `ClaudeBackend` (oficjalne SDK `anthropic`, klucz z env, wynik zgodny ze schematem; **przed implementacją załadować skill `claude-api`** w celu sprawdzenia aktualnych ID modeli i parametrów); `OllamaBackend` (HTTP, lokalny VLM); przełączanie backendu w konfiguracji; limit kosztów (maks. liczba zdjęć, downscale przed wysyłką); retry z backoffem.
- **Akceptacja:** testy z mockiem HTTP; ręczny test na 20–50 zdjęciach wymaga klucza lub Ollamy po stronie użytkownika, więc agent przygotowuje komendę i skrypt oceny, a uruchomienie należy do użytkownika (lub odbywa się za jego zgodą); prompt i wyniki próbki w raporcie.
- **Zależności:** T5a. **Decyzja użytkownika:** który backend jako pierwszy.

### T4b — Progi podobieństwa
- Skrypt lub notebook oceniający progi `phash` (Hamming) i cosine na materiale użytkownika; wynik: rekomendowane wartości domyślne w konfiguracji.
- **Zależności:** T2, T4, dane od użytkownika.

### T6 — Integracja i wdrożenie (Faza 6)
- **Zrobić:** `compose` dla NAS (skaner cyklicznie `:ro`, PostgreSQL, trwałe wolumeny); instrukcja `docs/wdrozenie-nas.md` (harmonogram zadań na Synology, build `amd64`, zmienne env); `Makefile` lub skrypty codziennego obiegu; opcjonalnie zapis tagów przez `exiftool` **wyłącznie na kopii**.
- **Akceptacja:** pełny przebieg na danych testowych: scan → raport dry-run → embeddings → analiza VLM (próbka). Wdrożenie na prawdziwym NAS wykonuje użytkownik.
- **Zależności:** T2d, T3, T4, T5b.

### T7 — Przegląd końcowy (niezależny agent)
- Świeży agent czyta kod i sprawdza „Definition of Done” z sekcji 4 `plan-pracy.md`: ruff i pytest, idempotencja, obsługa błędów pojedynczych plików, dry-run. Zwraca listę rozbieżności; poprawki wracają do właściwych agentów.

## Obsługa problemów
- `BLOCKED`: orkiestrator czyta raport i rozstrzyga sam, jeśli to wybór techniczny, albo pyta użytkownika. Zadania zależne czekają.
- `DONE_WITH_CONCERNS`: orkiestrator ocenia wpływ. Zmiana kontraktu `core` to osobne zadanie poprawkowe T1.x, po którym równoległe zadania są odświeżane.
- Każdy raport jest dopisywany do `docs/raporty/Tx.md` (prowadzi orkiestrator), co daje ciągły dziennik postępu.

## Weryfikacja całości
1. `uv sync && uv run ruff check . && uv run pytest` w korzeniu: zielone.
2. `docker compose -f compose/postgres.yml up -d`, skan folderu testowego; powtórny skan nie tworzy duplikatów (`SELECT count(*)` stabilne).
3. `quarantine` w dry-run pokazuje oczekiwane grupy; `--apply` na kopii, potem cofnięcie z logu.
4. Kontener scannera działa z `:ro`.
5. Embeddings: `similar` zwraca sensowne sąsiedztwo na próbce; VLM: wynik zgodny ze schematem, cache działa przy drugim uruchomieniu.
