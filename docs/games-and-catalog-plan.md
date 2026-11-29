---
version: 1
---

# Nowy wygląd, analiza na żywo, zbiór partii i katalog: plan

Specyfikacja: [games-and-catalog-spec.md](games-and-catalog-spec.md). Jeden epik; fale przeplatają wygląd i analizę na żywo z zapleczem zbioru partii, bo orkiestrator dociąga gałąź domyślną dopiero na końcu epiku, więc dwa równoległe epiki nie widziałyby nawzajem swojego kodu.

## Podejście

Bez nowych zależności Pythona i bez frameworka JS. Analiza na żywo używa `SimpleEngine.analysis` z python-chess (strumień `info`) i istniejącego `web/server_sent_events.py`. Klient chess.com na `httpx` jak explorer.

### Moduły ponownie użyte

| Moduł | Użycie |
|---|---|
| `engine` | proces w tle (cache, przerwanie, restart); wspólny kod startu procesu dla procesu na żywo |
| `move_quality` | `expected_score`, `move_loss`; klasyfikacja dokłada się obok |
| `explorer` | drugi zestaw parametrów (`/masters`) z tym samym odstępem między zapytaniami |
| `repertoire` | pozycje repertuaru i ruchy repertuaru (zejście z repertuaru), budowanie z wariantami z partii, klucz wariantu z `variants` |
| `assistant` | narzędzia, sesje Claude'a, strumienie odpowiedzi |
| `notation`, `json_files`, `web/server_sent_events` | SAN, zapis atomowy, SSE |

### Nowe moduły (`src/chess_analysis/`)

| Moduł | Zdolność |
|---|---|
| `live_analysis` | analiza na żywo jednej pozycji naraz na osobnym procesie, z przerywaniem i pamięcią ostatnich wyników |
| `move_classification` | kategoria ruchu z dwóch analiz, materiału i statusu książkowego (4.4) |
| `opening_book` | status książkowy ścieżki z bazy mistrzów |
| `chess_com` | klient publicznego API chess.com (archiwa miesięczne, ETag) |
| `game_collection` | zapis partii, synchronizacja z odstępami, pobieranie miesięcy |
| `game_analysis` | kolejka analizy partii, przypisanie do debiutu, klucz wariantu, zejście z repertuaru |
| `saved_lines` | zapisane linie i ich widoczność w kontekstach |
| `settings` | ostatnie ustawienia silnika |
| `catalog` | pozycja katalogowa, statystyki partii w wariantach, opisy katalogowe |
| `web/static/theme.css` | zmienne motywu |

## Przed rozpoczęciem

| Co | Kto |
|---|---|
| `LICHESS_TOKEN` jak dotąd (baza mistrzów wymaga tokenu) | gotowe |
| Sieć do api.chess.com przy nagraniu fixture (T4) i testach dymnych | agent |
| Konto chess.com z partiami w bieżącym miesiącu; jedna partia rozegrana w trakcie S6 | użytkownik |

## `TESTING.md`

Polecenia się nie zmieniają (testy procesu na żywo mają marker `engine`, reszta działa bez sieci). Zadania, które dodają wymaganie przy uruchamianiu aplikacji (sieć do chess.com dla synchronizacji), dopisują je w "Running the app".

## Fale

| Fala | Zadania | Zależności |
|---|---|---|
| 1 | T1, T2, T3, T4, T5, T6 | brak |
| 2 | T7, T8, T9, T10, T11 | T7: T1, T2, T5; T8: T2, T3, T4; T9: T1, T5; T10: T4, T6; T11: T1, T4 |
| 3 | T12, T13, T14 | T12: T3, T7; T13: T7, T8, T9, T11; T14: T7, T9, T10 |
| 4 | T15 | T13 |

## Zadania

### T1. Motyw "Klub szachowy" i układ z nawigacją (AC1, O1)

- **Cel:** `theme.css` ze zmiennymi według makiety `club-wood.html`; `app.css` tylko na zmiennych; szachownica w drewnie (styl cm-chessboard), symbole i kolory 7 kategorii jako wspólne klasy CSS; nawigacja Repertuar / Partie / Katalog z sekcją w `#`; istniejące widoki przeniesione do sekcji Repertuar w nowym rozmieszczeniu (szachownica w środku, miejsce na pasek oceny po lewej, panele boczne); puste sekcje Partie i Katalog z nagłówkiem.
- **Badanie O1 na początku:** czy usłojenie pól da się zrobić w cm-chessboard (wzór SVG albo tło pod polami). Wynik w raporcie zadania ze zrzutem; gdy się nie da, jednolite kolory i pytanie do użytkownika przez orkiestratora.
- **Poza zakresem:** pasek oceny i analiza na żywo (T7), treści sekcji Partie i Katalog.
- **Gotowe, gdy:** wszystkie przepływy ze spec nauki działają w nowym wyglądzie bez błędów w konsoli; w CSS poza `theme.css` nie ma literałów kolorów; kontrast tekstu AA sprawdzony narzędziem dla par z motywu.
- **Testy implementera:** test, że `index.html` i pliki CSS ładują się z serwera (istniejące testy tras); skrypt sprawdzający brak literałów kolorów poza `theme.css` jako test. Sprawdzenie w przeglądarce przy 1440 i 1280 px. Bez TDD: zmiana wizualna.
- **Na co patrzeć w przeglądzie:** zgodność z makietą; brak regresji funkcji (przełączanie wariantów, trening, czat); czytelność oznaczeń bez koloru.

### T2. Dwa procesy i analiza na żywo, zaplecze (AC2, AC3)

- **Cel:** konfiguracja `engine.live` i `engine.background` (zastępuje `threads`, `hash_mb`; README); `live_analysis` z przerywaniem poprzedniej analizy, głębokością bez limitu, pamięcią ostatnich wyników w sesji; `GET /api/live` (SSE `analysis`, `error`, `done`); usunięcie `POST /api/analysis`; budowanie i narzędzie Claude'a na procesie w tle z pierwszeństwem przed analizą partii (hak kolejki dla T8).
- **Poza zakresem:** zdarzenie `classification` (T12), interfejs (T7).
- **Gotowe, gdy:** strumień daje rosnące głębokości do zadanej; nowe żądanie przerywa poprzednie do 0,1 s; budowanie repertuaru w trakcie strumienia go nie zatrzymuje.
- **Testy implementera:** TDD dla zasad przerywania i "najnowsza pozycja wygrywa" na zastępczym silniku; z prawdziwym Stockfishem (marker `engine`): rosnąca głębokość, przerwanie, mat i pat bez analizy, restart po awarii jednego procesu bez wpływu na drugi; walidacja nowej konfiguracji (brak klucza, zły typ).
- **Na co patrzeć w przeglądzie:** wyścigi między przerwaniem a nowym startem; wątek i proces zamykane przy wyłączeniu; spóźnione `info` nie trafia do nowego strumienia; ocena z punktu widzenia białych.

### T3. Klasyfikacja ruchów i ruch książkowy (AC4)

- **Cel:** `move_classification` według 4.4 (strata, materiał na końcu linii z dokończeniem wymiany, dopuszczony mat, błąd przeciwnika przed ruchem, priorytety); `opening_book` (baza mistrzów przez `explorer` z drugim zestawem parametrów, wspólny odstęp zapytań, ścieżka książkowa do pierwszego ruchu spoza książki, `book_unknown`); sekcja `classification` w konfiguracji i README.
- **Poza zakresem:** podłączenie do analizy na żywo (T12) i partii (T8).
- **Gotowe, gdy:** każda reguła 4.4.3 ma przypadek testowy na swojej granicy i przypadek z wyższym priorytetem.
- **Testy implementera:** TDD, bo reguły są gęste: tabela przypadków z zastępczymi analizami (granice 0,05/0,10/0,20, przeoczenie z zyskiem materiału i z karaniem błędu, poważny błąd bez utraty materiału staje się błędem lub przeoczeniem, wymiana na granicy horyzontu, mat, czarne); `opening_book` na fixture z `/masters` i zastępczym transporcie (próg partii, przerwanie książki, brak sieci → `book_unknown`, jeden odstęp dla obu baz).
- **Na co patrzeć w przeglądzie:** perspektywa strony dla czarnych; liczenie materiału po promocji; brak zapytań do bazy mistrzów po wyjściu z książki.

### T4. Klient chess.com i zbiór partii (AC8)

- **Cel:** `chess_com` (archiwum miesiąca, `If-None-Match`, `User-Agent` z konfiguracji, 404, 429, błędy sieci); `game_collection` (pliki `games/RRRR-MM.json` i `sync.json`, duplikaty po `uuid`, tylko `rules = chess`, wynik i kolor użytkownika, pierwszy import bieżącego miesiąca, pętla synchronizacji z odstępami i poprzednim miesiącem w pierwszej dobie, "Odśwież teraz", "Pobierz miesiąc"); trasy `GET /api/games`, `GET /api/games/events`, `POST /api/games/sync`, `POST /api/games/months`, `GET /api/games/{uuid}` (bez analizy); sekcja `chess_com` w konfiguracji, README, "Running the app" w `TESTING.md` (sieć do chess.com).
- **Poza zakresem:** analiza (T8), interfejs (T11).
- **Gotowe, gdy:** na prawdziwym API pobiera bieżący miesiąc konta z konfiguracji; ponowne sprawdzenie dostaje 304.
- **Testy implementera:** fixture z prawdziwej odpowiedzi (zanonimizowana, z poleceniem nagrania); zastępczy transport i zegar: ETag/304, odstępy i powrót do krótkiego, zmiana miesiąca, 404, 429, zły kształt, duplikaty, pominięcie wariantów; filtry listy. TDD dla harmonogramu odstępów.
- **Na co patrzeć w przeglądzie:** zapytania wyłącznie szeregowe; pętla zatrzymuje się przy wyłączeniu; brak danych osobowych w `User-Agent` i logach; zapis atomowy przy równoległym "Pobierz miesiąc".

### T5. Zapisane linie i ustawienia silnika, zaplecze (AC6, AC7)

- **Cel:** `saved_lines` (tworzenie, dopisywanie ruchów, nazwa domyślna z SAN i numerami, notatka, gwiazdka, usuwanie, widoczność w kontekście debiutu i partii według 4.6 na podstawie pozycji repertuaru), `settings`; trasy z 6.1.
- **Poza zakresem:** nagrywanie w interfejsie (T9).
- **Gotowe, gdy:** linia z partii, której checkpoint leży na linii głównej wariantu, jest zwracana dla debiutu; ustawienia przeżywają restart.
- **Testy implementera:** testy tras i reguł widoczności (kontekst debiutu, partia z transpozycją do repertuaru, partia poza repertuarem), nielegalne ruchy odrzucone, kolejność (gwiazdka, data). Bez TDD.
- **Na co patrzeć w przeglądzie:** walidacja ścieżki i ruchów na serwerze; zapis po każdym ruchu bez utraty przy równoległych żądaniach.

### T6. Opisy katalogowe, zaplecze (AC13 w części)

- **Cel:** w `catalog`: pozycja katalogowa (`catalog.position_move`, walidacja zakresu w konfiguracji), magazyn opisów `catalog/{opening_id}.json` ze stanem i pozycją, której dotyczą; narzędzie `record_catalog_description` z walidacją pól; generowanie opisu (SSE) i zapis zmian użytkownika (`PUT`), potwierdzenie przy nadpisywaniu zmienionego lub zatwierdzonego; znacznik "dotyczy poprzedniej pozycji".
- **Poza zakresem:** statystyki partii (T10), widok (T14).
- **Gotowe, gdy:** z zastępczym Claude'em powstaje i zapisuje się opis z figurami; zmiana pozycji katalogowej po przebudowie daje znacznik.
- **Testy implementera:** narzędzie (pole puste, nieznane pole, poprawny opis), dokładny zbiór narzędzi przy generowaniu opisu, stany i nadpisywanie, unieważnienie; z zastępczym klientem Claude'a. Bez TDD.
- **Na co patrzeć w przeglądzie:** opis zapisuje wyłącznie narzędzie, nie parsowanie tekstu odpowiedzi; przerwany strumień nie zostawia połowicznego opisu.

### T7. Pasek oceny i analiza na żywo w interfejsie (AC3, AC7, AC14)

- **Cel:** wspólny komponent szachownicy z paskiem oceny po lewej (obracanie z szachownicą, liczba z punktu widzenia białych, wynik po macie i pacie), panel analizy (głębokość, linie, "na żywo", "bez limitu") zastępujący analizę na żądanie; ustawienia z `settings`; ukrycie w treningu do końca ćwiczenia; użyty w Repertuarze i treningu.
- **Poza zakresem:** kategorie (T12), przegląd partii (T13), katalog (T14).
- **Gotowe, gdy:** szybkie przechodzenie strzałkami pokazuje tylko wynik bieżącej pozycji; pierwszy wynik do 0,5 s; po restarcie wracają linie i głębokość.
- **Testy implementera:** testy tras dotkniętych w zadaniu; sprawdzenie w przeglądarce (szybkie zmiany, obrót, trening). Bez frameworka testów JS.
- **Na co patrzeć w przeglądzie:** zamykanie `EventSource` przy zmianie pozycji; brak migotania paska przy aktualizacjach; brak analizy w trakcie ćwiczenia.

### T8. Analiza partii w tle (AC9)

- **Cel:** `game_analysis`: kolejka (najnowsze najpierw, ustępuje budowaniu), analiza pozycji na procesie w tle, kategorie przez `move_classification` i `opening_book`, zegar `%clk`, przypisanie do debiutu, klucz wariantu (z explorera), zejście z repertuaru według 4.9.4 (przeliczane przy odczycie po przebudowie); "Analizuj ponownie"; zdarzenie `analysis_progress`; `GET /api/games/{uuid}` z analizą; liczniki kategorii na liście.
- **Poza zakresem:** interfejs (T11, T13).
- **Gotowe, gdy:** prawdziwa partia z fixture analizuje się na prawdziwym Stockfishu; czas 40-ruchowej partii zmierzony w raporcie zadania.
- **Testy implementera:** TDD dla zejścia z repertuaru (mój ruch inny, ruch przeciwnika poza repertuarem z karą i bez, transpozycja, zgodność do końca, partia poza repertuarem, debiut niezbudowany); kolejka i ustępowanie budowaniu na zastępczym silniku; przypisanie do debiutu dla obu kolorów.
- **Na co patrzeć w przeglądzie:** liczba analiz (jedna na pozycję, cache); zapis wyników bez kolizji z synchronizacją w tym samym pliku miesiąca.

### T9. Checkpoint w interfejsie (AC6)

- **Cel:** przycisk Checkpoint i Zakończ, zasady końca nagrywania z 4.6 (mat/pat/remis, cofnięcie w każdej formie, koniec ćwiczenia, zmiana kontekstu), zapis po każdym ruchu, panel Zapisane linie (nazwa, notatka, gwiazdka, usuwanie, otwarcie linii); w Repertuarze i treningu; komponent gotowy dla przeglądu partii i katalogu.
- **Poza zakresem:** kontekst partii w widoku (T13), katalog (T14).
- **Gotowe, gdy:** nagranie 4 ruchów i cofnięcie zostawia linię 3 ruchów, widoczną po przeładowaniu.
- **Testy implementera:** sprawdzenie w przeglądarce scenariuszy końca nagrywania; testy tras tylko dla zmian zaplecza. Bez frameworka testów JS.
- **Na co patrzeć w przeglądzie:** każdy sposób cofnięcia kończy nagrywanie; brak zapisu pustej linii.

### T10. Warianty z partii i statystyki katalogu (AC12, AC13 w części)

- **Cel:** budowanie repertuaru dokłada warianty z kluczy z co najmniej `catalog.min_own_games` partiami (4.13) z linią główną z partii; `schema_version` 3 repertuaru z wczytywaniem wersji 2; `GET /api/catalog/{opening_id}` z pozycją katalogową (z T6), liczbą partii i bilansem w wariancie, opisem i podpowiedzią "Przebuduj, aby dodać wariant X".
- **Poza zakresem:** widok (T14).
- **Gotowe, gdy:** na danych testowych z 3 partiami w nowym kluczu przebudowa daje 6 wariantów z oznaczeniem "z Twoich partii".
- **Testy implementera:** TDD dla reguły 4.13 (próg, remisy, klucz już wśród wybranych, linia główna z partii i przedłużenie); determinizm budowania; wczytanie repertuaru w wersji 2.
- **Na co patrzeć w przeglądzie:** budowanie bez partii daje dokładnie ten sam repertuar co dotąd; perspektywa bilansu dla czarnych.

### T11. Lista partii w interfejsie (AC8, AC10 w części)

- **Cel:** sekcja Partie: lista z filtrami, stan synchronizacji z informacją o opóźnieniu chess.com, "Odśwież teraz", "Pobierz miesiąc", aktualizacja na żywo przez `GET /api/games/events`, stan analizy i liczniki (gdy T8 jeszcze nie dał danych: "w kolejce").
- **Poza zakresem:** przegląd partii (T13).
- **Gotowe, gdy:** nowa partia z synchronizacji pojawia się na otwartej liście bez przeładowania.
- **Testy implementera:** sprawdzenie w przeglądarce na kopii `data_dir` wypełnionej partiami z fixture oraz z prawdziwą synchronizacją; testy tras filtrów są w T4. Bez frameworka testów JS.
- **Na co patrzeć w przeglądzie:** ponowne łączenie strumienia zdarzeń; brak ciągłego odpytywania z przeglądarki.

### T12. Klasyfikacja na żywo (AC5)

- **Cel:** `GET /api/live` wysyła `classification` dla ruchu prowadzącego do pozycji (doliczenie `P` do `min_depth`, przeliczanie przy pogłębianiu, ruch książkowy po odpowiedzi bazy mistrzów); oznaczenia na liście ruchów i przy polu docelowym w komponencie z T7; pamięć kategorii w sesji przeglądarki.
- **Poza zakresem:** kategorie partii z analizy w tle (T8, T13).
- **Gotowe, gdy:** oddanie hetmana daje "poważny błąd", niewzięcie wiszącej figury "przeoczenie", ruch teorii "książkowy", w do 2 s.
- **Testy implementera:** test strumienia z zastępczym silnikiem i bazą mistrzów: kolejność zdarzeń, doliczenie poprzedniej pozycji, aktualizacja kategorii; z prawdziwym Stockfishem (marker `engine`) trzy pozycje z kryterium "Gotowe, gdy".
- **Na co patrzeć w przeglądzie:** kategoria spóźnionej pozycji nie trafia do bieżącej; zapytania do bazy mistrzów nie blokują strumienia analizy.

### T13. Przegląd partii (AC10, AC6)

- **Cel:** widok partii z listy: komponent szachownicy z T7, kategorie obu stron z wyróżnieniem ruchów użytkownika, zejście z repertuaru z linią na szachownicy, "Wróć do partii", odnośnik do chess.com, "Analizuj ponownie", checkpoint i zapisane linie w kontekście partii.
- **Poza zakresem:** Claude (T15).
- **Gotowe, gdy:** prawdziwa partia repertuarowa pokazuje kategorie i zejście z repertuaru; linia nagrana w partii z pozycji repertuaru jest widoczna też w Repertuarze.
- **Testy implementera:** sprawdzenie w przeglądarce na partiach z fixture i prawdziwej; testy tras tylko dla zmian zaplecza. Bez frameworka testów JS.
- **Na co patrzeć w przeglądzie:** orientacja dla partii czarnymi; odróżnienie ruchów partii od ruchów zagranych na szachownicy.

### T14. Widok katalogu (AC13)

- **Cel:** sekcja Katalog: wybór debiutu, karty wariantów (udział, "z Twoich partii", partie i bilans, ruchy do pozycji, szachownica z obwódkami figur i komentarzami), "Opisz pozycję" / "Opisz wszystkie" ze strumieniem, edycja, dodawanie i usuwanie figur, zatwierdzanie z potwierdzeniem nadpisania, znacznik nieaktualnego opisu, otwarcie pozycji z analizą na żywo i checkpointem.
- **Poza zakresem:** zmiany reguł katalogu.
- **Gotowe, gdy:** oba debiuty pokazują karty; opis wygenerowany przez prawdziwego Claude'a rysuje obwódki; zmiana i zatwierdzenie przeżywają przeładowanie.
- **Testy implementera:** sprawdzenie w przeglądarce; testy tras tylko dla zmian zaplecza. Bez frameworka testów JS.
- **Na co patrzeć w przeglądzie:** tekst Claude'a i użytkownika wstawiany bez interpretacji HTML; obwódki na właściwych polach przy obróconej szachownicy.

### T15. Claude w przeglądzie partii (AC11)

- **Cel:** narzędzie `get_game_context` (bez nazw przeciwników), `game_id` w czacie, dokładny zbiór narzędzi z 4.12, instrukcja systemowa dla rozmowy o partii, panel czatu w przeglądzie partii z liniami na szachownicy.
- **Poza zakresem:** pamięć rozmów po restarcie.
- **Gotowe, gdy:** pytanie "gdzie przegrałem tę partię?" o prawdziwą partię wywołuje `get_game_context` i kończy się odpowiedzią po polsku z linią na szachownicy.
- **Testy implementera:** narzędzie na partii z fixture (zawartość, brak nazw, błąd bez partii), dokładny zbiór narzędzi, trasa czatu z `game_id` na zastępczym kliencie.
- **Na co patrzeć w przeglądzie:** granica uprawnień Claude'a; kontekst partii nie przecieka do rozmowy o repertuarze.

## Testy dymne

Na prawdziwym Stockfishu, explorerze, chess.com i Claude, z pustym `data_dir` na początku (repertuary budowane w S2 i S9).

| Nr | Akcja | Oczekiwany efekt |
|---|---|---|
| S1 | Start aplikacji, otwarcie strony, przejście po sekcjach | motyw "Klub szachowy" jak w makiecie, nawigacja działa i przeżywa odświeżenie, brak błędów w konsoli, start poniżej 3 s |
| S2 | Zbudowanie Caro-Kann; w trakcie budowania przeglądanie wariantu angielskiej ze strzałkami | pasek i linie aktualizują się na żywo, pierwszy wynik do 0,5 s, przy szybkich zmianach tylko bieżąca pozycja; szachownica i pasek obrócone dla Caro-Kann z liczbą z punktu widzenia białych; budowanie kończy się w budżecie ze spec nauki |
| S3 | Na szachownicy repertuaru: ruchy teorii, potem oddanie hetmana, cofnięcie, niewzięcie wiszącej figury | kolejno "książkowy", "poważny błąd", "przeoczenie", każda do 2 s |
| S4 | Checkpoint, 4 ruchy, cofnięcie; zmiana nazwy, gwiazdka; zmiana linii i głębokości; restart aplikacji | linia z 3 ruchami na górze listy; po restarcie linia, nazwa i ustawienia silnika są |
| S5 | Ćwiczenie wariantu z checkpointem | pasek i linie ukryte do końca, potem widoczne; nagrana linia ćwiczenia w Zapisanych liniach debiutu |
| S6 | Pusty zbiór: otwarcie Partii; potem użytkownik kończy partię na chess.com i czeka z otwartą listą; "Pobierz miesiąc" poprzedni | bieżący miesiąc zaimportowany i analizowany w tle (czas 40-ruchowej partii zmierzony); nowa partia pojawia się bez przeładowania, zmierzony czas od końca partii (O2); w spoczynku odpowiedzi 304; filtry działają; poprzedni miesiąc dochodzi bez duplikatów |
| S7 | Otwarcie partii repertuarowej; alternatywa na szachownicy z checkpointem; porównanie dwóch partii z Game Review chess.com (krok użytkownika) | kategorie obu stron, ruchy użytkownika wyróżnione, zejście z repertuaru z linią; alternatywa klasyfikowana na żywo; linia widoczna przy partii i w Repertuarze; ocena zgodności z chess.com rozstrzyga O3 |
| S8 | W przeglądzie partii pytanie "gdzie przegrałem tę partię?" | `get_game_context` użyte, odpowiedź po polsku z linią na szachownicy |
| S9 | Przebudowa debiutu z co najmniej 3 partiami w nowym wariancie (jeśli dane pozwalają), Katalog: "Opisz wszystkie", edycja i zatwierdzenie jednego opisu, ponowne generowanie | warianty z partii z oznaczeniem; karty z pozycją po 8 ruchu, statystykami, obwódkami figur; zmiany i zatwierdzenie po przeładowaniu; ponowne generowanie pyta o potwierdzenie |

## Ryzyka

| Ryzyko | Reakcja |
|---|---|
| Archiwum chess.com opóźnione lub niedostępne (zgłoszenia z 2025-2026) | stan synchronizacji i komunikat; brak obejść nieoficjalnymi adresami; pomiar w S6 |
| Kategorie odbiegają od chess.com (inny wzór oczekiwanych punktów) | progi w konfiguracji; porównanie w S7 |
| Usłojenie drewna niewykonalne w cm-chessboard | O1 w T1, decyzja użytkownika |
| 4 wątki na proces za mało dla analizy na żywo | wartości w konfiguracji; pomiar w S2 |
| Duża zmiana w jednym epiku | przegląd końcowy dzielony na części według `review.large_diff_lines` |
| Limit zapytań do explorera przy ruchach książkowych i kluczach wariantów | wspólny odstęp i cache; zapytania tylko do wyjścia z książki |
