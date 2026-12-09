---
version: 9
---

# Nowy wygląd, analiza na żywo, zbiór partii i katalog: specyfikacja

Rozszerza aplikację z [opening-study-spec.md](opening-study-spec.md) (dalej "spec nauki"). Pojęcia, wzory i zachowania stamtąd obowiązują, o ile ten dokument ich nie zmienia.

## 1. Cel

1. Nowocześniejszy wygląd w motywie drewna i zieleni.
2. Stockfish na żywo przy każdej szachownicy: pasek oceny, linie i klasyfikacja ruchów w stylu chess.com.
3. Zapisywanie linii rozgrywanych na szachownicy (checkpoint) i pamięć ustawień silnika.
4. Zbiór własnych partii z chess.com (konto z konfiguracji, `chess_com.username`), importowanych z jak najmniejszym opóźnieniem, z pełnym przeglądem i Claude'em.
5. Katalog debiutów: ściągawka, jak powinna wyglądać pozycja użytkownika po 7-8 ruchu w najczęstszych wariantach, z motywami oraz silnymi i słabymi figurami.

Ustalenia z rozmowy z użytkownikiem 2026-11-28/29; materiały: makiety i notatki w `D:/agent-artifacts/chess_analysis/ui-theme-planning/` (sekcja 12).

## 2. Zakres

**W zakresie:** motyw "Klub szachowy" i nowy układ z nawigacją; dwa procesy Stockfisha; analiza na żywo z paskiem oceny; klasyfikacja ruchów (7 kategorii) na szachownicy i w partiach; zapisane linie; pamięć liczby linii i głębokości; import i synchronizacja partii z chess.com; analiza partii w tle; lista i przegląd partii; Claude w przeglądzie partii; warianty z własnych partii w repertuarze; katalog z opisami Claude'a.

**Poza zakresem:** synchronizacja przy wyłączonej aplikacji; nieoficjalne adresy chess.com i logowanie do chess.com; kategorie "genialny" i "świetny"; procent dokładności partii; wykres oceny partii; warianty szachów inne niż standardowe; wiele kont; drugi motyw (zmienne CSS go umożliwiają, ale nie powstaje); obrona słowiańska i obrona przeciw Londonowi (dochodzą później samym wpisem w `openings`, bez nowego kodu).

## 3. Pojęcia

| Pojęcie | Znaczenie |
|---|---|
| Proces na żywo / proces w tle | dwa osobne procesy Stockfisha (4.2) |
| Ścieżka szachownicy | ruchy od pozycji początkowej partii do wyświetlanej pozycji; każda szachownica w aplikacji ją zna |
| Analiza na żywo | stopniowo pogłębiana analiza wyświetlanej pozycji (4.3) |
| Kategoria ruchu | jedna z: książkowy, najlepszy, dobry, niedokładność, błąd, poważny błąd, przeoczenie (4.4) |
| Ruch książkowy | ruch z bazy partii mistrzów spełniający 4.4.2 |
| Materiał strony | suma wartości jej figur (pion 1, skoczek 3, goniec 3, wieża 5, hetman 9) minus suma figur przeciwnika |
| Zapisana linia | ruchy nagrane od checkpointu (4.6) |
| Zbiór partii | partie użytkownika pobrane z chess.com (4.8) |
| Partia repertuarowa | partia przypisana do debiutu z konfiguracji (4.9.3) |
| Zejście z repertuaru | pierwszy ruch partii, który opuszcza repertuar (4.9.4) |
| Pozycja katalogowa | pozycja linii głównej wariantu po ruchu użytkownika numer `catalog.position_move` (4.13) |
| Opis katalogowy | motywy oraz silne i słabe figury pozycji katalogowej (4.14) |

## 4. Zachowanie

### 4.1 Wygląd i układ

- Motyw "Klub szachowy" według makiety `club-wood.html` (sekcja 12): ramy i panele z ciemnego drewna, środek jak zielone sukno, szachownica bukszpan/palisander w drewnianej ramie, jasne karty dla list i linii, mosiężne akcenty stanów aktywnych, nowoczesna czcionka bezszeryfowa.
- Wszystkie kolory, cienie i tekstury pochodzą z jednego zestawu zmiennych CSS w jednym pliku motywu; reszta CSS używa tylko zmiennych. Drugi motyw to drugi zestaw wartości.
- Kontrast tekstu co najmniej WCAG AA (4,5:1; duży tekst 3:1).
- Górna nawigacja: **Repertuar**, **Partie**, **Katalog**. Wybrana sekcja jest w adresie (fragment `#`), więc odświeżenie strony do niej wraca.
- Repertuar, trening, czat, wyjaśnienia i eksport zachowują funkcje ze spec nauki; zmienia się ich wygląd i rozmieszczenie.
- Każda kategoria ruchu ma własny kolor **i** symbol, odróżnialne bez koloru: książkowy 📖 (lub ikona książki), najlepszy ★, dobry ✓, niedokładność ?!, błąd ?, poważny błąd ??, przeoczenie (przekreślone oko). Legenda jest dostępna przy liście ruchów.
- Układ działa od szerokości 1280 px; przy 1440×900 szachownica ma około 560 px.

### 4.2 Dwa procesy Stockfisha

- **Proces na żywo** obsługuje wyłącznie analizę na żywo (4.3) i klasyfikację na szachownicy (4.5).
- **Proces w tle** obsługuje budowanie repertuaru, narzędzie `analyze_position` Claude'a i analizę partii (4.9). Kolejność: zapytanie budowania lub Claude'a ma pierwszeństwo przed kolejną pozycją analizy partii; analiza partii czeka, dopóki trwa budowanie.
- Każdy proces ma własne `threads` i `hash_mb` z konfiguracji. Oba startują przy pierwszym użyciu; awaria jednego nie zatrzymuje drugiego, a następne użycie uruchamia go ponownie (jak w spec nauki, rozdz. 5).

### 4.3 Analiza na żywo i pasek oceny

- Dotyczy każdej szachownicy: repertuar, trening, przegląd partii, katalog.
- Po każdej zmianie wyświetlanej pozycji proces na żywo przerywa poprzednią analizę i zaczyna nową. Wynik jest wysyłany do strony w trakcie, coraz głębiej, aż do wybranej głębokości (8-30) albo bez limitu, czyli do zmiany pozycji lub wyłączenia analizy.
- Panel analizy: ocena, osiągnięta głębokość, wybrana liczba linii (1-10) w SAN z oceną każdej, przełącznik "na żywo". Analiza jest domyślnie włączona. Wyłączona: brak analizy i klasyfikacji nowych ruchów, pasek i panel pokazują "analiza wyłączona".
- **Pasek oceny** stoi po lewej stronie szachownicy, na jej wysokości. Podział białe/czarne wynika z oczekiwanego wyniku białych `E` (spec nauki, rozdz. 3). Obraca się razem z szachownicą: kolor na dole szachownicy jest na dole paska. Liczba jest zawsze z punktu widzenia białych, jak na chess.com: `+0,8`, `-1,5`, `M3`, `-M2`; po macie na szachownicy `1-0` albo `0-1`, po pacie `½-½`.
- Spóźniony wynik poprzedniej pozycji nigdy nie trafia na pasek ani do panelu.
- Pozycja odwiedzona ponownie w tej samej sesji serwera od razu pokazuje ostatni najgłębszy wynik dla tej liczby linii, a analiza toczy się dalej od nowa.
- Analiza na żywo nie zapisuje cache na dysku.
- Strategia w treningu: 4.16.

Zastępuje to analizę na żądanie ze spec nauki 4.6 (przycisk analizy i `POST /api/analysis`). Granie dowolnych ruchów z wyświetlanej pozycji i "Wróć do wariantu" zostają.

### 4.4 Klasyfikacja ruchów

Ruch `m` strony `s` z pozycji `P` do pozycji `P'`. Dane: analiza `A(P)` i analiza `A(P')` (pierwsza linia każdej), ścieżka szachownicy do `P`.

#### 4.4.1 Wielkości

- `strata = max(0, E(A(P), s) - E(A(P'), s))`, z `E` ze spec nauki (rozdz. 3), z punktu widzenia `s`.
- **Materiał na końcu linii:** linię obcina się do `classification.material_horizon_plies` półruchów; gdy ostatni zachowany półruch jest biciem, a następny półruch linii też jest biciem, dołącza się go i powtarza to, dopóki trwa wymiana. Materiał liczy się w pozycji po obciętej linii.
- `zysk_najlepszej` = materiał `s` na końcu linii `A(P)` od `P` minus materiał `s` w `P`.
- `utrata_własna` = materiał `s` w `P` minus materiał `s` na końcu linii złożonej z `m` i linii `A(P')`, liczonej od `P`.
- **Dopuszczony mat:** `A(P')` to mat dla przeciwnika `s`, a `A(P)` nie był matem przeciwko `s`.
- **Błąd przeciwnika przed `m`:** ruch przeciwnika prowadzący do `P` ma `strata > classification.inaccuracy_max_loss` (czyli co najmniej błąd), liczoną tą samą metodą (z `A` pozycji przed nim i `A(P)`), gdy ta analiza jest dostępna; inaczej warunek nie jest spełniony.

#### 4.4.2 Ruch książkowy

`m` jest książkowy, gdy wszystkie wcześniejsze ruchy ścieżki od pozycji początkowej są książkowe, a w bazie partii mistrzów Lichess (`/masters`) ruch `m` w pozycji `P` ma co najmniej `classification.book_min_games` partii. Po pierwszym ruchu nieksiążkowym w ścieżce żaden następny nie jest książkowy, także po powrocie do znanej pozycji. Gdy baza mistrzów jest niedostępna (brak sieci, błąd), ruch jest klasyfikowany bez kategorii książkowej, a wynik ma znacznik "bez danych o teorii".

#### 4.4.3 Kategoria

Pierwsza spełniona reguła wygrywa:

| Kolejność | Kategoria | Warunek |
|---|---|---|
| 1 | książkowy | 4.4.2 |
| 2 | najlepszy | `m` jest pierwszym ruchem linii `A(P)` |
| 3 | poważny błąd | `strata > classification.mistake_max_loss` (0,20) **i** (`utrata_własna >= classification.material_loss_points` **albo** dopuszczony mat) |
| 4 | przeoczenie | `strata > classification.inaccuracy_max_loss` (0,10), `utrata_własna < classification.material_loss_points` **i** (`zysk_najlepszej >= classification.miss_material_gain` **albo** błąd przeciwnika przed `m`) |
| 5 | błąd | `strata > classification.inaccuracy_max_loss` (0,10) |
| 6 | niedokładność | `strata > classification.good_max_loss` (0,05) |
| 7 | dobry | pozostałe |

Uzasadnienie: progi straty (0,05 / 0,10 / 0,20) pochodzą z chess.com, który publikuje je dla "oczekiwanych punktów", ale nie publikuje wzoru przeliczenia oceny na punkty; aplikacja używa wzoru Lichess, który już ma. "Dobry" obejmuje "Excellent" i "Good" z chess.com. Przeoczenie ("Miss" na chess.com) to niewykorzystana okazja do zysku materiału lub ukarania błędu przeciwnika, bez utraty własnego materiału. Utrata materiału liczy się od `classification.material_loss_points` (2): spośród prawie równych linii wielowątkowy silnik może za każdym razem podać inną, a część z nich przy obcięciu ma o piona mniej (gambit, odbicie po cichym ruchu), więc przy progu 1 ten sam ruch bywał raz przeoczeniem, a raz poważnym błędem. Dlatego `utrata_własna` mniejsza niż próg nie czyni ruchu poważnym błędem i nie wyklucza przeoczenia, także gdy pion ginie naprawdę. Wszystkie progi są w konfiguracji.

Ruchy obu stron są klasyfikowane.

### 4.5 Klasyfikacja na szachownicy

- Dla wyświetlanej pozycji klasyfikowany jest ruch, który do niej prowadzi (zrobiony na szachownicy albo przejście po linii).
- Kategoria pojawia się przy ruchu na liście ruchów i przy polu docelowym na szachownicy, gdy `A(P)` i `A(P')` osiągnęły co najmniej `classification.min_depth`. Gdy `A(P)` nie ma tej głębokości (użytkownik ruszył szybko), proces na żywo najpierw dolicza `P` do `classification.min_depth`, potem analizuje `P'`.
- Kategoria jest przeliczana, gdy analiza `P'` się pogłębia; obowiązuje wynik z chwili zatrzymania analizy. Ruch książkowy dostaje kategorię po odpowiedzi bazy mistrzów (do około `explorer.request_interval_seconds`, pozycje z cache od razu).
- Kategorie policzone w sesji przeglądarki zostają przy ruchach, gdy użytkownik przechodzi w przód i w tył.

### 4.6 Zapisane linie (checkpoint)

- Przycisk **Checkpoint** przy każdej szachownicy, także w treningu, zaczyna nagrywanie od wyświetlanej pozycji. Widać, że nagrywanie trwa i ile ruchów ma linia.
- Nagrywany jest każdy następny ruch na szachownicy. W treningu nagrywane są ruchy przyjęte przez ćwiczenie (poprawne ruchy użytkownika i odpowiedzi aplikacji).
- Nagrywanie kończy się: matem, patem albo remisem z zasad; cofnięciem ruchu (przycisk "Wstecz", strzałka w lewo, kliknięcie wcześniejszego ruchu na liście); przejściem bez cofania (niżej); przyciskiem **Zakończ**; końcem ćwiczenia; zmianą wariantu, partii lub sekcji.
- Linia zawiera ruchy do chwili zakończenia. Ruchy usuwa z niej tylko cofnięcie: cofnięty ruch do niej nie wchodzi, a linia, w której cofnięto wszystkie ruchy, znika.
- Przejście bez cofania kończy nagrywanie i zachowuje linię, także gdy szachownica opuszcza przy nim nagrane ruchy: przyciski "Początek", "Wróć do wariantu" i "Wróć do partii"; "Pozycja docelowa" użyta spoza wariantu (działa jak "Wróć do wariantu"); kliknięcie na liście ruchu, który prowadzi inną drogą niż nagrywana. "Pozycja docelowa" użyta na linii głównej gra jej ruchy, więc są nagrywane.
- Linia zapisuje się na serwerze po każdym nagranym ruchu, bez potwierdzania. Linia bez ruchów nie jest zapisywana.
- Zapisana linia ma: ścieżkę do pozycji checkpointu, ruchy, nazwę (domyślnie SAN pierwszych ruchów z numerami, np. "8.Bd3 Bxd3 9.Qxd3…"), notatkę, gwiazdkę, kontekst (debiut albo partia) i datę.
- Panel **Zapisane linie** pokazuje linie bieżącego kontekstu: gwiazdkowane na górze, potem od najnowszej. Nazwę i notatkę można zmienić, gwiazdkę przełączyć, linię usunąć. Kliknięcie ustawia szachownicę na pozycji checkpointu z linią do przechodzenia ruch po ruchu (z analizą na żywo).
- Kontekst debiutu obejmuje repertuar, trening i katalog tego debiutu. Linia nagrana w partii jest widoczna przy tej partii, a także w debiucie, gdy pozycja checkpointu (pierwsze cztery pola FEN) leży na linii głównej wariantu tego debiutu albo ma zapisany wybór użytkownika.

### 4.7 Ustawienia silnika

Ostatnio wybrana liczba linii i głębokość (w tym "bez limitu") zapisują się na serwerze przy każdej zmianie i wracają po ponownym uruchomieniu. Bez historii. Przy pierwszym uruchomieniu obowiązują `engine.analysis_lines` i `engine.analysis_depth`.

### 4.8 Zbiór partii: import i synchronizacja

- Źródło: publiczne API chess.com (`/pub/player/{użytkownik}/games/{RRRR}/{MM}`), zapytania po jednym, nagłówek `User-Agent` z konfiguracji. Bez nieoficjalnych adresów.
- Pierwsze uruchomienie z pustym zbiorem pobiera bieżący miesiąc (UTC). Zbiór tylko rośnie; partie się nie powtarzają (klucz: `uuid`).
- Przycisk **Pobierz miesiąc** (wybór miesiąca i roku) dociąga dowolny wcześniejszy miesiąc.
- Do zbioru trafiają partie z `rules = chess`; pozostałe są pomijane.
- Gdy aplikacja działa, bieżący miesiąc jest sprawdzany co `chess_com.poll_seconds` z nagłówkiem `If-None-Match` (odpowiedź 304 to brak zmian). Po `chess_com.idle_after_minutes` bez nowej partii odstęp rośnie do `chess_com.idle_poll_seconds`. Nowa partia albo przycisk **Odśwież teraz** przywraca krótki odstęp. Przez pierwszą dobę miesiąca (UTC) sprawdzany jest też poprzedni miesiąc.
- Lista partii pokazuje stan synchronizacji: czas ostatniego sprawdzenia, wynik (nowe partie, brak zmian, błąd) i informację, że chess.com udostępnia partię zwykle od kilkudziesięciu sekund do kilku minut po jej zakończeniu, czasem później.
- Nowa partia pojawia się na otwartej liście bez przeładowania strony.

### 4.9 Analiza partii w tle

1. Każda nowa partia trafia do kolejki; najnowsze najpierw. Proces w tle analizuje każdą pozycję partii z jedną linią na głębokości `games.analysis_depth`, z cache silnika na dysku.
2. Wynik: kategoria (4.4) i strata każdego ruchu obu stron, czas z zegara (`%clk`) każdego ruchu, ocena każdej pozycji. Przycisk **Analizuj ponownie** powtarza analizę partii (np. po zmianie progów lub braku danych o teorii).
3. **Przypisanie do debiutu:** partia jest repertuarowa, gdy kolor użytkownika i pierwsze ruchy partii odpowiadają debiutowi z konfiguracji (`color` i `moves`). Pozostałe mają etykietę "poza repertuarem": są analizowane, ale nie mają zejścia z repertuaru i nie wchodzą do katalogu.
4. **Zejście z repertuaru** (partia repertuarowa, zbudowany repertuar). Pozycje repertuaru: pozycje linii głównych wariantów i pozycje z zapisanym wyborem (pierwsze cztery pola FEN, więc transpozycje się liczą). Idąc od pierwszego ruchu:
   - ruch użytkownika w pozycji repertuaru inny niż ruch repertuaru (spec nauki 4.1, 4.5): "Zszedłeś z repertuaru: zagrałeś X, repertuar Y";
   - ruch przeciwnika z pozycji repertuaru prowadzący poza pozycje repertuaru: "Przeciwnik zszedł z repertuaru"; gdy ten ruch jest na liście błędów przeciwnika wariantu, pokazana jest linia karząca, w przeciwnym razie najlepsza odpowiedź z analizy partii;
   - gdy partia nie opuszcza repertuaru do końca jego linii: "Zgodnie z repertuarem do ruchu N".
5. **Wariant partii:** klucz wariantu (spec nauki 4.2 pkt 3-4) liczony z pozycji partii do ruchu `repertoire.split_move`, z nazwami z explorera (cache, a brakujące pozycje są pobierane). Używany przez katalog (4.13). Z kluczem zapisuje się `split_move`, z którym powstał. Po zmianie `repertoire.split_move` aplikacja przy starcie usuwa klucze policzone z inną wartością i liczy je od nowa, przed analizą partii z kolejki, bez **Analizuj ponownie** i bez powtarzania analizy silnika. Partia bez nowego klucza (jeszcze niepoliczonego albo przy błędzie explorera) nie liczy się w katalogu ani w przebudowie; po błędzie aplikacja szuka klucza ponownie po następnym uruchomieniu.
6. Zmiana repertuaru (przebudowa) przelicza zejście z repertuaru przy następnym otwarciu partii; analiza silnika się nie powtarza.

### 4.10 Lista partii

- Sekcja **Partie**: partie od najnowszej. Każda: data, przeciwnik z rankingiem, kolor użytkownika, wynik, tempo, debiut z konfiguracji albo "poza repertuarem", liczba przeoczeń, błędów i poważnych błędów użytkownika, stan analizy (w kolejce, w toku, gotowa, błąd).
- Filtry: tempo (bullet, blitz, rapid, daily), kolor, wynik, debiut (w tym "poza repertuarem"). Filtry łączą się.
- Przyciski: **Odśwież teraz**, **Pobierz miesiąc**.

### 4.11 Przegląd partii

- Szachownica od strony koloru użytkownika, pasek oceny i analiza na żywo (4.3), przechodzenie po ruchach (przyciski, strzałki, kliknięcie ruchu).
- Lista ruchów z kategoriami obu stron; ruchy użytkownika wyróżnione. Przy ruchu z zegarem lista pokazuje czas, który został graczowi po ruchu, i czas ruchu (`spent`): `9:42 · 12 s`; zegar jako `m:ss` (`h:mm:ss` od godziny, pełne sekundy bez zaokrąglania w górę), czas ruchu w zaokrągleniu do sekundy: `12 s`, od minuty `1:05`. Ruch bez zegara nic nie dopisuje, a ruch z zegarem bez `spent` pokazuje sam zegar. Kategorie partii pochodzą z analizy w tle (4.9). Ruchy zagrane na szachownicy poza partią są klasyfikowane na żywo (4.5); "Wróć do partii" wraca do jej przebiegu.
- Dwa zegary przy szachownicy (nad nią i pod nią, w szerokości jej ramki; zegar koloru użytkownika na dole, więc przy odwróconej szachownicy zamieniają się miejscami) pokazują czas każdego gracza w oglądanej pozycji: `clock` jego ostatniego ruchu do oglądanej pozycji włącznie, w formacie listy ruchów; przed pierwszym ruchem gracza, także w pozycji początkowej, czas początkowy z `time_control` (`600` i `600+5` dają `10:00`). Zegary nie tykają. Zegar jest ukryty, gdy jego czasu nie można podać: oba przy partii bez zegarów i w pozycji spoza partii (ruchy zagrane na szachownicy, linia pokazana przez Claude'a), a czas początkowy także przy tempie dziennym (`1/86400` to sekundy na ruch, nie na partię).
- Dane przeglądu dają każdemu ruchowi `spent`: sekundy namysłu gracza, liczone przy odczycie (bez zmian w analizie i zapisanych danych) ze wzoru: poprzedni zegar tego samego gracza - zegar po ruchu + przyrost z `time_control` (chess.com: `600`, `600+5`; dla dziennego `1/86400` i dla tempa bez przyrostu przyrost 0), nie mniej niż 0. Pierwszy ruch każdego gracza ma 0. `spent` jest puste (null), gdy ruch nie ma zegara, gdy nie ma go poprzedni ruch gracza albo gdy `time_control` jest nieczytelny (przyrostu się nie zgaduje; pierwsze ruchy graczy zostają wtedy przy 0).
- Wykres czasu na ruch (karta pod listą ruchów): oś X to numer ruchu, oś Y sekundy namysłu (`spent`) w skali pierwiastkowej (oś kończy się na najbliższej z wartości 5, 10, 30, 60, 120, 300, 600, 1800, 3600 s, od godziny na pełnej godzinie, więc długi ruch nie spłaszcza reszty, a każdy ruch jest widoczny). Dwie serie, ruchy użytkownika (kropki) i przeciwnika (romby), każda z linią. Ruch bez `spent` nie ma punktu; gdy żaden ruch nie ma `spent`, karta jest ukryta. Punkt ruchu pokazanego na szachownicy jest wyróżniony (poza partią żaden). Najechanie lub fokus na punkt podpisuje ruch, jego stronę, czas ruchu i zegar pod wykresem (`2.Nf3 · Ty · 10 s · zostało 9:45`). Punkt jest przyciskiem (klik, Enter, spacja) przechodzącym do tego ruchu jak ruch z listy; jego nazwa dla czytnika ekranu to `2.Nf3, Ty, ruch 10 s`.
- Zejście z repertuaru (4.9.4) jest zaznaczone na liście ruchów i opisane obok szachownicy; jego linia karząca lub najlepsza odpowiedź może trafić na szachownicę jak linie Claude'a.
- Odnośnik do partii na chess.com.
- Checkpoint i zapisane linie w kontekście partii (4.6).
- Czat z Claude'em (4.12).

### 4.12 Claude w przeglądzie partii

- Czat działa jak w spec nauki 4.7. W przeglądzie partii wiadomość niesie identyfikator partii i wyświetlaną pozycję.
- Nowe narzędzie `get_game_context` zwraca: kolory i rankingi graczy, tempo, wynik, ruchy w SAN z kategoriami, stratą i czasem z zegara, bieżący ruch, debiut, zejście z repertuaru. Bez nazw przeciwników.
- Zestaw narzędzi Claude'a to dokładnie: `get_study_context`, `get_game_context`, `analyze_position`, `opening_statistics`, `show_line` (oraz `record_catalog_description` tylko przy generowaniu opisu katalogowego, 4.14).

### 4.13 Katalog: warianty z moich partii

Zmiana budowania repertuaru (spec nauki 4.2):

- Po wyborze `variant_count` wariantów z explorera do repertuaru dochodzi każdy klucz wariantu (4.9.5), który ma w zbiorze co najmniej `catalog.min_own_games` partii repertuarowych tego debiutu, a nie jest wśród wybranych. Ma oznaczenie "z Twoich partii".
- Linia główna takiego wariantu: od pozycji wyjściowej przeciwnik gra najczęstszy ruch przeciwników w partiach z tym kluczem (remis: alfabetycznie UCI), użytkownik ruch według spec nauki 4.1, do ruchu `split_move`; dalej przedłużenie jak w spec nauki 4.2 pkt 6.
- Błędy przeciwnika, wyjaśnienia i ćwiczenie działają dla tych wariantów jak dla pozostałych.
- Gdy klucz osiągnie próg po ostatnim budowaniu, katalog pokazuje "Przebuduj, aby dodać wariant X (N partii)".

### 4.14 Katalog: widok i opisy

- Sekcja **Katalog**: wybór debiutu, karta każdego wariantu z: nazwą, udziałem, oznaczeniem "z Twoich partii", liczbą partii użytkownika w wariancie i bilansem (wygrane-remisy-porażki), ruchami do pozycji katalogowej, szachownicą z pozycją katalogową i opisem katalogowym.
- Pozycja katalogowa: po ruchu użytkownika numer `catalog.position_move` linii głównej; gdy linia jest krótsza, jej ostatnia pozycja.
- Opis katalogowy: lista motywów (krótkie zdania) i lista figur, każda z polem, rodzajem (silna/słaba) i krótkim komentarzem; dotyczy figur obu kolorów. Na szachownicy silne figury mają zieloną obwódkę, słabe czerwoną; komentarz po najechaniu i na liście.
- Opis generuje Claude przyciskiem **Opisz pozycję** (dla jednego wariantu) albo **Opisz wszystkie** (kolejno, bez opisu). Claude zapisuje opis wyłącznie narzędziem `record_catalog_description`, podając kolor każdej figury; narzędzie odrzuca pole bez figury i figurę o złym kolorze (innym niż kolor figury stojącej na tym polu pozycji katalogowej), a odrzucenie wraca do Claude'a jako błąd narzędzia.
- Użytkownik może zmienić tekst motywów i komentarzy, usunąć wpis, dodać figurę wskazaną polem i rodzajem (jej kolor wynika z figury stojącej na tym polu, więc użytkownik go nie podaje, a opis go nie zapisuje), oraz oznaczyć opis jako **zatwierdzony**. Stan opisu: wygenerowany, zmieniony, zatwierdzony.
- Ponowne generowanie zmienionego lub zatwierdzonego opisu wymaga potwierdzenia.
- Gdy po przebudowie pozycja katalogowa wariantu się zmieni, opis zostaje, ale ma znacznik "dotyczy poprzedniej pozycji" i figury nie są rysowane.
- Z karty można otworzyć pozycję na szachownicy z analizą na żywo i checkpointem.

### 4.15 Debiuty w przyszłości

Nowy debiut, np. obrona słowiańska albo obrona czarnymi przeciw Londonowi (`d4 d5 Bf4`, `color: black`), to wpis w `openings`. Repertuar, trening, katalog, przypisanie partii i zejście z repertuaru działają dla niego bez zmian w kodzie.

### 4.16 Trening

- Pasek oceny, linie silnika i klasyfikacja są w trakcie ćwiczenia ukryte, a proces na żywo nie liczy. Po zakończeniu ćwiczenia pojawiają się dla pozycji docelowej, z możliwością przejścia po ruchach ćwiczenia.
- Checkpoint działa jak w 4.6.

## 5. Przypadki brzegowe

| Sytuacja | Zachowanie |
|---|---|
| Brak sieci lub chess.com niedostępne (błąd sieci, 5xx) | zbiór działa z partiami na dysku; stan synchronizacji pokazuje błąd i czas następnej próby; kolejna próba według odstępu |
| chess.com 404 dla bieżącego miesiąca | brak partii w tym miesiącu, bez błędu |
| chess.com 429 | przerwa 60 s, potem zwykły odstęp |
| Nieznany użytkownik chess.com (404 na liście archiwów przy starcie synchronizacji) | stan synchronizacji podaje nazwę z konfiguracji; reszta aplikacji działa |
| Odpowiedź chess.com o nieoczekiwanym kształcie | partia lub miesiąc pominięty z wpisem w logu i błędem w stanie synchronizacji; reszta się zapisuje |
| Partia z niestandardowej pozycji początkowej lub `rules` inne niż `chess` | pomijana |
| Partia przerwana po 0-1 ruchach | w zbiorze, bez analizy i bez zejścia z repertuaru |
| Pozycja bez legalnych ruchów na szachownicy | pasek pokazuje wynik partii, analiza się nie zaczyna |
| Szybkie zmiany pozycji | liczy się tylko ostatnia; poprzednie analizy przerwane |
| Budowanie w trakcie analizy na żywo | analiza na żywo działa bez przerwy (osobny proces) |
| Awaria procesu na żywo | panel pokazuje błąd; następna zmiana pozycji uruchamia proces ponownie; proces w tle działa dalej |
| Baza mistrzów niedostępna | 4.4.2: bez kategorii książkowej, znacznik "bez danych o teorii" |
| Debiut niezbudowany | partie przypisane do debiutu, ale bez zejścia z repertuaru; katalog pokazuje przycisk budowania |
| Opis katalogowy: Claude niedostępny | komunikat jak w spec nauki 4.7; zapisane opisy widoczne |
| Plik danych wprowadzony przez ten dokument (6.3: `games/RRRR-MM.json`, `games/sync.json`, `saved-lines.json`, `settings.json`, `catalog/{opening_id}.json`) z nieznaną `schema_version` | aplikacja nie startuje i podaje plik. Reguła nie obejmuje plików ze spec nauki: plik repertuaru opisuje wiersz niżej, pozostałe zachowują dotychczasowe zachowanie |
| Plik repertuaru z nieznaną `schema_version` | wyjątek, choć plik jest w tabeli 6.3: repertuar można zbudować ponownie, więc aplikacja startuje, wpis w logu podaje plik, debiut liczy się jako niezbudowany, a następne budowanie zastępuje plik |

## 6. Interfejsy

### 6.1 HTTP (nowe i zmienione)

| Metoda i ścieżka | Działanie |
|---|---|
| `GET /api/live` (`moves` UCI od pozycji początkowej, `lines`, `depth` lub `0` = bez limitu) | analiza na żywo, SSE: `analysis` (`fen`, `depth`, `score`, `lines`), `classification` (`ply`, `category`, `loss`, `book_unknown`), `error`, `done`; zamknięcie połączenia lub nowe żądanie przerywa analizę |
| `POST /api/analysis` | usunięte (zastąpione przez `/api/live`) |
| `GET /api/settings/engine`, `PUT /api/settings/engine` (`lines`, `depth`) | ostatnie ustawienia silnika |
| `GET /api/saved-lines` (`opening_id` albo `game_id`) | zapisane linie kontekstu (4.6) |
| `POST /api/saved-lines` (`context`, `path`, `moves`) | nowa linia, zwraca `id` |
| `PATCH /api/saved-lines/{id}` (`moves`, `name`, `note`, `starred`) | zmiana linii |
| `DELETE /api/saved-lines/{id}` | usunięcie |
| `GET /api/games` (filtry: `time_class`, `color`, `result`, `opening_id` lub `none`) | lista partii i stan synchronizacji |
| `GET /api/games/events` | SSE: `game_added`, `analysis_progress`, `sync_status` |
| `POST /api/games/sync` | "Odśwież teraz" |
| `POST /api/games/months` (`year`, `month`) | "Pobierz miesiąc" |
| `GET /api/games/{uuid}` | partia z analizą, kategoriami i zejściem z repertuaru |
| `POST /api/games/{uuid}/analysis` | "Analizuj ponownie" |
| `POST /api/chat` (dodatkowo `game_id` opcjonalnie) | czat jak w spec nauki, z kontekstem partii. Rozmowa o repertuarze (pytania bez `game_id`) i rozmowa o partii są osobne. Rozmowa o partiach jest jedna naraz: pytanie o inną partię zaczyna ją od nowa |
| `DELETE /api/chat` (`game_id` opcjonalnie) | nowa rozmowa: z `game_id` kończy rozmowę o partii (jedyną; wartość nie jest sprawdzana), bez niego rozmowę o repertuarze; druga rozmowa zostaje |
| `GET /api/catalog/{opening_id}` | warianty katalogu z pozycją katalogową, statystykami partii i opisem |
| `POST /api/catalog/{opening_id}/variants/{variant_id}/description` (`regenerate`) | generowanie opisu (SSE jak czat) |
| `PUT /api/catalog/{opening_id}/variants/{variant_id}/description` (`motifs`, `pieces`, `approved`) | zapis zmian użytkownika |

### 6.2 Narzędzia Claude'a (nowe)

| Narzędzie | Wejście | Wynik |
|---|---|---|
| `get_game_context` | brak | 4.12; błąd, gdy rozmowa nie dotyczy partii |
| `record_catalog_description` | `motifs` (lista tekstów), `pieces` (lista: `square`, `color` = `white`/`black`, `kind` = `strong`/`weak`, `note`) | zapis opisu (bez kolorów figur) albo błąd walidacji (pole puste, nieznane pole, kolor inny niż figury na tym polu) |

### 6.3 Pliki danych (w `data_dir`, JSON z `schema_version`, zapis atomowy)

| Plik | Zawartość |
|---|---|
| `games/RRRR-MM.json` | partie miesiąca: `uuid`, `url`, `end_time`, `time_class`, `time_control`, `rated`, gracze (`username`, `rating`, `result`), kolor użytkownika, wynik dla użytkownika, PGN, debiut, klucz wariantu i `split_move`, z którym powstał, analiza (stan, głębokość, ruchy z kategorią, stratą i zegarem, oceny pozycji, `book_unknown`) |
| `games/sync.json` | ETag i czas ostatniego sprawdzenia każdego miesiąca, ostatni wynik |
| `saved-lines.json` | zapisane linie (4.6) |
| `settings.json` | ostatnie ustawienia silnika (4.7) |
| `catalog/{opening_id}.json` | opisy katalogowe wariantów z pozycją, której dotyczą, i stanem |
| repertuar | `schema_version` 3: warianty mogą mieć oznaczenie "z Twoich partii"; wersja 2 wczytuje się bez tego oznaczenia; nieznana wersja nie zatrzymuje startu (rozdz. 5) |

## 7. Konfiguracja i sekrety

Nowe i zmienione klucze `config.yaml` (kod nie ma wartości domyślnych):

| Klucz | Wartość startowa | Kto zmienia i kiedy |
|---|---|---|
| `engine.live.threads`, `engine.live.hash_mb` | 4, 512 | użytkownik, zależnie od komputera (zastępują `engine.threads`, `engine.hash_mb`) |
| `engine.background.threads`, `engine.background.hash_mb` | 4, 512 | jw. |
| `classification.good_max_loss` | 0.05 | użytkownik stroi kategorie |
| `classification.inaccuracy_max_loss` | 0.10 | jw. |
| `classification.mistake_max_loss` | 0.20 | jw. |
| `classification.material_loss_points` | 2 | jw. |
| `classification.miss_material_gain` | 3 | jw. |
| `classification.material_horizon_plies` | 6 | jw. |
| `classification.min_depth` | 14 | jw. |
| `classification.book_min_games` | 20 | jw. |
| `chess_com.username` | nazwa konta użytkownika | użytkownik |
| `chess_com.user_agent` | ogólna nazwa narzędzia (bez danych osobowych; użytkownik może dopisać kontakt) | użytkownik |
| `chess_com.poll_seconds` | 20 | użytkownik |
| `chess_com.idle_poll_seconds` | 60 | użytkownik |
| `chess_com.idle_after_minutes` | 30 | użytkownik |
| `games.analysis_depth` | 16 | użytkownik |
| `catalog.position_move` | 8 | użytkownik (musi być między `repertoire.min_move` a `repertoire.target_move`) |
| `catalog.min_own_games` | 3 | użytkownik |

Adres bazy mistrzów to `explorer.url` ze ścieżką `/masters`; zapytania do obu baz explorera dzielą jeden odstęp `explorer.request_interval_seconds` i ten sam token. chess.com nie wymaga sekretu.

## 8. Wymagania niefunkcjonalne

- Wszystko ze spec nauki rozdz. 8, w tym start poniżej 3 s (procesy silnika startują przy pierwszym użyciu, synchronizacja po starcie serwera).
- Analiza na żywo: pierwszy wynik na pasku do 0,5 s po zmianie pozycji, gdy proces na żywo już działa (cel nie obejmuje analizy, która go dopiero uruchamia: przy pierwszym użyciu i po awarii, 4.2); aktualizacje najwyżej 5 razy na sekundę; poprzednia analiza przerwana do 0,1 s po zmianie.
- Klasyfikacja na szachownicy: do 2 s po ruchu przy `min_depth` 14 (pozycja z cache explorera).
- Analiza partii 40-ruchowej na głębokości 16 z 4 wątkami: cel do 90 s (do potwierdzenia pomiarem).
- Nowa partia widoczna na liście po tym, jak chess.com ją udostępni w archiwum, najpóźniej po: `chess_com.poll_seconds` + 5 s w stanie aktywnym (krótki odstęp, 4.8) i `chess_com.idle_poll_seconds` + 5 s w stanie bezczynności (po `chess_com.idle_after_minutes` bez nowej partii, 4.8).
- Synchronizacja w spoczynku (bez nowych partii): jedno zapytanie co `chess_com.poll_seconds` w stanie aktywnym i co `chess_com.idle_poll_seconds` w stanie bezczynności, większość z odpowiedzią 304; przez pierwszą dobę miesiąca (UTC) w każdym takim odstępie dochodzi zapytanie o poprzedni miesiąc (4.8).
- Interfejs: bez frameworka i budowania; tekstury drewna i sukna w CSS lub lokalnych plikach SVG, bez zasobów z sieci.

## 9. Dane testowe

- Odpowiedź archiwum chess.com zapisana z prawdziwego API, zanonimizowana (nazwy przeciwników zastąpione), w `tests/fixtures/chess_com/`, z poleceniem ją odtwarzającym; odpowiedź z bazy mistrzów analogicznie w `tests/fixtures/explorer/`.
- Klasyfikacja: tabela przypadków budowana w teście, z zastępczymi analizami (ocena i linia), każdy przypadek z kategorią wynikającą z 4.4 (granice progów, priorytety, wymiana na końcu linii, mat, ruch książkowy, przerwanie książki).
- Testy synchronizacji: zastępczy transport HTTP i zegar (ETag i 304, odstępy, 404, 429, zmiana miesiąca, duplikaty).
- Testy procesu na żywo z prawdziwym Stockfishem (marker `engine`); pozostałe z zastępczym silnikiem.

## 10. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Strona ma motyw "Klub szachowy" ze zmiennych CSS, nawigację Repertuar / Partie / Katalog i zachowuje funkcje ze spec nauki (4.1). |
| AC2 | Dwa procesy Stockfisha z osobną konfiguracją; budowanie nie wstrzymuje analizy na żywo (4.2). |
| AC3 | Analiza na żywo i pasek oceny działają według 4.3 przy każdej szachownicy. |
| AC4 | Klasyfikacja ruchów jest zgodna z 4.4 dla wszystkich kategorii i progów z konfiguracji. |
| AC5 | Kategoria ruchu na szachownicy pojawia się i aktualizuje według 4.5. |
| AC6 | Checkpoint i zapisane linie działają według 4.6 w każdym widoku, także w treningu. |
| AC7 | Liczba linii i głębokość wracają po ponownym uruchomieniu (4.7). |
| AC8 | Partie z chess.com są importowane i synchronizowane według 4.8 i rozdz. 5. |
| AC9 | Partie są analizowane w tle, przypisane do debiutu i mają zejście z repertuaru według 4.9. |
| AC10 | Lista partii z filtrami i przegląd partii działają według 4.10 i 4.11. |
| AC11 | Claude w przeglądzie partii korzysta z `get_game_context` i ma dokładnie narzędzia z 4.12. |
| AC12 | Warianty z własnych partii dochodzą do repertuaru według 4.13. |
| AC13 | Katalog pokazuje pozycje katalogowe, statystyki i opisy z oznaczeniami figur, które można edytować i zatwierdzać (4.14). |
| AC14 | W treningu analiza jest ukryta do końca ćwiczenia (4.16). |
| AC15 | Nowy debiut wymaga tylko wpisu w konfiguracji (4.15). |

## 11. Otwarte kwestie

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Czy cm-chessboard pozwala na usłojenie drewna na polach (wzór SVG lub tło pod przezroczystymi polami)? Jeśli nie: jednolite kolory bukszpan/palisander, decyzja użytkownika | zadanie T1 |
| O2 | Faktyczne opóźnienie archiwum chess.com po zakończeniu partii | test dymny S6 (pomiar) |
| O3 | Czy kategorie aplikacji są zbliżone do Game Review chess.com na partiach użytkownika? Ewentualna zmiana progów | test dymny S7 (porównanie przez użytkownika) |
| O4 | Czy podział 4+4 wątki daje dość szybką analizę na żywo i w tle? | testy dymne S2, S6 (pomiar) |

## 12. Źródła

- Makiety motywów: `D:/agent-artifacts/chess_analysis/ui-theme-planning/mockups/` (`club-wood.html` wybrana 2026-11-29; `forest-dark.html`, `parchment-light.html` odrzucone).
- Klasyfikacja chess.com (progi, definicje Miss, Blunder, Book) i porównanie z Lichess: `D:/agent-artifacts/chess_analysis/ui-theme-planning/research/chesscom-move-classification.md`; [How are moves classified](https://support.chess.com/en/articles/8572705-how-are-moves-classified-what-is-a-blunder-or-brilliant-and-etc).
- [chess.com Published-Data API](https://www.chess.com/news/view/published-data-api): odświeżanie, ETag, zapytania szeregowe, `User-Agent`; opóźnienia archiwum zgłaszane na forach (od ~30 s do ponad godziny), brak powiadomień push.
- [Lichess Opening Explorer API](https://github.com/lichess-org/api/tree/master/doc/specs/tags/openingexplorer): `/masters` z tokenem.
- [Lichess Advice.scala](https://github.com/lichess-org/lila/blob/master/modules/tree/src/main/Advice.scala) i [eval.scala](https://github.com/lichess-org/scalachess/blob/master/core/src/main/scala/eval.scala): wzór szansy na wygraną.
