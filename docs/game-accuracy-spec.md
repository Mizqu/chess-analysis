---
version: 1
---

# Dokładność partii: specyfikacja

Rozszerza aplikację z [games-and-catalog-spec.md](games-and-catalog-spec.md) (dalej "spec partii"), [position-games-and-categories-spec.md](position-games-and-categories-spec.md) i [finished-game-import-spec.md](finished-game-import-spec.md). Pojęcia i zachowania stamtąd obowiązują, o ile ten dokument ich nie zmienia. Plan: [game-accuracy-plan.md](game-accuracy-plan.md). Ustalenia z planowania, źródła i dopasowanie stałych: `D:/agent-artifacts/chess_analysis/research/game-accuracy/findings.md` oraz `chess-com-accuracy.md` w tym samym katalogu.

## 1. Cel

1. Każda przeanalizowana partia ma dokładność obu graczy (0–100), liczoną wzorem możliwie bliskim „Accuracy” z przeglądu partii na chess.com.
2. Gdy archiwum chess.com podaje oficjalną dokładność partii, aplikacja ją zapisuje i pokazuje obok własnej. Pary obu liczb służą później do kalibracji stałych wzoru (zadanie po epiku, 4.5).
3. Partie są analizowane na głębokości z `games.analysis_depth`. Gotowe analizy płytsze niż ta głębokość aplikacja robi od nowa w tle.

Ustalenia z rozmowy z użytkownikiem 2026-12-06:
- dokładność obu graczy, jak na chess.com;
- własny wzór i obok liczba chess.com, gdy archiwum ją ma;
- głębokość analizy partii 20 (w `config.yaml` użytkownika), z ponowną analizą starszych partii.

## 2. Zakres

**W zakresie:**
- dokładność obu graczy z zapisanej analizy, liczona przy odczycie, bez silnika;
- odczyt i zapis dokładności chess.com z archiwum miesięcznego, z jednorazowym ponownym odczytem archiwów miesięcy, z których aplikacja ma partie;
- ponowna analiza w tle gotowych analiz płytszych niż `games.analysis_depth`;
- pokazanie obu liczb na liście partii i w przeglądzie partii, z opisem w przewodniku.

**Poza zakresem:**
- kalibracja stałych na partiach użytkownika (zadanie po epiku, 4.5);
- dokładność w analizie na żywo, w praktyce i w czacie z Claude;
- pobieranie dokładności z przeglądu partii na stronie chess.com i z danych strony partii (import z rozszerzenia jej nie daje; uzupełnia ją archiwum, 4.2);
- uwzględnianie rankingu graczy;
- zmiana kategorii ruchów i progów `classification`.

## 3. Pojęcia

| Pojęcie | Znaczenie |
|---|---|
| Ocena pozycji | `cp` albo `mate` z analizy partii, z punktu widzenia białych (spec partii 4.9) |
| Procent wygranej | `W(cp)` z 4.1: szansa (0–100) strony, z której punktu widzenia jest `cp` |
| Strata ruchu | spadek procentu wygranej strony, która wykonała ruch, od pozycji przed ruchem do pozycji po nim; nie mniej niż 0 |
| Dokładność ruchu | liczba 0–100 ze straty ruchu (4.1) |
| Dokładność gracza | dokładność ruchów jednej strony partii złożona w jedną liczbę (4.1) |
| Dokładność chess.com | `accuracies.white` i `accuracies.black` z archiwum miesięcznego chess.com |

## 4. Zachowanie

### 4.1 Dokładność z analizy

Liczona przy każdym odczycie partii z gotową analizą (`ready`), z zapisanych ocen pozycji, bez silnika i bez zapisu. Zmiana stałych w kodzie zmienia więc wynik wszystkich partii od razu, bez ponownej analizy.

Stałe są stałymi w kodzie, nie konfiguracją: nikt nie ustawia ich inaczej na swoim komputerze, a zmienia je tylko kalibracja (4.5). Wartości początkowe pochodzą z dopasowania do opisu chess.com we wpisie Backrank (ustalenia z planowania).

| Stała | Wartość początkowa | Znaczenie |
|---|---|---|
| `K` | 0,00241 | nachylenie krzywej procentu wygranej, na centypion |
| `CP_LIMIT` | 1000 | ocena obcinana do ±`CP_LIMIT`; mat liczy się jak ±`CP_LIMIT` |
| `DECAY` | 0,124 | spadek dokładności ruchu na punkt procentowy straty |
| `EXPONENT` | 0,18 | wykładnik średniej potęgowej |
| `FLOOR` | 5 | najmniejsza dokładność ruchu przyjmowana do średniej |

1. **Ocena z punktu widzenia strony `s`:** `c = cp` dla białych, `−cp` dla czarnych, obcięte do [−`CP_LIMIT`, `CP_LIMIT`]. `mate > 0` (mat dla białych) to `c = CP_LIMIT` dla białych i `−CP_LIMIT` dla czarnych, `mate < 0` odwrotnie.
2. **Pozycja końcowa bez oceny** (mat albo pat na szachownicy; analiza zapisuje wtedy puste `cp`, `mate` i `best`):
   - mat: strona, która dała mata, ma `c = CP_LIMIT`, a strona zamatowana `c = −CP_LIMIT`;
   - pat: `c = 0` dla obu stron.
3. **Procent wygranej:** `W(c) = 100 / (1 + exp(−K · c))`.
4. **Strata ruchu** z pozycji `P` do `P'` strony `s`, która go wykonała: `strata = max(0, W(c_s(P)) − W(c_s(P')))`.
5. **Dokładność ruchu:** `a = 100 · exp(−DECAY · strata)`, w zakresie 0–100.
6. **Dokładność gracza `s`:** średnia potęgowa po wszystkich ruchach strony `s` w partii, od pierwszego do ostatniego, w tym po ruchach z teorii i jedynych legalnych: `A = ( (1/n) · Σ max(FLOOR, a_i)^EXPONENT )^(1/EXPONENT)`.
7. Wynik dla każdej strony to liczba z zakresu [`FLOOR`, 100] bez zaokrąglenia. Interfejs pokazuje ją z jednym miejscem po przecinku, w zapisie polskim (np. „84,3”).
8. **Dokładność brak** (`null`):
   - gdy analiza nie jest gotowa (`queued`, `running`, `failed`, `skipped`, brak analizy);
   - dla strony, która w partii nie wykonała żadnego ruchu.

   Podczas ponownej analizy (4.3) i przeliczania kategorii partia pokazuje dokładność z dotychczasowej analizy.

### 4.2 Dokładność chess.com

1. Rekord gry w archiwum może mieć pole `accuracies` z liczbami `white` i `black`. Mogą być całkowite albo ułamkowe. Aplikacja zapisuje je przy partii jako dokładność chess.com, bez zaokrąglania.
2. Gdy pole nie istnieje albo ma nieoczekiwany kształt, partia jest przyjmowana jak dotąd, a dokładność chess.com jest pusta. Nieoczekiwany kształt to: brak jednej z liczb, wartość nieliczbowa albo spoza 0–100. Zły kształt `accuracies` nie czyni rekordu nieczytelnym i nie trafia do logu z wartościami.
3. Dokładność chess.com to dana podana przez chess.com, jak ranking czy wynik. Pojawienie się albo zmiana jej wartości w archiwum zastępuje dane zapisanej partii według zasad zastępowania, które już istnieją. Analiza, debiut i wariant zostają, gdy ruchy są te same.
4. Partia z importu ze strony partii (rozszerzenie) nie ma dokładności chess.com, dopóki archiwum nie zastąpi jej danych (spec importu 4.4).
5. **Jednorazowe uzupełnienie:** pierwszy start po wdrożeniu odczytuje ponownie, w tle, archiwa wszystkich miesięcy, z których aplikacja ma zapisane partie. Dotyczy to także miesięcy już zakończonych. Uzupełnienie idzie z tymi samymi zasadami zapytań co synchronizacja: kolejność, przerwa po 429, bez nazw graczy w logach.
   - Udane uzupełnienie miesiąca zostaje zapamiętane i nie powtarza się przy następnych startach.
   - Miesiąc, którego nie udało się pobrać (brak sieci, błąd), jest uzupełniany przy następnym starcie.
6. Partia przejrzana na chess.com po zakończeniu jej miesiąca (miesiąc zakończony, spec wyszukiwania pozycji 4.4) nie dostaje dokładności chess.com, bo zakończonych miesięcy aplikacja już nie pobiera. Przewodnik o tym mówi.

### 4.3 Ponowna analiza płytszych analiz

1. Gotowa analiza z `depth` mniejszym niż `games.analysis_depth` czeka w kolejce analizy na ponowną analizę na głębokości `games.analysis_depth`. Analiza z większym albo równym `depth` nie czeka.
2. Kolejność w kolejce:
   - najpierw partie bez analizy i partie zlecone przez `POST /api/games/{uuid}/analysis` albo import, jak dotąd;
   - potem przeliczanie analiz starszych reguł kategorii (position games spec 4.9);
   - na końcu ponowna analiza płytszych.

   W obrębie każdej grupy kolejność idzie od najnowszej partii.
3. Do czasu zapisu nowej analizy partia zostaje `ready` ze starą analizą, kategoriami, licznikami i dokładnością. Nie wysyła postępu, tak jak przeliczanie kategorii. Po zapisie przychodzi `analysis_progress` ze stanem `ready`, nowymi licznikami i dokładnością, a otwarty przegląd wczytuje partię od nowa.
4. Ponowna analiza zachowuje zasady przeliczania co do teorii i błędów:
   - gdy baza partii mistrzów jest niedostępna dla partii, która miała pełne dane o teorii, stara analiza zostaje;
   - po innym błędzie stara analiza też zostaje, z wpisem w logu;
   - kolejna próba następuje dopiero po następnym starcie.
5. Analiza, która jest jednocześnie starszych reguł i płytsza, przechodzi jedną analizę na głębokości `games.analysis_depth` z bieżącymi regułami, nie dwie.
6. Zmniejszenie `games.analysis_depth` niczego nie analizuje ponownie.
7. **Wstrzymanie przeliczania historii (chess-52x).** Flaga „przeliczanie historii” wstrzymuje obie grupy przeliczania z p. 2, analizy starszych reguł kategorii i płytsze. Gdy jest wyłączona:
   - kolejka nie zalicza do siebie partii z gotową analizą starszych reguł ani płytszą od `games.analysis_depth`;
   - dalej działają: analiza partii bez analizy, `POST /api/games/{uuid}/analysis` i import, czyli grupa pierwsza z p. 2, oraz nadawanie otwarcia;
   - partia przeliczana w chwili wyłączenia jest dokończona, nie przerwana; potem kolejka bierze tylko to, co wolno;
   - stare analizy zostają widoczne i bez zmian;
   - włączenie budzi kolejkę, która wraca do przeliczania w kolejności z p. 2, bez restartu.

   Wartość startowa to `games.reanalyse_history` (config, `true` w `config.example.yaml`). Wybór użytkownika zapisuje `settings.json` (`schema_version` 3, pole `history_reanalysis`; plik w wersji 2 wczytuje się bez utraty ustawień) i obowiązuje po restarcie. `GET` i `PUT /api/settings/history-reanalysis` mają `enabled`, a odpowiedź także `waiting`: liczbę partii z grup przeliczania (bez tych, których przeliczenie się nie powiodło). Strona Partie ma przełącznik i wiersz „Przeliczanie historii wstrzymane, czeka N partii” albo, przy włączonym i niepustym, „Przeliczanie trwa, zostało N”.

### 4.4 Interfejs

1. **Lista partii:** nowa kolumna „Dokładność” po kolumnach liczników błędów. Pokazuje dokładność użytkownika z jednym miejscem po przecinku. Gdy archiwum podało dokładność chess.com użytkownika, obok w drugiej, wyciszonej linii stoi „chess.com 86,2”. Dokładność pusta to pusta komórka.
2. **Przegląd partii (karta „Partia”):** wiersz „Dokładność” z dokładnością białych i czarnych, oznaczonymi nazwami graczy jak w podsumowaniu partii. Pod nim, gdy jest, wiersz „chess.com” z dokładnością chess.com obu stron. Bez gotowej analizy wiersza „Dokładność” nie ma.
3. Opis kolumny (`title`) i przewodnik mówią, że to dokładność liczona przez aplikację, zbliżona do chess.com, ale z nią niezgodna: inna głębokość i wersja silnika, wzór chess.com niejawny.
4. Lista i przegląd odświeżają dokładność po `analysis_progress`, jak liczniki.

### 4.5 Kalibracja (po epiku)

Osobne zadanie po wdrożeniu, gdy aplikacja użytkownika skończy ponowną analizę na głębokości 20 i uzupełnienie dokładności chess.com.

1. Na partiach użytkownika z oboma liczbami agent dopasowuje stałe z 4.1. Rozważa też dwa warianty: wykluczenie ruchów z teorii i wariant dokładności ruchu z przesunięciem. Dopasowanie idzie z walidacją krzyżową.
2. Raportuje średni błąd bezwzględny i rozkład różnic dla trzech zestawów stałych:
   - stałych początkowych,
   - stałych Lichess (raport badawczy),
   - stałych dopasowanych.
3. Gdy dopasowane stałe poprawiają wynik poza próbą uczącą, zmienia stałe w kodzie razem z przykładami w testach i w tej specyfikacji.
4. Przy mniej niż 30 partiach z dokładnością chess.com raportuje liczbę partii i niczego nie zmienia.

## 5. Interfejsy

### 5.1 API

- `ListedGame` (`GET /api/games`, zdarzenie `analysis_progress`) dostaje dwa pola:
  - `accuracy`: obiekt z polami `white` i `black`, każde `number | null` (`null` dla strony bez ruchów, 4.1, p. 8), albo `null` zamiast obiektu, gdy analiza nie jest gotowa;
  - `chess_com_accuracy`: `{"white": number, "black": number}` albo `null`.
- `GET /api/games/{uuid}` ma oba pola, bo rozszerza wpis listy.
- Wartości bez zaokrąglenia; zaokrągla interfejs.

### 5.2 Konfiguracja

Jeden nowy klucz: `games.reanalyse_history` (bool, wymagany, wartość startowa przełącznika z 4.3, p. 7). `games.analysis_depth` dostaje dodatkowe znaczenie z 4.3. `config.example.yaml` zostaje przy 16, z komentarzem: zwiększenie przeanalizuje ponownie wszystkie gotowe partie w tle, a głębokość 20 kosztuje około pięć razy więcej czasu na pozycję niż 16. Użytkownik ustawia 20 w swoim `config.yaml` po wdrożeniu.

## 6. Dane

- Partia w pliku miesiąca dostaje opcjonalne pole dokładności chess.com (`white`, `black`). Brak pola w zapisanym pliku oznacza brak dokładności. Pliki z wcześniejszych wersji czyta się bez migracji.
- Stan synchronizacji zapamiętuje miesiące uzupełnione jednorazowo (4.2, p. 5). Stan bez tej informacji oznacza, że żaden miesiąc nie jest uzupełniony.
- Dokładność z analizy nie jest zapisywana (4.1).

## 7. Przypadki brzegowe

| Przypadek | Zachowanie |
|---|---|
| Partia kończy się matem | ostatni ruch zwycięzcy ma stratę 0, gdy pozycja przed nim była już oceniona na mata albo na co najmniej +`CP_LIMIT` (4.1, p. 2) |
| Partia kończy się patem strony wygrywającej | strata od `W(c)` do 50; np. z +500 cp strata 26,94, dokładność ruchu 3,54 |
| Strona miała jeden ruch | dokładność gracza to dokładność tego ruchu, nie mniej niż `FLOOR` |
| Ocena poza ±`CP_LIMIT` po obu stronach ruchu | strata 0 |
| `accuracies` tylko z jedną stroną, z tekstem albo z wartością 101 | dokładność chess.com pusta, partia przyjęta |
| Zmiana `games.analysis_depth` z 20 na 16 | nic się nie analizuje ponownie; nowe partie mają głębokość 16 |
| Partia w ponownej analizie zlecona przez „Analizuj ponownie” | jak dotąd: stara analiza usunięta, analiza na `games.analysis_depth` przed innymi |
| Uzupełnienie bez sieci | miesiące czekają do następnego startu; reszta aplikacji działa |

## 8. Wydajność

- Dokładność wszystkich partii listy (300 partii, ~18 tys. ruchów) liczy się przy odczycie w czasie pomijalnym wobec odczytu plików. Brak nowego zapisu na dysk przy odczycie.
- Ponowna analiza płytszych idzie jednym zadaniem w tle i nie wyprzedza nowych partii (4.3, p. 2).
  - Zmierzone u użytkownika: głębokość 20 to około 2 s na pozycję wobec 0,4 s przy 16 (Stockfish 19, 4 wątki, 1 proces).
  - 299 partii to około 10 godzin pracy w tle.
  - Nowa partia przy głębokości 20 jest gotowa w około 2 minuty.
- Uzupełnienie dokładności chess.com to jedno zapytanie na miesiąc z partiami.

## 9. Kryteria akceptacji

Wartości liczone ze stałych początkowych:

| | Dane wejściowe | Oczekiwany wynik |
|---|---|---|
| a | `W(0)`, `W(100)`, `W(−100)`, `W(1000)`, `W(1500)` | 50; 55,996; 44,004; 91,759; 91,759 |
| b | dokładność ruchu przy stracie 0, 2, 9, 20 | 100; 78,036; 32,759; 8,374 |
| c | dokładność gracza z ruchów 100, 100, 0 | 43,56 |
| d | dokładność gracza z dziewiętnastu ruchów 100 i jednego 0 | 88,958 |
| e | partia o ocenach pozycji (białe, cp) 20, 20, 20, −300, −300 | białe 35,666 (ruchy 100 i 10,047), czarne 100 |

- **AC1:** dokładność obu stron spełnia 4.1, z przykładami (a)–(e) z tabeli wyżej oraz przypadkami matu, patu i pustej dokładności z 4.1 i 7.
- **AC2:** `GET /api/games`, `GET /api/games/{uuid}` i `analysis_progress` mają `accuracy` i `chess_com_accuracy` według 5.1.
- **AC3:** dokładność chess.com z archiwum jest zapisana dla partii, które ją mają (fixture `month_archive.json`: 63,44 / 86,16). Jej pojawienie się w archiwum zastępuje dane partii z zachowaniem analizy. Zły kształt `accuracies` daje pustą dokładność i przyjętą partię (4.2).
- **AC4:** pierwszy start po wdrożeniu raz odczytuje archiwa wszystkich miesięcy z partiami, także zakończonych. Następny start już ich nie odczytuje. Miesiąc z nieudanym odczytem jest ponawiany po starcie (4.2, p. 5).
- **AC5:** gotowe analizy płytsze niż `games.analysis_depth` są analizowane ponownie w tle w kolejności z 4.3. Do końca zostają `ready` ze starą analizą, a po zapisie mają `depth` równe `games.analysis_depth`. Analizy równe albo głębsze nie czekają.
- **AC6:** lista partii i karta przeglądu pokazują dokładność i dokładność chess.com według 4.4 i odświeżają je po `analysis_progress`.
- **AC7:** przewodnik (`docs/guide`) opisuje dokładność, jej niezgodność z chess.com, uzupełnienie z archiwum i ponowną analizę po zwiększeniu głębokości. `config.example.yaml` ma komentarz z 5.2.

## 10. Otwarte pytania

Brak przed implementacją. Niepewność co do stałych i traktowania ruchów z teorii rozstrzyga kalibracja (4.5) na danych użytkownika.

## 11. Źródła

- Raport badawczy: `D:/agent-artifacts/chess_analysis/research/game-accuracy/chess-com-accuracy.md` (opis chess.com, algorytm Lichess z odnośnikami do kodu lila, porównania).
- Wpis Backrank: https://backrank.io/blog/how-chess-accuracy-works.
- Dopasowanie stałych: `D:/agent-artifacts/chess_analysis/research/game-accuracy/fit_blog_anchors.py`, wyniki w `findings.md` obok.
