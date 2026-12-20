# Plan pracy v2: odśmiecanie zdjęć + wydarzenia (GPS i czas) + propozycje albumów dla Synology Photos

> Ta wersja **zastępuje sekcje 1–6** z [plan-pracy.md](plan-pracy.md). Załącznik „Instalacja na Synology DS725+” z v1 (układ katalogów, kontenery, procedura, szkic `compose/app.yml`) pozostaje w mocy bez zmian.
> Zmiany wynikają z przeglądu założeń i decyzji z rozmowy (patrz sekcja 2).

## 1. Cel, zakres i podział ról

**Cel:** (a) nauczyć się budować taką aplikację, (b) w miarę bezboleśnie uporządkować bibliotekę (kilkaset GB, ok. 15–100 tys. plików) i utrzymywać porządek jako **stały proces**.

**Podział ról:**
* **Synology Photos = podstawowy system albumów i przeglądania.** Nie budujemy własnego menedżera albumów.
* **Nasz serwis = odśmiecanie + porządkowanie metadanych:**
  1. duplikaty (dokładne, podobne, serie),
  2. kategorie „do przejrzenia” (rozmazane, jednolite, zrzuty ekranu, komunikatory, GIF-y…),
  3. **wydarzenia** wyznaczane z czasu i GPS (bez AI),
  4. **propozycje albumów** generowane z wydarzeń, tagów i etykiet AI, zatwierdzane przez człowieka i przekazywane do Synology Photos.

**Poza zakresem (świadomie):** wideo (poza przenoszeniem plików towarzyszących, np. MOV z Live Photo), rozpoznawanie twarzy, własny edytor albumów, wyszukiwanie pełnotekstowe.

**Zasady bezpieczeństwa (bez zmian):** żadnego trwałego kasowania; „usunięcie” = przeniesienie do kosza na tym samym wolumenie z dziennikiem i cofaniem; każda akcja ma *dry-run* i potwierdzenie; kategoria ani propozycja albumu sama niczego nie zmienia, decyduje użytkownik; zdjęcia i GPS nie opuszczają sieci domowej (lokalne modele, geokodowanie offline).

## 2. Zapisane decyzje i założenia do weryfikacji

| # | Decyzja / założenie | Status |
|---|---|---|
| D1 | Cel: nauka + porządki; Immich/gotowe narzędzia tylko jako punkt odniesienia | decyzja |
| D2 | Proces stały: katalog `_inbox` → przetwarzanie → zatwierdzenie → biblioteka | decyzja |
| D3 | Zakres: tylko zdjęcia; formaty: HEIC/HEIF (iPhone), DNG/ProRAW, **Fuji RAF**, **DJI Action 3** (do potwierdzenia na próbce, jakie pliki produkuje) | decyzja |
| D4 | Albumy w Synology Photos; nasz serwis proponuje i przekazuje | decyzja |
| D5 | Pierwszy duży etap wartościowy po odduplikowaniu: **wydarzenia z GPS + czasu** | decyzja |
| D6 | Propozycje albumów przez LLM na podstawie tagów/etykiet i cech wydarzenia | decyzja, szczegóły w sekcji 6 |
| D7 | **Tagi są zapisywane do plików wyłącznie na wyraźne polecenie użytkownika w aplikacji** (akcja „wypchnij zatwierdzone tagi”, z *dry-run*, dziennikiem i cofaniem). Źródłem prawdy o tagach jest baza | decyzja |
| D8 | Albumy w Synology Photos budowane jako **albumy warunkowe oparte na tagach** (tworzone ręcznie raz); API albumów to tylko opcja zapasowa | decyzja, po E5b |
| D9 | **Tagi w plikach tylko dla JPEG.** Dla HEIC (i do czasu testu także RAW) tagi zostają w naszej bazie; do Synology trafiają ewentualnie przez nieoficjalne API tagów (E5c) lub wcale. Albumy warunkowe po tagach obejmują więc JPEG, a zdjęcia HEIC wymagają innej ścieżki (np. album z listy zdjęć przez API) | decyzja, po E5b-3 |
| D10 | **Architektura Mac-centryczna, baza na NAS.** Aplikacja (skan, GUI, AI, Ollama) działa na MacBooku; zdjęcia czytane przez SMB (analiza tylko do odczytu); **PostgreSQL w kontenerze na NAS-ie** (snapshoty + `pg_dump`). Odpada `ai-client`, protokół `/worker/v1/*`, lease, outbox i obrazy aplikacji dla NAS-a | decyzja, potwierdzona pomiarem E7 |
| Z1 | Synology Photos da się zasilić albumami programowo (nieoficjalne API `SYNO.Foto.*`) | **NIEZWERYFIKOWANE, eksperyment E5** |
| Z2 | Synology Photos odczytuje tagi/słowa kluczowe z XMP | **POTWIERDZONE dla JPEG** (E5b); sidecary nie działają; HEIC w trakcie (E5b-2) |
| Z3 | Reguły dla kategorii „semantycznych” są gorsze niż zero-shot CLIP | do pomiaru (E2) |
| Z4 | Zegary i GPS w EXIF są wystarczająco wiarygodne do wydarzeń (Fuji nie zapisuje GPS; zegary aparatów dryfują) | do pomiaru (E6) |

## 2a. Wyniki eksperymentu E5b (tagi zapisane w plikach)

Szczegóły: [experiments/e5b_tags/README.md](../experiments/e5b_tags/README.md).

| Przypadek | Wynik |
|---|---|
| JPEG, XMP `dc:Subject` | tagi widoczne po indeksacji |
| JPEG, tylko IPTC `Keywords` | tagi widoczne |
| JPEG, układ jak z Lightrooma | tagi widoczne |
| Polskie znaki (`moje:święta`) | do potwierdzenia wizualnie; do czasu potwierdzenia słownik preferuje ASCII |
| Zmiana tagu w już zindeksowanym pliku (T08: `rodzina` → `gory`) | **aktualizacja działa**: nowy tag widoczny |
| Sidecar `.xmp` i `.jpg.xmp` obok JPEG | **nie czytane** |
| Syntetyczny HEIC (T07) | plik w ogóle nie pojawił się w Synology Photos: wynik niemiarodajny |
| Prawdziwy HEIC z iPhone'a (H0 = niezmieniona kopia, H1/H2 = z tagami) | **brak miniatur i tagów także dla H0**: Synology Photos nie zaindeksował żadnego pliku HEIC (ani syntetycznego, ani prawdziwego). Wynik nierozstrzygający dla tagów. Hipoteza (zgodna z dokumentacją Synology): nowsze Synology Photos (od 1.7.0, DSM 7.2.2+) nie generuje miniatur HEIC/HEVC na serwerze, tylko deleguje to klientom (aplikacja iOS, przeglądarka) lub narzędziu Synology Image Assistant; pliki skopiowane przez SMB nie mają więc podglądu. **E5b-3 (wynik):** po użyciu Synology Image Assistant na H0–H2 tagi z H1 (`dc:Subject`) i H2 (`dc` + `lr` + `digiKam`) **nadal nie są widoczne**. Wniosek: dla HEIC zapis tagów do pliku nie jest czytany przez Synology Photos (przynajmniej w tej instalacji) |
| IPTC w HEIC | `exiftool` nie zapisuje (brak efektu); nie jest to droga dla HEIC |

**Konsekwencje dla projektu:**
* Zapis do JPEG jest wykonalny, a ścieżka: baza (prawda) → na polecenie użytkownika `exiftool` zapisuje `XMP-dc:Subject` → Synology po indeksacji pokazuje tag → albumy warunkowe.
* Sidecary nie rozwiązują RAW: dla RAF/DNG tagi zostają w bazie, dopóki nie sprawdzimy zapisu osadzonego na kopii (technicznie `exiftool` zapisuje do RAF, DNG, HEIC, JPG, ale to modyfikacja oryginału RAW).
* **Zapis tagów zmienia bajty pliku**, więc zmienia się jego SHA-256 i `mtime`. Dlatego:
  * tożsamość zasobu nie może opierać się wyłącznie na haszu całego pliku: przechowujemy `sha256_import` (z chwili importu) oraz hasz samych pikseli (`content_hash`), a cache AI i klucze idempotencji opieramy na `content_hash`;
  * zapis tagów to osobna operacja w `file_operations` z kopią pierwotnych metadanych (cofanie) i wymaga `:rw` tylko dla `api`;
  * po zapisie plik jest ponownie indeksowany przez skaner jako „zmieniony”, ale rozpoznawany jako ten sam zasób po `content_hash`;
  * przepisane pliki zwiększają ślad snapshotów i Hyper Backup: zapis hurtowy planować rzadko.
* Zasady słownika (prefiksy `moje:`/`auto:`, brak dat w tagach, kategorie sprzątania nie są tagami) zaimplementowane w `experiments/e5b_tags/vocab.py` i przeniesione do pakietu `core` przy fazie 2.

## 2b. Architektura docelowa (D10): Mac-centryczna, baza na NAS

**Podział ról:**

| Gdzie | Co |
|---|---|
| **MacBook (M1 Pro)** | aplikacja (FastAPI + HTMX), praca w tle w jednym procesie, pula procesów do dekodowania, embeddingi (MPS), Ollama na `localhost`, lokalny cache miniatur (odtwarzalny) |
| **NAS** | zdjęcia (udział SMB), **PostgreSQL + pgvector w Dockerze** (`compose/postgres.yml`), kopie zapasowe, Synology Photos jako przeglądarka/albumy |

**Zasada „czytaj raz”:** jedno przejście po oryginale robi SHA-256, dekodowanie, pHash, statystyki, EXIF i zapis miniatury 512 px na dysk Maca (klucz: `content_hash`). Embeddingi, VLM i GUI pracują na miniaturach i nie dotykają NAS-a. Cache jest odtwarzalny, więc jego utrata kosztuje tylko czas.

**Co jest niezastąpione, a co odtwarzalne:** w bazie na NAS-ie leżą decyzje człowieka (tagi ręczne, zatwierdzone propozycje, `file_operations`, ustawienia i progi). Wszystko inne (hasze, miniatury, embeddingi, etykiety automatyczne) można policzyć ponownie.

**Baza na NAS-ie, zasady:**
* Port 5432 opublikowany tylko w sieci lokalnej: silne hasło (`scram-sha-256`), `pg_hba.conf` ograniczony do adresu Maca, reguła zapory DSM; opcjonalnie TLS lub tunel SSH. Hasło tylko w `.env`/pęku kluczy, nigdy w repozytorium.
* Dane (`pgdata`) na lokalnym wolumenie NAS-a, nie na udziale sieciowym; limity pamięci kontenera dostosowane do 12 GB RAM.
* Kopie: częste snapshoty wolumenu (spójne awaryjnie, Postgres odtwarza się z WAL) **oraz** nocny `pg_dump` do `backups/` objęty Hyper Backup. Snapshot samego `pgdata` nie zastępuje zrzutu logicznego.
* Zapisy hurtowe z Maca w partiach (`executemany`/`COPY`), bez zapytań w pętli po jednym wierszu (opóźnienie sieci).
* Operacje na plikach: najpierw zapis zamiarów w bazie, potem `rename`, na końcu potwierdzenie; po awarii w trakcie skaner uzgadnia stan z rzeczywistością.
* **Ścieżki:** w bazie tylko ścieżki względne względem korzenia biblioteki. Korzeń (np. `/Volumes/photo/...` na Macu, `/data/...` w kontenerze) jest konfiguracją lokalną maszyny, nie wartością w bazie. Dzięki temu aplikacja może później działać także na NAS-ie bez migracji danych.
* Wykluczenia skanera dodatkowo: `.DS_Store` i pliki `._*` tworzone przez macOS na SMB.

**Co odpada względem sekcji 3:** `ai-client`, `/worker/v1/*`, lease/heartbeat, outbox SQLite, `WORKER_TOKEN`, kolejka dla wielu workerów, obrazy `linux/amd64` aplikacji, `compose/app.yml`, `:rw` dla kontenera aplikacji. Zostaje tabela `jobs` (postęp, wstrzymanie, anulowanie) w jednym procesie. Rozproszony protokół Mac ↔ NAS jest odłożony jako opcjonalny drugi etap (nauka), po tym jak narzędzie działa.

**Ryzyka i koszty:** Mac musi być włączony i połączony z NAS-em (skan chronić `caffeinate`, skaner jest wznawialny); terminal potrzebuje zgody macOS na wolumeny sieciowe; GUI działa tylko, gdy Mac jest włączony. **E7: wynik poniżej.**

**Wynik E7 (253 zdjęcia, 0,47 GB, SMB, 8 procesów):** odczyt 33 MB/s (1 wątek) i 47 MB/s (4 wątki), dekodowanie 41 zdjęć/s. Szacunek dla 300 GB: odczyt 1,8 h, dekodowanie 1,1 h, razem ok. 2 h.
* Wąskim gardłem jest odczyt, więc pierwotne kryterium („SMB nie jest wąskim gardłem”) nie zostało spełnione. Było źle postawione: liczy się łączny czas, a ten mieści się w jednej nocy.
* Samo dekodowanie 300 GB to ok. 8,5 godziny pracy jednego rdzenia M1. Na dwóch rdzeniach NAS-a trwałoby ponad 4 h, nawet gdyby były równie szybkie jak M1.
* Wnioski dla skanera: każdy plik czytany raz, kilka wątków odczytu, dekodowanie w puli procesów.
* Ograniczenia: mała próbka (każdy pomiar odczytu trwał kilka sekund) i tylko 5 plików RAW.

## 3. Architektura (wersja z v2.0; w części sprzeczna z D10, zob. sekcja 2b)

Podejście warstwowe (fale), od tanich i deterministycznych do AI. Każda fala jest wznawialna i idempotentna; wyniki wcześniejszych fal są od razu widoczne w GUI.

| Fala | Treść | AI |
|---|---|---|
| 1 | indeksowanie plików, grupowanie w zasoby (`assets`) | nie |
| 2 | SHA-256, pHash, wymiary, EXIF (czas, GPS, aparat), statystyki jakości; dla RAW tylko osadzony podgląd | nie |
| 3a | grupy duplikatów (`exact`, `near`) | nie |
| 3b | klasyfikacja regułowa (kategorie) | nie |
| 3c | **wydarzenia: sesje i wyjazdy z czasu i GPS** | nie |
| 4 | embeddingi, serie podobnych ujęć, zero-shot etykiety | tak (Mac) |
| 5 | VLM na reprezentantach wydarzeń i na „szarej strefie”; **LLM tekstowy: propozycje albumów** | tak (Mac) |

**Procesy (bez zmian względem v1, krótko):**
* `api` – FastAPI + Jinja2 + HTMX, bez buildu frontendu; endpointy JSON obok widoków HTML.
* `worker` – osobny proces, kolejka zadań w PostgreSQL (`SKIP LOCKED`), fale 1–3.
* `ai-client` na MacBooku – wyłącznie przez HTTP (`/worker/v1/*`, token), z lokalnym outboxem SQLite; Ollama tylko na `localhost`. Baza dostępna wyłącznie z kontenerów NAS-a.
* Dane i operacje na plikach: wszystko, co zapisuje, przechodzi przez `api`.

**Nowość: adapter docelowy albumów (`AlbumSink`).** Integracja z Synology Photos jest odizolowana za interfejsem (`Protocol`), bo API nie jest oficjalnie wspierane i może się zmienić z aktualizacją DSM:
* `SynologyPhotosSink` – tworzenie albumu i dodawanie zdjęć przez API (jeśli E5 się powiedzie),
* `ExportSink` – eksport listy plików/albumów (CSV/JSON/foldery tymczasowe) do ręcznego użycia,
* `NoopSink` – propozycje tylko do oglądania w naszym GUI.

Dzięki temu awaria integracji nie blokuje reszty systemu, a wynik pracy nie ginie.

**Struktura repozytorium:** jak w v1 (`packages/core`, `packages/contracts`, `services/*`), z dwiema zmianami: nowy moduł `services/events` (fala 3c, biblioteka wywoływana przez worker) oraz `services/album_sinks` (adaptery albumów używane przez `api`). Start może być jednym pakietem z modułami; rozdzielamy dopiero, gdy to się opłaca (poza `contracts`).

## 4. Model danych (szkic)

Największa zmiana: **zasób (`asset`) zamiast pojedynczego pliku**, bo jedno naciśnięcie migawki to często kilka plików.

| Tabela | Zawartość |
|---|---|
| `assets` | logiczne zdjęcie: wybrany plik „główny”, czas wykonania (z zaufaniem), współrzędne (z flagą `inferred`), status |
| `asset_files` | pliki zasobu: rola (`raw` / `jpeg` / `heic` / `sidecar_xmp` / `sidecar_aae` / `live_video`), ścieżka względna, rozmiar, `mtime`, `sha256` |
| `asset_features` | `phash`, wymiary, `is_animated`, statystyki jakości, wskazówki pochodzenia (komunikator, zrzut ekranu) |
| `asset_metadata` | wybrane pola EXIF (czas + `OffsetTimeOriginal`, aparat, obiektyw, ISO, GPS, orientacja) i pełny EXIF jako JSON |
| `device_clock_offsets` | korekta zegara per urządzenie (Make/Model/numer seryjny), stosowana do czasu wykonania |
| `libraries` (uproszczone) | jeden root i jeden kosz; wiele bibliotek odłożone (YAGNI) |
| `duplicate_groups` / `duplicate_members` | typ: `exact`, `near`, `series`; sugerowany egzemplarz; operacje działają na zasobach |
| `labels` | kategoria/tag, `score`, `source` (`rule`/`embedding`/`vlm`/`manual`), wersja reguły lub modelu; ręczne mają pierwszeństwo |
| `events` | poziom (`session` / `trip`), `parent_id`, zakres czasu, centroid, promień, liczba zasobów, miejsce (nazwa offline), `home_flag`, wersja parametrów |
| `event_assets` | przynależność zasobów do wydarzeń |
| `album_proposals` | wydarzenie lub zbiór wydarzeń, tytuł, typ, `confidence`, uzasadnienie, status (`proposed`/`accepted`/`rejected`/`exported`), zewnętrzne ID albumu |
| `jobs`, `job_items` | kolejka i dzierżawy dla klientów AI (jak w v1) |
| `file_operations` | dziennik przeniesień (źródło, cel, powód, czas, stan) – podstawa cofania; operacja działa na wszystkich plikach zasobu |
| `embeddings`, `analysis` | wyniki faz AI z wersją modelu i promptu |
| `important_dates` | konfigurowalne daty osobiste (np. urodziny bliskich, rocznice) używane przy propozycjach |

**Zasady dla zasobów:**
* Para RAW+JPEG (np. RAF + JPG) to jeden zasób, **nie duplikat**. Domyślnie nie sugerujemy kosza dla RAW-a, gdy istnieje JPEG, i odwrotnie bez wyraźnej decyzji użytkownika.
* Sidecary (`.xmp`, `.AAE`) i MOV z Live Photo podróżują z zasobem przy przenoszeniu i cofaniu.
* Rejestr rozszerzeń: JPEG, HEIC/HEIF, PNG, GIF, WebP, DNG, RAF, plus formaty DJI potwierdzone na próbce.

## 5. Wydarzenia z czasu i GPS (fala 3c)

**Najpierw czas, bo wszystko od niego zależy:**
* Źródło: `DateTimeOriginal` + `OffsetTimeOriginal` (iPhone ma strefę, aparaty zwykle nie). Fallback: `mtime`, oznaczony jako *niskie zaufanie* i nie używany do wydarzeń bez potwierdzenia.
* **Korekta zegara per urządzenie** (`device_clock_offsets`): zegary aparatów dryfują i bywają w złej strefie. Narzędzie w GUI: wskaż dwa zdjęcia z tej samej chwili z różnych urządzeń, system wylicza przesunięcie.

**Sesje (poziom 1):** sortuj zasoby po czasie, nowa sesja zaczyna się po przerwie większej niż `T` (wartość startowa 3 h) **lub** przy skoku lokalizacji (wartość startowa > 5 km między kolejnymi zdjęciami z GPS). Progi regulowane w GUI na żywo, z podglądem na osi czasu.

**Wyjazdy (poziom 2):** ciągi sesji oddalonych od „domu” o więcej niż `R` (start: 50 km) na kolejnych dniach łączą się w wyjazd (kandydat na „wakacje” / „wycieczkę”). Dom: współrzędne ustawione w konfiguracji lub największy klaster czasu spędzonego w jednym miejscu (do zatwierdzenia przez użytkownika).

**Braki GPS:** Fuji nie zapisuje GPS, a DJI Action 3 prawdopodobnie też nie (do sprawdzenia w E6). Zasób bez GPS **dziedziczy lokalizację od najbliższego w czasie zasobu z GPS** (limit np. 2 h, korygowany o zegar urządzenia) z flagą `location_inferred`; w GUI oznaczone, żeby nie udawać pewności.

**Miejsca:** nazwy miast/regionów z **lokalnej bazy** (np. zbiór GeoNames), bez zewnętrznych usług, bo współrzędne są wrażliwe.

**Święta i daty osobiste (deterministycznie):** kalendarz świąt (Wigilia, Wielkanoc itd.) i tabela `important_dates` dają silny sygnał dla propozycji bez żadnego AI, np. „urodziny mamy” trafia się z daty, nie z rozpoznania obrazu.

## 6. Propozycje albumów (fala 5, tanio i w kontrolowanej ilości)

Zasada kosztowa: **LLM pracuje na wydarzeniach, nie na pojedynczych zdjęciach.** Wydarzeń są setki–tysiące, zdjęć dziesiątki tysięcy.

1. **Cechy wydarzenia (bez AI):** zakres dat, długość, liczba zasobów, miejsce, dom/wyjazd, najbliższe święto lub data osobista, agregat tagów z regułowej klasyfikacji.
2. **Reprezentanci:** 3–5 zdjęć na wydarzenie (najbliższe centroidowi embeddingów) trafia do VLM, który zwraca tagi i krótki opis. Zdjęcia z kategorii „śmieci” są pomijane.
3. **LLM tekstowy** (lokalnie przez Ollamę, na wejściu streszczenie wydarzenia w formie tekstu): zwraca ustrukturyzowany wynik (`pydantic`: `title`, `type`, `confidence`, `reasoning`, propozycja scalenia sąsiednich wydarzeń).
4. **Człowiek:** w GUI akceptacja, edycja tytułu, scalenie lub podział, odrzucenie. Odrzucenia są zapamiętywane i służą do kalibracji.
5. **Przekazanie:** zaakceptowane propozycje trafiają do `AlbumSink`.
6. Wynik zależy od jakości danych, więc **pierwszy etap bez AI** (sesje + miejsca + święta) ma być użyteczny sam.

## 7. Kategorie do przeglądu (skrót)

Wielokrotne etykiety w `labels`, warstwowo (reguły → embeddingi → VLM), ręczna korekta ma pierwszeństwo: `solid_color`/`dark`, `blurry` (ranking, nie wyrok: bokeh i zdjęcia nocne dają fałszywe trafienia), `animated`, `messenger`, `screenshot`, `text_document`, `receipt`, `meme`, `low_res`, `overexposed`, `no_exif` (pomocnicza). Reguły dla kategorii semantycznych to tylko wstępny sygnał; po eksperymencie E2 część może przejść na zero-shot CLIP. Zdjęcia `solid_color`, ciemne i zrzuty ekranu **nie biorą udziału** w grupowaniu `near`.

## 8. Grupowanie duplikatów

* **Brak łączenia przechodniego.** Klastrowanie „gwiazdą”: każdy członek musi mieścić się w progu od jednego centrum grupy, nie od dowolnego innego członka.
* Wartości startowe (do strojenia w E1):

| Typ | Próg | Limit grupy | Po przekroczeniu |
|---|---|---|---|
| `exact` (SHA-256) | identyczne | bez limitu, w GUI pokazuj ok. 12, resztę zwiń | – |
| `near` (pHash 64-bit) | Hamming ≤ 6 | miękki 10, twardy 20 | zaostrzaj próg dla tej grupy (6→5→4), nie obcinaj |
| `series` (embeddingi) | podobieństwo kosinusowe | do ok. 50 | widok taśmy filmowej, nie porównywarki |

* Sugerowany egzemplarz: rozdzielczość, data, obecność EXIF; zawsze do potwierdzenia.
* Odmowa przeniesienia **ostatniego** egzemplarza grupy bez wyraźnego potwierdzenia; para RAW+JPEG to jeden zasób (patrz sekcja 4).
* Domyślnie bezpieczne **auto-akcje z cofaniem** (opcjonalne, włączane świadomie): dokładne duplikaty SHA-256 w obrębie jednego folderu mogą trafiać do kosza bez ręcznego przeglądu.

## 9. Plan prac krok po kroku

Kolejność jest dobrana tak, by wartość pojawiła się szybko, a złożoność (kolejka, protokół AI) dopiero gdy jest potrzebna.

### Faza 0: środowisko
`uv`, `ruff`, `pytest`, Git, PostgreSQL w Dockerze. **Próbka testowa 3–5 tys. zdjęć** (ok. 5% biblioteki) zawierająca: HEIC z iPhone'a, RAF (także pary RAF+JPG), materiał z DJI Action 3, zdjęcia z i bez GPS, duplikaty, GIF-y, zrzuty ekranu, kilka uszkodzonych plików.

### Faza 0.5: eksperymenty (zanim powstanie jakikolwiek poważny kod)
Wynik każdego eksperymentu jest wpisany do tego dokumentu jako decyzja.

| # | Pytanie | Kryterium |
|---|---|---|
| E1 | Jak zachowuje się pHash na próbce (`imagehash` lub `czkawka`) przy Hammingu 4/6/8/10? | liczba grup, odsetek fałszywych trafień, czy pojawiają się „grupy-potwory”; wybór progu i limitów |
| E2 | Reguły a zero-shot CLIP na 300–500 ręcznie oznaczonych zdjęciach | precision/recall per kategoria; decyzja, które kategorie idą na CLIP |
| E3 | Tempo dekodowania na DS725+ w kontenerze: HEIC, JPEG, podgląd RAF | zdjęcia/s → szacunek czasu pełnej biblioteki; decyzja o równoległości i limitach |
| E4 | Czy `@eaDir` zawiera miniatury i jakiego rozmiaru | czy można je użyć jako wejścia do pHash/AI |
| E5 | **Synology Photos: (a) czy da się utworzyć album i dodać zdjęcia przez API na koncie testowym, (b) czy odczytuje XMP/tagi** | wybór implementacji `AlbumSink`; jeśli (a) nie działa → `ExportSink` |
| E6 | Jakość czasu i GPS: ile zasobów per urządzenie (iPhone/Fuji/DJI) ma `DateTimeOriginal`, offset strefy i GPS | statystyki; czy potrzebna korekta zegara; ile zdjęć dziedziczy lokalizację |

### Faza 1: pionowy wycinek (cel: działa w jeden weekend, na kopii)
Skan (fala 1–2 w uproszczonej formie) → SHA-256 → grupy `exact` → prosta strona HTML z grupami → przeniesienie do kosza z *dry-run* i cofnięciem. Z modelem `assets`/`asset_files` od początku (RAW+JPEG, sidecary). Wynik: pierwsza realna wartość i sprawdzenie sensu architektury.

### Faza 2: `core` i `scanner` w pełnej wersji
Schemat z sekcji 4, migracje (Alembic), kolejka zadań, idempotentny zapis, fale 1–3 (w tym `near`, kategorie regułowe), formaty (HEIC przez `pillow-heif`, RAF przez osadzony podgląd, DNG), skan przyrostowy, błędy pojedynczych plików. Testy: uszkodzony plik, ponowne uruchomienie, wznowienie, dwa workery.

### Faza 3: `worker` i `quarantine`
Pętla workera z obsługą sygnałów, odzyskiwanie po awarii, jedno aktywne zadanie na bibliotekę. `quarantine`: atomowy `rename`, kolizje, struktura podkatalogów, praca na całych zasobach, dziennik i cofanie.

### Faza 4: wydarzenia (fala 3c)
Czas z korektą zegara, sesje, wyjazdy, dziedziczenie lokalizacji, nazwy miejsc offline, święta i daty osobiste. Widok osi czasu i mapy w GUI z regulacją progów na żywo; ręczne scalanie i dzielenie. **Pierwszy etap, który daje użytkownikowi coś więcej niż sprzątanie.**

### Faza 5: GUI (Jinja2 + HTMX)
Postęp zadań, grupy duplikatów i porównywarka (pełna ścieżka, EXIF, wyróżnienie różnic), galeria kategorii (zaznaczanie zakresem, sortowanie po pewności, akcje hurtowe z *dry-run*), historia i cofanie, widok wydarzeń (z Fazy 4), CSRF i kontrola `Origin`/`Host`. Dodatkowo prosta ochrona logowaniem (np. HTTP Basic), bo kontener ma zapis do zdjęć.

### Faza 6: integracja z Synology Photos (`AlbumSink`)
Implementacja wybrana na podstawie E5, z fallbackiem na eksport. Albumy tworzone ze zdjęć wydarzeń (na początek bez AI, z nazwami z miejsca i dat); test na koncie testowym i kopii.

### Faza 7: `ai-client`, embeddingi i serie (fala 4)
Kontrakty (`contracts`), klient z leasingiem, heartbeatem i **outboxem SQLite**, najpierw na atrapie modelu. Model wizyjny na M1 (MPS), grupy `series`, zero-shot etykiety dla kategorii wskazanych przez E2. Wyszukiwanie wektorowe w `pgvector` po stronie NAS-a.

### Faza 8: VLM i propozycje albumów (fala 5)
Backend Ollamy za `Protocol`; test 2–3 modeli na 20–50 zdjęciach; VLM na reprezentantach wydarzeń; LLM tekstowy z ustrukturyzowanym wynikiem; widok propozycji (akceptuj/edytuj/scal/odrzuć) i przekazanie do `AlbumSink`. Obsługa niedostępności Ollamy bez oznaczania zdjęć jako błędnych.

### Faza 9: wdrożenie i stały proces
Instalacja na NAS-ie według załącznika z v1. Katalog `_inbox`, skan przyrostowy (cykliczny), rytm: import → przetwarzanie → przegląd duplikatów i kategorii → przegląd wydarzeń/propozycji albumów → okresowy przegląd kosza i dopiero wtedy ręczne trwałe usunięcie. Zrzut bazy i kopia zapasowa.

## 10. Kryteria gotowości (Definition of Done)

* Kod przechodzi `ruff` i `pytest`; moduły są wznawialne i idempotentne.
* Każda operacja na plikach: *dry-run*, potwierdzenie w GUI, dziennik, odwracalność; operacje obejmują wszystkie pliki zasobu.
* Żaden komponent poza kontenerami NAS-a nie łączy się z bazą; `ai-client` używa wyłącznie `/worker/v1/*`.
* Klient AI nie traci wyników przy awarii serwera (outbox + idempotentna wysyłka).
* Błędy pojedynczych plików są widoczne w GUI i nie przerywają zadań.
* Ścieżki z żądań są walidowane względem dozwolonych korzeni (testy *path traversal*).
* Integracja z Synology Photos jest za interfejsem `AlbumSink`; zmiana lub awaria API nie wpływa na odśmiecanie.
* Współrzędne i zdjęcia nie są wysyłane do usług zewnętrznych.
