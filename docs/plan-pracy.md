# Plan pracy: Analizator zdjęć i wyszukiwarka duplikatów (architektura modułowa z `uv` i Dockerem)

## 1. Cel projektu i architektura ogólna

Celem projektu jest samodzielne zbudowanie od zera modułowego pipeline’u w Pythonie do indeksowania, deduplikacji, kategoryzacji („śmieciowe” obrazy, paragony, kartki z życzeniami z komunikatorów, GIF-y, ujęcia rozmazane/jednolite) oraz opcjonalnego opisywania zdjęć przy użyciu przetwarzania warstwowego.

### Założenia architektoniczne i sprzętowe
* **Podejście warstwowe:** Najpierw tanie, szybkie i deterministyczne metody lokalne (`SHA-256`, `pHash`/`dHash`, statystyki obrazu, EXIF), potem wektory/embeddingi wizyjne, a modele Vision LLM (lokalne lub Claude API) wyłącznie tam, gdzie wnoszą realną wartość.
* **Podział na niezależne moduły w `uv`:** Wspólny pakiet rdzeniowy (`packages/core`) oraz niezależne serwisy/moduły (`services/*`), każdy z własnym `pyproject.toml` i możliwością osobnego budowania w Dockerze.
* **Rozproszone wykorzystanie posiadanego sprzętu:**
  * **Synology DS725+ (Ryzen R1600, 12 GB RAM, `linux/amd64`):** magazyn zdjęć, baza danych (np. PostgreSQL w kontenerze) oraz lekkie zadania uruchamiane cyklicznie (np. `scanner` w trybie `:ro`, opcjonalnie `quarantine` na żądanie).
  * **MacBook Pro M1 (32 GB RAM):** stacja robocza do pisania kodu, uruchamiania cięższych zadań AI (embeddingi, lokalny VLM przez Ollamę lub wywołania Claude API) oraz budowania obrazów Dockerowych.
* **Bezpieczeństwo danych:** Żadnego automatycznego kasowania plików w pierwszych iteracjach; tryb *dry-run* dla operacji przenoszenia/porządkowania; niezależność od wewnętrznej bazy Synology Photos (integracja przez pliki, metadane i osobne foldery „do przejrzenia”).
* **Brak ciężkich frameworków agentowych:** Zamiast LangChaina – czysty Python, `pydantic` do walidacji ustrukturyzowanych wyników AI, oficjalne SDK / lekcy klienci HTTP oraz prosty wzorzec interfejsu/adaptera dla modeli.

---

## 2. Docelowa struktura repozytorium

```text
photo-pipeline/
├── docs/
│   └── plan-pracy.md
├── packages/
│   └── core/                     # wspólny rdzeń: połączenie do bazy, modele Pydantic, statusy, config
│       ├── pyproject.toml
│       └── src/photo_core/
├── services/
│   ├── scanner/                  # moduł 1: skanowanie, SHA-256, pHash, statystyki obrazu
│   │   ├── pyproject.toml
│   │   ├── Dockerfile
│   │   └── src/photo_scanner/
│   ├── embeddings/               # moduł 2: embeddingi wizyjne i wyszukiwanie podobnych ujęć
│   │   ├── pyproject.toml
│   │   ├── Dockerfile            # opcjonalnie; na macOS M1 testy natywne przez `uv`
│   │   └── src/photo_embeddings/
│   ├── classifier_vlm/           # moduł 3: klasyfikacja kategorii + opis/tagi/OCR przez VLM/API
│   │   ├── pyproject.toml
│   │   ├── Dockerfile
│   │   └── src/photo_classifier/
│   └── quarantine/               # moduł 4: raporty i przenoszenie kandydatów do folderów przeglądu
│       ├── pyproject.toml
│       ├── Dockerfile
│       └── src/photo_quarantine/
├── compose/
│   ├── postgres.yml              # baza danych (np. na NAS lub lokalnie do testów)
│   ├── scanner.yml               # wdrożenie skanera (`:ro` na zdjęcia)
│   └── quarantine.yml            # wdrożenie modułu porządkującego na żądanie (`:rw`)
├── pyproject.toml                # konfiguracja przestrzeni roboczej `uv` i narzędzi (np. ruff, pytest)
└── uv.lock
```

---

## 3. Założenia i plan prac krok po kroku (według modułów i faz)

### Faza 0: Przygotowanie środowiska, repozytorium i bazy danych
**Założenia:**
* Jednolite środowisko oparte o `uv`, `ruff` i `pytest`, z zablokowanymi zależnościami w `uv.lock`.
* Baza danych dostępna dla modułów bez ryzyka blokad plików sieciowych przy jednoczesnym dostępie z NAS-a i MacBooka.
* Praca początkowa wyłącznie na bezpiecznym, wydzielonym zestawie testowym (kopia zdjęć).

**Kroki:**
1. Zainstaluj `uv`, skonfiguruj Git, formatowanie/linting (`ruff`) oraz testy (`pytest`).
2. Załóż strukturę katalogów (`packages/core`, `services/*`, `compose/*`) oraz `pyproject.toml` dla przestrzeni roboczej `uv`.
3. Uruchom bazę danych (np. PostgreSQL w Dockerze) i utwórz początkowy schemat tabel (`photos`, `photo_embeddings`, `photo_analysis`).
4. Przygotuj mały folder testowy (kopia 100–300 zdjęć, w tym duplikaty, zmienione rozmiary, GIF-y, zrzuty ekranu/paragony/zdjęcia z komunikatorów).

---

### Faza 1: Moduł `packages/core` (wspólny fundament)
**Założenia:**
* Współdzielone typy danych, schemat bazy, warstwa dostępu do danych (repozytorium), konfiguracja ze zmiennych środowiskowych oraz definicja stanów przetwarzania rekordu (`scanned`, `embedded`, `analyzed`, `error`).
* Modele `pydantic` opisujące rekord zdjęcia, wynik analizy oraz raporty; funkcje zapisu/odczytu z obsługą ponawiania lub idempotentnego aktualizowania rekordów.
* Moduł **nie zawiera** logiki skanowania dysku, modeli ML ani operacji przenoszenia plików.

**Kroki:**
1. Zaprojektuj i utwórz modele `pydantic` oraz stałe dla statusów i kategorii w `packages/core`.
2. Zaimplementuj warstwę dostępu do bazy danych (odczyt i idempotentny zapis/aktualizacja rekordów).
3. Dodaj ładowanie konfiguracji ze zmiennych środowiskowych i napisz podstawowe testy w `pytest`.

---

### Faza 2: Moduł `services/scanner` (skaner, hasze i filtry statystyczne)
**Założenia:**
* Przechodzi po wskazanych katalogach zdjęć, zbiera metadane, liczy hasze i proste wskaźniki jakości/pochodzenia bez użycia modeli AI.
* Obsługuje `pathlib.Path`, ignoruje nieobsługiwane rozszerzenia lub pliki tymczasowe oraz łapie błędy uszkodzonych plików bez przerywania całego skanu.
* Normalizuje orientację EXIF przed haszowaniem percepcyjnym (`pHash` / `dHash`).
* Wylicza: `sha256` (identyczne pliki), `phash` (kopie po przeskalowaniu/kompresji), rozmiar pliku, wymiary, informację o animacji (`is_animated`, np. GIF), proste statystyki jasności/kontrastu/ostrości (wykrywanie zdjęć niemal jednolitych lub mocno rozmazanych) oraz podstawowe wskazówki pochodzenia (np. wzorzec `WA` w nazwie lub brak EXIF).
* Idempotentność: ponowne uruchomienie pomija pliki niezmienione (`mtime` + `size_bytes` + `sha256`) albo aktualizuje tylko zmienione.
* Wdrożenie: lekki obraz Dockerowy (budowany m.in. pod `linux/amd64` na Synology DS725+) z montowanym katalogiem zdjęć w trybie tylko do odczytu (`:ro`).

**Kroki:**
1. Zaimplementuj przechodzenie po katalogach, obsługę błędów uszkodzonych plików i normalizację EXIF.
2. Dodaj wyliczanie `SHA-256`, `pHash`/`dHash` oraz statystyk obrazu/animacji/wskazówek komunikatorów i zapis do bazy przez `core`.
3. Przetestuj lokalnie poleceniem przez `uv run` i napisz testy jednostkowe w `pytest` (wykrywanie duplikatów, obsługa błędnego pliku, ponowne uruchomienie).
4. Napisz `Dockerfile` dla `scannera`, zbuduj obraz i przetestuj uruchomienie w kontenerze na folderze testowym w trybie `:ro`.

---

### Faza 3: Moduł `services/quarantine` (raporty i bezpieczne przenoszenie do przeglądu)
**Założenia:**
* Zamienia wyniki z bazy w czytelne raporty oraz pomaga bezpiecznie odseparować duplikaty i kandydatów do usunięcia/przejrzenia.
* Generuje raporty (np. konsola, JSON/CSV): grupy identycznych plików (`sha256`), pary bliskich kopii (`phash`), zdjęcia oznaczone jako GIF, jednolite/rozmazane lub podejrzane kategorie.
* Domyślny tryb **dry-run** (wypisuje plan przeniesień bez modyfikacji systemu plików).
* Po wyraźnym potwierdzeniu / fladze przenosi wybrane pliki do wydzielonego katalogu „do przejrzenia” (np. z podziałem na powód), zachowując strukturę lub log zmian, aby ułatwić późniejszy przegląd (np. w Synology Photos) przed trwałym usunięciem.
* Wdrożenie: osobny obraz Dockerowy uruchamiany na żądanie z montowanym folderem zdjęć w trybie zapisu (`:rw`).

**Kroki:**
1. Zaimplementuj odczyt grup duplikatów (`sha256`, `phash`) oraz plików oznaczonych jako podejrzane.
2. Zbuduj raport w trybie *dry-run* i zweryfikuj wyniki ręcznie na folderze testowym.
3. Dodaj przenoszenie do folderu „do przejrzenia” z logowaniem operacji oraz testy w `pytest`.
4. Spakuj moduł do osobnego `Dockerfile` i przetestuj na kopii danych.

---

### Faza 4: Moduł `services/embeddings` (wektory cech i wyszukiwanie podobnych ujęć)
**Założenia:**
* Generuje wektory cech dla obrazów, aby umożliwić wyszukiwanie wizualnie podobnych ujęć (np. serii zdjęć) oraz wstępne dopasowania semantyczne.
* Pobiera z bazy rekordy gotowe do wektoryzacji, które nie mają jeszcze policzonego embeddingu.
* Zapisuje wektor wraz z informacją o użytym modelu i wymiarowości (aby wykryć zmianę modelu w przyszłości).
* Udostępnia funkcję/komendę wyszukiwania najbardziej podobnych zdjęć (np. po podobieństwie kosinusowym) oraz grupowania bliskich ujęć.
* Wdrożenie: uruchamiany głównie na MacBooku Pro M1 32 GB (natywnie przez `uv` z wykorzystaniem akceleracji Apple Silicon / MPS lub opcjonalnie w kontenerze do testów).

**Kroki:**
1. Zaimplementuj pobieranie zdjęć oczekujących na wektor i zapis embeddingów wraz z metadanymi modelu do bazy.
2. Przetestuj na MacBooku Pro M1 32 GB (przez `uv`) na próbce zdjęć, mierząc czas i zużycie pamięci.
3. Dodaj komendę wyszukiwania podobnych obrazów / grupowania serii ujęć i dobierz progi podobieństwa na własnym materiale.

---

### Faza 5: Moduł `services/classifier_vlm` (kategoryzacja, opis i OCR przez Vision LLM / API)
**Założenia:**
* Rozpoznaje bardziej złożone przypadki i treści na wybranych zdjęciach (np. paragon, kartka z życzeniami z WhatsAppa, mem, zrzut ekranu, dokument) oraz generuje krótki opis, tagi i ewentualny odczyt tekstu.
* Wybiera tylko określony podzbiór rekordów (np. niejednoznaczne z wcześniejszych warstw, wybrane kategorie lub konkretne partie), aby kontrolować czas i koszty.
* Posiada wspólny interfejs backendu (`Protocol` / klasa bazowa) z możliwością przełączania między lokalnym Vision LLM (np. Ollama na M1) a Claude API (klucz z Claude Console).
* Wymusza ustrukturyzowany wynik zgodny ze schematem `pydantic` (np. `category`, `confidence`, `keep_hint`, `summary`, `tags`, `ocr_excerpt`) oraz stosuje cache po haszu obrazu, aby nie powtarzać kosztownej analizy dla tego samego pliku.
* Wdrożenie: może działać lokalnie na MacBooku (wobec lokalnego modelu lub API) albo jako kontener z przekazanym kluczem API/adresem endpointu.

**Kroki:**
1. Zdefiniuj schemat odpowiedzi w `pydantic` oraz wspólny interfejs analizatora wizyjnego.
2. Zaimplementuj klienta dla wybranego backendu (lokalny model na M1 lub Claude API z klucza z Claude Console) oraz cache po haszu.
3. Przetestuj na małej próbce (np. 20–50 zdjęć), dopracuj prompt i kryteria doboru zdjęć do analizy, a następnie uruchom na większym wycinku.

---

### Faza 6: Integracja w docelowym środowisku i codzienny obieg pracy
**Założenia:**
* Stabilne działanie skanera na NAS-ie, przetwarzanie AI na żądanie na MacBooku M1 oraz bezpieczny przegląd kandydatów bez ingerencji w wewnętrzną bazę Synology Photos.

**Kroki:**
1. Wdróż skaner na **Synology DS725+** (budowanie pod `linux/amd64`, wolumeny `:ro` na zdjęcia i trwały wolumen na konfigurację/logi).
2. Ustal regularny rytm pracy: cykliczne skanowanie na NAS-ie, przetwarzanie AI na MacBooku M1 w razie potrzeby oraz przegląd folderów „do przejrzenia” (np. w Synology Photos) przed ostatecznym usunięciem niechcianych plików.
3. Opcjonalnie dodaj zapis wybranych tagów/opisów do metadanych plików (np. `exiftool` na kopii testowej) i zweryfikuj zachowanie Synology Photos po ponownym indeksowaniu.

---

## 4. Kryteria gotowości („Definition of Done”) dla każdego modułu

* Kod przechodzi `ruff` i podstawowe testy w `pytest`.
* Moduł potrafi uruchomić się powtórnie bez duplikowania rekordów w bazie ani psucia wcześniejszych wyników.
* Błędy pojedynczego pliku lub pojedynczego zapytania do modelu są logowane i obsługiwane bez przerywania całej partii.
* Operacje na plikach mają wyraźny podgląd/tryb testowy (*dry-run*) przed trwałym przeniesieniem.