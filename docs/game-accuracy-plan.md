---
version: 1
---

# Dokładność partii: plan

Specyfikacja: [game-accuracy-spec.md](game-accuracy-spec.md). Epik `chess-acc` (T1-T4: `chess-acc.1`-`chess-acc.4`); kalibracja: `chess-wt9`.

## Podejście

Dokładność z analizy to czysta funkcja ocen pozycji. Liczy się przy odczycie, tak jak `ErrorCounts`, więc nie ma nowego zapisu, wersji ani przeliczania. Kalibracja zmienia tylko stałe w kodzie.

Dokładność chess.com to nowe opcjonalne pole rekordu archiwum, które idzie istniejącą drogą `select_games` → `GameStore.add`. Zastępowanie danych z archiwum już zachowuje analizę przy tych samych ruchach. Jednorazowe uzupełnienie to znacznik w stanie synchronizacji i odczyt miesięcy z partiami w tle, tą samą drogą co pobranie miesiąca.

Ponowna analiza płytszych rozszerza warunek „czeka w kolejce” obok `of_earlier_rules`. Przeliczanie bierze wtedy głębokość z konfiguracji zamiast z zapisanej analizy.

### Moduły ponownie użyte

| Moduł | Użycie |
|---|---|
| `game_collection.analyses` (`GameAnalysis`, `PositionEvaluation`) | oceny pozycji z punktu widzenia białych, `depth`, `state` |
| `game_collection.games` (`Game`, `ListedGame`, `select_games`) | nowe pola wpisu listy i partii; przyjęcie rekordu archiwum |
| `chess_com` (`ArchiveGame`, `ChessCom.month_archive`) | odczyt `accuracies`; zapytania uzupełnienia z tymi samymi zasadami |
| `game_collection.storage` (`GameStore`, `SyncState`) | zastępowanie danych partii; znacznik uzupełnionych miesięcy |
| `game_collection.synchronization` | uzupełnienie w tle, zdarzenia po zastąpieniu |
| `game_analysis.analysis_queue`, `game_analysis.analyser` (`recalculate`) | kolejka i przeliczanie ze starą analizą do końca |
| `web/games`, `web/static/game_list.js`, `web/static/game_review.js`, `index.html` | API i wyświetlanie |

### Nowe moduły

| Moduł | Zdolność |
|---|---|
| `game_accuracy` | dokładność ruchów i graczy partii z ocen jej pozycji |

## Przed rozpoczęciem

| Co | Kto |
|---|---|
| Sieć do `api.chess.com` dla T2 (test z prawdziwym archiwum niepotrzebny; fixture wystarcza) i testów dymnych S2 | gotowe |
| Stockfish dla S3 | gotowe |

## `TESTING.md`

Bez zmian. Nie zmienia się sposób uruchamiania testów ani aplikacji. „Próby” już wymagają osobnego `data_dir`, co chroni dane użytkownika przed uzupełnieniem i ponowną analizą.

## Fale

| Fala | Zadania | Zależności |
|---|---|---|
| 1 | T1, T2, T3 | brak |
| 2 | T4 | T1, T2 |

T1–T3 dotykają `games.py` i kolejki w różnych miejscach. Zmiany się nie wykluczają, a fala je scala.

Kalibracja (spec 4.5) to osobne zadanie z etykietą `run`, poza epikiem, zależne od niego. Startuje po wdrożeniu, gdy aplikacja użytkownika skończy ponowną analizę na głębokości 20 (około 10 h) i uzupełnienie.

## Zadania

### T1. Dokładność z analizy (AC1, AC2 w części `accuracy`, spec 4.1, 5.1)

- **Cel:**
  - moduł `game_accuracy` ze stałymi i wzorem z 4.1:
    - wejście: oceny pozycji partii (`PositionEvaluation`, od początkowej, o jedną więcej niż ruchów) i plansze potrzebne do rozpoznania mata i pata w pozycji bez oceny;
    - wyjście: dokładność białych i czarnych (`float | None`);
  - pole `accuracy` w `ListedGame` (więc w `GET /api/games`, `GET /api/games/{uuid}` i `analysis_progress`), `null` poza `ready`;
  - przewodnik `docs/guide/game-analysis.md`: pole `accuracy` i wzór w skrócie, z odnośnikiem do spec.
- **Poza zakresem:** interfejs (T4), dokładność chess.com (T2).
- **Gotowe, gdy:** przykłady (a)–(e) z 9 i przypadki z 4.1 i 7 dają wartości ze spec (z dokładnością 0,001). API zwraca `accuracy` dla gotowej analizy i `null` dla innych stanów.
- **Testy implementera:** TDD, bo to wzór z wieloma granicami, a oczekiwane wartości daje spec. Testy przez publiczną funkcję modułu na zbudowanych ocenach pozycji:
  - (a)–(e) z rozdziału 9;
  - mat zwycięzcy na końcu, pat strony wygrywającej (+500 → dokładność ruchu 3,54);
  - oceny `mate` po obu stronach i poza ±`CP_LIMIT`;
  - strona z jednym ruchem;
  - strona bez ruchów;
  - partia czarnymi: perspektywa.

  Plus jeden test API (`tests/test_games_api.py` albo `test_game_analysis_api.py`): `accuracy` w wpisie listy i w szczegółach, `null` dla `queued`.
- **Na co patrzeć w przeglądzie:** perspektywa (oceny z punktu widzenia białych, ruchy czarnych); pozycje bez oceny (mat albo pat) i ostatnia pozycja partii; czy stałe są w jednym miejscu, nazwane, bez kopii w innym module; brak zapisu przy odczycie.

### T2. Dokładność chess.com z archiwum (AC2 w części `chess_com_accuracy`, AC3, AC4, spec 4.2, 6)

- **Cel:**
  - `ArchiveGame` czyta opcjonalne `accuracies`. Zły kształt daje brak dokładności, a nie nieczytelny rekord;
  - pole dokładności chess.com w `Game` i `ListedGame` (`chess_com_accuracy`), zapisywane w pliku miesiąca. Stare pliki czyta się bez migracji;
  - zastępowanie danych przy pojawieniu się albo zmianie wartości, z zachowaniem analizy (istniejąca reguła; sprawdzić, że pole nie należy do „ustalonych przez aplikację”);
  - jednorazowe uzupełnienie: znacznik uzupełnionych miesięcy w stanie synchronizacji i odczyt w tle archiwów wszystkich miesięcy z partiami, także zakończonych, przy starcie. Nieudany miesiąc czeka do następnego startu;
  - przewodnik `docs/guide/game-collection.md`: dokładność chess.com, uzupełnienie i brak aktualizacji dla zakończonych miesięcy (4.2, p. 6).
- **Poza zakresem:** interfejs (T4), import ze strony partii (bez zmian).
- **Gotowe, gdy:** AC3 i AC4 przechodzą na fixture'ach i zastępczym kliencie chess.com.
- **Testy implementera:** TDD dla odczytu i uzupełnienia; zbudowany rekord archiwum i jego warianty z jedną zmianą:
  - `accuracies` całkowite i ułamkowe;
  - brak pola;
  - jedna strona;
  - tekst;
  - 101;
  - wartość pojawia się w drugim odczycie: dane zastąpione, analiza zostaje;
  - ta sama wartość: plik niezapisany.

  Uzupełnienie z zastępczym klientem:
  - pierwszy start odczytuje każdy miesiąc z partiami, także zakończony;
  - drugi start nie odczytuje żadnego;
  - błąd jednego miesiąca: ten miesiąc ponowiony po starcie, reszta nie;
  - plik stanu bez znacznika.

  Istniejący test z `month_archive.json`: 63,44 / 86,16.
- **Na co patrzeć w przeglądzie:** czy uzupełnienie nie blokuje startu ani zwykłej synchronizacji; zgodność z istniejącą obsługą 429 i ETag (uzupełnienie bez ETag, żeby dostać pełną treść); czy znacznik jest zapisywany dopiero po udanym zapisie partii miesiąca; brak nazw graczy w logach.

### T3. Ponowna analiza płytszych analiz (AC5, spec 4.3)

- **Cel:**
  - warunek oczekiwania w kolejce: gotowa analiza z `depth < games.analysis_depth`. Kolejność grup według 4.3, p. 2;
  - przeliczenie takiej analizy na głębokości `games.analysis_depth` (`GameAnalyser.recalculate` z głębokością z konfiguracji dla płytszych), z zachowaniem starej analizy do zapisu i zasad błędów z 4.3, p. 4;
  - analiza starszych reguł i płytsza: jedna analiza na nowej głębokości (4.3, p. 5);
  - `config.example.yaml`: komentarz przy `games.analysis_depth` według 5.2; przewodnik `docs/guide/game-analysis.md`, „Recomputing analyses”: ponowna analiza po zwiększeniu głębokości, czas (około 5× dłużej na pozycję przy 20 niż przy 16).
- **Poza zakresem:** zmiana głębokości w `config.yaml` użytkownika (użytkownik po wdrożeniu); postęp ponownej analizy w interfejsie.
- **Gotowe, gdy:** AC5 przechodzi na zastępczym silniku.
- **Testy implementera:** TDD w `tests/test_analysis_queue.py` i `tests/test_game_analyser.py` z zastępczym silnikiem i zbudowanymi partiami:
  - płytsza czeka, a równa i głębsza nie;
  - kolejność: nowa partia, potem starsze reguły, potem płytsze, w grupie od najnowszej;
  - po przeliczeniu `depth` równe konfiguracji;
  - do końca `ready` ze starą analizą;
  - błąd: stara zostaje, bez ponownej próby do restartu;
  - starsze reguły i płytsza: jedna analiza;
  - zmniejszenie głębokości: nic nie czeka.
- **Na co patrzeć w przeglądzie:** czy płytsze nie wyprzedzają nowych partii i importu z rozszerzenia; czy „Analizuj ponownie” w trakcie ponownej analizy działa jak dotąd; czy pętla nie analizuje w kółko partii, której ponowna analiza się nie udała.

### T4. Dokładność w interfejsie (AC6, AC7, spec 4.4)

- **Cel:**
  - lista partii: kolumna „Dokładność” z dokładnością użytkownika i wyciszonym „chess.com …”, gdy jest, opis w `title`;
  - karta przeglądu: wiersz „Dokładność” (białe, czarne, z nazwami graczy) i wiersz „chess.com”;
  - zapis polski z jednym miejscem po przecinku;
  - odświeżenie po `analysis_progress`;
  - przewodniki `docs/guide/game-collection.md` (kolumna) i `docs/guide/game-review.md` (karta), z uwagą o niezgodności z chess.com (4.4, p. 3).
- **Poza zakresem:** zmiany API (T1, T2).
- **Gotowe, gdy:** lista i karta pokazują wartości z API według 4.4 dla partii gotowej z dokładnością chess.com, gotowej bez niej i niegotowej. Po zdarzeniu `analysis_progress` wartość się zmienia bez przeładowania.
- **Testy implementera:** brak testów JS w repozytorium (jak dotąd). Sprawdzenie w Chromium z Playwright na próbie aplikacji, skrypt poza repozytorium, z danymi dla trzech przypadków: zrzut i wynik w raporcie. Testy `pytest` tylko, jeśli zmienia się coś po stronie serwera.
- **Na co patrzeć w przeglądzie:** dostępność (nagłówek kolumny, tekst czytany przez czytnik ekranu), szerokość tabeli przy wąskim oknie, zaokrąglenie i przecinek, brak „NaN” i „null” w widoku.

## Testy dymne

Aplikacja według „Próby” z `TESTING.md` (osobny `data_dir` z kopią danych użytkownika, inny port), prawdziwy chess.com i Stockfish.

| Nr | Akcja | Oczekiwane | Wydajność | Wykonawca |
|---|---|---|---|---|
| S1 | Kopia `data_dir` użytkownika (partie gotowe na głębokości 16), `games.analysis_depth` 16. Otworzyć listę partii, potem przegląd trzech partii: wygranej, przegranej i remisu | Każda gotowa partia ma w kolumnie dokładność użytkownika. W karcie jest dokładność obu stron, równa wartościom z niezależnego skryptu agenta, który liczy wzór ze spec 4.1 z ocen w `GET /api/games/{uuid}` (±0,05). Konsola bez błędów | Lista otwiera się nie wolniej niż przed epikiem (pomiar na `main` przed scaleniem, ±10%) | agent |
| S2 | Ta sama kopia z siecią: start po wdrożeniu, poczekać na koniec uzupełnienia, potem restart | Partie, którym archiwum chess.com podaje `accuracies` (porównanie z bezpośrednim pobraniem archiwów przez skrypt), mają `chess_com_accuracy` równe archiwum. Lista i karta pokazują „chess.com …”. Analizy i ich `depth` bez zmian. Po restarcie log nie pokazuje odczytu zakończonych miesięcy | Jedno zapytanie na miesiąc z partiami; uzupełnienie nie opóźnia otwarcia listy | agent |
| S3 | Kopia z 3 partiami gotowymi na 16, `games.analysis_depth` 20. Start; w trakcie zlecić **Analizuj ponownie** czwartej partii (dodanej do kopii bez analizy) | Czwarta partia analizuje się pierwsza. Trzy płytsze zostają `ready` ze starą dokładnością do końca, potem mają `depth` 20 i nową dokładność, po `analysis_progress` bez przeładowania. Po drugim starcie nic nie czeka | Czas na pozycję przy 20 podany; nie więcej niż ~3 s na pozycję przy ustawieniach użytkownika (zmierzone 2 s) | agent |

**Full check inputs:** brak (pełne sprawdzenie to `python -m pytest`).

## Kalibracja (zadanie po epiku, etykieta `run`)

- **Cel:** spec 4.5.
- **Kiedy:** po wdrożeniu, gdy u użytkownika wszystkie partie mają `depth` 20 i uzupełnienie się skończyło. Dane użytkownika tylko do odczytu.
- **Próba:** dopasowanie na połowie partii z oboma liczbami, raport MAE. Pełne dopasowanie i zmiana stałych dopiero po zgodzie użytkownika na liczbach z próby.
- **Wynik:** raport w `D:/agent-artifacts/chess_analysis/chess-acc/research/calibration.md` (skrypt obok), a przy poprawie zmiana stałych w `game_accuracy`, przykładów w testach i rozdziału 9 spec z podbiciem `version`.
- **Gotowe, gdy:** raport podaje liczbę partii, MAE i rozkład różnic dla trzech zestawów stałych, a decyzja (zmiana albo jej brak) jest zapisana z powodem.
