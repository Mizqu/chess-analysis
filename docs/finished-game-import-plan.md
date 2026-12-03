---
version: 3
---

# Wysyłanie skończonej partii z chess.com i procesy analizy w tle: plan

Specyfikacja: [finished-game-import-spec.md](finished-game-import-spec.md). Epik `chess-w7k`.

## Podejście

Rozszerzenie jest małe i bez budowania: manifest, okienko i opcje w czystym JS. Wysyła aplikacji tylko adres karty. Całą wiedzę o danych chess.com ma aplikacja, więc rozszerzenie nie zależy od wyglądu strony. Import składa z danych strony partii rekord w kształcie `ArchiveGame`. Dalej idzie tą samą drogą co partia z archiwum (`select_games`, przygotowanie, `GameStore.add`, `game_added`), więc żadne nowe pola nie powstają. Procesy w tle tworzą pulę w module `engine`. Analiza partii zleca pozycje równolegle, z ograniczeniem do liczby procesów.

### Moduły ponownie użyte

| Moduł | Użycie |
|---|---|
| `chess_com` (`ChessCom`) | jedno zapytanie o dane strony partii: kolejność, przerwa po 429, `User-Agent`, błędy bez nazw graczy |
| `game_collection.games` (`select_games`, `Game`) | warunki zbioru (zasady, pozycja początkowa, konto) dla wysłanej partii |
| `game_collection.storage` (`GameStore`) | zapis, wyszukanie po `url`, zastąpienie danymi z archiwum |
| `game_collection.synchronization` | przygotowanie partii, zdarzenia, krótki odstęp po nowej partii, porównanie z archiwum |
| `game_analysis.analysis_queue` | pierwszeństwo wysłanej partii (jak `reanalyse`) |
| `game_analysis.analyser`, `engine` | równoległe pozycje, pula procesów |
| `game_analysis.game_moves` | sprawdzenie, że PGN z importu daje te same ruchy i zegary co archiwum |
| `web/local_only` | `Origin` rozszerzenia tylko dla trasy importu |
| `web/games` | nowa trasa w istniejącym routerze |

### Nowe moduły

| Moduł | Zdolność |
|---|---|
| `chess_com_move_list` | dekodowanie zapisu ruchów chess.com (`moveList`) na ruchy |
| `game_collection.game_page_import` | import jednej skończonej partii z danych strony partii |
| `browser_extension/` | rozszerzenie Chrome: wysyłanie adresu skończonej partii do aplikacji |

## Przed rozpoczęciem

| Co | Kto |
|---|---|
| Sieć do `www.chess.com` i `api.chess.com` dla T1 i testów dymnych | gotowe |
| Chromium z Playwright (dla T1, T5 i S1) | agent |
| Chrome użytkownika do S3 | użytkownik |

## `TESTING.md`

Pełne sprawdzenie bez zmian (`python -m pytest`). T5 dopisuje w "Running the app", jak załadować rozszerzenie do próby (Chromium z Playwright, `--load-extension`, adres aplikacji próby w opcjach), i że rozszerzenie nie ma własnych testów poza testem manifestu w `pytest`.

## Fale

| Fala | Zadania | Zależności |
|---|---|---|
| 1 | T1, T2, T3 | brak |
| 2 | T4, T5 | T4: T1, T3; T5: T1 |

T3 jest w fali 1, bo zastąpienie danymi z archiwum nie zależy od importu. T4 korzysta z niego w teście "import, potem archiwum".

## Zadania

### T1. Badanie: dane strony partii, adresy i zachowanie Chrome (O1, O2, O3)

- **Cel:** rozstrzygnąć O1-O3 i przygotować dane testowe dla T4 i T5.
  - Zebrać odpowiedzi danych strony partii dla 6-10 skończonych partii użytkownika ze zbioru. Mają objąć wygraną, przegraną, remis (różne powody), przekroczenie czasu, mat, poddanie i partię przerwaną po 0-1 półruchu, jeśli są. Do tego jedną odpowiedź partii w toku: dowolnej publicznej partii z chess.com TV, nie użytkownika.
  - Porównać każdą skończoną z rekordem tej samej partii w archiwum.
  - Spisać odwzorowanie każdego pola `ArchiveGame`: kody wyniku, `time_class`, `end_time`, zegary z `moveTimestamps` względem `[%clk]`, rozpoznanie zasad i pozycji początkowej.
  - Ustalić dekodowanie `moveList` i sprawdzić je na zebranych partiach (skrypt poza repozytorium).
  - Spisać postacie adresu skończonej partii na żywo, które pokazuje chess.com: ekran po partii, archiwum, analiza, udostępnianie.
  - W Chromium z Playwright załadować minimalne rozszerzenie z kluczem w manifeście. Sprawdzić identyfikator, `Origin` wysyłany przy `fetch` z okienka do `127.0.0.1`, prośbę o dostęp do sieci lokalnej i adres karty z `activeTab` w okienku.
  - Wygenerować parę kluczy rozszerzenia. Publiczny i identyfikator trafiają do notatki, prywatny jest zbędny (rozszerzenie rozpakowane) i nie trafia nigdzie.
- **Wynik:**
  - notatka `D:/agent-artifacts/chess_analysis/<epik>/research/game-page-data.md`;
  - odpowiedzi jako dane testowe w `tests/data/chess_com_game_page/` z nazwami przeciwników zastąpionymi stałymi zastępczymi i z rekordem archiwum każdej partii obok. Są to dane z prawdziwego źródła, więc wolno je trzymać w plikach (reguła danych testowych);
  - uzupełnienie spec 4.2 pkt 6 i 5.1 o ustalone odwzorowanie i gramatykę adresu, z podbiciem `version` specyfikacji.
- **Poza zakresem:** kod aplikacji i rozszerzenia.
- **Gotowe, gdy:** O1-O3 mają odpowiedź w notatce i w spec. Dekodowanie i odwzorowanie dają dla każdej zebranej partii te same ruchy, zegary (±0,1 s) i pola co archiwum, co pokazuje wynik skryptu w notatce.
- **Testy implementera:** brak testów w repozytorium. Dowód to wynik skryptu porównania i zapis próby w Chromium w notatce.
- **Na co patrzeć w przeglądzie:** czy dane testowe nie mają nazw przeciwników ani innych danych spoza potrzebnych pól; czy odwzorowanie pokrywa każdy kod wyniku, który pojawił się w archiwum użytkownika.

### T2. Kilka procesów Stockfisha w tle (AC6, spec 4.5)

- **Cel:**
  - `engine.background.processes` w konfiguracji (walidacja, `config.yaml` 1, README "Dwa procesy Stockfisha");
  - pula procesów w `Engine`: zlecenia idą na wolny proces, pierwszeństwo i przepuszczanie jak dotąd, wspólny cache bez podwójnego liczenia tej samej pozycji, start przy pierwszym użyciu, restart po awarii, przerwanie wszystkich wyszukiwań porzuconej analizy;
  - `GameAnalyser` zleca pozycje partii równolegle, najwyżej tyle, ile jest procesów, i składa wynik w kolejności partii;
  - zamknięcie aplikacji kończy wszystkie procesy.
- **Poza zakresem:** proces na żywo, kilka partii naraz.
- **Gotowe, gdy:** przy 2 procesach analiza zastępczej partii używa obu, a wynik jest równy wynikowi przy 1. Przy 1 zachowanie i kolejność zleceń są jak dotąd.
- **Testy implementera:** TDD dla puli, bo współbieżność ma wiele granic. Zastępczy silnik (`tests/engine_substitute.py`) z kontrolą czasu:
  - liczba jednoczesnych wyszukiwań nie przekracza liczby procesów;
  - ta sama pozycja w tym samym czasie liczona raz;
  - porzucenie zatrzymuje wyszukiwania na obu procesach;
  - awaria jednego procesu nie zatrzymuje drugiego, a następne użycie go uruchamia;
  - budowanie ma pierwszeństwo przed pozycjami partii;
  - wynik analizy partii równy dla 1 i 2 procesów;
  - walidacja klucza (0, brak, tekst).

  Jeden test z prawdziwym Stockfishem (marker `engine`): 2 procesy, krótka partia, ten sam wynik co przy 1.
- **Na co patrzeć w przeglądzie:** zakleszczenia między pulą, `wait_while_holding_back` i blokadą cache; wyciek procesów przy zamknięciu i po awarii; kolejność wyników niezależna od kolejności zakończenia wyszukiwań.

### T3. Archiwum zastępuje dane zapisanej partii (AC3, spec 4.4)

- **Cel:**
  - `GameStore` zastępuje dane partii o znanym `uuid`, gdy archiwum przynosi inne. Zachowuje analizę, debiut i wariant przy tych samych ruchach, a przy innych usuwa analizę i wariant i przypisuje debiut od nowa. Przenosi partię do pliku właściwego miesiąca, gdy zmienia się jej `end_time`;
  - synchronizacja publikuje zdarzenia jak po zmianie analizy i nie liczy zastąpienia jako nowej partii;
  - README "Zbiór partii": zdanie o niepowtarzaniu się partii zmienione według 4.4.
- **Poza zakresem:** import (T4).
- **Gotowe, gdy:** przypadki z 4.4 zachowują się według specyfikacji na zbudowanych partiach.
- **Testy implementera:** TDD na zbudowanych partiach (mała funkcja budująca partię i wariant z jedną zmianą na przypadek):
  - inny ranking: zastąpione, analiza zostaje, `added` 0;
  - inne ruchy: analiza usunięta, partia w kolejce;
  - te same dane: plik niezapisany;
  - inny miesiąc `end_time`: jedna partia, we właściwym pliku;
  - nieczytelny plik: bez nadpisania;
  - zdarzenie dla otwartej listy.
- **Na co patrzeć w przeglądzie:** czy zwykła synchronizacja nie zapisuje plików bez zmiany (koszt w spoczynku); wyścig z kolejką analizy, która w tej chwili zapisuje wynik tej samej partii; atomowość przeniesienia między plikami.

### T4. Import skończonej partii w aplikacji (AC1, AC2, AC3, AC5, spec 4.2, 4.3, 5)

- **Cel:**
  - `chess_com_move_list` (dekodowanie według T1);
  - `ChessCom.game_page(numer)` (jedno zapytanie, bez cache);
  - `game_collection.game_page_import`: gramatyka adresu, partia w zbiorze po `url`, odmowa partii niezakończonej, odwzorowanie z T1, zapis drogą archiwum;
  - `POST /api/games/import`;
  - pierwszeństwo w kolejce analizy;
  - krótki odstęp synchronizacji;
  - `LocalOnlyMiddleware` z `Origin` rozszerzenia tylko dla tej trasy (identyfikator z T1 jako stała);
  - README: trasa w tabeli "Zbioru partii" i opis importu.
- **Poza zakresem:** rozszerzenie (T5).
- **Gotowe, gdy:** wszystkie punkty 4.2 i 4.3 mają testy, które przechodzą, a partie z danych testowych T1 zapisują się z polami, ruchami i zegarami równymi rekordom archiwum.
- **Testy implementera:** TDD dla dekodowania i odwzorowania. Oczekiwany wynik to rekord archiwum z danych T1, czyli niezależne źródło. Testy trasy na zastępczym transporcie chess.com (`tests/chess_com_substitute.py`):
  - każda odmowa z 4.2 ze zbiorem bez zmian. `isFinished` false i brak pola dają 409, a odpowiedź nie ma ruchów;
  - partia w zbiorze: 200 bez zapytania;
  - dwa równoczesne importy;
  - 429 dzieli przerwę z synchronizacją;
  - komunikaty i logi bez nazw graczy;
  - kolejka: wysłana partia przed czekającymi, analizowana nie przerwana;
  - import, a potem archiwum z tą samą partią: jedna partia, analiza zostaje (razem z T3);
  - `Origin` rozszerzenia: trasa importu przyjęta, inna trasa 403, WebSocket 1008, `Origin` innego rozszerzenia 403.
- **Na co patrzeć w przeglądzie:** odmowa partii w toku przed jakimkolwiek zapisem, przygotowaniem i analizą; brak cache odpowiedzi; zakres wyjątku w `LocalOnlyMiddleware`; nazwy graczy w logach; dopasowanie po `url` w postaci kanonicznej.

### T5. Rozszerzenie Chrome (AC1, AC4, AC5, AC7, spec 4.1)

- **Cel:**
  - `browser_extension/`: manifest z kluczem i uprawnieniami z 4.1, okienko według 4.1, strona opcji, ikony;
  - test `pytest` sprawdzający dokładny zbiór pól uprawnień w manifeście, brak `content_scripts` i `background` oraz zgodność identyfikatora z kluczu ze stałą aplikacji;
  - README: sekcja "Rozszerzenie Chrome" (instalacja, opcje, zasada z 2.1, prośba Chrome o sieć lokalną według T1, praca z aplikacją w Dockerze);
  - `TESTING.md` według sekcji wyżej.
- **Poza zakresem:** zmiany po stronie aplikacji (T4). Okienko przyjmuje kontrakt trasy z 5.2. Do czasu scalenia T4 sprawdza się je na zastępczym serwerze w skrypcie.
- **Gotowe, gdy:** w Chromium z Playwright okienko przechodzi każdą gałąź z 4.1 na zastępczym serwerze z kontraktem 5.2, bez błędów w konsoli rozszerzenia.
- **Testy implementera:** test manifestu w `pytest`. Gałęzie okienka sprawdzone w Playwright z `--load-extension` (skrypt poza repozytorium): brak adresu, obca karta, sukces z nową kartą i z istniejącą kartą aplikacji, 409, 422, aplikacja wyłączona. Bez TDD: małe UI bez logiki domenowej.
- **Na co patrzeć w przeglądzie:** czy manifest i kod nie robią niczego bez kliknięcia; czy odczytywany jest tylko adres karty; walidacja adresu aplikacji w opcjach; brak wartości domyślnej adresu.

## Testy dymne

Aplikacja według "Próby" z `TESTING.md` (osobny `data_dir`, inny port), prawdziwy chess.com i Stockfish.

| Nr | Akcja | Oczekiwane | Wydajność | Wykonawca |
|---|---|---|---|---|
| S1 | Kopia danych użytkownika bez najnowszej partii, z ETag-iem w `sync.json` (archiwum odpowiada 304, więc jej nie przynosi). Chromium z rozszerzeniem i adresem próby w opcjach. Otworzyć stronę tej partii na chess.com i wywołać okienko rozszerzenia. Kliknąć drugi raz. Na koniec **Pobierz miesiąc** bieżącego miesiąca | Otwiera się `#games/<uuid>`, partia analizuje się przed innymi czekającymi. Ruchy i zegary (±0,1 s) są jak w kopii użytkownika, a liczby ruchów książkowych, przeoczeń, błędów i poważnych błędów w rozrzucie między powtórzeniami analizy; kategorii pojedynczych ruchów się nie porównuje (spec 4.5). Drugie kliknięcie: ten sam przegląd, bez zapytania do chess.com (log). Po pobraniu miesiąca: jedna partia z danymi z archiwum, analiza zachowana. Konsola bez błędów | Import do 3 s; przegląd otwarty do 1 s po odpowiedzi; czas od kliknięcia do gotowej analizy podany | agent |
| S2 | Ta sama partia na pustym cache silnika: **Analizuj ponownie** przy `engine.background.processes` 1, potem (pusty cache, restart) przy 2. Przy 2 zbudować angielską | Przy 1 i 2 te same ruchy, a liczby ruchów książkowych, przeoczeń, błędów i poważnych błędów przy 2 w rozrzucie między powtórzeniami przy 1 (po kilka przebiegów każdego wariantu, spec 4.5); straty różnią się nieznacznie, jak oceny. Kategorie poszczególnych ruchów nie są porównywane (Stockfish na 4 wątkach nie jest deterministyczny). Budowanie działa i ma pierwszeństwo. Po zamknięciu aplikacji nie zostaje żaden proces Stockfisha | Przy 2 najwyżej 75% czasu z 1; przy 1 najwyżej 5% gorzej niż przed epikiem (pomiar na `master` przed scaleniem) | agent |
| S3 | Użytkownik w swoim Chrome: instaluje rozszerzenie według README i ustawia adres swojej aplikacji (Docker, po przebudowie). Gra partię na chess.com. **Po jej końcu** klika ikonę. Kilka minut później sprawdza listę partii | Otwiera się przegląd tej partii, analiza kończy się bez czekania na archiwum. Po przyjściu partii z archiwum lista ma ją raz | Podać czas od kliknięcia do gotowej analizy | użytkownik |

**Full check inputs:** brak (pełne sprawdzenie to `python -m pytest`).
