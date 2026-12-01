---
version: 8
---

# Partie z tą pozycją, czat w katalogu i nowe kategorie ruchów: specyfikacja

Rozszerza aplikację z [games-and-catalog-spec.md](games-and-catalog-spec.md) (dalej "spec partii") i [opening-study-spec.md](opening-study-spec.md) (dalej "spec nauki"). Pojęcia, wzory i zachowania stamtąd obowiązują, o ile ten dokument ich nie zmienia. Plan: [position-games-and-categories-plan.md](position-games-and-categories-plan.md).

## 1. Cel

1. Przy każdej szachownicy widać historyczne partie użytkownika, w których wystąpiła wyświetlana pozycja, z przejściem do przeglądu tamtej partii i powrotem.
2. Claude jest dostępny także przy szachownicy katalogu, a we wszystkich czatach potrafi sięgnąć po te partie.
3. Kategorie ruchów zyskują "genialny", "wspaniały" i "bardzo dobry".

Ustalenia z rozmowy z użytkownikiem 2026-11-30 (w tym o figurze z promocji w 4.8.1, o stronach wyniku w 4.6 i, po zbudowaniu karty, o liście ruchów nad nią w 4.2) oraz z 2026-12-01 (o pokazanym ruchu w repertuarze w 4.2, o limicie zapytań do modelu w 4.6 i o pozycji opisu katalogowego w 4.7).

## 2. Zakres

**W zakresie:** wyszukiwanie pozycji w zebranych partiach; karta z wynikami przy szachownicy repertuaru, treningu, przeglądu partii i katalogu; ustawienia zasięgu wyszukiwania; dociąganie miesięcy obejmujących zasięg; przejście do partii i powrót; narzędzie Claude'a z tymi partiami; czat przy szachownicy katalogu; trzy nowe kategorie w analizie partii i na żywo; przeliczenie kategorii zapisanych analiz.

**Poza zakresem:** dopasowanie "podobnych" pozycji (np. tej samej struktury pionów) i podpowiadanie wcześniejszej pozycji, gdy dokładnej brak; licznik partii na kartach listy katalogu; zmiana opisu katalogowego z czatu; otwieranie partii przez Claude'a; nowe kolumny listy partii; zależność kategorii od rankingu gracza.

## 3. Pojęcia

| Pojęcie | Znaczenie |
|---|---|
| Pozycja | pierwsze cztery pola FEN: figury, strona na ruchu, prawa roszad, bicie w przelocie tylko gdy jest legalne |
| Dni wstecz | zasięg wyszukiwania w czasie: partie z `end_time` nie wcześniejszym niż teraz minus tyle razy 24 h |
| Do ruchu `N` | przeszukiwane są pozycje partii po półruchach 1 do `2N` (do pozycji po `N`-tym ruchu czarnych włącznie) |
| Półruch pozycji | z liczników FEN: `2 * (numer ruchu - 1)`, plus 1, gdy na ruchu są czarne |
| Dalszy ruch | ruch zagrany w partii z dopasowanej pozycji |
| Skok | przejście z karty partii do przeglądu wybranej partii |
| `E(linia, s)` | oczekiwany wynik strony `s` dla oceny linii (spec nauki, rozdz. 3) |
| `A(P)` | analiza pozycji `P` z jedną linią (spec partii 4.4) |
| `A2(P)` | analiza pozycji `P` z dwiema liniami, na tej samej głębokości |

## 4. Zachowanie

### 4.1 Wyszukiwanie pozycji w partiach

- Przeszukiwane są wszystkie zebrane partie, które spełniają łącznie: kolor użytkownika w partii równy kolorowi szachownicy (4.2), partia w zasięgu "dni wstecz", dowolne tempo, dowolny stan analizy. Partia wskazana do pominięcia nie jest zwracana.
- Partia pasuje, gdy pozycja po którymś jej półruchu od 1 do `2N` równa się szukanej. Kolejność ruchów nie ma znaczenia (transpozycje się liczą).
- Partia występuje w wyniku raz, z pierwszym pasującym półruchem `p`. Numer ruchu partii to `(p + 1) // 2`.
- Dalszy ruch to ruch partii o numerze półruchu `p + 1`, także gdy leży poza `2N`, w SAN, z kategorią z analizy partii (bez kategorii, gdy analiza nie jest gotowa). Gdy partia skończyła się na tej pozycji, wynik mówi "koniec partii". Gdy zapisu partii nie da się odczytać za tym półruchem, nie ma ani ruchu, ani "końca partii".
- Kolejność: od najnowszej. Wynik ma bilans wygrane-remisy-porażki zwróconych partii.
- Pozycja początkowa nie jest przeszukiwana (pasuje do każdej partii).
- Pozycja, której półruch jest większy niż `2N`, jest poza zakresem i nie jest przeszukiwana.
- Wynik podaje brakujące miesiące zasięgu: te przed bieżącym, które nie są jeszcze kompletne (4.4).
- Wyszukiwanie czyta tylko zebrane partie; nie pyta sieci ani silnika.

### 4.2 Karta "Twoje partie z tej pozycji"

- Jest w prawym panelu pod analizą silnika przy szachownicy: repertuaru, treningu, przeglądu partii i widoku szachownicy katalogu. Na liście kart katalogu jej nie ma.
- Lista ruchów stoi nad kartą: przy szachownicy repertuaru (razem z "Mój ruch"), przeglądu partii i katalogu. W treningu ruchy są w karcie ćwiczenia, nad analizą.
- Otwarta karta nie spycha pokazanego ruchu poza okno przy 1440x900 i 1280x800.
- W repertuarze przy tych rozmiarach pokazany ruch jest w każdej pozycji w całości w oknie i nieucięty przez listę, z kartą partii rozwiniętą i zwiniętą: lista ruchów przewija się za pokazanym ruchem, a karta z listą ruchów kończy się w oknie (panel nieprzewinięty), więc karta partii zaczyna się pod dolną krawędzią okna. Przyjęty koszt: przy wysokości 800 px widać ok. 2-3 wiersze listy. Gdy karty nad listą zabierają więcej miejsca, najpierw ustępuje legenda kategorii, a potem zapisane linie, każde z własnym przewijaniem.
- Śledzi wyświetlaną pozycję, także na liniach karzących, liniach Claude'a, zapisanych liniach i po dowolnych ruchach.
- Kolor szachownicy: w repertuarze, treningu i katalogu kolor debiutu; w przeglądzie partii kolor użytkownika w oglądanej partii. W przeglądzie oglądana partia jest pomijana.
- Nagłówek: tytuł, liczba partii i bilans. Pod nim pola "Dni wstecz" i "Do ruchu" oraz lista o ograniczonej wysokości z własnym przewijaniem. Kartę można zwinąć i rozwinąć; po załadowaniu strony jest rozwinięta, a stan zwinięcia jest wspólny dla szachownic i trwa do przeładowania strony.
- Pozycja listy: data, przeciwnik z rankingiem, wynik, tempo, numer ruchu, dalszy ruch z oznaczeniem kategorii albo "koniec partii".
- Komunikaty zamiast listy: wczytywanie; brak partii z tą pozycją w ostatnich `D` dniach; pozycja początkowa nie jest przeszukiwana; pozycja poza zakresem (do `N`-tego ruchu); błąd z powodem. Brakujące miesiące zasięgu są wymienione nad listą.
- Po zmianie pozycji spóźniona odpowiedź o poprzedniej nigdy nie trafia na kartę.
- Nowa partia i zakończona analiza partii odświeżają widoczną kartę bez przeładowania strony.
- Trening: do końca ćwiczenia karta jest ukryta i nie wysyła zapytań. Po zakończeniu pojawia się dla pozycji docelowej i śledzi przechodzenie po ruchach.
- Karta jest samodzielnym komponentem: dostaje pozycję, kolor i opcjonalnie partię do pominięcia, a o wybranej partii informuje wywołującego. Nie zależy od widoku, w którym stoi.

### 4.3 Ustawienia zasięgu

- "Dni wstecz": 1-90. "Do ruchu": 1-20. Wartości startowe z `position_search.days` i `position_search.max_move` (30 i 15).
- Zmiana na stronie zapisuje się na serwerze, obowiązuje przy wszystkich szachownicach i w narzędziu Claude'a, i wraca po ponownym uruchomieniu. Wartość spoza zakresu nie jest przyjmowana, a pole wraca do zapisanej.

### 4.4 Miesiące obejmujące zasięg

Zmienia spec partii 4.8.

- Miesiące zasięgu: wszystkie miesiące UTC, które nachodzą na okres od "teraz minus dni wstecz" do teraz.
- Miesiąc jest **kompletny**, gdy został pomyślnie pobrany co najmniej 24 h po swoim końcu. Kompletność ustawia też **Pobierz miesiąc**.
- Aplikacja pobiera sama każdy miesiąc zasięgu, który nie jest kompletny: po starcie i po zmianie "dni wstecz", szeregowo, z ETag. Dotyczy to także miesiąca pobranego niegdyś przed jego końcem. 404 oznacza miesiąc bez partii i kompletuje go po tym samym warunku.
- Nieudane pobranie nie kompletuje miesiąca; kolejna próba następuje przy następnym sprawdzeniu według odstępu, a błąd widać w stanie synchronizacji. 429 działa jak dotąd.
- Partie ze starszych miesięcy trafiają do kolejki analizy jak inne i nie skracają odstępu sprawdzania.
- Zmniejszenie zasięgu niczego nie usuwa.
- Sprawdzanie bieżącego miesiąca działa jak dotąd.
- Bieżący miesiąc, który przed swoim końcem nie może być kompletny, nie jest brakującym miesiącem: wynik wyszukiwania (4.1) i narzędzia (4.6) go nie wymienia, a karta nie zgłasza go jako braku. Poprzedni miesiąc, dopóki nie jest kompletny (także przed upływem 24 h od końca), jest wymieniany.

### 4.5 Skok do partii i powrót

- Kliknięcie partii na karcie otwiera jej przegląd z szachownicą na dopasowanej pozycji (po półruchu `p`), od strony koloru użytkownika.
- W przeglądzie otwartym skokiem jest przycisk **Wróć** z nazwą celu (repertuar, trening, katalog z nazwą wariantu, partia z datą). Cofa o jeden skok i przywraca poprzednie miejsce: ten sam widok, tę samą pozycję z drogą do niej (linia i ruchy zagrane poza nią), a w treningu zakończone ćwiczenie.
- Skoki się piętrzą: katalog → partia A → partia B; "Wróć" prowadzi do A, potem do katalogu.
- Przycisk Wstecz przeglądarki, który prowadzi pod adres celu ostatniego skoku, działa jak "Wróć". Każde inne opuszczenie przeglądu (nawigacja górna, lista partii) i przeładowanie strony czyści historię skoków.
- Skok i powrót kończą trwające nagrywanie checkpointu; linia zostaje.
- Gdy celu nie da się przywrócić (np. repertuar przebudowano), otwiera się jego sekcja z komunikatem.

### 4.6 Claude: partie z pozycją

- Czaty repertuaru, przeglądu partii i katalogu mają narzędzie `find_position_games`. Jedyne wejście to numer strony `page` (liczba całkowita od 1, domyślnie 1). Działa dla wyświetlanej pozycji, koloru szachownicy (4.2) i zapisanych ustawień zasięgu; w czacie o partii pomija tę partię.
- Partie są dzielone na strony po 50, od najnowszej: strona 1 to 50 najnowszych pasujących partii, każda następna to kolejne 50 starszych. Rozmiar strony jest stałą w kodzie. Przy niezmienionym zbiorze partii kolejne strony dają wszystkie pasujące partie, bez powtórzeń i braków. Strona dalsza niż ostatnia jest pusta; błędny numer strony i inne wejście dają błąd.
- Wynik: pozycja, ustawienia, stan (`searched`, `initial_position`, `out_of_range`), brakujące miesiące, bilans wszystkich pasujących partii (taki sam na każdej stronie), liczba pasujących partii, numer strony, informacja, czy jest następna strona, oraz dla każdej partii strony: data (UTC), wynik, tempo, numer ruchu, dalszy ruch, jego kategoria albo brak, oraz czy partia skończyła się na tej pozycji. Bez nazw i rankingów przeciwników, identyfikatorów i adresów partii.
- Bez debiutu i bez partii (brak koloru) narzędzie zwraca błąd.
- Instrukcje czatów mówią, że partie użytkownika z pozycją Claude bierze wyłącznie z tego narzędzia, i jak pobrać następną stronę.
- Wyjaśnienie planu i opis katalogowy nie dostają tego narzędzia.
- Jedno pytanie w każdym z trzech czatów może wykonać do 20 zapytań do modelu (wliczając te po wywołaniach narzędzi); pytanie, które potrzebuje więcej, kończy się błędem `too_many_steps`. Limit jest stałą w kodzie i obowiązuje też wyjaśnienie planu i opis katalogowy.

Zmienia spec partii 4.12: zestaw narzędzi czatów to `get_study_context`, `get_game_context`, `analyze_position`, `opening_statistics`, `show_line`, `find_position_games`.

### 4.7 Czat w katalogu

- Widok szachownicy katalogu ma czat po lewej stronie, wyglądem i obsługą jak w przeglądzie partii.
- Wiadomość niesie debiut, wariant i wyświetlaną pozycję. `get_study_context` zwraca w czacie katalogu dodatkowo opis katalogowy wariantu w chwili pytania (pozycja, której dotyczy opis, motywy, figury, stan, czy dotyczy obecnej pozycji katalogowej) albo informację, że opisu nie ma.
- Pola figur opisu odnoszą się do pozycji, której dotyczy opis, a nie do wyświetlanej; dla opisu nieaktualnego jest to poprzednia pozycja katalogowa. Opis narzędzia i instrukcje czatu mówią Claude'owi, jak ją czytać względem pozycji wyświetlanej.
- Narzędzia: `get_study_context`, `analyze_position`, `opening_statistics`, `show_line`, `find_position_games`. Czat nie zmienia opisów.
- Jest jedna rozmowa dla całego katalogu, osobna od rozmów o repertuarze i partiach. Claude pamięta ją po zmianie wariantu i debiutu, zamknięciu widoku i zmianie sekcji. Kończy ją **Nowa rozmowa** albo zamknięcie aplikacji.
- Linia z odpowiedzi o otwartym wariancie trafia na szachownicę. Linia z odpowiedzi o innym wariancie czeka na kliknięcie, które otwiera tamten wariant z tą linią.

### 4.8 Kategorie ruchów

Zmienia spec partii 4.4.3 i usuwa "genialny" i "świetny" z jej listy poza zakresem. Kategorii jest dziesięć. Pierwsza spełniona reguła wygrywa:

| Kolejność | Kategoria (wartość) | Warunek |
|---|---|---|
| 1 | książkowy (`book`) | jak dotąd |
| 2 | genialny (`brilliant`) | 4.8.2 |
| 3 | wspaniały (`great`) | 4.8.3 |
| 4 | najlepszy (`best`) | `m` jest pierwszym ruchem linii `A(P)` |
| 5 | bardzo dobry (`excellent`) | `strata <= classification.excellent_max_loss` (0,02) |
| 6 | poważny błąd (`blunder`) | jak dotąd |
| 7 | przeoczenie (`miss`) | jak dotąd |
| 8 | błąd (`mistake`) | jak dotąd |
| 9 | niedokładność (`inaccuracy`) | jak dotąd |
| 10 | dobry (`good`) | pozostałe (strata powyżej 0,02, najwyżej `good_max_loss`) |

#### 4.8.1 Poświęcenie figury

- Zysk bicia na polu: największy wynik materialny, jaki strona na ruchu może uzyskać na tym polu legalnymi biciami, gdy obie strony na przemian biją na nim i każda może przestać; wartości figur jak w spec partii rozdz. 3; zero, gdy żadne bicie się nie opłaca.
- Po ruchu `m` strony `s` ofiarowana jest figura `s` (skoczek, goniec, wieża, hetman), gdy zysk bicia przeciwnika na jej polu, pomniejszony o wartość figury zbitej ruchem `m`, wynosi co najmniej `classification.brilliant_min_sacrifice` (2), oraz:
  - to figura przestawiona ruchem `m`, albo
  - jest znana pozycja po poprzednim ruchu `s` (przed ostatnim ruchem przeciwnika) i w niej przeciwnik nie miał na tym polu zysku z bicia tej figury wynoszącego co najmniej `classification.brilliant_min_sacrifice` (bez odejmowania figury zbitej ruchem `m`, bo w tamtej pozycji `m` jeszcze nie padł), a ponadto w pozycji przed `m` istnieje legalny ruch niedający szacha, po którym `s` nie ma ofiarowanej figury w rozumieniu tego rozdziału bez tego ostatniego warunku. Szach nie ratuje, bo przeciwnik odpowiada na niego, a figura wisi dalej. Dzięki pierwszemu warunkowi figura wisząca od poprzedniego ruchu nie liczy się drugi raz; dzięki drugiemu strata wymuszona ostatnim ruchem przeciwnika (widełki, podwójny atak: żaden ruch nie ratuje wszystkiego) nie jest poświęceniem.
- W ruchu promującym figura powstała z promocji nie jest ofiarowana; pozostałe figury ocenia się jak wyżej.
- `m` jest poświęceniem, gdy po nim ofiarowana jest co najmniej jedna figura.

#### 4.8.2 Genialny

Spełnione łącznie:

1. `m` jest pierwszym ruchem `A(P)` albo `strata <= excellent_max_loss`;
2. `m` jest poświęceniem (4.8.1);
3. `E` po ruchu (jak w `strata`) dla `s` wynosi co najmniej `classification.brilliant_min_result` (0,50);
4. alternatywa dla `s` ma `E` mniejsze niż `classification.brilliant_max_alternative` (0,90). Gdy `m` jest pierwszym ruchem `A(P)`, alternatywą jest pierwsza linia `A2(P)` zaczynająca się innym ruchem niż `m`; w przeciwnym razie pierwsza linia `A(P)`.

#### 4.8.3 Wspaniały

Spełnione łącznie:

1. `m` jest pierwszym ruchem `A(P)` i pierwszym ruchem pierwszej linii `A2(P)`;
2. w pozycji `P` są co najmniej dwa legalne ruchy;
3. `E(pierwsza linia A2, s) - E(druga linia A2, s) >= classification.great_min_gap` (0,10);
4. `m` nie jest prostym odbiciem: ostatni ruch przeciwnika nie był biciem albo `m` nie bije na polu, na którym ten ruch się skończył.

Gdy `A2(P)` jest potrzebna, a niedostępna, ruch nie jest genialny ani wspaniały i dostaje kategorię z dalszych reguł.

#### 4.8.4 Kiedy liczy się druga linia

`A2(P)` jest liczona tylko dla ruchu, który nie jest książkowy, jest pierwszym ruchem `A(P)`, w pozycji z co najmniej dwoma legalnymi ruchami, i który może zostać genialny (jest poświęceniem i spełnia warunek 3 z 4.8.2) albo wspaniały (nie jest prostym odbiciem, a `E(A(P), s) >= great_min_gap`).

- Analiza partii: `A2(P)` na tej samej głębokości co `A(P)`, w procesie w tle, z cache silnika.
- Na żywo: proces na żywo dolicza `A2(P)` do `classification.min_depth`; kategoria ruchu, który jej potrzebuje, pojawia się dopiero z nią.

#### 4.8.5 Wygląd

Genialny "!!", wspaniały "!", bardzo dobry: ikona kciuka w górę. Każda ma własny kolor z motywu, odróżnialny też bez koloru, i wpis w legendzie. Nazwy po polsku jak w tabeli, wszędzie tam, gdzie dziś są kategorie (listy ruchów, pole docelowe, karta partii, Claude).

### 4.9 Przeliczenie zapisanych analiz

- Zapisana analiza ma numer wersji reguł kategorii (stała w kodzie; ten dokument: 3; brak pola: 1). Wersja 3 zmieniła 4.8.1: strata wymuszona nie jest poświęceniem.
- Gotowe analizy starszej wersji aplikacja przelicza sama w tle, na zapisanej głębokości, z cache silnika, bez udziału użytkownika. Kolejka bierze razem partie bez analizy i partie do przeliczenia, od najnowszej; **Analizuj ponownie** nadal idzie przed nimi.
- Do czasu przeliczenia partia pozostaje gotowa i pokazuje stare kategorie.
- Gdy przy przeliczaniu baza mistrzów jest niedostępna dla ruchu partii, która wcześniej miała pełne dane o teorii, zostaje stara analiza, a próba powtarza się po następnym uruchomieniu. Inny błąd przeliczenia także zostawia starą analizę, z wpisem w logu.
- Zmiana progów w konfiguracji nie uruchamia przeliczenia (jak dotąd **Analizuj ponownie**).

## 5. Przypadki brzegowe

| Sytuacja | Zachowanie |
|---|---|
| Pusty zbiór | karta: brak partii; narzędzie: zero partii |
| Nieczytelny plik miesiąca | jego partie pominięte z wpisem w logu, jak dotąd |
| Brak sieci przy dociąganiu | wyszukiwanie działa na tym, co jest; brakujące miesiące wymienione na karcie |
| Zapytanie o pozycję z niepoprawnym FEN, nieznany kolor | błąd 422 |
| Plik ustawień zapisany bez ustawień zasięgu | obowiązują wartości z konfiguracji |
| Nieczytelny plik ustawień | karta pokazuje błąd; następny wybór zastępuje plik, jak przy ustawieniach silnika |
| Partia z karty zniknęła lub nie da się jej wczytać | przegląd pokazuje błąd; "Wróć" działa |
| `E(A(P))` to mat dla `s` i druga linia też | różnica 0: nie jest wspaniały |
| Ruch kończący partię matem | nie jest poświęceniem; kategoria z dalszych reguł |
| Ścieżka szachownicy bez poprzedniego ruchu | w 4.8.1 liczy się tylko figura przestawiona; w 4.8.3 ruch nie jest odbiciem |

## 6. Interfejsy

### 6.1 HTTP

| Metoda i ścieżka | Działanie |
|---|---|
| `GET /api/position-games` (`fen`, `color`, opcjonalnie `exclude` = uuid) | `state`, `days`, `max_move`, `missing_months`, `record`, `games` (`uuid`, `end_time`, `time_class`, `opponent` {`username`, `rating`}, `result`, `ply`, `move_number`, `next_move` {`san`, `category`} lub null, `ended`) |
| `GET /api/settings/position-search`, `PUT /api/settings/position-search` (`days`, `max_move`) | ustawienia zasięgu; zmiana dni zleca sprawdzenie synchronizacji |
| `POST /api/chat` (dodatkowo `catalog`: bool) | `catalog: true` wymaga `opening_id` i `variant_id` i wyklucza `game_id` |
| `DELETE /api/chat` (dodatkowo `catalog`: bool) | nowa rozmowa katalogu; pozostałe zostają |

Zdarzenie `classification` i `GET /api/games/{uuid}` mogą nieść nowe wartości kategorii.

### 6.2 Narzędzie Claude'a

`find_position_games` (opcjonalnie `page`): wynik jak w 4.6, polami `fen`, `settings` {`days`, `max_move`}, `state`, `missing_months`, `record` {`wins`, `draws`, `losses`}, `matching_games`, `page`, `has_next_page`, `games` (`date`, `result`, `time_class`, `move_number`, `next_move`, `next_move_category`, `ended`).

W czacie katalogu `get_study_context` ma pole `catalog_description` (4.7): `null` albo dokładnie `fen` (pozycja, której dotyczy opis: pierwsze cztery pola FEN, rozdz. 3), `motifs`, `pieces` (`square`, `kind`, `note`), `state` i `outdated`. W pozostałych czatach tego pola nie ma.

### 6.3 Pliki danych

Nowa wersja pliku wczytuje się razem z poprzednią; zapis tworzy nową. Inna wersja zatrzymuje start jak dotąd.

| Plik | Zmiana |
|---|---|
| `settings.json` | `schema_version` 2: `engine` i `position_search`, oba opcjonalne |
| `games/RRRR-MM.json` | `schema_version` 2: nowe kategorie i `categories_version` w analizie |
| `games/sync.json` | `schema_version` 2: `completed` przy miesiącu; w wersji 1 żaden miesiąc nie jest kompletny |

## 7. Konfiguracja

Nowe klucze `config.yaml` (kod nie ma wartości domyślnych):

| Klucz | Wartość startowa | Kto zmienia |
|---|---|---|
| `position_search.days` | 30 (1-90) | użytkownik |
| `position_search.max_move` | 15 (1-20) | użytkownik |
| `classification.excellent_max_loss` | 0.02 (nie więcej niż `good_max_loss`) | użytkownik stroi kategorie |
| `classification.great_min_gap` | 0.10 | jw. |
| `classification.brilliant_min_sacrifice` | 2 | jw. |
| `classification.brilliant_min_result` | 0.50 | jw. |
| `classification.brilliant_max_alternative` | 0.90 | jw. |

Maksima 90 dni i 20 ruchów są stałymi w kodzie.

## 8. Wymagania niefunkcjonalne

- Wszystko ze spec nauki i spec partii, w tym start poniżej 3 s.
- Wyszukiwanie przy 800 partiach: pierwsze po uruchomieniu do 5 s, każde następne do 0,5 s.
- Karta nie opóźnia szachownicy ani analizy na żywo; przy wielu szybkich zmianach pozycji liczy się ostatnia.
- Klasyfikacja na szachownicy: do 2 s po ruchu jak dotąd; ruch wymagający `A2(P)`: do 3 s przy `min_depth` 14.
- Analiza partii: cel najwyżej 50% dłużej niż bez drugiej linii (do potwierdzenia pomiarem; przekroczenie rozstrzyga użytkownik).

## 9. Dane testowe

Partie, analizy i pozycje testów buduje się w testach istniejącymi zastępcami (chess.com, silnik, Claude, baza mistrzów). Przypadki klasyfikacji to tabela pozycji FEN z zastępczymi liniami i kategorią wynikającą z 4.8.

## 10. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Wyszukiwanie zwraca partie dokładnie według 4.1. |
| AC2 | Karta działa przy czterech szachownicach według 4.2, w treningu dopiero po ćwiczeniu. |
| AC3 | Ustawienia zasięgu działają i wracają po uruchomieniu (4.3). |
| AC4 | Miesiące zasięgu są dociągane i kompletowane według 4.4. |
| AC5 | Skok i powrót działają według 4.5. |
| AC6 | `find_position_games` w trzech czatach daje wynik według 4.6, bez danych o przeciwnikach. |
| AC7 | Czat katalogu działa według 4.7. |
| AC8 | Kategorie są zgodne z 4.8 w analizie partii i na żywo. |
| AC9 | Zapisane analizy przeliczają się według 4.9. |

## 11. Otwarte kwestie

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Czy nowe kategorie są zbliżone do Game Review chess.com na partiach użytkownika? Ewentualna zmiana progów | porównanie przez użytkownika (test dymny) |
| O2 | O ile druga linia wydłuża analizę partii? | pomiar w zadaniu analizy i w teście dymnym |

## 12. Źródła

- Progi i opisy kategorii chess.com: `D:/agent-artifacts/chess_analysis/ui-theme-planning/research/chesscom-move-classification.md`. chess.com publikuje próg "bardzo dobrego"; "genialny" i "wspaniały" opisuje tylko słownie, więc reguły 4.8.1-4.8.3 są przybliżeniem tej aplikacji.
- Pomiar 2026-11-30 na kopii partii użytkownika (269 partii z 30 dni): dokładna pozycja po 8. ruchu powtarza się rzadko (6 z 254 partii), po 4. ruchu często (88 z 264); przejście partii do 15. ruchu trwało 0,75 s.
