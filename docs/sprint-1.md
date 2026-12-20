# Sprint 1: od skanu do kosza w przeglądarce

**Daty:** pon. 21.12.2026 – nd. 3.01.2027 | **Zespół:** 1 osoba + Claude Code

**Cel sprintu:** na kopii 300 prawdziwych zdjęć przeglądam w przeglądarce dokładne duplikaty, przenoszę wybrane do kosza i potrafię to cofnąć.

Podstawa: [plan-pracy-v2.md](plan-pracy-v2.md), faza 1 i decyzja D10 (aplikacja na Macu, baza na NAS-ie).

## Punkt wyjścia (sprawdzony 20.12)

* Działa wersja terminalowa: skan, raport duplikatów, `move --apply`, `undo`. Testy: 265 przechodzi, 1 pominięty; `ruff` czysty.
* Brakuje: modelu zasobów (RAW+JPEG, Live Photo), ścieżek względnych, dziennika operacji w bazie (dziś plik JSONL) i GUI.
* Kod jest w publicznym repozytorium na GitHubie (`origin/main`), więc zdjęcia, `.env` i pliki z eksperymentów są w `.gitignore`.

## Pojemność (założenie, do korekty)

| Osoba | Czas brutto | Plan | Uwagi |
|---|---|---|---|
| Ty | 20 h (2 tyg. × 10 h) | 14,25 h (71%) | w środku święta i Nowy Rok; reszta to bufor |

Godziny to **Twój czas**: przegląd kodu, decyzje, praca na NAS-ie i testy ręczne. Są szacunkiem, bo nie ma jeszcze danych z poprzednich sprintów. Kod pisze Claude.

## Backlog

| Priorytet | # | Zadanie | Twój czas | Kto | Zależy od |
|---|---|---|---|---|---|
| P0 | S1 ✅ | Repozytorium podpięte do `origin`, `.gitignore` uzupełniony, stan sprzed przebudowy w commicie | 0,25 h | Claude, Ty zatwierdzasz | – |
| P0 | S2 ✅ | Próbka 300 zdjęć (zamiast 3–5 tys.; do E1 i oceny tempa może być za mała); dostęp terminala do wolumenów sieciowych | 1,5 h | Ty | – |
| P0 | S3 ✅ | E7: pierwszy skan 300 GB to ok. 2 h, D10 zostaje ([wynik](plan-pracy-v2.md), sekcja 2b) | 0,5 h | Claude pisze, Ty uruchamiasz | S2 |
| P0 | S4 ⏳ | Gotowe, czeka na przegląd. `core` v3 w minimalnym zakresie: `assets`, `asset_files`, `file_operations`, ścieżki względne, migracja schematu | 2 h | Claude, Ty przeglądasz | S1 |
| P0 | S5 ⏳ | Gotowe, czeka na przegląd. Próba na 287 plikach udana, próbka nie zawiera dokładnych kopii. Skaner: łączenie plików w zasoby, RAF przez osadzony podgląd, wykluczenia (`.DS_Store`, `._*`, `@eaDir`, `#recycle`, kosz) | 1,5 h | Claude, Ty przeglądasz | S4 |
| P0 | S6 ⏳ | Gotowe, czeka na przegląd (komenda `photo-trash`). Kosz: przenoszenie całych zasobów, zapis zamiaru przed `rename`, uzgadnianie po awarii, ochrona ostatniego egzemplarza, cofanie | 2 h | Claude, Ty przeglądasz | S4 |
| P0 | S7 | GUI: lista grup `exact`, miniatury, podsumowanie przed przeniesieniem, przeniesienie, historia z cofaniem | 2,5 h | Claude, Ty testujesz | S5, S6 |
| P0 | S8 | Test całości na kopii z S2, razem z przerwaniem w trakcie przenoszenia | 1,5 h | Ty | S2, S7 |
| P1 | S9 | Postgres na NAS-ie: `compose/postgres.yml` z `pgvector`, zapora DSM, `pg_dump` także poza NAS | 2 h | Claude plik, Ty wdrożenie | S1 |
| P1 | S10 | Uporządkowanie dokumentów: `postep-i-nastepne-kroki.md` i `plan-implementacji.md` zgodne z D10; poprawki sekcji 2b planu | 0,5 h | Claude, Ty przeglądasz | – |
| P2 | S11 | E6: ile zdjęć ma czas, strefę i GPS, w podziale na urządzenia (wejście do sprintu o wydarzeniach) | 0,5 h | Claude pisze, Ty uruchamiasz | S2 |
| P2 | S12 | E1: progi pHash dla podobnych zdjęć | 1 h | Claude pisze, Ty oceniasz | S2 |

**P0: 11,75 h. P0 + P1: 14,25 h. P2 (1,5 h) tylko z bufora.**

S9 nie blokuje reszty: do końca S8 wystarczy baza w kontenerze na Macu.

### Poza sprintem

Podobne zdjęcia w GUI, kategorie, wydarzenia, embeddingi, VLM, propozycje albumów, zapis tagów do plików, API Synology, uruchamianie skanu z GUI (na razie z terminala), praca na prawdziwej bibliotece.

## Reguły, których nie wolno pominąć

1. Dwa zasoby są duplikatami `exact` tylko wtedy, gdy zgadzają się **wszystkie** ich pliki ze zdjęciem. Samotny JPG identyczny z JPG-iem z pary RAF+JPG można wskazać do kosza, ale pary nigdy.
   Różnica w samych tagach (plik `.xmp` albo tagi wpisane w JPEG) nie ma znaczenia.
2. MOV z Live Photo i sidecary przenoszą się i wracają razem ze zdjęciem.
3. GUI słucha tylko na `localhost`. Dostęp z iPada dopiero po dodaniu logowania.
4. Aplikacja w tym sprincie ma skonfigurowaną wyłącznie kopię testową, nie prawdziwą bibliotekę.

## Ryzyka

| Ryzyko | Skutek | Co robimy |
|---|---|---|
| Święta zjadają czas | cel niedowieziony | 28.12 decyzja: najpierw wypadają P2, potem S9 i S10 |
| SMB okaże się wąskim gardłem | D10 do zmiany | S3 robimy przed S5 |
| Zmiana `core` psuje istniejące moduły | dużo poprawek | commit S1 przed S4; `embeddings` i `classifier_vlm` dostosowujemy tylko tyle, by testy przechodziły |
| Błędne parowanie plików o tej samej nazwie | przeniesienie niewłaściwego pliku | parowanie tylko w tym samym folderze, testy na RAF+JPG i HEIC+MOV |
| Postgres na NAS-ie nie ruszy | brak bazy na NAS-ie | zostaje baza na Macu i `pg_dump` na NAS po każdej sesji |

## Definition of Done

- [ ] Testy i `ruff` przechodzą, zmiany są w commitach.
- [ ] Ponowny skan nie tworzy nowych rekordów.
- [ ] Przeniesienie i cofnięcie daje te same pliki (porównanie SHA-256 przed i po).
- [ ] Przerwanie aplikacji w trakcie przenoszenia nie gubi żadnego pliku.
- [ ] Przejrzane co najmniej 20 grup duplikatów, zapisany czas: to pierwsza miara wygody przeglądu.

## Terminy

| Data | Co |
|---|---|
| 21.12 | start: S1, S2 |
| do 23.12 | S3 i decyzja, czy D10 zostaje |
| 28.12 | punkt kontrolny: S4–S6 gotowe, decyzja o cięciach |
| 2.01 | S8 na kopii testowej |
| 3.01 | podsumowanie i wybór celu sprintu 2 (kandydat: wydarzenia z GPS i czasu) |
