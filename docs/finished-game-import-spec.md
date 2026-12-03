---
version: 6
---

# Wysyłanie skończonej partii z chess.com i procesy analizy w tle: specyfikacja

Rozszerza aplikację z [games-and-catalog-spec.md](games-and-catalog-spec.md) (dalej "spec partii") i [position-games-and-categories-spec.md](position-games-and-categories-spec.md). Pojęcia i zachowania stamtąd obowiązują, o ile ten dokument ich nie zmienia. Plan: [finished-game-import-plan.md](finished-game-import-plan.md). Ustalenia z planowania i źródła: `D:/agent-artifacts/chess_analysis/finished-game-import-planning/research/findings.md`.

## 1. Cel

1. Przegląd partii jest gotowy krótko po jej końcu. Nie trzeba czekać, aż chess.com doda partię do archiwum miesięcznego (zmierzone około 3 min, bywa dłużej).
2. Jedno kliknięcie po partii wysyła ją do aplikacji i otwiera jej przegląd.
3. Analiza w tle może używać kilku procesów Stockfisha. Domyślnie działa jak dotąd, czyli na jednym.

Ustalenia z rozmowy z użytkownikiem 2026-12-01:
- przycisk na pasku Chrome;
- aplikacja pobiera partię z nieoficjalnego adresu chess.com;
- po wysłaniu otwiera się przegląd;
- wysłana partia nie ma na liście żadnego oznaczenia;
- liczba procesów w tle jest w konfiguracji, z wartością 1.

## 2. Zakres

**W zakresie:**
- rozszerzenie Chrome z przyciskiem na pasku;
- import jednej skończonej partii na żywo po jej adresie;
- pierwszeństwo tej partii w kolejce analizy;
- uzupełnienie danych partii przez archiwum;
- kilka procesów Stockfisha w tle z podziałem pozycji jednej partii.

**Poza zakresem:**
- wszystko, co działa na stronie chess.com w trakcie partii (2.1);
- partie korespondencyjne (`daily`);
- inne przeglądarki niż Chrome i przeglądarki na Chromium inne niż Chrome;
- publikacja rozszerzenia w Chrome Web Store;
- odczyt ruchów z planszy na stronie;
- oznaczanie wysłanych partii;
- analiza kilku partii naraz;
- zmiana procesu na żywo.

### 2.1 Zasada Fair Play

Regulamin chess.com zabrania w trakcie gry rozszerzeń, wtyczek i automatycznej analizy partii w toku. Wynikają z tego wymagania, których żadne zadanie nie łagodzi:

- Rozszerzenie nie ma skryptów treści (`content_scripts`), uprawnień do adresów chess.com, `scripting`, alarmów ani pracy w tle bez kliknięcia. Działa tylko po kliknięciu ikony i odczytuje wtedy wyłącznie adres aktywnej karty (`activeTab`).
- Aplikacja niczego nie zapisuje, nie analizuje i nie pokazuje dla partii, która nie jest zakończona (4.2). Jej odpowiedź nie zawiera ruchów, pozycji ani ocen takiej partii.
- Rozszerzenie nie wysyła niczego samo, ani okresowo, ani po zmianie strony.

## 3. Pojęcia

| Pojęcie | Znaczenie |
|---|---|
| Adres partii | adres strony skończonej partii na żywo na chess.com, z numerem partii; dokładna gramatyka w 5.1 |
| Dane strony partii | odpowiedź `https://www.chess.com/callback/live/game/<numer>`: nieoficjalny adres chess.com, z którego korzysta strona partii |
| Import partii | dodanie do zbioru jednej partii na podstawie danych strony partii |
| Adres aplikacji | adres, pod którym rozszerzenie znajduje aplikację, np. `http://127.0.0.1:8765` |

## 4. Zachowanie

### 4.1 Rozszerzenie

- Rozszerzenie Manifest V3 leży w repozytorium w katalogu `browser_extension/`. Instaluje się je przez "Załaduj rozpakowane" w `chrome://extensions`, bez budowania. Ma stały identyfikator: klucz publiczny w manifeście, a identyfikator wynikający z niego jest stałą w kodzie aplikacji.
- Uprawnienia są dokładnie takie:
  - `permissions`: `activeTab`, `storage`;
  - `host_permissions`: `http://127.0.0.1/*`, `http://localhost/*`.

  Rozszerzenie nie ma `content_scripts`, `background` z alarmami ani `externally_connectable`. Zbiór uprawnień sprawdza test.
- **Opcje:** jedno pole "Adres aplikacji", zapisane w `chrome.storage.local`. Rozszerzenie nie ma wartości domyślnej. Pole przyjmuje tylko `http://127.0.0.1:<port>` albo `http://localhost:<port>`.
- **Kliknięcie ikony** otwiera okienko rozszerzenia, które:
  1. bez zapisanego adresu aplikacji pokazuje "Ustaw adres aplikacji" z przejściem do opcji i nic nie wysyła;
  2. odczytuje adres aktywnej karty; gdy nie jest adresem partii (5.1), pokazuje "To nie jest strona partii chess.com" i nic nie wysyła;
  3. w przeciwnym razie pokazuje "Wysyłanie…" i wysyła `POST <adres aplikacji>/api/games/import` z `{"url": "<adres karty>"}`;
  4. po sukcesie otwiera przegląd partii (`<adres aplikacji>/#games/<uuid>`): przełącza na kartę aplikacji z tym adresem aplikacji, jeśli jest otwarta, i zmienia jej adres, a w przeciwnym razie otwiera nową kartę;
  5. po odmowie pokazuje komunikat z odpowiedzi aplikacji (`detail`) i nic nie otwiera;
  6. gdy aplikacja nie odpowiada, pokazuje "Aplikacja nie odpowiada pod <adres aplikacji>".
- Jedno kliknięcie to najwyżej jedno żądanie do aplikacji.

### 4.2 Import po stronie aplikacji

`POST /api/games/import` z `{"url": "<adres>"}`:

1. **Adres:** gdy nie pasuje do gramatyki z 5.1, zwraca 422 "To nie jest adres partii na żywo z chess.com" i nie wysyła żadnego zapytania.
2. **Partia już w zbiorze** (`url` partii z numerem z adresu, w postaci kanonicznej z 5.1): zwraca 200 z `uuid` i `added: false`, bez zapytania do chess.com. Nie zmienia jej miejsca w kolejce analizy.
3. **Pobranie:** w przeciwnym razie aplikacja wysyła jedno zapytanie o dane strony partii. Używa tego samego klienta chess.com co synchronizacja: zapytania idą po kolei, z tym samym `User-Agent`, z tą samą przerwą po 429 i bez nazwy gracza w logach i komunikatach błędów. Odpowiedź nie jest zapisywana w żadnym cache.
4. **Partia niezakończona:** gdy `isFinished` nie jest dokładnie `true`, zwraca 409 "Partia jeszcze trwa. Wyślij ją po zakończeniu." Niczego nie zapisuje i nie liczy. Tak samo traktuje odpowiedź bez tego pola. Zmierzone w T1: zapytanie bez logowania o partię w toku nie daje odpowiedzi z `isFinished` równym `false`, tylko status 404 z ciałem `{"message":"Game is not found."}`, takim samym jak dla numeru, którego nie ma. Decyzja użytkownika (2026-12-02): ta odpowiedź ma własny komunikat, a nie ogólne 502. Odpowiedź 404 z dokładnie takim ciałem to 409 "Partia jeszcze trwa albo chess.com jej nie zna. Wyślij ją po zakończeniu."; każde inne 404 (inne ciało) to 502 jak inny błąd chess.com.
5. **Odmowy:**
   - partia, w której żaden gracz nie jest `chess_com.username` (bez rozróżniania wielkości liter): 422 "To nie jest partia konta <username>";
   - partia innych zasad niż standardowe szachy albo rozpoczęta od innej pozycji niż zwykła (te same warunki co przy archiwum, spec partii 4.8): 422 "Zbiór przyjmuje tylko standardowe szachy od zwykłej pozycji";
   - ruchy, których nie da się odczytać do końca (zapis ruchów z nieznanym znakiem, nielegalnym ruchem albo nieparzystej długości, mniej zegarów niż półruchów, `plyCount` różny od liczby ruchów, nieznany `gameEndReason`): 502 "Nie udało się odczytać ruchów partii z chess.com";
   - odpowiedź w nieoczekiwanym kształcie albo z błędem chess.com (poza 404 z ciałem z pkt 4): 502 z komunikatem jak przy archiwum;
   - brak sieci: 503;
   - przerwa po 429: 429 z czasem do następnej próby;
   - nieudany zapis: 500.

   Każda odmowa zostawia zbiór bez zmian.
6. **Zapis:** partia trafia do zbioru z tymi samymi polami, które daje archiwum (spec partii 4.8), według odwzorowania ustalonego w T1. Dane strony partii to obiekt `game` z odpowiedzi; poniżej `game.<pole>`. Odwzorowanie dało dla 279 partii zbioru użytkownika te same wartości pól, ruchy i zegary co archiwum, a dla 1662 partii z archiwów (z polem `tcn`) te same ruchy; szczegóły i skrypty w notatce T1.
   - `uuid` = `game.uuid`; `rated` = `game.isRated`;
   - `url` w postaci kanonicznej (5.1) z `game.id`;
   - `end_time` = `game.endTime` (sekundy od 1970, UTC);
   - `time_control`: z `game.timeControl`, czyli `<baseMs/1000>+<incrementMs/1000>`, a bez przyrostu (`incrementMs` równy 0 albo bez klucza) samo `<baseMs/1000>`, np. `600+5`, `300`; to samo co `game.pgnHeaders.TimeControl`. Czas w ułamkach sekundy: 502;
   - `time_class` według zasady chess.com: czas partii = `baseMs/1000 + 40 * incrementMs/1000` sekund; poniżej 180 `bullet`, poniżej 600 `blitz`, w przeciwnym razie `rapid`. Zgodne z archiwum dla 1662 partii standardowych (60, 60+1, 180, 180+1, 180+2, 300, 300+1, 300+3, 600, 600+5);
   - gracze: biali z `game.pgnHeaders.White` i `WhiteElo`, czarni z `Black` i `BlackElo` (nazwa i ranking sprzed partii, takie same jak w archiwum);
   - kody wyniku: przegrany ma `game.gameEndReason`, zwycięzca `win`; zwycięzcą jest strona z `game.colorOfWinner` (`white` albo `black`). Bez `colorOfWinner` (remis) obaj mają `gameEndReason`. Wyjątek: `doubleforfeit` daje `aborted` u obu graczy (tak zapisuje to archiwum). Przyjmowane `gameEndReason`: `resigned`, `checkmated`, `timeout`, `abandoned`, `agreed`, `repetition`, `stalemate`, `insufficient`, `50move`, `timevsinsufficient`, `doubleforfeit`; każda inna wartość: 502. W zbiorze użytkownika występują `win`, `checkmated`, `resigned`, `timeout`, `abandoned`, `agreed`, `repetition`, `stalemate` i `insufficient`; pozostałe sprawdzono na partiach z publicznych archiwów;
   - zasady i pozycja początkowa: standardowe szachy to `game.type` równe `chess` i `game.typeName` równe `Standard Chess`; inne wartości (np. `chess960` z `Chess960`) to odmowa z pkt 5. Pozycja początkowa: `game.initialSetup` pusty albo FEN o tej samej pozycji co zwykła (porównanie `epd()`, jak przy archiwum); inna to odmowa;
   - ruchy: `game.moveList` to zapis TCN chess.com, identyczny z polem `tcn` archiwum, dwa znaki na półruch. Alfabet, w którym indeks znaku to jego kod: `abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!?{~}(^)[_]@#$`. Pierwszy znak to pole wyjścia (indeks 0-63: kolumna = indeks mod 8, wiersz = indeks div 8, a1 = 0). Drugi znak o indeksie 0-63 to pole docelowe tak samo. Drugi znak o indeksie `k` od 64 w górę to promocja: figura to element `(k - 64) div 3` listy `q`, `n`, `r`, `b`, a pole docelowe ma indeks `w + d + ((k - 64) mod 3) - 1`, gdzie `w` to indeks pola wyjścia, a `d` to -8 dla `w` poniżej 16 (promocja czarnych) i 8 w przeciwnym razie (promocja białych). Roszada jest ruchem króla o dwa pola. Każdy ruch musi być legalny od zwykłej pozycji, a ich liczba równa `game.plyCount`; inaczej 502;
   - zegary: `game.moveTimestamps` to liczby całkowite oddzielone przecinkami: dziesiąte części sekundy, które zostają na zegarze gracza po jego półruchu, w kolejności półruchów (`6025` to `[%clk 0:10:02.5]`). Liczą się pierwsze `plyCount` wpisów; w każdej odpowiedzi z T1 jest jeden wpis więcej (zegar gracza na ruchu w chwili końca), który się pomija. Mniej wpisów niż półruchów: 502. Partia bez ruchów ma pustą `moveList` i jeden wpis;
   - PGN z nagłówkami, ruchami i komentarzami `[%clk]`. Nagłówki: `Event`, `Site`, `Date`, `White`, `Black`, `WhiteElo`, `BlackElo`, `TimeControl`, `Termination` z `game.pgnHeaders`, `Round` równe `-`, `Result` z `colorOfWinner` (`1-0`, `0-1`, `1/2-1/2`) i `Link` równy `url`. Bez `ECO`: kod ze strony różni się od kodu w archiwum w 71 z 279 partii, a aplikacja go z PGN nie czyta. Ruchy w SAN od zwykłej pozycji, każdy z komentarzem `{[%clk h:mm:ss.d]}` (dziesiąta część pominięta, gdy równa 0, jak w archiwum). Odczyt ruchów (`game_moves.read_game`) daje z niego te same ruchy i czasy zegara co PGN z archiwum tej samej partii; w T1 różnica zegara wyniosła 0,0 s dla wszystkich 279 partii, a dopuszczalna jest 0,1 s.
7. **Po zapisie** partia od razu dostaje debiut, co publikuje zdarzenie `game_added`. Trafia do kolejki analizy **przed wszystkimi czekającymi**, tak jak partia z **Analizuj ponownie**. Partia analizowana w tej chwili nie jest przerywana. Synchronizacja wraca do krótkiego odstępu, jak po nowej partii z bieżącego miesiąca. Odpowiedź: 201 z `uuid` i `added: true`.
8. **Dwa jednoczesne importy** tej samej partii zapisują ją raz. Obydwa dostają `uuid`, a jeden z nich `added: false`.

### 4.3 Kontrola pochodzenia żądań

Zmienia `LocalOnlyMiddleware`:

- Kontrola nagłówka `Host` się nie zmienia.
- `Origin` równy `chrome-extension://<identyfikator rozszerzenia>` jest przyjmowany **wyłącznie** dla `POST /api/games/import`. Dla każdej innej trasy i metody działa jak obcy `Origin` (403, a przy WebSocket zamknięcie 1008).
- Ta trasa przyjmuje też żądania z własnego adresu aplikacji (jak dotąd). Każdy inny `Origin` jest odrzucany.

### 4.4 Archiwum po imporcie

Zmienia spec partii 4.8 ("partie się nie powtarzają i nie znikają"):

- Gdy archiwum przynosi partię o `uuid` już zapisanym i jej dane z archiwum różnią się od zapisanych (którekolwiek pole poza debiutem, wariantem i analizą), dane z archiwum zastępują zapisane.
- Analiza, debiut i wariant zostają, gdy ruchy partii (UCI) są te same. Gdy się różnią, partia traci analizę i wariant, dostaje debiut od nowa i trafia do kolejki jak nowa partia. Zdarzenie dla otwartej listy i przeglądu jest takie samo jak po zmianie analizy.
- Zastąpienie nie tworzy drugiej partii i nie liczy się jako nowa partia w stanie synchronizacji (`added`).
- Partie z archiwum, których dane się nie różnią, zostają nietknięte, tak jak dziś (bez zapisu pliku).

### 4.5 Procesy analizy w tle

- Nowy klucz `engine.background.processes` (dodatnia liczba całkowita, w `config.yaml` 1). Każdy proces w tle ma `engine.background.threads` wątków i `engine.background.hash_mb` pamięci.
- Wszystko, co dziś idzie na proces w tle, rozkłada się na wolne procesy w tle: analiza partii, budowanie repertuaru i narzędzie `analyze_position` Claude'a. Zasady pierwszeństwa się nie zmieniają: analiza partii przepuszcza pozostałe i czeka w trakcie budowania.
- Analiza partii zleca pozycje jednej partii równolegle, najwyżej tyle naraz, ile jest procesów w tle. Kolejka nadal analizuje jedną partię naraz. Liczba procesów nie zmienia wyniku analizy bardziej niż powtórzenie analizy przy tej samej liczbie procesów: ruchy są te same, a liczby ruchów książkowych, przeoczeń, błędów i poważnych błędów mieszczą się w rozrzucie między powtórzeniami. Oceny w centypionach mogą się różnić nieznacznie, najwyżej o 40 cp w jednej pozycji, a straty tylko o tyle, o ile różnią się oceny (Stockfish zachowuje tablicę haszującą między wyszukiwaniami; zmierzone do ok. 17 cp). Kategorie poszczególnych ruchów nie są porównywane: Stockfish na kilku wątkach nie jest deterministyczny i dwie analizy tej samej partii (83 półruchy, 4 wątki, głębokość 16) różnią się kategorią w 14-16 półruchach także wtedy, gdy obie idą na 1 procesie, a analizy na 1 i na 2 procesach w 12-20 (S2, 2026-12-03). Decyzja użytkownika (2026-12-03).
- Cache silnika jest wspólny. Ta sama pozycja z tymi samymi parametrami nie jest liczona jednocześnie na dwóch procesach.
- Każdy proces startuje przy pierwszym użyciu. Awaria jednego nie zatrzymuje pozostałych, a następne użycie uruchamia go ponownie. Przerwanie analizy (zamknięcie, porzucenie, **Analizuj ponownie**) przerywa jej wyszukiwania na wszystkich procesach.
- Proces na żywo się nie zmienia.
- README opisuje obciążenie: wątki wszystkich procesów w tle razem z wątkami procesu na żywo nie powinny przekraczać liczby wątków procesora.

## 5. Interfejsy

### 5.1 Adres partii

- Przyjmowane są adresy kart, które chess.com pokazuje dla skończonej partii na żywo (T1 sprawdził każdą postać w Chromium; adres karty to adres po przekierowaniach):
  - `https://www.chess.com/game/live/<numer>` (ekran partii po jej końcu, wiersze archiwum partii na stronie);
  - `https://www.chess.com/analysis/game/live/<numer>`, także z końcówką `/review` albo `/analysis` (chess.com przekierowuje adres bez niej na `/review`);
  - `https://www.chess.com/live/game/<numer>` i `https://www.chess.com/game/<numer>` (krótsze postacie; chess.com obsługuje je bez przekierowania i pokazuje tę samą partię na żywo co `/game/live/<numer>`).

  Po adresie może stać `/`, a potem zapytanie (`?...`) i fragment (`#...`) bez białych znaków; aplikacja ich nie czyta. `<numer>` to cyfry, bez wiodącego zera, najwyżej 20 cyfr. Dozwolony jest tylko schemat `https` i host `www.chess.com`: `chess.com` i `http` chess.com przekierowuje, więc karta ich nie pokazuje. Gramatyka jest zamknięta i sprawdzana tak samo w rozszerzeniu i w aplikacji, na całym adresie naraz (w Pythonie `fullmatch`):

  `https://www\.chess\.com/(?:(?:game/live|live/game|game)/(N)|analysis/game/live/(N)(?:/(?:review|analysis))?)/?(?:[?#]\S*)?`, gdzie `N` to `[1-9][0-9]{0,19}`.
- Nie są przyjmowane (sprawdzone): `/game/daily/<numer>` (partia korespondencyjna; ten sam numer pod `/game/<numer>` i `/game/live/<numer>` to inna, partia na żywo), `/game/live/<numer>/analysis` (404), `/live#g=<numer>` (chess.com przenosi na `/play/online`), `/analysis?gameId=<numer>` (pusta plansza) i każdy inny host.
- Postać kanoniczna (pole `url` w zbiorze): `https://www.chess.com/game/live/<numer>`, czyli tak, jak zapisuje ją archiwum.
- Dane strony partii: `https://www.chess.com/callback/live/game/<numer>`.

### 5.2 Trasy

| Żądanie | Działanie |
|---|---|
| `POST /api/games/import` z `{"url": "<adres>"}` | 201 `{"uuid", "added": true}` albo 200 `{"uuid", "added": false}`; odmowy według 4.2, z polem `detail` napisanym dla użytkownika; `Origin` według 4.3 |

### 5.3 Konfiguracja

| Klucz | Znaczenie | Wartość w `config.yaml` |
|---|---|---|
| `engine.background.processes` | liczba procesów Stockfisha w tle | 1 |

Identyfikator rozszerzenia nie jest konfiguracją. Wynika z klucza w manifeście z repozytorium i jest stałą w kodzie.

## 6. Dane

- Format plików partii się nie zmienia (`schema_version` 2). Wysłana partia ma te same pola co partia z archiwum.
- Dane strony partii nie są zapisywane poza samą partią.

## 7. Przypadki brzegowe

- Kliknięcie w trakcie partii: aplikacja odpowiada 409 (4.2 pkt 4), a okienko pokazuje komunikat. Nic nie zostaje zapisane.
- Kliknięcie na stronie partii przeciwnika albo cudzej: 422.
- Kliknięcie dwa razy: drugie zwraca `added: false` i otwiera ten sam przegląd bez zapytania do chess.com.
- Partia zakończona po 0 albo 1 półruchu: zapisana jako przerwana (`skipped`), jak przy archiwum. Przegląd się otwiera.
- Aplikacja w Dockerze: rozszerzenie łączy się z portem opublikowanym na `127.0.0.1`, a kontener pobiera dane strony partii przez swoją sieć.
- Zmiana nieoficjalnego adresu przez chess.com: import zwraca 502. Partia przychodzi z archiwum jak dotąd.
- Archiwum przynosi wysłaną partię w innym miesiącu niż ten, w którym import ją zapisał (inne `end_time` na granicy miesiąca): zastąpienie przenosi ją do pliku właściwego miesiąca. W zbiorze nadal jest jedna.
- Prośba Chrome o dostęp do sieci lokalnej (Local Network Access): T1 sprawdził w Chromium 159, że `fetch` z okienka rozszerzenia z `host_permissions` do `127.0.0.1` i `localhost` jej nie wywołuje (bez zgody, bez żądania wstępnego `OPTIONS`, bez nagłówków CORS w odpowiedzi), choć ta sama przeglądarka zawiesza `fetch` z publicznej strony do `127.0.0.1` do czasu zgody. README opisuje jednorazową zgodę tylko wtedy, gdy S3 w Chrome użytkownika (158) pokaże prośbę.

## 8. Wydajność

- Import: od otrzymania żądania do odpowiedzi najwyżej 3 s przy odpowiedzi chess.com w ciągu 2 s. To jedno zapytanie do chess.com i zapis.
- Okienko rozszerzenia: przegląd otwarty najwyżej 1 s po odpowiedzi aplikacji.
- 2 procesy w tle po 4 wątki: analiza tej samej partii trwa najwyżej 75% czasu na 1 procesie (pomiar w S2). Decyzja użytkownika (2026-12-03): wcześniejszy cel 65% zmieniony po pomiarze w S2, który dał 71% na procesorze z 6 rdzeniami fizycznymi. Przy 1 procesie czas analizy nie jest gorszy niż przed zmianą o więcej niż 5%.

## 9. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Kliknięcie ikony na stronie skończonej partii użytkownika zapisuje ją w zbiorze, otwiera jej przegląd i analizuje ją przed innymi partiami z kolejki (4.1, 4.2) |
| AC2 | Partia w toku, cudza, niestandardowa lub z nieczytelnymi ruchami nie zostaje zapisana; odpowiedź ma komunikat dla użytkownika, a dla partii w toku nie ma ani ruchów, ani oceny (4.2, 2.1) |
| AC3 | Wysłana partia ma te same pola, ruchy i zegary co ta sama partia z archiwum; gdy archiwum ją przyniesie, w zbiorze jest jedna partia z danymi z archiwum i zachowaną analizą (4.2 pkt 6, 4.4) |
| AC4 | Rozszerzenie ma dokładnie uprawnienia z 4.1 i nie ma skryptów treści; aplikacja przyjmuje jego `Origin` tylko na trasie importu (4.1, 4.3) |
| AC5 | Ponowne wysłanie partii ze zbioru nie pyta chess.com i otwiera jej przegląd (4.2 pkt 2) |
| AC6 | `engine.background.processes` 2 dzieli pozycje partii na dwa procesy. Wynik ma te same ruchy co przy 1, a liczby ruchów książkowych, przeoczeń, błędów i poważnych błędów w rozrzucie między powtórzeniami analizy; straty różnią się tylko o tyle, o ile oceny w centypionach (nieznaczna różnica, 4.5). Czas z rozdz. 8; 1 działa jak dotąd (4.5) |
| AC7 | README opisuje instalację i opcje rozszerzenia, zasadę z 2.1, trasę importu i nowy klucz konfiguracji |

## 10. Otwarte pytania

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Odwzorowanie danych strony partii na pola archiwum: kody wyniku z `gameEndReason`/`colorOfWinner`, zasada `time_class`, zegary z `moveTimestamps`, dekodowanie `moveList`, rozpoznanie zasad i pozycji początkowej | T1: rozstrzygnięte w 4.2 pkt 6 |
| O2 | Postacie adresu skończonej partii na stronach chess.com | T1: rozstrzygnięte w 5.1 |
| O3 | Czy Chrome pyta o dostęp do sieci lokalnej przy `fetch` z rozszerzenia do `127.0.0.1`, jaki `Origin` wysyła i czy `activeTab` daje adres karty w okienku | T1: nie pyta (Chromium 159); `Origin: chrome-extension://<identyfikator>`; adres karty tak, po wywołaniu akcji. Potwierdzenie w Chrome użytkownika w S3 |

## 11. Źródła

- [chess.com Fair Play Policy](https://www.chess.com/legal/fair-play): zakaz rozszerzeń i analizy partii w toku.
- Pomiar opóźnienia archiwum i czasu analizy: epik `chess-wap`, smoke S6, `D:/agent-artifacts/chess_analysis/chess-wap/review/verification/audit.md`.
- Sprawdzenie danych strony partii 2026-12-01: `D:/agent-artifacts/chess_analysis/finished-game-import-planning/research/findings.md`.
