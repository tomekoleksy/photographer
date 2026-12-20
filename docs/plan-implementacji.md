# Plan implementacji: Analizator zdjęć (delegowanie do subagentów)

Plan wykonawczy dla zakresu opisanego w [plan-pracy.md](plan-pracy.md) (wersja z GUI w przeglądarce, workerem i kolejką zadań, API oraz klientem AI na Macu). Stan zrealizowanych zadań: [postep-i-nastepne-kroki.md](postep-i-nastepne-kroki.md).

## Context
`docs/plan-pracy.md` opisuje system: `uv` workspace, PostgreSQL z `pgvector`, Docker na Synology; procesy `api` (FastAPI + Jinja2 + HTMX), `worker` (fale 1–3 na NAS-ie) i `ai-client` (Mac: embeddingi + Ollama, komunikacja wyłącznie przez API, lokalny outbox).

Zadania T0–T5a zostały zrealizowane według **wcześniejszej, terminalowej wersji planu** (skaner i kwarantanna jako CLI, ścieżki absolutne, wektory jako `double precision[]`, brak GUI). Ten dokument zachowuje je jako fundament i dodaje zadania potrzebne, by dojść do nowej architektury. Zadania „v” (np. T1.v) oznaczają **przebudowę istniejącego modułu** pod nowy plan.

## Zasady orkiestracji
- **Orkiestrator** uruchamia agentów (typ `general-purpose`), czyta raporty, weryfikuje kryteria akceptacji (sam uruchamia `uv run ruff check` i `uv run pytest`), dopiero potem odblokowuje zadania zależne. Deklaracji „zrobione" bez weryfikacji nie przyjmujemy.
- **Kontrakty między modułami** (schemat DB, modele pydantic, API repozytorium, schemat `/worker/v1/*`) są zamrażane na końcu T1.v i T8. Późniejsi agenci ich nie zmieniają. Potrzebną zmianę zgłaszają w raporcie jako problem, a decyzję podejmuje orkiestrator.
- **Rozłączne zakresy plików:** agent edytuje tylko swój katalog (`services/<x>/`, `packages/core/` albo `packages/contracts/`). Dzięki temu zadania z tej samej fali mogą iść równolegle (opcjonalnie `isolation: worktree`).
- **Zasada dostępu do bazy:** do bazy łączą się wyłącznie `api` i `worker` (kontenery NAS-a). `ai-client` i każdy kod uruchamiany poza NAS-em używa tylko API; agent nie dodaje mu zależności od `photo_core` ani od sterownika bazy.
- **Bezpieczeństwo:** zero automatycznego kasowania (przenoszenie do kosza, odwracalne), `dry-run` przed każdą operacją na plikach, testy tylko na kopii lub syntetycznych danych, żadnych prawdziwych zdjęć w repo. Sekrety (`WORKER_TOKEN`, hasło bazy) wyłącznie ze zmiennych środowiskowych.
- **Ścieżki:** każdy parametr ścieżki przyjmowany przez API jest walidowany względem dozwolonych korzeni (testy *path traversal* są częścią akceptacji).
- **Decyzje poza zakresem agentów** (pytamy użytkownika): ścieżka do kopii testowych zdjęć, wybór modeli (VLM w Ollamie, model embeddingów), układ katalogów na NAS-ie, migracja istniejących danych.
- **Bez zewnętrznych usług AI:** przetwarzanie wyłącznie lokalne (Ollama). Nie dodajemy klientów Claude API ani innych zewnętrznych dostawców.

## Szablon briefu dla subagenta
```
Cel: <1–2 zdania>
Kontekst: przeczytaj docs/plan-pracy.md (sekcja Faza N) i docs/plan-implementacji.md (zadanie Tx)
Zakres plików: edytujesz TYLKO <ścieżki>; nie zmieniaj zamrożonych kontraktów
Wejście: <artefakty z poprzednich zadań, ścieżki>
Do zrobienia: <lista kroków>
Kryteria akceptacji: <komendy, które muszą przejść>
Ograniczenia: bez kasowania plików użytkownika, dry-run, bez sekretów w kodzie, zasada dostępu do bazy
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
Zrealizowane:  T0, T1(.x/.y/.z), T2, T2d, T3(.x/.y), T4, T5a(.x)      ← fundament z wersji terminalowej

Fala A:  T1.v (core v3: schemat pod nowy plan, pgvector, ścieżki względne)   ← zamraża kontrakty v3
         T8   (packages/contracts: modele API, w tym /worker/v1/*)
Fala B:  T2.v (scanner jako biblioteka fal 1–3, reguły kategorii)
         ∥ T3.v (quarantine jako biblioteka: kosz, file_operations, cofanie)
         ∥ T4.v (embeddings: sam encoder, bez dostępu do bazy)
         ∥ T5.v (classifier_vlm: sam backend i schemat, bez dostępu do bazy)
Fala C:  T9  (worker: kolejka, fale 1–3)
         ∥ T10a (api: biblioteki, przeglądarka katalogów, zadania, odczyt, miniatury)
         → T10b (api: akcje przenoszenia/cofania)  ∥ T10c (api: /worker/v1/*)
Fala D:  T11 (GUI: Jinja2 + HTMX)   [wymaga T10a, T10b]
         ∥ T12 (ai_client + outbox) [wymaga T8, T10c, T4.v, T5.v]
         → T5b (backend Ollama w ai_client, test na próbce)
Fala E:  T6 (integracja, wdrożenie na NAS), T4b (progi), T7 (przegląd końcowy)
```
Uwaga: T4.v i T5.v nie zależą od API, więc mogą ruszyć równolegle ze zmianami skanera. Testy end-to-end wymagają jednak T9 i T10.

## Zadania zrealizowane (fundament)
Szczegóły i uwagi: [postep-i-nastepne-kroki.md](postep-i-nastepne-kroki.md).
- **T0** środowisko, `uv` workspace, `compose/postgres.yml`, generator obrazów testowych.
- **T1 (+ .x, .y, .z)** `packages/core`: modele, migracje (SQLAlchemy Core + Alembic), repozytorium, konfiguracja.
- **T2 / T2d** `services/scanner`: hasze, statystyki, idempotentny skan, CLI; Dockerfile i `compose/scanner.yml`.
- **T3 (+ .x, .y)** `services/quarantine`: raporty, dry-run, `move --apply`, `undo`, podpowiedź od sąsiadów.
- **T4** `services/embeddings`: encoder `open_clip`, podobieństwo, grupowanie.
- **T5a (+ .x)** `services/classifier_vlm`: schemat, interfejs, cache, `prompt-v2`.

## Zadania do wykonania

### T1.v — `packages/core` v3 (Faza 1 nowego planu), zamraża kontrakty v3
- **Zakres:** `packages/core/`, migracje Alembic.
- **Zrobić:**
  - **Obraz bazy:** `pgvector/pgvector:pg16` w `compose/postgres.yml` i w testcontainers; migracja `CREATE EXTENSION vector`.
  - **Nowe tabele:** `libraries` (`root_path`, `trash_path`), `photo_metadata` (wybrane pola EXIF + pełny EXIF jako JSON), `duplicate_groups` / `duplicate_members`, `jobs`, `job_items`, `photo_labels` (`category`, `score`, `source`, wersja; ręczne `manual` nie nadpisywane), `file_operations`.
  - **Ścieżki:** `photos.path` względna wobec `libraries.root_path` (plus `library_id`); funkcja składania ścieżki bezwzględnej i walidacji (brak wyjścia poza korzeń).
  - **Wektory:** przejście z `double precision[]` na `vector(N)` z jawnym zapisem modelu i wymiarowości; indeks wektorowy.
  - **Kolejka:** dodawanie zadań, atomowe pobieranie (`SELECT … FOR UPDATE SKIP LOCKED`), heartbeat, odzyskiwanie zadań i dzierżaw `job_items` po wygaśnięciu, pauza/anulowanie, blokada jednego aktywnego skanu na bibliotekę.
  - **Migracja danych:** skrypt przenoszący istniejące rekordy (ścieżki absolutne → biblioteka + ścieżka względna; wektory) albo jawna decyzja o przeskanowaniu od zera. **Najpierw raport z propozycją do akceptacji orkiestratora.**
  - `packages/core/CONTRACT.md` w wersji v3 (publiczne API repozytorium i kolejki).
- **Akceptacja:** ruff i pytest zielone (w tym testy z bazą z `pgvector`); współbieżne pobieranie zadań przez dwa procesy nie daje duplikatów; powtórny zapis tego samego rekordu nie duplikuje danych; wyniki z wygasłą dzierżawą obsługiwane zgodnie z planem (zapis przyjęty, jeśli `sha256` się zgadza).
- **Zależności:** T1.z. **Uwaga:** zmiana łamiąca kontrakt v2 → po zakończeniu T2.v–T5.v odświeżają integrację.

### T8 — `packages/contracts` (modele API)
- **Zakres:** `packages/contracts/` (nowy pakiet, bez zależności od bazy i od `photo_core`).
- **Zrobić:** modele pydantic żądań i odpowiedzi: `lease`, `heartbeat`, `results` (embedding: wektor + model + wymiarowość; VLM: schemat wyniku, `confidence_reason`, wersja promptu), `failures`, odpowiedź z częściowym sukcesem (listy przyjętych i odrzuconych pozycji z powodem), klucz idempotencji; wersjonowanie schematu.
- **Akceptacja:** testy serializacji i walidacji (zły wymiar, brak pola, nieznana wersja); pakiet instaluje się bez `photo_core`; ruff zielony.
- **Zależności:** T1.v (nazwy kluczy naturalnych).

### T2.v — `services/scanner` jako biblioteka fal 1–3 (Faza 2 nowego planu)
- **Zrobić:** wydzielić funkcje fal wywoływane przez worker (nie tylko CLI):
  - **fala 1:** szybki indeks (ścieżka względna, rozmiar, `mtime`), wykluczenia (`_kosz/`, `@eaDir`, `#recycle`);
  - **fala 2:** istniejące hasze i statystyki + pełny EXIF do `photo_metadata`; **bez miniatur**;
  - **fala 3:** grupowanie `exact` (`sha256`) i `near` (`phash` z indeksem/bucketingiem zamiast O(n²), próg konfigurowalny), sugerowany egzemplarz do zachowania; **klasyfikacja regułowa** do `photo_labels` według tabeli kategorii z sekcji 4 planu (`solid_color`, `blurry`, `animated`, `messenger`, `screenshot`, `text_document`, `receipt`, `meme`, `low_res`, `overexposed`, `no_exif`) z wersjonowaną konfiguracją progów;
  - raportowanie postępu (`done/total`) i sprawdzanie flagi wstrzymania/anulowania między partiami; równoległość z limitem zasobów.
  - CLI `photo-scanner` zostaje jako narzędzie deweloperskie.
- **Akceptacja:** testy: duplikaty, przeskalowana kopia, uszkodzony plik, drugi przebieg bez zmian, wznowienie po przerwaniu, wykluczenia katalogów, po kilka przykładów każdej kategorii na danych syntetycznych; ruff zielony; skan tylko do odczytu.
- **Zależności:** T1.v.

### T3.v — `services/quarantine` jako biblioteka kosza (Faza 4 nowego planu)
- **Zrobić:** przeniesienie logiki do API wywoływanego przez `api`: plan przeniesienia (*dry-run*), wykonanie, cofnięcie; atomowy `rename` w obrębie wolumenu (fallback kopiuj-zweryfikuj-usuń); zachowanie struktury w koszu (`_kosz/`), obsługa kolizji nazw; zapis każdej operacji w `file_operations`; odmowa przeniesienia ostatniego egzemplarza grupy bez jawnego potwierdzenia; spójna aktualizacja `photos` po przeniesieniu i po cofnięciu. Dotychczasowe CLI (`move --apply`, `undo`, raporty) pozostaje jako narzędzie pomocnicze, ale bez własnej logiki; log JSONL zastępuje `file_operations` (migracja formatu, jeśli potrzebna).
- **Akceptacja:** testy na katalogach tymczasowych: dry-run nie zmienia plików; przeniesienie zapisuje operację; cofnięcie przywraca; kolizje; ochrona ostatniego egzemplarza; ścieżki spoza biblioteki odrzucone; ruff zielony.
- **Zależności:** T1.v.

### T4.v — `services/embeddings` jako biblioteka encodera
- **Zrobić:** odseparować encoder (`open_clip`, `mps` z fallbackiem na CPU) od dostępu do bazy: wejście = obraz/bajty, wyjście = wektor + `model_name` + `dim`; wsadowe liczenie; wykrywanie zmiany modelu po stronie klienta (nazwa i wymiar zgłaszane przy `lease`/`results`). Usunąć zależność od `photo_core` i sterownika bazy. Podobieństwo i grupowanie po stronie serwera przechodzą do `api` jako zapytania `pgvector` (T10a). Klasyfikacja *zero-shot* (opisy tekstowe kategorii → etykiety `source = embedding`) jako funkcja biblioteki.
- **Akceptacja:** testy z zamockowanym modelem; brak importów `photo_core`/sterownika bazy (test importów); pomiar czasu i pamięci na 50–100 zdjęciach na M1 w raporcie; ruff zielony.
- **Zależności:** T8 (kształt wyniku). Weryfikacja na prawdziwych wagach: `RUN_MODEL_TESTS=1 uv run pytest -m models`.

### T5.v — `services/classifier_vlm` jako biblioteka backendu
- **Zrobić:** zostawić schemat wyniku, `Protocol VisionBackend`, `FakeBackend`, `prompt-v2` i regułę przeglądu; usunąć dostęp do bazy i cache po `sha256` z biblioteki (cache jest teraz po stronie serwera: `lease` nie wydaje zdjęć, które mają wynik dla `model@prompt-version`). Selektor zdjęć do analizy przechodzi do API (`lease`, T10c). Zakładamy wyłącznie lokalne modele (Ollama); **bez** `ClaudeBackend`.
- **Akceptacja:** testy na `FakeBackend`: błąd jednego zdjęcia nie przerywa partii; walidacja odrzuca niepoprawny JSON; brak importów bazy; ruff zielony.
- **Zależności:** T8.

### T9 — `services/worker` (Faza 3 nowego planu)
- **Zakres:** `services/worker/`, Dockerfile.
- **Zrobić:** pętla pobierająca zadania z kolejki, rejestr typów zadań (fale 1–3), łańcuch „pełne przetwarzanie biblioteki”, pauza/wznowienie/anulowanie, `SIGTERM`, heartbeat i odzyskiwanie po awarii; **bez** obsługi zadań `embed`/`vlm` (to klienci AI przez API); `Dockerfile` (`linux/amd64`, wolumen zdjęć `:ro`).
- **Akceptacja:** testy: restart w trakcie fali, anulowanie, błąd pliku, dwa workery naraz; kontener skanuje folder testowy w `:ro`, próba zapisu do wolumenu zdjęć kończy się błędem; ruff zielony.
- **Zależności:** T1.v, T2.v.

### T10a — `services/api`: biblioteki, zadania, odczyt, miniatury (Faza 4 nowego planu)
- **Zakres:** `services/api/` (szkielet aplikacji FastAPI, Dockerfile).
- **Zrobić:** `GET /fs/browse` (w granicach `PHOTO_ALLOWED_ROOTS`), CRUD `/libraries` z walidacjami (korzeń, kosz, wspólny punkt montowania), `POST /libraries/{id}/scan`, zadania i ich sterowanie, SSE z postępem; `duplicate-groups`, `photos/{id}` (EXIF), kategorie i listy zdjęć w kategorii, `POST /photos/labels`; miniatury `GET /photos/{id}/thumb?size=thumb|preview|ai|vlm`: generowane na żądanie, cache na dysku z limitem i usuwaniem najdawniej używanych (`thumb`, `preview`), `ai` i `vlm` w locie bez cache, klucz `sha256`+rozmiar, blokada per klucz i limit równoległości, `ETag`/`immutable`, obrazek zastępczy dla uszkodzonego pliku; zapytania podobieństwa (`pgvector`) dla „serii podobnych ujęć”.
- **Akceptacja:** testy `TestClient`; testy bezpieczeństwa ścieżek (`..`, symlinki, ścieżki spoza korzeni); test cache miniatur (limit, kolizje, równoległe żądania); ruff zielony.
- **Zależności:** T1.v, T2.v.

### T10b — `services/api`: akcje na plikach
- **Zrobić:** `POST /actions/move-to-trash` (z `dry-run`, walidacja listy `photo_id`, ochrona ostatniego egzemplarza), `POST /actions/restore`; historia operacji; `PHOTO_READONLY`; ochrona CSRF (token w formularzach HTMX, kontrola `Origin`/`Host`).
- **Akceptacja:** testy end-to-end na katalogach tymczasowych; tryb tylko do odczytu odrzuca akcje; żądanie bez tokenu CSRF odrzucone; ruff zielony.
- **Zależności:** T3.v, T10a.

### T10c — `services/api`: `/worker/v1/*`
- **Zrobić:** `lease` (partie z `SKIP LOCKED`; `embed` tylko zdjęcia bez wektora dla danego modelu, `vlm` tylko szara strefa lub wybrana kategoria, bez zdjęć mających już wynik dla `model@prompt-version`), `heartbeat`, `results` (idempotentny po kluczu naturalnym, przyjmowanie wyników po wygaśnięciu dzierżawy przy zgodnym `sha256`, częściowy sukces partii, walidacja wymiaru wektora), `failures` (licznik prób); autoryzacja `WORKER_TOKEN`.
- **Akceptacja:** testy: wygasanie dzierżawy, wynik po wygaśnięciu, dwóch klientów naraz, powtórne wysłanie, zły token, niezgodny wymiar lub `sha256`; ruff zielony.
- **Zależności:** T1.v, T8, T10a (szkielet aplikacji).

### T11 — GUI (Faza 5 nowego planu)
- **Zakres:** `services/api/src/photo_api/{templates,static,routes}`.
- **Zrobić:** szablony Jinja2 + HTMX (bez Node.js): biblioteki z przeglądarką katalogów, postęp zadań (odświeżanie fragmentów), lista grup duplikatów, porównywarka (ścieżka, rozmiar, wymiary, EXIF, `sha256`, wyróżnione różnice, sugerowany egzemplarz), okno podsumowania przeniesienia, historia i przywracanie, **widok „Kategorie”** (kafelki, galeria, zaznaczanie zakresem, suwak pewności, ręczna korekta etykiet, przenoszenie do kosza).
- **Akceptacja:** testy renderowania widoków i fragmentów; jeden scenariusz end-to-end (dodaj bibliotekę → skan → duplikaty → przeniesienie → cofnięcie), opcjonalnie Playwright; ruff zielony.
- **Zależności:** T10a, T10b.

### T12 — `services/ai_client` z outboxem (Faza 6 nowego planu)
- **Zakres:** `services/ai_client/` (zależności: `contracts`, `embeddings`, `classifier_vlm`; **bez** `photo_core`).
- **Zrobić:** pętla *lease → pobranie obrazów (równolegle, z limitem) → embedding/VLM → zapis do outboxu → wysyłka*; heartbeat w tle; konfiguracja (`API_URL`, `WORKER_TOKEN`, modele, rozmiar partii); łagodne zamknięcie; **outbox** (SQLite WAL, klucz idempotencji UNIQUE, statusy `pending/sent/rejected`, nadawca z *backoffem* i *jitterem*, limity `OUTBOX_MAX_ITEMS`/`OUTBOX_MAX_MB`, opróżnianie outboxu przed pobraniem nowych zadań, polecenia `outbox status|flush|retry-rejected|purge-sent`); niedostępność `api` nie jest błędem zdjęcia; niedostępność Ollamy wstrzymuje i ponawia.
- **Akceptacja:** testy z atrapą API i atrapą modelu: ubicie procesu między obliczeniem a wysyłką nie gubi wyniku; `api` niedostępne przez dłuższy czas, potem powrót; wygaśnięcie dzierżawy przed wysyłką; powtórne wysłanie; odrzucenie `4xx` trafia do `rejected`; test importów (brak bazy); ruff zielony.
- **Zależności:** T8, T10c, T4.v, T5.v.

### T5b — Backend Ollama w `ai_client`
- **Zrobić:** `OllamaBackend` (HTTP do `localhost`), wybór modelu w konfiguracji, retry z backoffem, obsługa braku modelu; skrypt oceny na próbce 20–50 zdjęć porównujący 2–3 modele (trafność kategorii, jakość OCR paragonów, czas, pamięć); zapis nazwy modelu i wersji promptu w wyniku (`model@prompt-version`).
- **Akceptacja:** testy z mockiem HTTP; ręczny test wymaga Ollamy po stronie użytkownika – agent przygotowuje komendę i skrypt oceny, uruchomienie należy do użytkownika; prompt i wyniki próbki w raporcie.
- **Zależności:** T12. **Decyzja użytkownika:** model VLM (np. wynik `ollama list`).

### T4b — Progi podobieństwa i kategorii
- Skrypt lub notebook oceniający progi `phash` (Hamming), kosinusowy oraz progi reguł kategorii (`blurry`, `solid_color`, …) na materiale użytkownika; wynik: rekomendowane wartości domyślne w konfiguracji.
- **Zależności:** T2.v, T4.v, dane od użytkownika.

### T6 — Integracja i wdrożenie na NAS (Faza 8 nowego planu)
- **Zrobić:** `compose/app.yml` (`postgres` z `pgvector`, `api` `:rw`, `worker` `:ro`, limity CPU/RAM, port bazy nieopublikowany), `.env.example` (w tym `PHOTO_ROOT`, `PHOTO_ALLOWED_ROOTS`, `WORKER_TOKEN`, `APP_UID`/`APP_GID`, `THUMB_CACHE_MAX_GB`), instrukcja `docs/wdrozenie-nas.md` według sekcji „Instalacja na Synology” w planie (układ `root/biblioteka` + `root/_kosz` montowany jako jeden wolumen, użytkownik DSM zamiast `root`, `pg_dump` + Hyper Backup, zapora, build `amd64` i przeniesienie obrazu); wycofanie `compose/scanner.yml` i `compose/quarantine.yml`; skrypty codziennego obiegu; opcjonalnie zapis tagów przez `exiftool` **wyłącznie na kopii**.
- **Akceptacja:** pełny przebieg na danych testowych: dodanie biblioteki w GUI → skan → duplikaty i kategorie → przeniesienie i cofnięcie → embeddingi i VLM z `ai-client` (próbka) → symulowana awaria `api` bez utraty wyników z outboxu. Wdrożenie na prawdziwym NAS wykonuje użytkownik; test, jak Synology Photos zachowuje się wobec `_kosz`, na kopii.
- **Zależności:** T9, T10b, T10c, T11, T12.

### T7 — Przegląd końcowy (niezależny agent)
- Świeży agent czyta kod i sprawdza „Definition of Done” z sekcji 6 `plan-pracy.md`: ruff i pytest, idempotencja, obsługa błędów pojedynczych plików, dry-run i odwracalność operacji, brak dostępu do bazy poza kontenerami NAS-a (importy `ai_client`), walidacja ścieżek. Zwraca listę rozbieżności; poprawki wracają do właściwych agentów.

## Obsługa problemów
- `BLOCKED`: orkiestrator czyta raport i rozstrzyga sam, jeśli to wybór techniczny, albo pyta użytkownika. Zadania zależne czekają.
- `DONE_WITH_CONCERNS`: orkiestrator ocenia wpływ. Zmiana zamrożonego kontraktu (`core` v3, `contracts`) to osobne zadanie poprawkowe (T1.v.x / T8.x), po którym równoległe zadania są odświeżane.
- Każdy raport jest dopisywany do `docs/raporty/Tx.md` (prowadzi orkiestrator), co daje ciągły dziennik postępu.

## Weryfikacja całości
1. `uv sync && uv run ruff check . && uv run pytest` w korzeniu: zielone.
2. `docker compose -f compose/postgres.yml up -d` (obraz z `pgvector`), skan folderu testowego; powtórny skan nie tworzy duplikatów (`SELECT count(*)` stabilne).
3. GUI: dodanie biblioteki, postęp fal, grupy duplikatów z metadanymi, przeniesienie do `_kosz` w `dry-run` i faktycznie, cofnięcie z historii.
4. Kategorie: galeria wypełnia się według reguł; ręczna korekta etykiety przetrwała ponowny skan.
5. Kontener `worker` działa z `:ro` na zdjęcia; port Postgresa nie jest dostępny spoza sieci Dockera.
6. `ai-client`: embeddingi i VLM zapisane przez API; po wyłączeniu `api` w trakcie pracy wyniki czekają w outboxie i po powrocie są dosynchronizowane bez duplikatów; test importów potwierdza brak dostępu do bazy.
