---
version: 1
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
4. **Partia niezakończona:** gdy `isFinished` nie jest dokładnie `true`, zwraca 409 "Partia jeszcze trwa. Wyślij ją po zakończeniu." Niczego nie zapisuje i nie liczy. Tak samo traktuje odpowiedź bez tego pola.
5. **Odmowy:**
   - partia, w której żaden gracz nie jest `chess_com.username` (bez rozróżniania wielkości liter): 422 "To nie jest partia konta <username>";
   - partia innych zasad niż standardowe szachy albo rozpoczęta od innej pozycji niż zwykła (te same warunki co przy archiwum, spec partii 4.8): 422 "Zbiór przyjmuje tylko standardowe szachy od zwykłej pozycji";
   - ruchy, których nie da się odczytać do końca: 502 "Nie udało się odczytać ruchów partii z chess.com";
   - odpowiedź w nieoczekiwanym kształcie albo z błędem chess.com, w tym 404: 502 z komunikatem jak przy archiwum;
   - brak sieci: 503;
   - przerwa po 429: 429 z czasem do następnej próby;
   - nieudany zapis: 500.

   Każda odmowa zostawia zbiór bez zmian.
6. **Zapis:** partia trafia do zbioru z tymi samymi polami, które daje archiwum (spec partii 4.8), według odwzorowania ustalonego w T1 (plan):
   - `uuid` i `rated` wprost z danych strony partii;
   - `url` w postaci kanonicznej (5.1);
   - `end_time`, `time_control` i rankingi;
   - `time_class` według zasady chess.com, ustalonej w T1;
   - kody wyniku obu graczy;
   - PGN z nagłówkami, ruchami i komentarzami `[%clk]`. Odczyt ruchów (`game_moves.read_game`) daje z niego te same ruchy i czasy zegara co PGN z archiwum tej samej partii, z dokładnością zegara do 0,1 s.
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
- Analiza partii zleca pozycje jednej partii równolegle, najwyżej tyle naraz, ile jest procesów w tle. Kolejka nadal analizuje jedną partię naraz. Wynik analizy (kategorie, straty, oceny) nie zależy od liczby procesów.
- Cache silnika jest wspólny. Ta sama pozycja z tymi samymi parametrami nie jest liczona jednocześnie na dwóch procesach.
- Każdy proces startuje przy pierwszym użyciu. Awaria jednego nie zatrzymuje pozostałych, a następne użycie uruchamia go ponownie. Przerwanie analizy (zamknięcie, porzucenie, **Analizuj ponownie**) przerywa jej wyszukiwania na wszystkich procesach.
- Proces na żywo się nie zmienia.
- README opisuje obciążenie: wątki wszystkich procesów w tle razem z wątkami procesu na żywo nie powinny przekraczać liczby wątków procesora.

## 5. Interfejsy

### 5.1 Adres partii

- Przyjmowane: `https://www.chess.com/game/live/<numer>` oraz inne postacie adresu skończonej partii na żywo, które T1 znajdzie na stronach chess.com (np. z `/analysis/` albo z parametrami i fragmentem). `<numer>` to cyfry, bez wiodącego zera, najwyżej 20 cyfr. Gramatyka jest zamknięta i sprawdzana tak samo w rozszerzeniu i w aplikacji.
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
- Prośba Chrome o dostęp do sieci lokalnej (Local Network Access): jeśli T1 ustali, że Chrome jej wymaga dla rozszerzenia z `host_permissions`, README opisuje jednorazową zgodę.

## 8. Wydajność

- Import: od otrzymania żądania do odpowiedzi najwyżej 3 s przy odpowiedzi chess.com w ciągu 2 s. To jedno zapytanie do chess.com i zapis.
- Okienko rozszerzenia: przegląd otwarty najwyżej 1 s po odpowiedzi aplikacji.
- 2 procesy w tle po 4 wątki: analiza tej samej partii trwa najwyżej 65% czasu na 1 procesie (pomiar w S2). Przy 1 procesie czas analizy nie jest gorszy niż przed zmianą o więcej niż 5%.

## 9. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Kliknięcie ikony na stronie skończonej partii użytkownika zapisuje ją w zbiorze, otwiera jej przegląd i analizuje ją przed innymi partiami z kolejki (4.1, 4.2) |
| AC2 | Partia w toku, cudza, niestandardowa lub z nieczytelnymi ruchami nie zostaje zapisana; odpowiedź ma komunikat dla użytkownika, a dla partii w toku nie ma ani ruchów, ani oceny (4.2, 2.1) |
| AC3 | Wysłana partia ma te same pola, ruchy i zegary co ta sama partia z archiwum; gdy archiwum ją przyniesie, w zbiorze jest jedna partia z danymi z archiwum i zachowaną analizą (4.2 pkt 6, 4.4) |
| AC4 | Rozszerzenie ma dokładnie uprawnienia z 4.1 i nie ma skryptów treści; aplikacja przyjmuje jego `Origin` tylko na trasie importu (4.1, 4.3) |
| AC5 | Ponowne wysłanie partii ze zbioru nie pyta chess.com i otwiera jej przegląd (4.2 pkt 2) |
| AC6 | `engine.background.processes` 2 dzieli pozycje partii na dwa procesy z tym samym wynikiem analizy co przy 1, w czasie z rozdz. 8; 1 działa jak dotąd (4.5) |
| AC7 | README opisuje instalację i opcje rozszerzenia, zasadę z 2.1, trasę importu i nowy klucz konfiguracji |

## 10. Otwarte pytania

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Odwzorowanie danych strony partii na pola archiwum: kody wyniku z `gameEndReason`/`colorOfWinner`, zasada `time_class`, zegary z `moveTimestamps`, dekodowanie `moveList`, rozpoznanie zasad i pozycji początkowej | T1 |
| O2 | Postacie adresu skończonej partii na stronach chess.com | T1 |
| O3 | Czy Chrome pyta o dostęp do sieci lokalnej przy `fetch` z rozszerzenia do `127.0.0.1`, jaki `Origin` wysyła i czy `activeTab` daje adres karty w okienku | T1 |

## 11. Źródła

- [chess.com Fair Play Policy](https://www.chess.com/legal/fair-play): zakaz rozszerzeń i analizy partii w toku.
- Pomiar opóźnienia archiwum i czasu analizy: epik `chess-wap`, smoke S6, `D:/agent-artifacts/chess_analysis/chess-wap/review/verification/audit.md`.
- Sprawdzenie danych strony partii 2026-12-01: `D:/agent-artifacts/chess_analysis/finished-game-import-planning/research/findings.md`.
