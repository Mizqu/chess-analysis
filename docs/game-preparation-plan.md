---
version: 3
---

# Przygotowanie analizy partii w toku: plan

Specyfikacja: [game-preparation-spec.md](game-preparation-spec.md). Epik `chess-gln`.

## Podejście

Rozszerzenie czyta tylko listę ruchów i przesyła ją aplikacji. Cała wiedza o szachach i o silniku jest w aplikacji. Stan partii w toku to mały moduł w pamięci, bez zapisu na dysk. Liczenie pozycji używa tego samego `GameAnalyser` i tej samej pamięci podręcznej silnika co analiza po partii, więc nie powstaje druga ścieżka analizy: analiza po partii zastaje wyniki w pamięci podręcznej. Po partii użytkownik klika ikonę jak dotąd; import i analiza zastają pozycje w pamięci podręcznej.

### Moduły ponownie użyte

| Moduł | Użycie |
|---|---|
| `game_analysis.analyser` (`GameAnalyser`, `_Searches`) | liczenie pozycji z jedną linią na głębokości analizy; wyciągnięcie z `_analyse_moves` funkcji liczącej pozycje listy ruchów, używanej też przez analizę po partii |
| `engine` (`Engine.analyse`, `Abandonment`, `deferrable`) | pamięć podręczna po pozycji, głębokości i liczbie linii; odroczenie; przerywanie |
| `game_analysis.game_moves` | SAN na ruchy, sprawdzenie legalności |
| `game_collection.game_page_import` (trasa importu) | import po kliknięciu ikony bez zmian; po nim koniec stanu partii w toku (4.4) |
| `web/local_only` | `Origin` rozszerzenia także dla nowej trasy |
| `web/games` | nowa trasa w istniejącym routerze |
| `browser_extension/` | manifest, adres aplikacji z opcji (`addresses.js`), wysyłanie importu |

### Nowe moduły

| Moduł | Zdolność |
|---|---|
| `game_collection.game_in_progress` | stan partii w toku w pamięci: przyjęcie listy ruchów, zastępowanie, wygasanie, wiedza "czy trwa partia" |
| `game_analysis.position_preparation` | zlecanie silnikowi pozycji listy ruchów w tle i przerywanie ich przy zmianie stanu |
| `browser_extension/move_list_reader.js` (skrypt treści) | odczyt listy ruchów strony, rozpoznanie własnej i standardowej partii |
| `browser_extension/service_worker.js` | wysyłanie listy ruchów do aplikacji |

## Przed rozpoczęciem

| Co | Kto |
|---|---|
| Użytkownik gra jedną partię przeciw botowi chess.com i, po końcu, zapisuje stronę zwykłej partii według kroków z T1 | użytkownik |
| Sieć do `www.chess.com` | gotowe |
| Chromium z Playwright (T1, T4, S1) | agent |
| Chrome użytkownika do S3 | użytkownik |

## `TESTING.md`

Pełne sprawdzenie bez zmian. T4 dopisuje w "Running the app", jak załadować rozszerzenie z nowym skryptem treści do próby (Chromium z Playwright) i jak sprawdzić czytanie listy ruchów na zapisanej stronie partii.

## Fale

| Fala | Zadania | Zależności |
|---|---|---|
| 1 | T1, T2 | brak |
| 2 | T3, T4 | T3: T2; T4: T1, T2 |

## Zadania

### T1. Badanie: strona partii w toku (O1, O2, O3)

- **Cel:** rozstrzygnąć O1-O3 i dać T4 dane testowe.
- **Zakres:** agent otwiera zapisane strony skończonych partii użytkownika (Playwright, tylko odczyt) i znajduje listę ruchów: selektor, format SAN z figurkami, numer półruchu. Użytkownik gra partię przeciw botowi chess.com (nie ma tam zasad Fair Play dla graczy), i w trakcie (po 5 półruchach) oraz po końcu zapisuje fragment strony według kroków agenta (`copy(<element>.outerHTML)` w konsoli i wklejenie do pliku w `artifacts_root/chess_analysis/game-preparation/research/`). Potem to samo jednorazowo na stronie zwykłej partii na żywo po jej końcu. Ustala: adresy stron partii w toku, rozpoznanie własnej partii bez czytania nazw graczy, rozpoznanie standardowych szachów od zwykłej pozycji (wobec Chess960 i innych wariantów).
- **Poza zakresem:** kod rozszerzenia i aplikacji; czytanie czegokolwiek ze strony w trakcie partii innej niż bot.
- **Gotowe, gdy:** notatka w `artifacts_root/chess_analysis/game-preparation/research/` rozstrzyga O1-O3, spec 4.1 i 5.2 mają konkretne adresy `matches` i selektory, a w repozytorium są próbki stron (zanonimizowane, bez nazw graczy) potrzebne T4.
- **How to test:**
  1. *Implementer tests:* brak kodu; kontrola to próbki. Plik z próbką jest czytany w testach T4.
  2. *Review focus:* czy rozpoznanie własnej partii nie wymaga czytania nazw graczy; czy selektory nie zależą od klas generowanych (hashy).

### T2. Stan partii w toku i trasa ruchów (spec 4.2, 5.1, 5.3, 5.4)

- **Cel:** aplikacja przyjmuje ruchy partii w toku i trzyma jej stan w pamięci.
- **Zakres:** moduł `game_collection.game_in_progress`; `POST /api/games/in-progress` z walidacją SAN (legalność od zwykłej pozycji, 600 półruchów); zastępowanie, porzucanie pozycji przy cofnięciu, wygasanie po 15 minutach (zegar wstrzykiwany w testach); `Origin` rozszerzenia dla tej trasy (`local_only`); klucz `engine.prepare_games_in_progress` w `config.py`, `config.example.yaml`, `config.yaml` użytkownika i `docs/guide/configuration.md`; brak wpisów w logach poza liczbą półruchów; koniec stanu po imporcie partii o tym numerze (spec 4.4), także nieudanym.
- **Poza zakresem:** liczenie silnikiem (T3), rozszerzenie (T4).
- **Gotowe, gdy:** AC1 i AC5 spełnione w testach trasy.
- **How to test:**
  1. *Implementer tests:* trasa przez klienta testowego: legalna lista daje 204 bez ciała; nielegalny ruch, zła liczba, za długa lista, zły numer dają 422 i nie zmieniają stanu; zastąpienie, cofnięcie, wygaśnięcie (zegar), nowy numer; `Origin` rozszerzenia tylko na tej trasie i na imporcie; klucz `false` daje 404; brak logów z ruchami (przechwycenie logów). Dane budowane w testach z kilku ruchów. TDD zalecane: małe, dobrze określone zachowania.
  2. *Review focus:* że nic z stanu nie wycieka (odpowiedź, logi, zdarzenia); że wygasanie nie zostawia stanu w nieskończoność.

### T3. Liczenie pozycji w toku (spec 4.3, AC2)

- **Cel:** pozycje listy ruchów są liczone w tle do pamięci podręcznej silnika.
- **Zakres:** moduł `game_analysis.position_preparation`, który po zmianie stanu (T2) zleca `GameAnalyser` pozycje listy ruchów (jedna linia, `games.analysis_depth`, `deferrable`), przerywa przy zmianie, zastąpieniu, końcu i wygaśnięciu; wyciągnięcie w `GameAnalyser` funkcji liczącej pozycje listy ruchów, którą używa też analiza po partii (bez zmiany jej wyniku); pomiar O4 (ile z czasu analizy po partii zostaje, gdy pozycje są w pamięci).
- **Poza zakresem:** druga linia i klasyfikacja przed końcem; pokazywanie wyników.
- **Gotowe, gdy:** po wysłaniu listy 40 półruchów do stanu pozycje są w pamięci podręcznej; analiza po partii tych samych ruchów nie woła silnika dla pozycji z jedną linią; wynik analizy po partii jest taki sam jak bez przygotowania (te same ruchy i kategorie przy tym samym wyniku silnika).
- **How to test:**
  1. *Implementer tests:* z silnikiem zastępczym (`tests/engine_substitute.py`): lista ruchów zleca pozycje po jednej na półruch z głębokością i liczbą linii z konfiguracji; zmiana listy przerywa zbędne; po przygotowaniu analiza partii nie woła silnika dla przygotowanych pozycji; wyniki analizy bez i z przygotowaniem są równe. Jeden test z prawdziwym Stockfishem (znacznik `engine`), z listą 6 półruchów, na niskiej głębokości z konfiguracji testu.
  2. *Review focus:* odroczenie (inne prace silnika idą pierwsze); że przerwanie nie zostawia niepełnego wyniku w pamięci podręcznej; że analiza po partii się nie zmienia.

### T4. Rozszerzenie: odczyt ruchów i wysyłanie (spec 4.1, AC4)

- **Cel:** rozszerzenie czyta ruchy własnej, standardowej partii w toku i wysyła je do aplikacji. Ikona działa jak dotąd.
- **Zakres:** `move_list_reader.js` (czyta tylko listę ruchów; rozpoznanie własnej i standardowej partii według T1), `service_worker.js` (wysyłanie listy po zmianie, bez ponawiania i kolejkowania), zmiany manifestu (skrypt treści z `matches` z T1, proces tła), test manifestu z dokładnym zbiorem uprawnień; adres aplikacji z istniejących opcji; w `TESTING.md` próba z Playwright.
- **Poza zakresem:** zmiany w aplikacji; pokazywanie czegokolwiek użytkownikowi.
- **Gotowe, gdy:** na próbkach stron z T1 skrypt wydobywa właściwą listę SAN, a na stronie cudzej partii, partii niestandardowej i na stronach spoza listy nic nie wysyła; manifest ma dokładnie uprawnienia ze spec 4.1 pkt 5.
- **How to test:**
  1. *Implementer tests:* skrypt czytający listę jako czysta funkcja nad próbkami HTML (jest też test, że z próbki cudzej albo niestandardowej partii nie wychodzi nic); proces tła: dla zmiany listy jedno żądanie, bez adresu aplikacji brak żądań (`fetch` wstrzykiwany); test manifestu w `pytest` czyta `manifest.json` i porównuje zbiór uprawnień i `content_scripts` z oczekiwanym. TDD dla czytania listy (wejście i wyjście jasne).
  2. *Review focus:* czy skrypt nie czyta nic poza listą ruchów i niczego nie wstawia do strony; że `matches` jest tak wąskie, jak pozwala T1.

## Wejścia do pełnego sprawdzenia

Full check inputs: brak nowych specyfikacji E2E; `tests/test_browser_extension.py` obejmuje manifest.

## Scenariusze dymne

| Nr | Działanie | Oczekiwane | Wykonawca |
|---|---|---|---|
| S1 | Aplikacja ze Stockfishem i pustym `data_dir`, rozszerzenie w Chromium z Playwright wskazujące na nią; lokalnie serwowana strona testowa z T1, dopisująca ruchy co sekundę | po każdym ruchu aplikacja przyjmuje listę (204); w `/api/games` brak nowej partii i żadne zdarzenie SSE o niej nie wychodzi; ze strony cudzej i niestandardowej nic nie jest wysyłane | agent |
| S2 | Ta sama partia 40 ruchów po jej końcu: kliknięcie ikony (import), pomiar czasu od importu do `ready`; to samo na świeżym `data_dir` bez przygotowania | przegląd gotowy w czasie z rozdz. 8 spec (cel 60 s dla partii do 80 półruchów); wyniki analizy takie same; liczby zapisane do decyzji użytkownika | agent |
| S3 | Użytkownik gra krótką partię (przeciw botowi, potem zwykłą) z rozszerzeniem w swoim Chrome i aplikacją działającą, po końcu klika ikonę | partii nie ma w aplikacji w trakcie gry; po kliknięciu otwiera się przegląd z analizą gotową po kilku sekundach; kroki dokładne opisuje agent po T4 | użytkownik |
| S4 | Wyłączony klucz `engine.prepare_games_in_progress`; ta sama próba co S1 | trasa 404, partia przychodzi tylko z kliknięcia ikony | agent |

## Do potwierdzenia pomiarem

Cel czasu po kliknięciu ikony (spec rozdz. 8) był założeniem 30 s. S2 go zmierzył (80 półruchów 27-62 s z przygotowaniem wobec 145-233 s bez; 40 półruchów 37-47 s wobec 160-204 s; 97-99% reszty to drugie linie), a użytkownik 2026-12-09 ustalił cel 60 s dla partii do 80 półruchów (O4 rozstrzygnięte).
