# Plan pracy: Analizator zdjęć i wyszukiwarka duplikatów (architektura modułowa z `uv`, Dockerem i interfejsem webowym)

## 1. Cel projektu i architektura ogólna

Celem projektu jest samodzielne zbudowanie od zera modułowego systemu w Pythonie do indeksowania, deduplikacji, kategoryzacji („śmieciowe” obrazy, paragony, kartki z życzeniami z komunikatorów, GIF-y, ujęcia rozmazane/jednolite) oraz opcjonalnego opisywania zdjęć przy użyciu przetwarzania warstwowego. Całością steruje się z **interfejsu graficznego w przeglądarce**, a terminal służy tylko do uruchomienia i diagnostyki.

### Główne scenariusze użytkownika
1. **Konfiguracja biblioteki:** użytkownik wskazuje w GUI folder ze zdjęciami (oraz folder „kosza”) i zapisuje go jako *bibliotekę*.
2. **Przetwarzanie w tle:** po kliknięciu „Skanuj” serwis asynchronicznie indeksuje folder i przetwarza zdjęcia **falami** (patrz niżej); GUI pokazuje postęp na żywo, a przetwarzanie można wstrzymać, wznowić lub przerwać.
3. **Porównywarka wizualna:** po zakończeniu fali deduplikacji użytkownik przegląda grupy duplikatów obok siebie (podgląd, ścieżka, rozmiar, wymiary, EXIF), wybiera, które zachować, i jednym kliknięciem **przenosi pozostałe do dedykowanego folderu-kosza** (z możliwością cofnięcia).
4. **Przeglądanie kategorii:** zdjęcia automatycznie przypisane do kategorii „do przejrzenia” (patrz sekcja 4) użytkownik ogląda w galerii per kategoria, może poprawić błędną klasyfikację i hurtowo przenieść zaznaczone zdjęcia do kosza (ten sam mechanizm co przy duplikatach).

### Założenia architektoniczne i sprzętowe
* **Podejście warstwowe (fale przetwarzania):** najpierw tanie, szybkie i deterministyczne metody lokalne (`SHA-256`, `pHash`/`dHash`, statystyki obrazu, EXIF), potem wektory/embeddingi wizyjne, a lokalne modele Vision LLM (Ollama) wyłącznie tam, gdzie wnoszą realną wartość. Każda fala jest osobnym, wznawialnym etapem, a wyniki wcześniejszych fal są od razu widoczne w GUI.
* **Podział na niezależne moduły w `uv`:** wspólny pakiet rdzeniowy (`packages/core`) oraz niezależne serwisy (`services/*`), każdy z własnym `pyproject.toml` i możliwością osobnego budowania w Dockerze.
* **Architektura procesów:**
  * `api` – aplikacja webowa (FastAPI + szablony **Jinja2** + **HTMX**): konfiguracja bibliotek, start/stop zadań, widoki grup duplikatów, miniatury, akcje przenoszenia. Renderuje HTML po stronie serwera, **bez osobnego buildu frontendu** (HTMX i minimalny CSS jako pliki statyczne w repozytorium, bez Node.js).
  * `worker` – osobny proces przetwarzający zadania z kolejki (fale). Nie jest wątkiem w `api`, więc restart API nie przerywa pracy.
  * Komunikacja `api` ↔ `worker` przez **kolejkę zadań w PostgreSQL** (tabela `jobs`, pobieranie przez `SELECT … FOR UPDATE SKIP LOCKED`) – bez dodatkowego brokera (Redis/Celery). Postęp raportowany do tabel; GUI odświeża fragmenty strony przez HTMX (cykliczne `hx-trigger="every 2s"` lub SSE).
  * `ai-client` – **dedykowany klient AI** uruchamiany na MacBooku (natywnie przez `uv`). Sam liczy embeddingi (MPS) i odpytuje lokalną Ollamę (`localhost`), a z resztą systemu komunikuje się **wyłącznie przez HTTP API** (`/worker/v1/…`): pobiera partię zdjęć do przetworzenia (*lease*), ściąga obrazy z `api`, odsyła wyniki. **Nie ma dostępu do bazy danych** ani do plików na NAS-ie, a Ollama nie jest wystawiana do sieci.
  * Endpointy JSON pozostają dostępne obok widoków HTML, więc w przyszłości można dołożyć bogatszy frontend bez przepisywania backendu.
* **Rozproszone wykorzystanie posiadanego sprzętu:**
  * **Synology DS725+ (Ryzen R1600, 12 GB RAM, `linux/amd64`):** magazyn zdjęć, PostgreSQL, a także `api` + `worker` (fale lekkie: skan, hasze, grupowanie duplikatów; miniatury generuje `api` na żądanie). GUI dostępne w sieci domowej pod adresem NAS-a.
  * **MacBook Pro M1 (32 GB RAM):** stacja robocza do kodu oraz cięższych fal AI (embeddingi, VLM). Działa tu `ai-client` + lokalna Ollama. Połączenia są **wychodzące z Maca do `api` na NAS-ie** (model *pull*): NAS nie musi znać adresu Maca, a uśpiony Mac po prostu przestaje pobierać zadania.
* **Bezpieczeństwo danych:**
  * Żadnego trwałego kasowania plików. „Usunięcie” = **przeniesienie do folderu kosza** na tym samym wolumenie (atomowy `rename`), z zapisem w bazie (`file_operations`) umożliwiającym **cofnięcie**.
  * Skanowanie działa na odczycie; zapis (przenoszenie) wymaga osobnego, jawnie skonfigurowanego montowania z `:rw` i potwierdzenia w GUI.
  * Przeglądarka nie ma dostępu do systemu plików serwera, więc wybór folderu odbywa się przez **serwerową przeglądarkę katalogów ograniczoną do listy dozwolonych korzeni** (`PHOTO_ALLOWED_ROOTS`, zgodnych z wolumenami Dockera). Wszystkie ścieżki z żądań są walidowane (ochrona przed *path traversal*, brak wychodzenia poza bibliotekę).
  * **Zasada dostępu do bazy:** dostęp do bazy danych jest realizowany **wyłącznie z kontenerów NAS-a** (`api` i `worker`, w wewnętrznej sieci Dockera); port 5432 nie jest publikowany na zewnątrz. Każdy komponent spoza NAS-a (w tym `ai-client` na Macu) komunikuje się z systemem **tylko przez API**, które jako jedyne waliduje i zapisuje jego dane. Uzasadnienie: `worker` działa w tej samej strefie zaufania co baza (te same wolumeny, ten sam kod `photo_core`) i zapisuje duże ilości wyników skanu, więc pośrednictwo HTTP nie dałoby mu nic poza narzutem; klient zdalny nie powinien natomiast znać haseł do bazy ani mieć do niej dostępu sieciowego.
  * Endpointy `/worker/v1/*` (zapis wyników AI) wymagają **statycznego tokenu** (`WORKER_TOKEN` w nagłówku; przechowywany w `.env`/zmiennej środowiskowej klienta). To jedyny wyjątek od „bez uwierzytelniania”: chroni zapis wyników przed przypadkowym lub złośliwym klientem w LAN. Ruch tylko w sieci wewnętrznej.
  * Niezależność od wewnętrznej bazy Synology Photos (integracja przez pliki i osobne foldery).
  * **GUI dostępne wyłącznie w sieci wewnętrznej, bez uwierzytelniania:** na NAS-ie port aplikacji nie jest przekierowywany na routerze ani wystawiany przez Synology QuickConnect/reverse proxy; w razie potrzeby dostępu z zewnątrz tylko przez VPN. Dodatkowo ochrona przed CSRF dla akcji zapisu (token w formularzach HTMX, sprawdzanie nagłówka `Origin`/`Host`), bo brak logowania nie zwalnia z ochrony przed złośliwą stroną otwartą w tej samej sieci.
* **Brak ciężkich frameworków agentowych:** zamiast LangChaina – czysty Python, `pydantic` do walidacji wyników AI, oficjalne SDK / lekkie klienty HTTP oraz prosty wzorzec interfejsu/adaptera dla modeli.

---

## 2. Docelowa struktura repozytorium

```text
photo-pipeline/
├── docs/
│   └── plan-pracy.md
├── packages/
│   ├── core/                     # wspólny rdzeń serwera: baza, statusy, config, kolejka zadań (zależy od `contracts`)
│   │   ├── pyproject.toml
│   │   └── src/photo_core/
│   └── contracts/                # lekki pakiet z modelami Pydantic żądań/odpowiedzi API (bez zależności od bazy); używany przez `api` i `ai-client`
│       ├── pyproject.toml
│       └── src/photo_contracts/
├── services/
│   ├── scanner/                  # fale 1–3: skanowanie, SHA-256, pHash, EXIF, statystyki, klasyfikacja regułowa (biblioteka wywoływana przez worker)
│   │   ├── pyproject.toml
│   │   └── src/photo_scanner/
│   ├── worker/                   # proces w tle: pobiera zadania z kolejki i uruchamia fale
│   │   ├── pyproject.toml
│   │   ├── Dockerfile
│   │   └── src/photo_worker/
│   ├── api/                      # aplikacja FastAPI: biblioteki, zadania, grupy duplikatów, miniatury, akcje na plikach + GUI
│   │   ├── pyproject.toml
│   │   ├── Dockerfile
│   │   └── src/photo_api/
│   │       ├── routes/           # widoki HTML i endpointy JSON
│   │       ├── templates/        # szablony Jinja2 (strony + fragmenty HTMX)
│   │       └── static/           # htmx.js, style.css
│   ├── quarantine/               # logika bezpiecznego przenoszenia do kosza + cofanie (używana przez api; opcjonalne CLI)
│   │   ├── pyproject.toml
│   │   └── src/photo_quarantine/
│   ├── embeddings/               # biblioteka (fala 4): ładowanie modelu wizyjnego i liczenie wektorów; używana przez `ai-client`
│   │   ├── pyproject.toml
│   │   └── src/photo_embeddings/
│   ├── classifier_vlm/           # biblioteka (fala 5): `Protocol` backendu, klient Ollamy, prompty, schemat wyniku
│   │   ├── pyproject.toml
│   │   └── src/photo_classifier/
│   └── ai_client/                # uruchamialny klient na Macu: pętla lease → pobranie obrazu → embedding/VLM → lokalny outbox → wysyłka wyniku przez API
│       ├── pyproject.toml
│       └── src/photo_ai_client/
├── compose/
│   ├── postgres.yml              # baza danych
│   ├── app.yml                   # postgres + api + worker (+ wolumeny zdjęć i kosza); `ai-client` nie jest kontenerem NAS-a
│   └── dev.yml                   # tryb deweloperski (hot reload, kopia testowa zdjęć)
├── pyproject.toml                # przestrzeń robocza `uv` i narzędzia (ruff, pytest)
└── uv.lock
```

---

## 3. Model danych (szkic)

| Tabela | Zawartość |
|---|---|
| `libraries` | zdefiniowane przez użytkownika foldery zdjęć: `root_path`, `trash_path`, nazwa, daty |
| `photos` | rekord pliku: ścieżka względna, `size_bytes`, `mtime`, `sha256`, `phash`, wymiary, `is_animated`, statystyki jakości, wskazówki pochodzenia, status |
| `photo_metadata` | wybrane pola EXIF (data wykonania, aparat, obiektyw, ISO, GPS, orientacja) + pełny EXIF jako JSON |
| `duplicate_groups` / `duplicate_members` | grupy: typ (`exact` – SHA-256, `near` – pHash), członkowie, sugerowany „najlepszy” egzemplarz |
| `jobs` | kolejka: typ fali, biblioteka, status (`queued/running/paused/done/failed/cancelled`), postęp (`done/total`), błędy, znaczniki czasu |
| `file_operations` | dziennik przeniesień: źródło, cel, powód, czas, stan (`moved/restored`) – podstawa cofania |
| `photo_labels` | etykiety kategorii: `photo_id`, `category`, `score` (0–1), `source` (`rule` / `embedding` / `vlm` / `manual`), wersja reguły/modelu; jedno zdjęcie może mieć wiele etykiet, a ręczna korekta użytkownika (`manual`) ma pierwszeństwo i nie jest nadpisywana przy ponownym skanie |
| `job_items` | element zadania AI: `job_id`, `photo_id`, status (`pending/leased/done/failed`), `client_id`, `lease_until`, `attempts`, błąd – podstawa *lease* dla klientów przez API |
| `photo_embeddings`, `photo_analysis` | wyniki faz AI (model, wymiarowość, wynik VLM) |

---

## 4. Kategorie zdjęć do przeglądu

Każde zdjęcie może mieć wiele etykiet (`photo_labels`). Etykiety powstają warstwowo: najpierw reguły (fala 3), potem embeddingi (zero-shot), na końcu VLM dla przypadków niejednoznacznych. Użytkownik może je ręcznie poprawić.

| Kod | Kategoria | Jak wykrywana (pierwsza warstwa) | Dopracowanie |
|---|---|---|---|
| `solid_color` | Zdjęcia z kieszeni / jeden kolor | bardzo niskie odchylenie standardowe jasności i barwy, mało krawędzi; osobno bardzo ciemne (`dark`) | – |
| `blurry` | Mocno rozmazane | wariancja Laplasjanu poniżej progu (z korektą na rozdzielczość), próg regulowany w GUI | embedding/VLM przy wartościach granicznych |
| `animated` | GIF-y i animacje | `is_animated`, format GIF/animowany WebP | – |
| `messenger` | Obrazki z WhatsAppa i innych komunikatorów | wzorce nazw (`IMG-YYYYMMDD-WA…`, `Telegram`, `Messenger`, `signal-…`), brak EXIF aparatu, typowe rozmiary po kompresji | VLM (kartki z życzeniami, memy) |
| `screenshot` | Zrzuty ekranu | nazwa (`Screenshot`, `Zrzut ekranu`), PNG bez EXIF, wymiary zgodne z rozdzielczościami ekranów urządzeń | zero-shot |
| `text_document` | Tekst i dokumenty | niska nasycenie, wysoki kontrast, jasne tło z ciemnymi drobnymi detalami (wstępny sygnał) | zero-shot/VLM (OCR) |
| `receipt` | Paragony | wąski, wysoki kadr i cechy jak powyżej (wstępny sygnał) | zero-shot/VLM (OCR) |
| `meme` | Memy i grafiki z internetu | brak EXIF, typowe rozmiary, tekst na obrazie | zero-shot/VLM |
| `low_res` | Miniatury i bardzo małe obrazy | wymiary lub rozmiar pliku poniżej progu | – |
| `overexposed` | Prześwietlone / bardzo ciemne | rozkład histogramu skrajnie przesunięty | – |
| `no_exif` | Bez EXIF (pomocniczo) | brak podstawowych pól EXIF; etykieta pomocnicza, nie kategoria do czyszczenia | – |

Uwagi:
* Reguły dla `text_document`, `receipt` i `meme` są tylko wstępnym sygnałem (dużo fałszywych trafień) – rzetelne wyniki dają dopiero fale 4–5; w GUI etykiety te oznaczamy źródłem, by użytkownik wiedział, na ile im ufać.
* Progi (rozmycie, jednolitość, rozmiar) dobieramy w GUI na żywo na podglądzie galerii, a do bazy zapisujemy jako wersjonowaną konfigurację.
* Lista jest otwarta: nowe kategorie to nowy wpis w rejestrze reguł i w tabeli powyżej, bez zmian w schemacie bazy.

---

## 5. Plan prac krok po kroku (według faz)

### Faza 0: Przygotowanie środowiska, repozytorium i bazy danych
**Założenia:**
* Jednolite środowisko oparte o `uv`, `ruff` i `pytest`, z zablokowanymi zależnościami (`uv.lock`). Frontend nie wymaga Node.js.
* Praca początkowa wyłącznie na bezpiecznym, wydzielonym zestawie testowym (kopia zdjęć).

**Kroki:**
1. Zainstaluj `uv`, skonfiguruj Git, `ruff` i `pytest`.
2. Załóż strukturę katalogów i `pyproject.toml` przestrzeni roboczej `uv`.
3. Uruchom PostgreSQL w Dockerze (`compose/postgres.yml`).
4. Przygotuj folder testowy (100–300 zdjęć: duplikaty, zmienione rozmiary, GIF-y, zrzuty ekranu/paragony/zdjęcia z komunikatorów, kilka plików uszkodzonych, kilka z EXIF i bez).

---

### Faza 1: `packages/core` (wspólny fundament)
**Założenia:**
* Modele `pydantic`, schemat bazy (migracje, np. Alembic), warstwa dostępu do danych, konfiguracja ze zmiennych środowiskowych.
* **Kolejka zadań** w PostgreSQL: dodawanie zadania, atomowe pobieranie (`SKIP LOCKED`), aktualizacja postępu, heartbeat i odzyskiwanie zadań porzuconych po awarii workera, wstrzymywanie/anulowanie.
* Statusy rekordu (`scanned`, `hashed`, `embedded`, `analyzed`, `error`) i zadania.
* Moduł **nie zawiera** logiki skanowania, ML ani operacji na plikach.

**Kroki:**
1. Zaprojektuj modele i schemat z sekcji 3, dodaj migracje.
2. Zaimplementuj repozytoria (idempotentny zapis/aktualizacja) i kolejkę zadań.
3. Dodaj konfigurację (w tym `PHOTO_ALLOWED_ROOTS`) i testy w `pytest` (w tym współbieżne pobieranie zadań przez dwóch workerów).

---

### Faza 2: `services/scanner` (fale 1–3: indeks, hasze, grupy duplikatów, klasyfikacja regułowa)
**Założenia:**
* Logika podzielona na fale, każda wznawialna i idempotentna:
  * **Fala 1 – indeksowanie:** szybkie przejście po folderze (`pathlib`), zapis ścieżki, rozmiaru, `mtime`; pliki niezmienione od ostatniego skanu są pomijane. Po tej fali GUI już widzi liczbę plików.
  * **Fala 2 – analiza zawartości:** `sha256`, `phash`/`dHash` (po normalizacji orientacji EXIF), wymiary, `is_animated`, statystyki jasności/kontrastu/ostrości, wskazówki komunikatorów (np. wzorzec `WA` w nazwie, brak EXIF), pełny odczyt EXIF do `photo_metadata`. **Miniatur skaner nie generuje** – powstają na żądanie w `api` (patrz Faza 4), co oszczędza czas skanu i miejsce na dysku.
  * **Fala 3 – klasyfikacja regułowa:** na podstawie danych z fali 2 (bez modeli AI) przypisuje etykiety z sekcji 4 do `photo_labels` wraz z `score`; progi i reguły konfigurowalne i wersjonowane (zmiana progu pozwala przeliczyć etykiety bez ponownego skanu plików). Zadanie niezależne od grupowania duplikatów, może działać równolegle.
  * **Fala 3 – grupowanie duplikatów:** grupy `exact` (`sha256`) i `near` (odległość Hamminga `phash` z progiem konfigurowalnym w GUI; użyj indeksu/bucketingu, by uniknąć porównań O(n²)), wskazanie sugerowanego egzemplarza do zachowania (np. największa rozdzielczość, najstarsza data, obecność EXIF).
* Błędy pojedynczych plików są zapisywane i nie przerywają zadania; przetwarzanie równoległe (pula procesów) z limitem zasobów przyjaznym dla NAS-a.
* Fale raportują postęp (`done/total`) i sprawdzają flagę wstrzymania/anulowania między partiami.

**Kroki:**
1. Zaimplementuj falę 1 (przechodzenie, filtrowanie rozszerzeń, pomijanie niezmienionych).
2. Zaimplementuj falę 2 (hasze, EXIF, statystyki) z obsługą uszkodzonych plików.
3. Zaimplementuj falę 3: grupowanie `exact` i `near` oraz klasyfikację regułową (testy na zestawie testowym z po kilkoma przykładami każdej kategorii).
4. Napisz testy jednostkowe (duplikaty, błędny plik, ponowne uruchomienie, wznowienie po przerwaniu) i uruchom lokalnie przez `uv run` na folderze testowym.

---

### Faza 3: `services/worker` (przetwarzanie asynchroniczne w tle)
**Założenia:**
* Osobny proces w pętli: pobiera zadanie z kolejki, uruchamia odpowiednią falę, raportuje postęp i błędy, obsługuje wstrzymanie/anulowanie i łagodne zamknięcie (`SIGTERM`).
* Zadanie „pełne przetwarzanie biblioteki” tworzy łańcuch: fala 1 → 2 → 3 (kolejne fale AI dodawane na żądanie).
* `worker` obsługuje wyłącznie fale lokalne dla NAS-a (1–3). Zadania `embed` i `vlm` nie są wykonywane przez worker – tworzą pozycje `job_items`, które pobierają klienci AI przez API (Faza 4).
* Jedno aktywne zadanie skanowania na bibliotekę (blokada przed podwójnym uruchomieniem).

**Kroki:**
1. Zaimplementuj pętlę workera, rejestr typów zadań i obsługę sygnałów.
2. Dodaj odzyskiwanie po awarii (zadanie `running` bez heartbeatu wraca do kolejki).
3. Przetestuj scenariusze: restart w trakcie fali, anulowanie, błąd pliku, dwa workery naraz.
4. Dodaj `Dockerfile` (`linux/amd64` dla NAS-a) i usługę w `compose/app.yml`; wolumen ze zdjęciami `:ro` dla workera.

---

### Faza 4: `services/api` + `services/quarantine` (backend HTTP i bezpieczne akcje na plikach)
**Założenia:**
* **API (FastAPI)** udostępnia m.in.:
  * `GET /fs/browse?path=…` – przeglądanie katalogów wyłącznie w obrębie `PHOTO_ALLOWED_ROOTS`;
  * `POST/GET/PATCH/DELETE /libraries` – definiowanie bibliotek (folder zdjęć, folder kosza; walidacja: istnieją, kosz nie leży w obrębie skanowanego drzewa lub jest z niego wykluczony, ten sam wolumen);
  * `POST /libraries/{id}/scan`, `GET /jobs`, `POST /jobs/{id}/pause|resume|cancel`, `GET /jobs/{id}/events` (SSE z postępem);
  * `GET /libraries/{id}/duplicate-groups` (paginacja, filtr po typie/progu), `GET /photos/{id}` (pełne metadane + EXIF);
  * `GET /libraries/{id}/categories` (liczności per kategoria), `GET /libraries/{id}/categories/{kod}/photos` (paginacja, sortowanie po `score`, filtr źródła etykiety i zakresu `score`), `POST /photos/labels` (ręczna zmiana/usunięcie etykiety dla zaznaczonych zdjęć);
  * `GET /photos/{id}/thumb?size=…` – miniatury i podglądy **generowane na żądanie** (rozmiary predefiniowane: `thumb` 400 px, `preview` 1600 px, `ai` 512 px i `vlm` 1024 px dla klientów AI; dowolny inny rozmiar jest odrzucany) i zapisywane w cache na dysku (**wyjątek: rozmiary `ai` i `vlm` są generowane w locie i nie są buforowane** – to wejście jednorazowe dla embeddingów/VLM, a cache służy wyłącznie oglądaniu w GUI); oryginał tylko do odczytu przez ścieżkę zweryfikowaną względem biblioteki;
  * **Zasady cache miniatur:** klucz = `sha256` + rozmiar (zmiana nazwy/przeniesienie pliku nie unieważnia cache); format WebP; limit rozmiaru katalogu (`THUMB_CACHE_MAX_GB`, domyślnie np. 5 GB) z usuwaniem najdawniej używanych; blokada per klucz (jedna generacja na zdjęcie przy wielu równoległych żądaniach) i globalny limit równoległych generacji, by galeria nie dławiła NAS-a; nagłówki `ETag`/`Cache-Control: immutable`; dla animowanych plików miniatura to pierwsza klatka; uszkodzony plik daje obrazek zastępczy zamiast błędu 500. Galeria dodatkowo może z góry rozgrzewać cache dla następnej strony wyników;
  * **API dla klientów AI (`/worker/v1/*`, token `WORKER_TOKEN`):**
    * `POST /worker/v1/lease` – klient podaje `client_id`, obsługiwane typy (`embed`, `vlm`), nazwy modeli i rozmiar partii; w odpowiedzi dostaje partię pozycji (`photo_id`, `sha256`, adres obrazu, parametry: wersja promptu, wymagany rozmiar wejścia) i `lease_until`. Pozycje wybierane przez `SKIP LOCKED`; do `embed` tylko zdjęcia bez wektora dla danego modelu, do `vlm` tylko zdjęcia w „szarej strefie” lub wybranej kategorii;
    * `POST /worker/v1/heartbeat` – przedłużenie dzierżawy; po wygaśnięciu pozycje wracają do puli (odporność na uśpienie Maca);
    * `POST /worker/v1/results` – partia wyników (wektor + nazwa modelu + wymiarowość, albo wynik VLM zgodny ze schematem z `contracts`). Zapis **idempotentny** po kluczu naturalnym (embedding: `photo_id` + model + wymiarowość; analiza VLM: `sha256` + model + wersja promptu) – powtórne wysłanie tego samego wyniku jest bezpieczne i zwraca sukces. Walidacja wymiarowości względem kolumny `vector(N)`. **Wynik z wygasłej dzierżawy jest przyjmowany**, jeśli zdjęcie nadal istnieje, jego `sha256` się zgadza i nie ma jeszcze wyniku dla tego klucza (praca wykonana nie może przepaść tylko dlatego, że `api` było chwilowo niedostępne); odrzucane są wyniki o niezgodnym `sha256`/modelu/wymiarze, z odpowiedzią `4xx` i czytelnym powodem. Odpowiedź zawiera listę przyjętych i odrzuconych pozycji (częściowy sukces partii);
    * `POST /worker/v1/failures` – raport błędu pojedynczego zdjęcia (z licznikiem prób, po przekroczeniu limitu zdjęcie oznaczane jako `error` bez blokowania zadania);
    * obrazy dla klienta: `GET /photos/{id}/thumb?size=ai|vlm` (generowane w locie, bez cache; `vlm` to większe wejście, np. 1024 px, do OCR);
  * `POST /actions/move-to-trash` (lista `photo_id`, tryb *dry-run* zwracający plan), `POST /actions/restore` (cofnięcie na podstawie `file_operations`).
* **Moduł `quarantine`** realizuje przenoszenie: atomowy `rename` w obrębie wolumenu (z fallbackiem kopiuj-zweryfikuj-usuń przy innym wolumenie), zachowanie struktury podkatalogów w koszu, **obsługa kolizji nazw** (sufiks), zapis operacji w `file_operations`, odmowa przeniesienia **ostatniego** pozostałego egzemplarza grupy bez wyraźnego potwierdzenia.
* Backend w trybie zapisu (`:rw`) ma dostęp wyłącznie do folderu zdjęć, który wskazano jawnie w konfiguracji `compose`; operacje zapisu można wyłączyć zmienną (`PHOTO_READONLY=true`), wtedy GUI działa jako sama przeglądarka.

**Kroki:**
1. Zaimplementuj `quarantine` (przenoszenie, kolizje, cofanie, dziennik) z testami na katalogach tymczasowych.
2. Zaimplementuj endpointy bibliotek, przeglądarki katalogów i zadań (z testami bezpieczeństwa ścieżek: `..`, dowiązania symboliczne, ścieżki spoza korzeni).
3. Zaimplementuj endpointy duplikatów, metadanych i miniatur.
4. Zaimplementuj `/worker/v1/*` (lease, heartbeat, wyniki, błędy) z testami: wygasanie dzierżawy, wynik po wygaśnięciu dzierżawy, dwóch klientów naraz, powtórne wysłanie wyniku, częściowy sukces partii, zły token, niezgodny wymiar wektora lub `sha256`.
5. Zaimplementuj akcje przenoszenia/cofania z *dry-run* i walidacjami.
6. Dodaj `Dockerfile` oraz usługę w `compose/app.yml`; przetestuj na kopii danych.

---

### Faza 5: Interfejs graficzny (szablony Jinja2 + HTMX w `services/api`)
**Założenia:**
* Strony renderowane po stronie serwera (Jinja2), interaktywność przez HTMX: częściowe odświeżanie fragmentów (postęp zadań, lista grup, wynik akcji) bez przeładowania strony. Odrobina zwykłego JavaScriptu tylko tam, gdzie HTMX nie wystarcza (synchroniczny zoom/pan w porównywarce, skróty klawiaturowe).
* Szablony dzielone na strony pełne i fragmenty (`partials/`), aby te same fragmenty służyły do pierwszego renderu i do odświeżeń HTMX.
* Stylowanie lekkim CSS (np. Pico.css lub własny), bez bundlera.
* **Widoki:**
  1. **Biblioteki / Ustawienia:** lista bibliotek, formularz dodania (wybór folderu zdjęć i folderu kosza za pomocą serwerowej przeglądarki katalogów z punktu 4), próg podobieństwa `pHash`, przycisk „Skanuj”.
  2. **Postęp przetwarzania:** lista fal ze statusem i paskiem postępu, liczba przetworzonych plików/błędów, przyciski wstrzymaj/wznów/anuluj; widok błędów per plik. Wyniki fal dostępne na bieżąco.
  3. **Duplikaty (lista grup):** filtry (dokładne/podobne, rozmiar grupy, potencjalne zyskane miejsce), sortowanie, paginacja/wirtualizacja listy.
  4. **Porównywarka grupy:** zdjęcia obok siebie (powiększenie, synchroniczny zoom/pan), a pod każdym: **pełna ścieżka**, rozmiar pliku, wymiary, data wykonania i modyfikacji, aparat/obiektyw, ISO/czas/przysłona, GPS, `sha256`; wyróżnienie różnic między egzemplarzami i sugerowanego „najlepszego”. Użytkownik oznacza, które zachować; pozostałe trafiają do kosza.
  5. **Akcja przeniesienia:** okno podsumowania (co zostanie przeniesione, dokąd, ile miejsca zwolni) → potwierdzenie → wynik; skróty klawiaturowe do szybkiego przeglądania.
  6. **Historia operacji:** lista przeniesień z przyciskiem „Przywróć”.
  7. **Kategorie:** strona główna z kafelkami kategorii i liczbą zdjęć, a po wejściu galeria miniatur (siatka, leniwe ładowanie, paginacja). Zaznaczanie pojedyncze i zakresem (Shift), sortowanie od najpewniejszych (`score`) lub najmniej pewnych; suwak progu pewności. Klik w miniaturę otwiera podgląd z pełną ścieżką, EXIF i listą etykiet. Akcje na zaznaczeniu: „Przenieś do kosza” (przez okno podsumowania z *dry-run*), „To nie ta kategoria” (ręczne usunięcie etykiety) oraz „Przypisz do kategorii…”. Zasada bezpieczeństwa: kategoria sama niczego nie kasuje – zawsze decyduje użytkownik.
* Dostępność i wydajność: leniwe ładowanie miniatur, obsługa dużych bibliotek (dziesiątki tysięcy zdjęć).

**Kroki:**
1. Szkielet: szablon bazowy (layout, nawigacja), pliki statyczne, konfiguracja Jinja2, token CSRF.
2. Widoki bibliotek (z przeglądarką katalogów) i postępu (odświeżanie HTMX).
3. Lista grup duplikatów i porównywarka z metadanymi.
4. Akcja przeniesienia do kosza, historia i cofanie.
5. Testy: renderowanie widoków i fragmentów w `pytest` (`TestClient`) oraz jeden scenariusz end-to-end (Playwright, opcjonalnie) na folderze testowym: dodaj bibliotekę → skan → przegląd duplikatów → przeniesienie → cofnięcie.

---

### Faza 6: `services/embeddings` + `services/ai_client` (fala 4: wektory cech i podobne ujęcia)
**Założenia:**
* Biblioteka `embeddings` ładuje model wizyjny i liczy wektory; **uruchamia ją `ai-client`** na Macu. Wejściem jest obraz `ai` pobierany z `api`. Wyszukiwanie podobnych ujęć (serie zdjęć) po podobieństwie kosinusowym odbywa się po stronie NAS-a w `pgvector` (zapytanie w `api`), a nie u klienta.
* Zapisuje wektor wraz z nazwą modelu i wymiarowością.
* GUI tworzy zadanie typu `embed` (przycisk „Wyszukaj podobne ujęcia”); `ai-client` na Macu (akceleracja MPS) pobiera je przez `/worker/v1/lease`. Ten sam klient może zostać uruchomiony na CPU w kontenerze na NAS-ie, jeśli Mac jest niedostępny (wolniej, ale bez zmian w kodzie).
* **`ai-client`:** pętla *lease → pobranie obrazów (równolegle, z limitem) → batch embeddingów → odesłanie wyników*; heartbeat w tle; wznawianie po utracie połączenia z `api` (wykładniczy *backoff*); łagodne zamknięcie (`Ctrl+C` zwraca niedokończone pozycje); konfiguracja przez zmienne środowiskowe/plik (`API_URL`, `WORKER_TOKEN`, modele, rozmiar partii); w terminalu tylko log i prosty pasek postępu – stanem steruje się w GUI.
* **Outbox po stronie klienta (odporność na niedostępność NAS-a/`api`):** żaden wynik nie jest wysyłany „prosto z pamięci”. Obowiązuje kolejność: *obliczenie → zapis do lokalnego outboxu → dopiero wtedy wysyłka*.
  * **Magazyn:** lokalna baza SQLite (tryb WAL, np. `~/.local/share/photo-ai-client/outbox.sqlite`), tabela `outbox`: `idempotency_key` (UNIQUE; ten sam klucz naturalny co po stronie serwera), `kind` (`embedding`/`vlm`), `payload` (JSON zgodny z `contracts`), `status` (`pending`/`sent`/`rejected`), `attempts`, `next_attempt_at`, `last_error`, `created_at`. Zapis w jednej transakcji, `fsync` przed uznaniem wyniku za bezpieczny; wektory przechowywane binarnie (kompaktowo).
  * **Nadawca:** osobny wątek/zadanie wysyła partie `pending` do `/worker/v1/results`, niezależnie od pętli obliczeń. Błędy sieci i `5xx` → ponowienie z wykładniczym *backoffem* i *jitterem*; `4xx` dla pozycji (np. niezgodny `sha256` – zdjęcie zmienione lub usunięte w międzyczasie) → status `rejected` z powodem, **bez ponawiania** i bez utraty wpisu (można go obejrzeć i ponowić ręcznie). Pozycje `sent` są usuwane po potwierdzeniu przez serwer (po krótkim okresie retencji do diagnostyki).
  * **Zachowanie przy awarii NAS-a:** klient kończy już pobraną partię i odkłada wyniki do outboxu; nie pobiera nowych zdjęć, dopóki `api` nie odpowiada lub gdy liczba/rozmiar zaległych wpisów przekroczy limit (`OUTBOX_MAX_ITEMS`, `OUTBOX_MAX_MB`) – wtedy czeka i pozwala dosynchronizować zaległości. Błąd pobrania obrazu z powodu niedostępności `api` nie jest zgłaszany jako błąd zdjęcia; pozycja po prostu wygasa i wraca do puli.
  * **Start i zamknięcie:** po uruchomieniu klient **najpierw opróżnia outbox**, a dopiero potem pobiera nowe zadania. Przy `Ctrl+C`/`SIGTERM` próbuje jednorazowo wysłać zaległości, a to, czego nie zdąży, zostaje bezpiecznie na dysku.
  * **Narzędzia w terminalu:** `photo-ai-client outbox status` (liczby per status, najstarszy wpis), `outbox flush` (wymuś wysyłkę), `outbox retry-rejected`, `outbox purge-sent`. Zaległości widoczne również w GUI (liczba zdjęć „przeliczonych, oczekujących na zapis” na stronie postępu, jeśli klient je zgłasza przy kolejnym `lease`/`heartbeat`).
  * **Ograniczenia:** outbox chroni przed awarią NAS-a i sieci, ale nie przed utratą dysku Maca; to akceptowalne, bo wynik zawsze można policzyć ponownie.
* GUI: nowy typ grup w porównywarce („seria podobnych ujęć”) z regulowanym progiem podobieństwa.
* Klasyfikacja *zero-shot* na embeddingach (porównanie z opisami tekstowymi kategorii, jeśli model obsługuje tekst, np. CLIP/SigLIP) uzupełnia etykiety `text_document`, `receipt`, `screenshot`, `meme`, `scenery`… ze `source = embedding` – tanio i bez VLM, a wyniki trafiają do tych samych galerii.

**Kroki:**
1. Zaimplementuj `contracts` (modele lease/results) oraz klienta `ai_client` z pętlą lease → embedding → wyniki, najpierw na atrapie modelu (testy bez GPU).
2. Zaimplementuj outbox (SQLite, nadawca z *backoffem*, limity, polecenia `outbox …`) z testami: ubicie procesu między obliczeniem a wysyłką, `api` niedostępne przez dłuższy czas, wygaśnięcie dzierżawy przed wysyłką, powtórne wysłanie tego samego wyniku, wynik odrzucony z `4xx`.
3. Podłącz prawdziwy model; zmierz czas i pamięć na M1 na próbce.
4. Dodaj grupowanie/wyszukiwanie i dobierz progi na własnym materiale; zintegruj z API i GUI.

---

### Faza 7: `services/classifier_vlm` w `ai-client` (fala 5: kategoryzacja, opis, OCR)
**Założenia:**
* Rozpoznaje paragony, kartki z życzeniami, memy, zrzuty ekranu, dokumenty; generuje krótki opis, tagi i fragment OCR.
* Analizuje wybrany podzbiór (niejednoznaczne rekordy, wybrane kategorie), by kontrolować czas i koszt; w GUI widoczny **szacunek liczby zdjęć** przed uruchomieniem.
* Wspólny interfejs backendu (`Protocol`) z jedną implementacją na start: **wyłącznie lokalne modele** przez Ollamę na `localhost` Maca (wywoływaną przez `ai-client`). Zdjęcia nie opuszczają sieci domowej, a nie ma kosztów ani kluczy API. Interfejs służy do wymiany modeli (np. porównania kilku VLM-ów); dodanie zewnętrznego API w przyszłości nie wymagałoby zmian w reszcie systemu.
* Ustrukturyzowany wynik (`pydantic`: `category`, `confidence`, `keep_hint`, `summary`, `tags`, `ocr_excerpt`) oraz cache po haszu obrazu **po stronie serwera**: `lease` nie wydaje zdjęć, których `sha256` ma już wynik dla danej wersji modelu i promptu (wersje zapisywane w `photo_analysis`).
* VLM doprecyzowuje etykiety tylko dla przypadków niejednoznacznych (np. `score` regułowy/embeddingowy w „szarej strefie”), zapisując je jako `source = vlm`; w widoku „Kategorie” użytkownik może filtrować po źródle etykiety.

**Kroki:**
1. Zdefiniuj schemat odpowiedzi i interfejs analizatora.
2. Zaimplementuj backend Ollamy w bibliotece `classifier_vlm`, podłącz go do pętli `ai-client` i obsłuż niedostępność Ollamy (pauza i ponowienie, bez oznaczania zdjęć jako błędnych).
3. Przetestuj na 20–50 zdjęciach **2–3 lokalne modele wizyjne dostępne w Ollamie** (porównaj trafność kategorii, jakość OCR paragonów, czas na zdjęcie i zużycie pamięci na M1), wybierz jeden, dopracuj prompt i kryteria doboru, następnie uruchom na większym wycinku; zintegruj z API i GUI.

---

### Faza 8: Integracja w docelowym środowisku i codzienny obieg pracy
**Kroki:**
1. Wdróż `postgres`, `api` i `worker` (bez publikowania portu Postgresa) na **Synology DS725+** (obrazy `linux/amd64`; wolumeny: zdjęcia, kosz, dane aplikacji z cache miniatur).
2. Ustal rytm pracy: skan z GUI (opcjonalnie cykliczny), przegląd duplikatów w porównywarce, okresowe przeglądanie folderu kosza (np. w Synology Photos) i dopiero wtedy ręczne trwałe usunięcie.
3. Gdy potrzebne są fale 4–5: na MacBooku uruchom Ollamę i `ai-client` (`uv run photo-ai-client`) z `API_URL` NAS-a i `WORKER_TOKEN`; bez dostępu do bazy i bez zmian w zaporze Maca (połączenia tylko wychodzące).
4. Opcjonalnie: zapis wybranych tagów/opisów do metadanych plików (`exiftool`) na kopii testowej.

---

#### Instalacja na Synology DS725+ (szczegóły)

**Układ katalogów na NAS-ie.** Jeden folder główny (`root`) zawiera zarówno wszystkie zdjęcia, jak i kosz, np.:

```text
/volume1/zdjecia/            # <- jedyny wolumen montowany do kontenerów jako /data
├── biblioteka/              # wszystkie zdjęcia (dowolna struktura podfolderów)
└── _kosz/                   # kosz aplikacji (przenoszone pliki, struktura zachowana)
```

* Do kontenerów montujemy **tylko `root`** jako `/data`. Dzięki temu zdjęcia i kosz są na jednym punkcie montowania, więc przeniesienie to atomowy `rename` (bez kopiowania i bez błędu `EXDEV`).
* Skaner **zawsze wyklucza** `_kosz/`, `@eaDir`, `#recycle` i podobne katalogi systemowe, więc przeniesione pliki nie wracają do indeksu.
* Jeśli `root` jest jednocześnie folderem indeksowanym przez Synology Photos, przeniesione zdjęcia mogą nadal być w nim widoczne. Najbezpieczniej użyć folderu współdzielonego, który **nie jest** źródłem Synology Photos (zdjęcia przeglądamy w naszym GUI), albo sprawdzić na kopii testowej, czy Synology Photos pomija katalog `_kosz` (np. po zmianie jego nazwy).
* W GUI przy definiowaniu biblioteki: folder zdjęć = `/data/biblioteka`, kosz = `/data/_kosz`. `PHOTO_ALLOWED_ROOTS=/data`.

**Kontenery.** Aplikacja to **trzy kontenery z dwóch obrazów**:

| Kontener | Obraz | Zadanie | Montowanie zdjęć |
|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg16` (Postgres z rozszerzeniem `pgvector`) | baza danych, kolejka zadań i wyszukiwanie wektorowe | – (dane na lokalnym wolumenie) |
| `api` | `photo-app` (nasz) | GUI i API, przenoszenie plików | `/data` jako `:rw` |
| `worker` | ten sam `photo-app`, inne polecenie startowe | skan, hasze, klasyfikacja | `/data` jako `:ro` |

Obraz `photo-app` zawiera `api` i `worker`; różni je tylko `command`. Cache miniatur (z limitem rozmiaru) leży w wolumenie `/app-data`, używanym przez `api`; `worker` go nie potrzebuje, ale może go współdzielić dla spójności konfiguracji.

**Procedura instalacji.**
1. Na NAS-ie utwórz folder współdzielony (np. `zdjecia`) z podfolderami `biblioteka` i `_kosz`; utwórz osobnego użytkownika DSM dla aplikacji z prawem zapisu tylko do tego folderu i zapisz jego UID/GID.
2. Utwórz folder na dane aplikacji i bazy (np. `/volume1/docker/photo-pipeline/{pgdata,app-data,backups}`) – na lokalnym wolumenie, nie na udziale sieciowym.
3. Na MacBooku zbuduj obraz: `docker buildx build --platform linux/amd64 -t photo-app:<wersja> .`; przenieś go na NAS przez prywatny rejestr (np. GHCR) lub `docker save` → import w Container Manager.
4. Wgraj na NAS `compose/app.yml` i `.env` (na podstawie `.env.example`: hasło bazy, UID/GID, ścieżki, `PHOTO_READONLY`).
5. W **Container Manager → Project** utwórz projekt z `compose/app.yml` i uruchom; sprawdź logi i otwórz GUI pod `http://<adres-nasa>:8080` z sieci domowej.
6. W zaporze DSM ogranicz dostęp do portu GUI/API (8080) do sieci lokalnej. Port Postgresa **nie jest publikowany** (baza dostępna tylko w sieci Dockera). Bez przekierowań portów na routerze.
7. Ustaw cykliczny zrzut bazy (`pg_dump` do `backups/`, zadanie w Harmonogramie zadań DSM) i włącz folder `backups/` w Hyper Backup.
8. Aktualizacja: nowy obraz z nowym tagiem → zmiana tagu w `.env` → *Rebuild/Recreate* projektu; migracje bazy uruchamiane automatycznie przy starcie `api`.

**Szkic `compose/app.yml` (do doprecyzowania w Fazie 3–4).**

```yaml
services:
  postgres:
    image: pgvector/pgvector:pg16   # zwykły postgres:16 nie zawiera rozszerzenia pgvector
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD}
      POSTGRES_DB: photos
    volumes:
      - ${APP_BASE}/pgdata:/var/lib/postgresql/data
    restart: unless-stopped

  api:
    image: photo-app:${APP_VERSION}
    command: ["uvicorn", "photo_api.main:app", "--host", "0.0.0.0", "--port", "8080"]
    user: "${APP_UID}:${APP_GID}"
    environment:
      DATABASE_URL: postgresql://postgres:${DB_PASSWORD}@postgres/photos
      PHOTO_ALLOWED_ROOTS: /data
      PHOTO_READONLY: ${PHOTO_READONLY:-false}
    volumes:
      - ${PHOTO_ROOT}:/data            # rw: tylko api przenosi pliki
      - ${APP_BASE}/app-data:/app-data
    ports:
      - "8080:8080"
    depends_on: [postgres]
    restart: unless-stopped

  worker:
    image: photo-app:${APP_VERSION}
    command: ["python", "-m", "photo_worker"]
    user: "${APP_UID}:${APP_GID}"
    environment:
      DATABASE_URL: postgresql://postgres:${DB_PASSWORD}@postgres/photos
    volumes:
      - ${PHOTO_ROOT}:/data:ro         # worker nigdy nie modyfikuje zdjęć
      - ${APP_BASE}/app-data:/app-data
    cpus: 2                            # limit, by nie dławić NAS-a
    mem_limit: 3g
    depends_on: [postgres]
    restart: unless-stopped
```

**Uwagi.**
* `ai-client` na MacBooku łączy się wyłącznie z `api` (HTTP, `WORKER_TOKEN`) i pobiera obrazy `ai`/`vlm` generowane w locie, więc oryginały nie są montowane przez SMB, a baza nie jest wystawiona. Każde zdjęcie jest dekodowane na NAS-ie raz na potrzeby AI (limit równoległości chroni go przed przeciążeniem); po zapisaniu wyniku obraz nie jest już potrzebny.
* Przed pierwszym uruchomieniem na prawdziwych danych: pełny test na kopii (kilkaset zdjęć), w tym przeniesienie do kosza, cofnięcie i sprawdzenie, jak zachowuje się Synology Photos.

---

## 6. Kryteria gotowości („Definition of Done”) dla każdego modułu

* Kod przechodzi `ruff` i testy (`pytest`).
* Moduł można uruchomić ponownie bez duplikowania rekordów ani psucia wcześniejszych wyników; zadania są wznawialne po awarii.
* Żaden komponent poza kontenerami NAS-a nie łączy się z bazą; `ai-client` (i każdy przyszły klient zdalny) używa wyłącznie `/worker/v1/*`.
* Klient AI nie traci obliczonych wyników przy awarii serwera: każdy wynik najpierw trafia do trwałego outboxu i jest wysyłany idempotentnie.
* Błędy pojedynczego pliku lub zapytania do modelu są logowane i widoczne w GUI, bez przerywania całej partii.
* Każda operacja zmieniająca pliki ma podgląd (*dry-run*), wymaga potwierdzenia w GUI, jest zapisana w dzienniku i **odwracalna**; nic nie jest trwale kasowane.
* Ścieżki przyjmowane przez API są walidowane względem dozwolonych korzeni (testy przeciwko *path traversal*).
