---
version: 2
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


### 2.1 Granice, które żadne zadanie nie łagodzi

Funkcja ma służyć tylko szybszemu przeglądowi po partii, nigdy pomocy w niej. Wynika z tego:

- Nic o partii w toku nie opuszcza aplikacji ani jej nie ujawnia: partii nie ma na liście partii, w przeglądzie, w zdarzeniach SSE, w odpowiedzi żadnej trasy ani w logach (poza liczbą ruchów). Odpowiedź trasy z 4.2 nie ma ani ruchów, ani ocen.
- Wyniki liczenia z 4.3 nie są wystawione żadną trasą ani żadnym zdarzeniem. Pamięć podręczna silnika jest po pozycji i nie mówi, z której partii pochodzi wpis, a żadna trasa ani widok nie wylicza jej zawartości. Aplikacja niczego nie blokuje: gdyby użytkownik sam poprosił o analizę tej samej pozycji (narzędzie `analyze_position`, budowanie repertuaru), dostałby wynik z pamięci podręcznej tak jak z każdego innego liczenia. Decyzja użytkownika (2026-12-06): bez blokady, zasada polega na tym, że aplikacja sama niczego z tego nie pokazuje.
- Rozszerzenie czyta tylko listę ruchów. Nie czyta nazw graczy, ocen, zegarów, czatu ani niczego innego ze strony i niczego do niej nie wstawia ani nie klika.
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

1. **Skrypt treści** działa tylko na stronach z zamkniętej listy adresów partii na żywo, którą ustala T1 (O1). Czyta listę ruchów ze strony i przy każdej zmianie przesyła ją procesowi tła. Przesyła pełną listę ruchów w SAN od początku partii, nie przyrost.
2. **Tylko własna i standardowa partia.** Skrypt nie przesyła niczego, gdy strona nie jest partią, którą użytkownik teraz gra (rozpoznanie ustala T1, O2), ani gdy to nie są standardowe szachy od zwykłej pozycji (rozpoznanie ustala T1, O3). Gdy nie da się tego rozpoznać pewnie, nie przesyła.
3. **Proces tła** (event-driven, bez alarmów i pracy bez zdarzenia) wysyła `POST <adres aplikacji>/api/games/in-progress` (5.1). Bez zapisanego adresu aplikacji nic nie wysyła. Nie ponawia nieudanego wysłania i niczego nie kolejkuje: następna zmiana listy niesie całość. Wysyła najwyżej jedno żądanie na zmianę listy.
4. **Koniec partii:** rozszerzenie nic nie robi samo. Użytkownik klika ikonę, a okienko działa dokładnie jak w spec importu 4.1 (wysłanie adresu karty, otwarcie przeglądu).
5. **Uprawnienia**: poza `activeTab` i `storage` dochodzą: skrypt treści z `matches` ustalonym w T1 i proces tła. Rozszerzenie nie ma uprawnienia `tabs`, `scripting`, `webRequest` ani `host_permissions` do `chess.com`. Test manifestu sprawdza dokładnie ten zbiór.

### 4.2 Trasa ruchów partii w toku

`POST /api/games/in-progress` z `{"number": "<numer partii>", "moves": ["e4", "e5", ...]}`:

1. **Walidacja**: `number` pasuje do `[1-9][0-9]{0,19}`; `moves` to lista napisów SAN, najwyżej 600 półruchów. Każdy ruch musi być legalny od zwykłej pozycji. Inaczej 422 i stan bez zmian.
2. **Stan**: aplikacja trzyma w pamięci najwyżej jedną partię w toku. Nowy numer zastępuje poprzedni (jej liczenie jest przerywane). Ta sama partia: lista zastępuje poprzednią. Gdy nowa lista nie zaczyna się od ruchów poprzedniej (cofnięcie ruchu), pozycje spoza wspólnego początku są porzucane.
3. **Odpowiedź**: 204 bez ciała. Nie zawiera ruchów, pozycji ani ocen.
4. **Bez wpływu na zbiór**: nie powstaje partia, plik, zdarzenie SSE ani wpis w logu poza liczbą półruchów.
5. **`Origin`** rozszerzenia jest przyjmowany dla tej trasy tak jak dla trasy importu (spec importu 4.3); inne trasy bez zmian.
6. **Wyłączone w konfiguracji** (5.3): 404 i stan bez zmian.

### 4.3 Liczenie pozycji w toku

- Po każdej zmianie listy aplikacja zleca silnikowi analizę każdej pozycji listy (od początkowej do ostatniej), z jedną linią i na głębokości analizy partii (`engine.analysis_depth`), tak jak pierwsza analiza w `GameAnalyser`. Wynik trafia do pamięci podręcznej silnika pod tym samym kluczem co przy analizie po partii, więc ta znajduje go bez liczenia.
- Analiza jest odroczona (`deferrable`): każda inna praca silnika w tle idzie przed nią.
- Wynik nie jest nigdzie pokazany ani odczytywany przed końcem partii.
- Przy zmianie albo porzuceniu partii liczenie jej pozycji jest przerywane.
- Druga linia pozycji, dla których klasyfikacja jej wymaga, jest liczona dopiero przy analizie po partii.

### 4.4 Po partii

Import po kliknięciu ikony (spec importu 4.2) kończy stan partii w toku, gdy numer partii jest numerem stanu, także gdy import się nie powiedzie. Analiza zaimportowanej partii działa według spec importu 4.2 pkt 7; pozycje, które policzono w trakcie, są w pamięci podręcznej.

## 5. Interfejsy

### 5.1 Trasy

| Żądanie | Działanie |
|---|---|
| `POST /api/games/in-progress` z `{"number", "moves"}` | 204 albo odmowa według 4.2 |

### 5.2 Rozszerzenie

Adresy z `matches`, selektory listy ruchów, rozpoznanie własnej partii i końca partii ustala T1 i zapisuje w 4.1 (O1-O3). Jest to jedyne miejsce, gdzie kod rozszerzenia zależy od wyglądu strony chess.com.

### 5.3 Konfiguracja

| Klucz | Znaczenie | Wartość w `config.yaml` |
|---|---|---|
| `engine.prepare_games_in_progress` | `true`: aplikacja przyjmuje ruchy partii w toku i liczy je w tle; `false`: trasa 4.2 odpowiada 404 | `true` |

### 5.4 Stan partii w toku

Stan partii w toku istnieje od pierwszego przyjętego żądania z 4.2 do: końca importu (4.4), zastąpienia inną partią albo 15 minut bez żądania z 4.2 (stała w kodzie: partia bez ruchu tak długo jest porzucona, a nie trwa). Zamknięcie aplikacji go kasuje.

## 6. Dane

- Brak nowych plików. Format plików partii bez zmian.
- Pamięć podręczna silnika bez zmian: wpisy są po pozycji, głębokości i liczbie linii i nie mówią, z której partii pochodzą.
- Logi nie zawierają ruchów ani numeru partii w toku, tylko liczbę półruchów.

## 7. Przypadki brzegowe

- Aplikacja wyłączona w trakcie partii: wysyłania kończą się niczym, a po partii import działa jak dotąd po kliknięciu ikony, tylko analiza trwa jak zawsze.
- Zamknięta karta przed końcem albo kliknięcie ikony po 15 minutach od ostatniego ruchu: stan wygasł (5.4), import działa jak dotąd, analiza liczy wszystko od nowa.
- Strona partii otwarta do oglądania cudzej partii: nic nie jest wysyłane (4.1 pkt 2).
- Dwie partie naraz (dwie karty): stan trzyma ostatnio zgłoszoną, poprzednia jest porzucana.
- Partia przerwana, bez ruchów albo z jednym: lista krótsza niż 2 półruchy nie uruchamia liczenia.
- Cofnięcie ruchu, gdy chess.com je dopuszcza: 4.2 pkt 2.
- Partia w toku, a użytkownik otwiera pasek oceny lub czat z Claude'em: działają jak zawsze, bo nic ich nie blokuje, a wyniki z 4.3 nie są im udostępniane.
- Kliknięcie ikony przed końcem partii: aplikacja odpowiada 409 (spec importu 4.2 pkt 4), stan zostaje.
- chess.com zmienia wygląd listy ruchów: skrypt nie czyta nic pewnego, więc nic nie wysyła. Partię można wysłać ikoną po końcu.

## 8. Wydajność

- Trasa 4.2: odpowiedź w ciągu 0,1 s niezależnie od liczenia (liczenie idzie w tle).
- Czas od końca partii do gotowego przeglądu przy przygotowanych pozycjach: cel najwyżej 30 s dla partii 40 ruchów na głębokości 20 (dziś ok. 2 minut i więcej). Liczbę potwierdza pomiar w S2 przed przeglądem; użytkownik decyduje po pomiarze, czy cel zostaje.
- Liczenie w tle w czasie partii nie przekracza wątków z `engine.background`.

## 9. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Trasa 4.2 przyjmuje legalną listę ruchów, odpowiada 204 bez ruchów i ocen, nie tworzy partii, pliku, zdarzenia ani wpisu w logu z ruchami; zastępuje, porzuca i wygasa według 4.2 i 5.4 |
| AC2 | Pozycje partii w toku są liczone w tle na głębokości analizy partii i po końcu partii analiza znajduje je w pamięci podręcznej; czas z rozdz. 8 |
| AC3 | Nic z liczenia z 4.3 nie jest dostępne żadną trasą, zdarzeniem ani w interfejsie przed końcem partii; po imporcie przegląd partii pokazuje analizę po partii jak zawsze |
| AC4 | Rozszerzenie wysyła tylko listę ruchów własnej, standardowej partii w toku i nic innego nie czyta; ma dokładnie uprawnienia z 4.1 pkt 5 |
| AC5 | `engine.prepare_games_in_progress: false` wyłącza trasę (404) |
| AC6 | README i `docs/guide` opisują funkcję, ryzyko z 2.1, nowy klucz konfiguracji i uprawnienia rozszerzenia |

## 10. Otwarte pytania

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Adresy stron partii w toku i selektory listy ruchów (SAN w znakach z figurkami, kolejność, zmiana po ruchu przeciwnika) | T1 |
| O2 | Jak pewnie rozpoznać, że użytkownik gra tę partię, a nie ją ogląda, bez czytania nazw graczy | T1 |
| O3 | Jak rozpoznać na stronie standardowe szachy od zwykłej pozycji (a nie Chess960 i inne warianty) | T1 |
| O4 | Czy 30 s po końcu partii jest osiągalne i ile z 2 minut zajmują pozycje, a ile druga linia, książka i klasyfikacja | T3 (pomiar), S2 |

## 11. Źródła
- [Spec importu](finished-game-import-spec.md) 4.2 (trasa importu, nieoficjalny adres chess.com: dla partii w toku zwraca 404), 4.3 (`Origin`).
- `game_analysis/analyser.py` (pierwsza analiza: jedna linia, `deferrable`), `engine.py` (pamięć podręczna po pozycji, głębokości i liczbie linii).
