# E5b: czy Synology Photos wczytuje tagi zapisane w plikach

**Pytanie:** czy tagi zapisane w plikach (XMP / IPTC / sidecar) stają się tagami w Synology Photos po indeksacji, i czy da się na nich oprzeć albumy warunkowe?

**Status:** strona plików gotowa i zweryfikowana lokalnie (`run.py verify`: 10/10 OK). Do wykonania po Twojej stronie: kroki 1–6 poniżej, bo ten komputer nie ma dostępu do `/Volumes/photo`.

## Zasady tagów zastosowane w eksperymencie (`vocab.py`)

* Kontrolowany słownik: tylko tagi z listy, żadnych surowych tagów z LLM.
* Prefiksy: `moje:` (zatwierdzone ręcznie) i `auto:` (propozycje AI).
* Brak tagów per wydarzenie: tag z rokiem jest odrzucany. Wydarzenie wyznacza album warunkowy przez zakres dat.
* Kategorie do sprzątania (`blurry`, `screenshot`…) nie są tagami: kosz to osobny mechanizm.

## Pliki testowe (`out/faza1/`)

| Plik | Metoda zapisu | Tag(i) | Co sprawdza |
|---|---|---|---|
| T01_dc-subject.jpg | XMP `dc:Subject` | `moje:urodziny`, `auto:tort` | czy to podstawowa ścieżka; dwa prefiksy naraz |
| T02_iptc-keywords.jpg | tylko IPTC `Keywords` (UTF-8) | `moje:swieta` | czy IPTC wystarcza |
| T03_lightroom-style.jpg | `dc:Subject` + IPTC + `lr:HierarchicalSubject` | `moje:wakacje` | układ jak z Lightrooma |
| T04_sidecar-base.jpg + `.xmp` | sidecar `nazwa.xmp`, JPEG bez tagów | `moje:gory` | czy sidecar do JPEG jest czytany |
| T05_sidecar-full.jpg + `.jpg.xmp` | sidecar `nazwa.jpg.xmp`, JPEG bez tagów | `moje:spacer` | drugi wariant nazwy sidecara |
| T06_diakrytyki.jpg | `dc:Subject` + IPTC | `moje:święta` | czy polskie znaki przeżywają |
| T07_heic.heic | XMP `dc:Subject` | `moje:zwierzeta` | iPhone: HEIC |
| T08_faza.jpg | XMP `dc:Subject` | `moje:rodzina` (potem `moje:gory`) | ponowna indeksacja po zmianie tagu |
| T09_wykluczenie.jpg | XMP `dc:Subject` | `moje:urodziny`, `moje:prywatne` | wykluczanie tagu w albumie |
| T10_kontrola.jpg | brak | – | kontrola: nic nie powinno się pojawić |

Wszystkie pliki mają dzisiejszą datę wykonania i utworzenia (`DateTimeOriginal`, `CreateDate`, data pliku), różniącą się tylko godziną (co 5 minut), więc w Synology Photos trafią na początek osi czasu. Pliki są syntetyczne (gradient z podpisem). Daty są ustalane w momencie uruchomienia `run.py make`.

## Procedura

1. **Folder testowy.** Na NAS-ie utwórz nowy podfolder (np. `_test_e5b`) w folderze indeksowanym przez Synology Photos i zapisz, w której przestrzeni to jest (osobista czy współdzielona). Uwaga: zdjęcia testowe będą widoczne w Twoich Zdjęciach do czasu sprzątania.
2. **Kopiowanie.** Skopiuj całą zawartość `out/faza1/` (razem z plikami `.xmp`, w tym samym folderze co JPEG-i). Nie używaj prawdziwych zdjęć.
3. **Indeksacja.** Poczekaj, aż zdjęcia pojawią się w Synology Photos. Jeśli nie pojawiają się po kilkunastu minutach, wymuś indeksację (w ustawieniach Synology Photos lub w usługach indeksowania w DSM; dokładne miejsce zależy od wersji).
4. **Odczyt tagów.** Dla każdego pliku sprawdź w Synology Photos (panel informacji o zdjęciu i wyszukiwanie po tagu / lista tagów), czy tag się pojawił, i uzupełnij tabelę wyników poniżej.
5. **Albumy warunkowe.** Utwórz album warunkowy z warunkiem *tag = `moje:urodziny`* i sprawdź, czy zawiera T01 i T09. Następnie dodaj warunek daty: zakres z dzisiejszym dniem powinien zostawić T01 i T09, a zakres bez dzisiejszego dnia (np. zeszły miesiąc) powinien dać pusty album. Na koniec spróbuj wykluczyć `moje:prywatne` (T09 powinien odpaść). Ponieważ wszystkie pliki mają ten sam dzień, test zakresu sprawdza tylko, czy warunek daty działa, a nie rozróżnianie dni. Zapisz, które warunki interfejs w ogóle oferuje (tag, data, miejsce, wykluczenie, AND/OR).
6. **Ponowna indeksacja (faza 2).** Nadpisz na NAS-ie plik `T08_faza.jpg` wersją z `out/faza2/` (tag `moje:gory` zamiast `moje:rodzina`), poczekaj i sprawdź, czy tag się zmienił i czy stary zniknął. To kluczowe dla stałego procesu: tagi będą się zmieniać po zatwierdzeniu propozycji.
7. **Sprzątanie.** Usuń folder testowy z NAS-a (także z kosza Synology) i testowe albumy. Zostaną w Synology tagi z listy; usuń te, których nie chcesz (zwłaszcza `moje:święta`).

## Wyniki (do uzupełnienia)

| Plik | Tag widoczny w Synology? | Uwagi |
|---|---|---|
| T01 | | |
| T02 | | |
| T03 | | |
| T04 | | |
| T05 | | |
| T06 | | czy polskie znaki są poprawne? |
| T07 | | |
| T08 faza 1 | | |
| T08 faza 2 | | czy nowy tag, czy stary zniknął? |
| T09 w albumie z wykluczeniem | | |
| T10 (kontrola) | | powinno być puste |

Warunki albumu warunkowego dostępne w interfejsie: …
Przestrzeń (osobista/współdzielona), wersja DSM i Synology Photos: …

## Jak wynik wpływa na plan (reguła decyzyjna)

| Wynik | Decyzja |
|---|---|
| Tagi z `dc:Subject` w pliku są czytane (T01/T07) i aktualizują się po zmianie (T08) | zapis XMP do plików staje się główną ścieżką; `TagSink` = `exiftool`; albumy warunkowe tworzysz ręcznie raz |
| Czytany tylko IPTC lub tylko wariant z Lightroom (T02/T03) | zapisujemy w tym formacie (lub w obu, jeśli się nie gryzą) |
| Sidecary czytane (T04/T05) | sidecar jest bezpieczniejszy: nie modyfikujemy oryginałów; wybieramy wariant nazwy, który działa |
| Nic nie jest czytane | próbujemy nieoficjalnego API tagów (E5c) albo zostajemy z tagami w naszej bazie i eksportem |
| Tagi czytane, ale nie aktualizują się po zmianie (T08) | zmiana tagu wymaga wymuszonej reindeksacji; ocenimy koszt w stałym procesie |
| Polskie znaki psują się (T06) | słownik tylko ASCII (np. `swieta`) |
| Album nie wspiera wykluczenia (T09) | „prywatne” rozwiązujemy innym mechanizmem (np. osobny folder), nie tagiem |

## Ograniczenia eksperymentu

* Nie testuje RAW (RAF z Fuji, DNG): brak próbki. Po tym eksperymencie powtórz T04/T05 na jednym prawdziwym RAF-ie z sidecarem (na kopii).
* Pliki są syntetyczne, więc nie testują, czy Synology zmienia zachowanie dla prawdziwych zdjęć z pełnym EXIF.
