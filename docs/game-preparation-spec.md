---
version: 4
---

# Przygotowanie analizy partii w toku: specyfikacja

Rozszerza [finished-game-import-spec.md](finished-game-import-spec.md) (dalej "spec importu") i [games-and-catalog-spec.md](games-and-catalog-spec.md) (dalej "spec partii"). Pojęcia i zachowania stamtąd obowiązują, o ile ten dokument ich nie zmienia. Plan: [game-preparation-plan.md](game-preparation-plan.md).

## 1. Cel

Przegląd partii ma być gotowy zaraz po jej końcu. Dziś po końcu partii trzeba czekać na analizę: około 2 minut, przy głębokości 20 więcej (słowa użytkownika, 2026-12-06). Rozszerzenie czyta więc ruchy trwającej partii i wysyła je do aplikacji, a aplikacja liczy w tle pozycje, żeby po końcu partii analiza zastała je w pamięci podręcznej silnika.

Ustalenia z rozmowy z użytkownikiem 2026-12-06:
- użytkownik nie chce widzieć niczego o partii w trakcie jej trwania: ruchy trafiają do aplikacji i są liczone w jej procesie, ale ani oceny, ani linie, ani kategorie nie są nigdzie pokazywane, dopóki partia się nie skończy;
- aplikacja nie blokuje własnych funkcji w czasie partii (analiza na żywo i narzędzia Claude'a działają jak zawsze);
- ruchy czyta skrypt treści z listy ruchów na stronie (nie z połączenia sieciowego chess.com);
- ruchy idą do aplikacji po każdym półruchu, nie dopiero po końcu;
- po partii użytkownik klika ikonę rozszerzenia jak dotąd (spec importu 4.1), a przegląd partii otwiera się z analizą już gotową;
- tylko partie użytkownika i tylko standardowe szachy.

## 2. Ryzyko i granice

[Regulamin Fair Play chess.com](https://www.chess.com/legal/fair-play) zabrania w trakcie gry rozszerzeń i automatycznej analizy partii w toku. Ta funkcja robi jedno i drugie: skrypt treści rozszerzenia działa na stronie partii, którą użytkownik gra, a aplikacja analizuje jej pozycje, zanim partia się skończy. Dzieje się tak także wtedy, gdy nic nie jest pokazywane. Grozi to zamknięciem konta chess.com, a włączenie funkcji jest na ryzyko użytkownika.

`engine.prepare_games_in_progress: false` (5.3) wyłącza tylko przyjmowanie i liczenie ruchów w aplikacji. Skrypt treści nadal czyta stronę, dopóki rozszerzenie jest włączone w Chrome.

Decyzja użytkownika (2026-12-08): funkcja powstaje na jego ryzyko, a README i `docs/guide` zawierają to ostrzeżenie. Granice z 2.1 nie usuwają ryzyka.

### 2.1 Granice, które żadne zadanie nie łagodzi

Funkcja ma służyć tylko szybszemu przeglądowi po partii, nigdy pomocy w niej. Wynika z tego:

- Nic o partii w toku nie opuszcza aplikacji ani jej nie ujawnia: partii nie ma na liście partii, w przeglądzie, w zdarzeniach SSE, w odpowiedzi żadnej trasy ani w logach (poza liczbą ruchów). Odpowiedź trasy z 4.2 nie ma ani ruchów, ani ocen.
- Wyniki liczenia z 4.3 nie są wystawione żadną trasą ani żadnym zdarzeniem. Pamięć podręczna silnika jest po pozycji i nie mówi, z której partii pochodzi wpis, a żadna trasa ani widok nie wylicza jej zawartości. Aplikacja niczego nie blokuje: gdyby użytkownik sam poprosił o analizę tej samej pozycji (narzędzie `analyze_position`, budowanie repertuaru), dostałby wynik z pamięci podręcznej tak jak z każdego innego liczenia. Decyzja użytkownika (2026-12-06): bez blokady, zasada polega na tym, że aplikacja sama niczego z tego nie pokazuje.
- Rozszerzenie czyta tylko listę ruchów. Poza nią bierze numer partii z adresu karty i sprawdza obecność albo brak elementów wymienionych w 5.2 (karta partii na pasku bocznym, jej przycisk zamknięcia i ikona rodzaju partii), bez czytania ich tekstu. Nie czyta nazw graczy, ocen, zegarów, czatu ani niczego innego ze strony i niczego w niej nie wstawia, nie zmienia ani nie klika.
- Rozszerzenie wysyła tylko w trakcie partii użytkownika (4.1 pkt 2), nigdy dla partii, którą ktoś ogląda.

## 3. Zakres

**W zakresie:**
- skrypt treści i proces tła rozszerzenia czytające ruchy partii użytkownika w toku;
- trasa przyjmująca ruchy partii w toku i jej stan w pamięci aplikacji;
- liczenie pozycji partii w toku w tle, do pamięci podręcznej silnika;
- użycie przygotowanych pozycji przy imporcie po kliknięciu ikony (istniejąca trasa importu, bez zmian).

**Poza zakresem:**
- pokazywanie czegokolwiek o partii w toku;
- partie korespondencyjne (`daily`), warianty inne niż standardowe szachy (np. Chess960), partie ze strony `analysis`;
- blokowanie funkcji aplikacji w czasie partii;
- automatyczne wysyłanie partii po jej końcu: robi to kliknięcie ikony, jak dotąd;
- zegary i dane graczy z partii w toku (przychodzą z importem po końcu);
- zapis partii w toku na dysku aplikacji (stan jest w pamięci i znika przy zamknięciu);
- inne przeglądarki niż Chrome;
- zmiana zasad analizy po partii.

## 4. Zachowanie

### 4.1 Rozszerzenie

Zmienia 4.1 specyfikacji importu: dochodzi skrypt treści i proces tła, a jedno kliknięcie ikony działa dalej jak w spec importu.

1. **Skrypt treści** działa tylko na stronach z `matches` w 5.2. Czyta listę ruchów ze strony i przy każdej zmianie przesyła ją procesowi tła. Przesyła pełną listę ruchów w SAN od początku partii, nie przyrost.
2. **Tylko własna i standardowa partia.** Skrypt nie przesyła niczego, gdy strona nie jest partią, którą użytkownik teraz gra, ani gdy to nie są standardowe szachy (rozpoznanie w 5.2). Gdy nie da się tego rozpoznać pewnie albo listy nie da się odczytać w całości, nie przesyła. Partii przeciw botom nie przesyła: w trakcie nie mają numeru partii.
3. **Proces tła** (event-driven, bez alarmów i pracy bez zdarzenia) wysyła `POST <adres aplikacji>/api/games/in-progress` (5.1). Bez zapisanego adresu aplikacji nic nie wysyła. Nie ponawia nieudanego wysłania i niczego nie kolejkuje: następna zmiana listy niesie całość. Wysyła najwyżej jedno żądanie na zmianę listy.
4. **Koniec partii:** rozszerzenie nic nie robi samo. Użytkownik klika ikonę, a okienko działa dokładnie jak w spec importu 4.1 (wysłanie adresu karty, otwarcie przeglądu).
5. **Uprawnienia**: poza `activeTab` i `storage` dochodzą: skrypt treści z `matches` z 5.2 i proces tła. Rozszerzenie nie ma uprawnienia `tabs`, `scripting`, `webRequest` ani `host_permissions` do `chess.com`. Test manifestu sprawdza dokładnie ten zbiór.

### 4.2 Trasa ruchów partii w toku

`POST /api/games/in-progress` z `{"number": "<numer partii>", "moves": ["e4", "e5", ...]}`:

1. **Walidacja**: `number` pasuje do `[1-9][0-9]{0,19}`; `moves` to lista napisów SAN, najwyżej 600 półruchów. Każdy ruch musi być legalny od zwykłej pozycji. Inaczej 422 i stan bez zmian.
2. **Stan**: aplikacja trzyma w pamięci najwyżej jedną partię w toku. Nowy numer zastępuje poprzedni (jej liczenie jest przerywane). Ta sama partia: lista zastępuje poprzednią. Gdy nowa lista nie zaczyna się od ruchów poprzedniej (cofnięcie ruchu), pozycje spoza wspólnego początku są porzucane.
3. **Odpowiedź**: 204 bez ciała. Nie zawiera ruchów, pozycji ani ocen.
4. **Bez wpływu na zbiór**: nie powstaje partia, plik, zdarzenie SSE ani wpis w logu poza liczbą półruchów.
5. **`Origin`** rozszerzenia jest przyjmowany dla tej trasy tak jak dla trasy importu (spec importu 4.3); inne trasy bez zmian.
6. **Wyłączone w konfiguracji** (5.3): 404 i stan bez zmian.

### 4.3 Liczenie pozycji w toku

- Po każdej zmianie listy aplikacja zleca silnikowi analizę każdej pozycji listy (od początkowej do ostatniej), z jedną linią i na głębokości analizy partii (`games.analysis_depth`), tak jak pierwsza analiza w `GameAnalyser`. Wynik trafia do pamięci podręcznej silnika pod tym samym kluczem co przy analizie po partii, więc ta znajduje go bez liczenia.
- Analiza jest odroczona (`deferrable`): każda praca silnika w tle, która nie jest odroczona, idzie przed nią. Analiza partii z kolejki (także ponowna i przeliczenie) jest odroczona tak samo, więc dzieli z przygotowaniem procesy w tle.
- Wynik nie jest nigdzie pokazany ani odczytywany przed końcem partii.
- Liczenie pozycji, których nowa lista już nie ma (cofnięcie ruchu, inna partia, koniec albo porzucenie partii), jest przerywane. Dopisanie ruchu nie przerywa trwającego liczenia.
- Druga linia pozycji, dla których klasyfikacja jej wymaga, jest liczona dopiero przy analizie po partii.

### 4.4 Po partii

Import po kliknięciu ikony (spec importu 4.2) kończy stan partii w toku, gdy numer partii jest numerem stanu, także gdy import się nie powiedzie. Analiza zaimportowanej partii działa według spec importu 4.2 pkt 7; pozycje, które policzono w trakcie, są w pamięci podręcznej.

## 5. Interfejsy

### 5.1 Trasy

| Żądanie | Działanie |
|---|---|
| `POST /api/games/in-progress` z `{"number", "moves"}` | 204 albo odmowa według 4.2 |

### 5.2 Rozszerzenie

Jest to jedyne miejsce, gdzie kod rozszerzenia zależy od wyglądu strony chess.com (stan z 2026-12-08, klient `play` 2026.12.3).

**`matches`:** `https://www.chess.com/play/online*` i `https://www.chess.com/game/*`. Skrypt treści jest wstrzykiwany przy załadowaniu dokumentu, a partia zaczęta na `/play/online` dostaje własny adres bez przeładowania. Partii otwartej bez przeładowania z innej strony (np. turnieju) skrypt nie widzi.

**Numer partii:** ścieżka karty w chwili odczytu to `/game/<numer>` albo `/game/live/<numer>`, z opcjonalnym `/` na końcu; `<numer>` to `[1-9][0-9]{0,19}`. Inna ścieżka: nic.

**Rozpoznanie własnej, standardowej partii w toku.** Wszystkie warunki naraz, sprawdzana jest tylko obecność elementów:

| Selektor | Warunek | Co oznacza |
|---|---|---|
| `#board-layout-sidebar [data-tab="game"].tabs-active` | dokładnie jeden | wybrana jest karta partii |
| `button.tabs-close` w tej karcie | brak | chess.com daje ten przycisk partii skończonej i oglądanej; nie ma go tylko wtedy, gdy zalogowany użytkownik gra tę partię i ona trwa |
| `svg[data-glyph="game-time-<R>"]` w tej karcie, `<R>`: `hyper`, `bullet`, `blitz`, `rapid`, `classic` | jest | standardowe szachy na żywo; warianty mają ikony `game-type-*`, partie korespondencyjne `game-time-daily`, karta w trakcie ładowania `square-hollow-blank` |

Koniec partii: karta dostaje przycisk zamknięcia i skrypt przestaje przesyłać.

Brak przycisku w trakcie własnej partii wynika z kodu klienta chess.com; strony partii na żywo w trakcie gry nie zapisano, więc potwierdza to dopiero S3. Partia standardowych zasad zaczęta od ustawionej pozycji ma tę samą ikonę; jej ruchy aplikacja zwykle odrzuca jako nielegalne od zwykłej pozycji (4.2 pkt 1).

**Lista ruchów:**
- `#board-layout-sidebar wc-simple-move-list`, dokładnie jedna;
- półruchy to jej elementy `.main-line-ply` w kolejności dokumentu, a i-ty (od 0) ma `data-node="0-<i>"`;
- SAN półruchu to złączenie w kolejności dzieci `.node-highlight-content`: tekstu węzłów tekstowych (bez spacji na brzegach) i wartości `data-figurine` elementów; element bez `data-figurine` niczego nie dodaje;
- litera figury po `=` bywa w języku interfejsu: `H`, `W`, `G`, `S` oznaczają `Q`, `R`, `B`, `N`; angielskie zostają. Obsługiwany jest interfejs polski i angielski;
- każdy ruch pasuje do `O-O(-O)?`, `[KQRBN][a-h]?[1-8]?x?[a-h][1-8]` albo `([a-h]x)?[a-h][1-8](=[QRBN])?`, z opcjonalnym `+` albo `#`;
- niespełniony którykolwiek warunek: nic z całej listy. Wiersz wyniku i czasy ruchów nie są czytane.

**Odczyt:** powtarzany po zmianach DOM dokumentu, bo karty i lista powstają po załadowaniu, a lista znika po przejściu na inną zakładkę (czat, informacje). Skrypt nie kopiuje elementów strony (`cloneNode`): po skopiowaniu całej strony w T1 widoczna lista ruchów chess.com została opróżniona do końca partii.

### 5.3 Konfiguracja

| Klucz | Znaczenie | Wartość w `config.yaml` |
|---|---|---|
| `engine.prepare_games_in_progress` | `true`: aplikacja przyjmuje ruchy partii w toku i liczy je w tle; `false`: trasa 4.2 odpowiada 404 | `false` |

### 5.4 Stan partii w toku

Stan partii w toku istnieje od pierwszego przyjętego żądania z 4.2 do: końca importu (4.4), zastąpienia inną partią albo 15 minut bez żądania z 4.2 (stała w kodzie: partia bez ruchu tak długo jest porzucona, a nie trwa). Zamknięcie aplikacji go kasuje.

## 6. Dane

- Brak nowych plików. Format plików partii bez zmian.
- Pamięć podręczna silnika bez zmian: wpisy są po pozycji, głębokości i liczbie linii i nie mówią, z której partii pochodzą.
- Logi nie zawierają ruchów ani numeru partii w toku, tylko liczbę półruchów.

## 7. Przypadki brzegowe

- Aplikacja wyłączona w trakcie partii: wysyłania kończą się niczym, a po partii import działa jak dotąd po kliknięciu ikony, tylko analiza trwa jak zawsze.
- Zamknięta karta przed końcem albo kliknięcie ikony po 15 minutach od ostatniego ruchu: stan wygasł (5.4), import działa jak dotąd. Pozycje policzone przed wygaśnięciem zostają w pamięci podręcznej silnika, więc analiza liczy tylko brakujące.
- Strona partii otwarta do oglądania cudzej partii: nic nie jest wysyłane (4.1 pkt 2).
- Dwie partie naraz (dwie karty): stan trzyma ostatnio zgłoszoną, poprzednia jest porzucana.
- Partia przerwana, bez ruchów albo z jednym: lista krótsza niż 2 półruchy nie uruchamia liczenia.
- Cofnięcie ruchu, gdy chess.com je dopuszcza: 4.2 pkt 2.
- Partia w toku, a użytkownik otwiera pasek oceny lub czat z Claude'em: działają jak zawsze, bo nic ich nie blokuje, a wyniki z 4.3 nie są im udostępniane.
- Kliknięcie ikony przed końcem partii: aplikacja odpowiada 409 (spec importu 4.2 pkt 4), stan zostaje.
- chess.com zmienia wygląd listy ruchów: skrypt nie czyta nic pewnego, więc nic nie wysyła. Partię można wysłać ikoną po końcu.

## 8. Wydajność

- Trasa 4.2: odpowiedź w ciągu 0,1 s niezależnie od liczenia (liczenie idzie w tle).
- Czas od kliknięcia ikony do gotowego przeglądu przy przygotowanych pozycjach: cel najwyżej 60 s dla partii do 80 półruchów (40 ruchów) na głębokości 20 (dziś ok. 2 minut i więcej, bez przygotowania 145-233 s). Cel ustalił użytkownik 2026-12-09 po pomiarze S2 (O4); zakres bez zmian, czyli bez drugich linii w trakcie partii.
- Liczenie w tle w czasie partii nie przekracza wątków z `engine.background`.

## 9. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Trasa 4.2 przyjmuje legalną listę ruchów, odpowiada 204 bez ruchów i ocen, nie tworzy partii, pliku, zdarzenia ani wpisu w logu z ruchami; zastępuje, porzuca i wygasa według 4.2 i 5.4 |
| AC2 | Pozycje partii w toku są liczone w tle na głębokości analizy partii i po końcu partii analiza znajduje je w pamięci podręcznej; czas z rozdz. 8 |
| AC3 | Nic z liczenia z 4.3 nie jest dostępne żadną trasą, zdarzeniem ani w interfejsie przed końcem partii; po imporcie przegląd partii pokazuje analizę po partii jak zawsze |
| AC4 | Rozszerzenie wysyła tylko listę ruchów własnej, standardowej partii w toku i poza listą czyta tylko to, co dopuszcza 2.1; ma dokładnie uprawnienia z 4.1 pkt 5 |
| AC5 | `engine.prepare_games_in_progress: false` wyłącza trasę (404) |
| AC6 | README i `docs/guide` opisują funkcję, ryzyko z 2.1, nowy klucz konfiguracji i uprawnienia rozszerzenia |

## 10. Otwarte pytania

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Adresy stron partii w toku i selektory listy ruchów (SAN w znakach z figurkami, kolejność, zmiana po ruchu przeciwnika) | T1: 5.2 |
| O2 | Jak pewnie rozpoznać, że użytkownik gra tę partię, a nie ją ogląda, bez czytania nazw graczy | T1: 5.2, potwierdza S3 |
| O3 | Jak rozpoznać na stronie standardowe szachy od zwykłej pozycji (a nie Chess960 i inne warianty) | T1: 5.2 |
| O4 | Czy 30 s po końcu partii jest osiągalne i ile z 2 minut zajmują pozycje, a ile druga linia, książka i klasyfikacja | Rozstrzygnięte pomiarem S2 (2026-12-08) i decyzją użytkownika (2026-12-09): cel 60 s zamiast 30 s. Z przygotowaniem: 80 półruchów 27-62 s wobec 145-233 s bez; 40 półruchów 37-47 s wobec 160-204 s. 97-99% pozostałego czasu to drugie linie (8-16 wyszukiwań po 2,3-4 s), których w trakcie partii nie liczymy (poza zakresem); po kliknięciu 0 wyszukiwań jednej linii. Komputer nigdy nie był w pełni wolny, więc 30 s nie wyszło wiarygodnie |

## 11. Źródła
- [chess.com Fair Play Policy](https://www.chess.com/legal/fair-play): zakaz rozszerzeń i analizy partii w toku (rozdz. 2).
- [Spec importu](finished-game-import-spec.md) 4.2 (trasa importu, nieoficjalny adres chess.com: dla partii w toku zwraca 404), 4.3 (`Origin`).
- `game_analysis/analyser.py` (pierwsza analiza: jedna linia, `deferrable`), `engine.py` (pamięć podręczna po pozycji, głębokości i liczbie linii).
