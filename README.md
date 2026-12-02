# Nauka debiutów

Lokalna aplikacja dla jednego użytkownika do nauki debiutów szachowych. Specyfikacja: [docs/opening-study-spec.md](docs/opening-study-spec.md), plan: [docs/opening-study-plan.md](docs/opening-study-plan.md).

Obecny zakres: strona do nauki (budowanie repertuaru, przeglądanie wariantów i błędów przeciwnika, zmiana własnego ruchu, analiza pozycji, ćwiczenie wariantów, czat z Claude'em, wyjaśnienia wariantów, eksport PGN) oraz API pozycji (legalne ruchy i statystyki z Lichess Opening Explorer), analizy na żywo (Stockfish), budowania repertuaru, ćwiczenia, eksportu PGN, czatu i wyjaśnień.

## Wymagania

- Windows 11, Python 3.12.
- [Stockfish](https://stockfishchess.org/download/) dla Windows.
- Do czatu i wyjaśnień wariantów: [Claude Code](https://code.claude.com/docs/en/setup) zalogowany na subskrypcję Claude (polecenie `claude`, potem `/login`). Bez logowania reszta aplikacji działa.

Do [uruchomienia w Dockerze](#uruchomienie-w-dockerze) wystarczy Docker Desktop: Python, Stockfish i Claude Code są w obrazie.

## Instalacja

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Ustaw w `config.yaml` co najmniej `engine.path` (plik Stockfisha) i `data_dir` (katalog poza repozytorium).

## Uruchomienie

```powershell
python -m chess_analysis --config config.yaml
```

Potem otwórz `http://127.0.0.1:8765` (port z `server.port`). Aplikację zatrzymuje `Ctrl+C`.

Serwer nasłuchuje tylko na `127.0.0.1` i odrzuca żądania z obcym nagłówkiem `Host` lub `Origin`.

## Uruchomienie w Dockerze

Na tym komputerze, w katalogu repozytorium:

```powershell
docker compose up -d --build --wait
```

Potem otwórz `http://127.0.0.1:8765`. Pierwsze budowanie obrazu pobiera pakiety i Stockfisha. `--wait` kończy polecenie dopiero, gdy aplikacja odpowiada, a gdy kontener się zatrzyma (np. przez błąd konfiguracji), kończy je błędem. `docker compose logs -f` pokazuje log, a `docker compose down` zatrzymuje aplikację. Niezatrzymana startuje razem z Docker Desktop.

Logowanie do czatu i wyjaśnień robi się raz, przy działającym kontenerze; polecenie podaje adres do otwarcia w przeglądarce:

```powershell
docker compose exec app claude auth login
```

Logowanie zostaje w wolumenie `chess-analysis_claude-login` i jest niezależne od Claude Code zainstalowanego w Windows. Usuwa je `docker compose down --volumes`. Komunikat czatu o braku logowania mówi o poleceniu `claude` i `/login`; w Dockerze zrób to poleceniem powyżej.

- **Konfiguracja:** kontener czyta ten sam `config.yaml` i zastępuje w nim tylko `data_dir` (katalog `D:/chess_analysis_data` zapisany w `compose.yaml`) oraz `engine.path` (Stockfish 19 dla Linuksa). Po zmianie `config.yaml`: `docker compose up -d --force-recreate --wait`. `data_dir` i `server.port` są też w `compose.yaml` (katalog danych i port); kontener nie startuje, gdy któraś z tych wartości różni się między plikami, i `docker compose logs` mówi, która. Po zmianie jednej z nich popraw drugi plik i uruchom to samo polecenie.
- **Aktualizacja:** po zmianie kodu ponów `docker compose up -d --build --wait`.
- **`LICHESS_TOKEN`:** kontener dostaje wartość ze zmiennej środowiskowej okna, w którym działa `docker compose up`. Bez niej kontener nie startuje (`up --wait` kończy się błędem, a `docker compose logs` mówi dlaczego), zamiast po cichu działać bez tokenu; pozostałe polecenia (`logs`, `down`, `exec`) nie wymagają zmiennej. Start bez tokenu na własne życzenie: plik `.env` obok `compose.yaml` z jedną linią `LICHESS_TOKEN=` (plik jest poza repozytorium). Docker przechowuje ją w ustawieniach kontenera (widać ją w `docker inspect` i `docker compose config`), nie w obrazie.
- **Jedno uruchomienie naraz:** przed startem w Dockerze zatrzymaj aplikację uruchomioną bez niego, i odwrotnie, bo obie pracują na tych samych danych.
- **Sieć:** port jest publikowany tylko na `127.0.0.1` komputera. W kontenerze `docker/start.py` przekazuje połączenia do serwera, który nadal słucha na pętli zwrotnej.

## Strona

U góry są sekcje `Repertuar`, `Partie` i `Katalog`; wybrana jest w adresie (`#repertoire`, `#games`, `#catalog`), więc odświeżenie strony do niej wraca. `Partie` to lista partii z chess.com (opis w [Zbiorze partii](#zbiór-partii)) i [przegląd partii](#przegląd-partii), a `Katalog` to ściągawka z pozycjami wariantów (opis w [Katalogu](#katalog)). W Repertuarze po lewej są debiuty, warianty i czat, w środku szachownica, przyciski ruchów i plan wariantu, po prawej analiza, mój ruch oraz zakładki `Ruchy`, `Błędy przeciwnika` i `Co grają ludzie` z legendą kategorii ruchów (po ćwiczeniu legenda jest pod `Kategorie ruchów` w jego karcie). Układ działa od szerokości 1280 px.

Wygląd to motyw „Klub szachowy”: wszystkie kolory, cienie, tekstury i czcionkę definiują zmienne CSS w `src/chess_analysis/web/static/theme.css`, a pozostałe arkusze tylko z nich korzystają (pilnują tego testy, razem z kontrastem tekstu WCAG AA). Drugi motyw to drugi zestaw wartości. Symbole i kolory kategorii ruchów to klasy `move-category` z `move_categories.css`.

- **Debiuty:** `Zbuduj` buduje repertuar i pokazuje postęp; `Zbuduj ponownie` korzysta z cache, a `Odśwież dane` pobiera dane explorera od nowa. W trakcie budowania przyciski budowania i zmiany ruchu są wyłączone. Po nieudanym budowaniu zostaje poprzedni repertuar, a pod debiutem stoi przyczyna.
- **Wariant:** ruchy przechodzi się przyciskami i strzałkami w lewo i w prawo; `Pozycja docelowa` prowadzi na koniec linii głównej. Błąd przeciwnika pokazuje na szachownicy ten ruch i linię karzącą.
- **Szachownica:** z wyświetlanej pozycji można zagrać dowolny legalny ruch (kliknięciem albo przeciągnięciem, także z wyborem figury przy promocji); `Wróć do wariantu` wraca tam, skąd odeszło się od linii.
- **Tabela ruchów:** pozycje z cache pojawiają się od razu. O inne strona pyta explorer dopiero, gdy pozycja zostaje na szachownicy, i zadaje jedno takie pytanie naraz.
- **Mój ruch:** w pozycji użytkownika można zapisać dowolny legalny ruch albo przywrócić polecany; repertuar buduje się wtedy od nowa. Lista `Twoje ruchy` pokazuje wszystkie zapisane wybory, także te, przez które nie przechodzi już żadna linia, ze stratą każdego. Wybór, który traci więcej niż `repertoire.max_own_move_loss`, ma ostrzeżenie. Stratę liczy budowanie, więc pojawia się po jego udanym zakończeniu.
- **Analiza:** silnik analizuje na żywo wyświetlaną pozycję. Pasek po lewej stronie szachownicy pokazuje ocenę z punktu widzenia białych (`+0,8`, `-1,5`, `M3`, `-M2`, po końcu partii `1-0`, `0-1` albo `½-½`), jego podział odpowiada oczekiwanemu wynikowi białych i obraca się razem z szachownicą. Panel po prawej pokazuje osiąganą głębokość i linie silnika. Przełącznik `na żywo` wyłącza analizę do przeładowania strony; pasek i panel mówią wtedy „analiza wyłączona”. Liczbę linii, głębokość i `bez limitu` aplikacja zapamiętuje. Silnik liczy tylko wtedy, gdy strona pokazuje tę szachownicę (inna sekcja aplikacji zatrzymuje analizę). Aplikacja analizuje dla jednego okna naraz: pozostałe pokazują, że analizę przejęło inne.
- **Kategorie ruchów:** ruch, który prowadzi do wyświetlanej pozycji, dostaje kategorię: książkowy, genialny (`!!`), wspaniały (`!`), najlepszy, bardzo dobry (kciuk w górę), dobry, niedokładność, błąd, poważny błąd albo przeoczenie (progi `classification`; [reguły](#kategorie-ruchów)). Jej znak stoi przy polu docelowym na szachownicy i przy ruchu na liście ruchów (także po ćwiczeniu), gdy analizy pozycji przed ruchem i po nim mają głębokość co najmniej `classification.min_depth`, a baza mistrzów odpowiedziała (część ruchów silnika czeka jeszcze na [analizę z dwiema liniami](#kategorie-ruchów)); w miarę pogłębiania analizy kategoria może się zmienić. Przerywana obwódka znaczy „bez danych o teorii”: bazy mistrzów nie dało się zapytać (brak sieci lub tokenu) albo droga do pozycji od początku partii nie jest znana. Kategorie zostają przy ruchach do przeładowania strony. Przy wyłączonej analizie nowe ruchy ich nie dostają.
- **Zapisane linie:** `Checkpoint` (w karcie `Zapisane linie`, w Repertuarze, przy ćwiczeniu, w przeglądzie partii i na szachownicy katalogu) nagrywa każdy następny ruch od wyświetlanej pozycji i zapisuje linię po każdym ruchu; linia bez ruchów nie powstaje. Nagrywanie kończy cofnięcie ruchu (`Wstecz`, strzałka w lewo, wcześniejszy ruch na liście; cofnięte ruchy wypadają z linii, więc cofnięcie wszystkich usuwa linię), a bez usuwania ruchów z linii: `Zakończ`, mat, pat lub remis z zasad, `Początek`, `Wróć do wariantu`, `Wróć do partii`, `Pozycja docelowa` spoza wariantu (w partii `Koniec partii` spoza jej przebiegu), `Pozycja katalogowa` spoza linii albo zza tej pozycji, `Wróć do katalogu`, linię zejścia z repertuaru, ruch z listy leżący na innej drodze niż nagrywana, wybór wariantu, debiutu lub partii, przejście na błąd przeciwnika, `Twoje ruchy`, linię Claude'a albo zapisaną, zmiana sekcji, początek, koniec i opuszczenie ćwiczenia. W ćwiczeniu nagrywane są ruchy, które ćwiczenie przyjęło, razem z odpowiedziami aplikacji, a lista linii czeka w nim za przyciskiem, bo może zdradzić ruchy. Po końcu ćwiczenia checkpoint nagrywa od przeglądanej pozycji ruchy przechodzone do przodu. Gwiazdkowane linie są na górze; nazwę i notatkę zmienia `Edytuj`, a kliknięcie linii pokazuje na szachownicy do nauki (w przeglądzie partii na szachownicy partii, a w katalogu na szachownicy katalogu) jej checkpoint, od którego przechodzi się ją ruch po ruchu. Z pozycji, do której strona nie zna drogi od początku partii (np. linia Claude'a z nieoglądanej pozycji), nagrywać nie można.
- **Czat** (w Repertuarze; [przegląd partii](#przegląd-partii) i [katalog](#katalog) mają osobne): pytanie dotyczy wyświetlanej pozycji i pokazanego wariantu; `Enter` wysyła, `Shift+Enter` zaczyna nowy wiersz. Linia, którą pokazuje Claude, trafia od razu na szachownicę (z pierwszym ruchem) i zostaje w rozmowie jako przycisk; `Wróć do wariantu` wraca tam, skąd się na nią przeszło. Linia z odpowiedzi o innym debiucie niż wybrany czeka na kliknięcie. `Przerwij` zatrzymuje odpowiedź, a `Nowa rozmowa` czyści rozmowę.
- **Plan wariantu:** `Wyjaśnij plan` prosi Claude'a o wyjaśnienie pokazanego wariantu; zapisane pojawia się od razu, także po przeładowaniu strony, a `Wygeneruj od nowa` zastępuje je nowym.
- **Twoje partie z tej pozycji:** karta w prawym panelu przy szachownicy Repertuaru, ćwiczenia, [przeglądu partii](#przegląd-partii) i [katalogu](#katalog), pod analizą silnika i listą ruchów (w Repertuarze także pod `Mój ruch`; tam lista ruchów kończy się w oknie i przewija się za pokazanym ruchem, więc do karty przewija się prawy panel), pokazuje [zebrane partie, które przeszły przez wyświetlaną pozycję](#wyszukiwanie-pozycji-w-partiach), od strony koloru debiutu (w przeglądzie: Twojego koloru w oglądanej partii, bez niej samej). Nagłówek ma liczbę partii i bilans (wygrane-remisy-porażki), pod nim są pola `Dni wstecz` i `Do ruchu` oraz lista od najnowszej: data, przeciwnik z rankingiem, wynik, tempo, numer ruchu i dalszy ruch z kategorią albo „koniec partii”. Kliknięcie partii otwiera jej przegląd na tej pozycji. Zmiana pól zapisuje się w [ustawieniach](#ustawienia) i obowiązuje przy wszystkich szachownicach; wartość spoza zakresu nie jest przyjmowana. Kartę można zwinąć (na wszystkich szachownicach, do przeładowania strony). Nowa partia i zakończona analiza pojawiają się na widocznej karcie bez przeładowania; karta pyta tylko, gdy jest na ekranie, a w ćwiczeniu pojawia się dopiero po jego końcu.

## Kategorie ruchów

Kategorii jest dziesięć, a o ruchu decyduje pierwsza spełniona reguła (specyfikacja [partii z pozycją i kategorii](docs/position-games-and-categories-spec.md), rozdział 4.8): książkowy, genialny, wspaniały, najlepszy (pierwszy ruch silnika), bardzo dobry (strata najwyżej `classification.excellent_max_loss`), poważny błąd, przeoczenie, błąd, niedokładność i dobry. Te same reguły obowiązują w analizie partii i na żywo.

- **Genialny** to poświęcenie figury: po ruchu przeciwnik może na polu skoczka, gońca, wieży albo hetmana wygrać legalnymi biciami co najmniej `classification.brilliant_min_sacrifice` pionów więcej, niż ruch zbił. Liczy się figura, która się ruszyła, albo taka, której przed ostatnim ruchem przeciwnika nie dało się tak wygrać, o ile istniał ruch niedający szacha, po którym nie ofiarowano żadnej figury; strata wymuszona (widełki, podwójny atak) nie jest poświęceniem. Figura powstała z promocji nie jest ofiarowana w ruchu, który ją promuje. Ponadto ruch jest pierwszym ruchem silnika albo bardzo dobry, jego stronie zostaje oczekiwany wynik co najmniej `classification.brilliant_min_result`, a alternatywa daje mniej niż `classification.brilliant_max_alternative`.
- **Wspaniały** to pierwszy ruch silnika, który przewyższa drugi o co najmniej `classification.great_min_gap` oczekiwanego wyniku, w pozycji z co najmniej dwoma legalnymi ruchami, i nie jest prostym odbiciem.
- Genialny ruch silnika i ruch wspaniały wymagają jeszcze analizy pozycji przed ruchem z dwiema liniami, na tej samej głębokości co zwykła. Aplikacja liczy ją tylko dla ruchu, którego kategoria może od niej zależeć: pierwszego ruchu silnika, który nie jest książkowy, w pozycji z co najmniej dwoma legalnymi ruchami, i który może zostać genialny albo wspaniały. W [analizie partii](#analiza-partii) liczy ją proces w tle, na żywo [proces na żywo](#analiza-na-żywo) do `classification.min_depth`. Bez niej (awaria silnika) ruch dostaje kategorię z dalszych reguł.

## Ćwiczenie

`Ćwicz` przy wariancie albo `Ćwicz losowy wariant` (częstszy wariant wypada częściej) zastępuje stronę do nauki szachownicą ćwiczenia. Aplikacja gra ruchy wyjściowe i ruchy przeciwnika z linii głównej, a swoje ruchy wykonuje się przeciąganiem albo kliknięciem. Po pierwszym błędzie w pozycji próbuje się jeszcze raz; od drugiego właściwy ruch jest podświetlony. W trakcie ćwiczenia nie ma paska ani panelu analizy, a silnik nie liczy. Na końcu linii widać pozycję docelową i liczbę błędów; pojawiają się pasek i panel analizy, a ruchy ćwiczenia można przejść przyciskami, strzałkami w lewo i w prawo albo kliknięciem w ruch. Przy wariancie zapisuje się liczba przejść, błędy z ostatniego i jego data (`data_dir/practice`). Ćwiczenie korzysta tylko z zapisanego repertuaru, więc działa bez sieci, Stockfisha i Claude'a (bez Stockfisha panel analizy po ćwiczeniu pokazuje błąd silnika).

| Żądanie | Działanie |
|---|---|
| `POST /api/practice/sessions` z `{"opening_id": ..., "variant_id": ...}` | nowe ćwiczenie (201); bez `variant_id` wariant jest losowany według udziału; nieznany lub niezbudowany debiut i nieznany wariant dają 404 |
| `POST /api/practice/sessions/{id}/moves` z `{"move": ...}` | ocena ruchu (UCI); nielegalny ruch daje 422 i nie liczy się jako błąd, nieznane ćwiczenie 404, zakończone 409 |

Obie odpowiadają stanem ćwiczenia: zagrane ruchy, pozycja i legalne ruchy, a właściwy ruch (`hint`) dopiero po drugim błędzie w pozycji. Ćwiczenia żyją do zatrzymania aplikacji. Gdy przebudowa repertuaru zmieni linię ćwiczonego wariantu, następny ruch daje 409 i ćwiczenie trzeba zacząć od nowa; przebudowa, która linii nie zmienia, nie przeszkadza.

## Konfiguracja

Wszystkie klucze w `config.yaml` są wymagane; kod nie ma wartości domyślnych. Przy brakującym, nieznanym lub błędnym kluczu aplikacja nie startuje i podaje jego nazwę.

| Klucz | Znaczenie |
|---|---|
| `server.port` | port serwera (1-65535) |
| `data_dir` | katalog na dane aplikacji |
| `engine.path` | plik wykonywalny Stockfisha; musi istnieć |
| `engine.live.threads`, `engine.live.hash_mb` | wątki i pamięć (MB) procesu na żywo, który analizuje wyświetlaną pozycję |
| `engine.background.processes` | liczba procesów Stockfisha w tle (dodatnia liczba całkowita); analiza partii zleca pozycje jednej partii równolegle, najwyżej tyle naraz, ile jest procesów |
| `engine.background.threads`, `engine.background.hash_mb` | wątki i pamięć (MB) każdego procesu w tle: budowanie repertuaru, narzędzie analizy Claude'a i analiza partii |
| `engine.build_depth` | głębokość analizy przy budowaniu repertuaru |
| `engine.analysis_depth` (8-30), `engine.analysis_lines` (1-10) | wartości startowe analizy wyświetlanej pozycji |
| `explorer.url` | adres Lichess Opening Explorer |
| `explorer.ratings` | przedziały rankingowe Lichess: 0, 1000, 1200, 1400, 1600, 1800, 2000, 2200, 2500 |
| `explorer.speeds` | tempa: `ultraBullet`, `bullet`, `blitz`, `rapid`, `classical`, `correspondence` |
| `explorer.request_interval_seconds` | najmniejszy odstęp w sekundach między zapytaniami do explorera (więcej niż 0) |
| `repertoire.variant_count` | liczba wariantów na debiut |
| `repertoire.split_move` | numer ruchu, do którego drzewo się rozgałęzia |
| `repertoire.min_move`, `repertoire.target_move` | minimalna i docelowa długość linii w ruchach; `min_move` nie większe niż `target_move` |
| `repertoire.min_branch_share`, `repertoire.min_own_move_share` | minimalny udział ruchu przeciwnika i własnego (0-1) |
| `repertoire.min_path_share` | najmniejsze prawdopodobieństwo ścieżki, przy którym pozycja jest jeszcze rozwijana (0-1) |
| `repertoire.max_own_move_loss` | największa dopuszczalna strata własnego ruchu (0-1) |
| `repertoire.min_mistake_share`, `repertoire.opponent_mistake_loss` | progi błędu przeciwnika: udział i strata (0-1) |
| `repertoire.min_move_games`, `repertoire.min_position_games` | minimalna liczba partii dla ruchu i pozycji |
| `catalog.position_move` | numer ruchu użytkownika, po którym linia główna daje pozycję katalogową; od `repertoire.min_move` do `repertoire.target_move` |
| `catalog.min_own_games` | liczba Twoich partii w wariancie, od której budowanie dodaje go do repertuaru |
| `classification.excellent_max_loss`, `classification.good_max_loss`, `classification.inaccuracy_max_loss`, `classification.mistake_max_loss` | największa strata (0-1) ruchu bardzo dobrego, dobrego, niedokładności i błędu; muszą być niemalejące |
| `classification.great_min_gap` | o ile (0-1) oczekiwany wynik najlepszego ruchu musi przewyższać drugi, by ruch był wspaniały |
| `classification.brilliant_min_sacrifice` | najmniejsza ofiara (w pionach, liczba całkowita od 1) ruchu genialnego |
| `classification.brilliant_min_result` | najmniejszy oczekiwany wynik (0-1) strony po ruchu genialnym |
| `classification.brilliant_max_alternative` | ruch jest genialny tylko, gdy alternatywa daje oczekiwany wynik (0-1) mniejszy niż ten |
| `classification.material_loss_points` | najmniejsza utrata materiału (w pionach), przy której duża strata jest poważnym błędem |
| `classification.miss_material_gain` | najmniejszy niewykorzystany zysk materiału (w pionach), który daje przeoczenie |
| `classification.material_horizon_plies` | liczba półruchów linii silnika, po której liczy się materiał (trwająca wymiana jest doliczana do końca) |
| `classification.min_depth` | najmniejsza głębokość obu analiz przy klasyfikacji ruchu na szachownicy |
| `classification.book_min_games` | najmniejsza liczba partii mistrzów, przy której ruch jest książkowy |
| `openings` | lista debiutów: `id` (małe litery, cyfry, myślniki), `name`, `moves` (ruchy w SAN od pozycji początkowej), `color` (`white` lub `black`) |
| `assistant.model` | model Claude'a |
| `chess_com.username` | nazwa konta chess.com, którego partie trafiają do zbioru (litery, cyfry, `_`, `-`) |
| `chess_com.user_agent` | nagłówek `User-Agent` zapytań do chess.com (ASCII): nazwa narzędzia bez danych osobowych; możesz dopisać kontakt |
| `chess_com.poll_seconds` | odstęp w sekundach między sprawdzeniami bieżącego miesiąca (liczba całkowita od 1) |
| `chess_com.idle_poll_seconds` | dłuższy odstęp w sekundach, gdy od dawna nie ma nowej partii (liczba całkowita od 1) |
| `chess_com.idle_after_minutes` | po ilu minutach bez nowej partii obowiązuje dłuższy odstęp (liczba całkowita od 1) |
| `games.analysis_depth` | głębokość analizy każdej pozycji zebranej partii (liczba całkowita od 1) |
| `position_search.days` (1-90), `position_search.max_move` (1-20) | wartości startowe [wyszukiwania pozycji w partiach](#wyszukiwanie-pozycji-w-partiach): ile dni wstecz i do którego ruchu partii; dni wstecz to też zasięg, którego [miesiące aplikacja pobiera](#zbiór-partii) |

Token Lichess nie należy do konfiguracji: aplikacja czyta go przy starcie ze zmiennej środowiskowej `LICHESS_TOKEN` (token bez żadnych uprawnień, tworzony w ustawieniach konta Lichess). Bez tokenu aplikacja startuje i odpowiada z cache, a pytanie o nową pozycję kończy się komunikatem o tokenie.

## Dane explorera

Odpowiedzi explorera są zapisywane w `data_dir/explorer_cache` i nie wygasają. Klucz wpisu obejmuje pozycję, `explorer.url`, `explorer.ratings` i `explorer.speeds`, więc po zmianie filtrów dane są pobierane od nowa. Ruchy książkowe pochodzą z bazy partii mistrzów (`explorer.url` ze ścieżką `/masters`); jej wpisy leżą w tym samym katalogu i nie zależą od filtrów. Zapytania do obu baz idą po jednym, ze wspólnym odstępem i tym samym tokenem; po statusie 429 aplikacja czeka 60 s i próbuje jeszcze raz.

`GET /api/positions?fen=<FEN>` zwraca legalne ruchy (z pozycją po każdym) i statystyki. Z parametrem `cached_only=true` odpowiada bez zapytania do explorera, a dla pozycji spoza cache `statistics` jest puste. Błąd explorera trafia do pola `error`, a legalne ruchy są zwracane mimo niego.

## Dwa procesy Stockfisha

Aplikacja uruchamia Stockfisha w procesie na żywo i w `engine.background.processes` procesach w tle (w `config.yaml` 1), każdy z własnymi wątkami i pamięcią. Proces na żywo obsługuje wyłącznie analizę wyświetlanej pozycji. Procesy w tle obsługują budowanie repertuaru, narzędzie `analyze_position` Claude'a i [analizę partii](#analiza-partii); każdy liczy jedną analizę naraz, a zlecenie idzie na pierwszy wolny proces. Analiza partii przepuszcza dwa pozostałe rodzaje pracy i czeka, dopóki trwa budowanie. Analiza partii zleca pozycje jednej partii równolegle, najwyżej tyle naraz, ile jest procesów w tle, a wynik składa w kolejności partii; kolejka nadal analizuje jedną partię naraz. Ta sama pozycja z tymi samymi parametrami nie jest liczona jednocześnie na dwóch procesach: cache wyników jest wspólny. Każdy proces startuje przy pierwszym użyciu, a po awarii uruchamia go ponownie następne użycie; awaria jednego nie zatrzymuje pozostałych. Przerwanie analizy partii (zamknięcie aplikacji, porzucenie, **Analizuj ponownie**) przerywa jej wyszukiwania na wszystkich procesach, a zamknięcie aplikacji kończy wszystkie procesy.

**Obciążenie.** Wątki wszystkich procesów w tle (`engine.background.processes` razy `engine.background.threads`) razem z wątkami procesu na żywo (`engine.live.threads`) nie powinny przekraczać liczby wątków procesora. Wyniki jednej pozycji mogą się różnić o kilka setnych piona przy innej liczbie procesów, bo Stockfish zachowuje w pamięci to, co znalazł w poprzednich wyszukiwaniach; kategorie ruchów zwykle zostają te same.

## Analiza na żywo

`GET /api/live?moves=<ruchy>&lines=<1-10>&depth=<0 lub 8-30>` analizuje coraz głębiej pozycję po ruchach `moves` od pozycji początkowej (UCI, rozdzielone przecinkami; bez ruchów pozycja początkowa) i odpowiada strumieniem zdarzeń SSE. Z parametrem `fen=<FEN>` ruchy liczą się od tej pozycji (dla pozycji, do której droga nie jest znana). `depth=0` to analiza bez limitu.

| Zdarzenie | Dane |
|---|---|
| `analysis` | `fen`, `depth` (osiągnięta głębokość), `score` (ocena pierwszej linii), `white_expected_score` (oczekiwany wynik białych 0-1 według tej oceny), `lines` (od najlepszej: `score` i `moves` w UCI i SAN). Ocena jest z punktu widzenia białych: `cp` w setnych piona albo `mate`, liczba ruchów do mata, ujemna, gdy matują czarne |
| `done` | `fen`, `reason` i `result`. `reason`: `completed` (osiągnięta żądana głębokość), `game_over` (brak legalnych ruchów; `result` to `1-0`, `0-1` albo `1/2-1/2`, poza tym `null`), `superseded` (przyszło nowsze żądanie) |
| `classification` | kategoria ostatniego ruchu z `moves` (specyfikacja partii, rozdziały 4.4 i 4.5): `ply` (numer tego ruchu w `moves`, od 1), `category` (`book`, `brilliant`, `great`, `best`, `excellent`, `good`, `inaccuracy`, `mistake`, `blunder`, `miss`), `loss` (strata oczekiwanego wyniku 0-1), `book_unknown` (ruch oceniony bez danych o teorii) |
| `error` | `message` dla użytkownika (awaria silnika); następne żądanie uruchamia proces ponownie |

**Klasyfikacja na żywo.** Gdy do pozycji prowadzi ruch z `moves`, pozycja przed nim jest najpierw analizowana jedną linią do głębokości `classification.min_depth`, chyba że taki wynik (z dowolną liczbą linii) jest już zapamiętany; dopiero potem analiza wyświetlanej pozycji. Szuka ona co najmniej do `classification.min_depth`, także przy mniejszym `depth`, ale zdarzenia `analysis` nie wychodzą poza żądaną głębokość. Gdy kategoria ruchu może zależeć od [dwóch linii](#kategorie-ruchów) pozycji przed nim, analiza wyświetlanej pozycji po osiągnięciu `classification.min_depth` i po odpowiedzi bazy mistrzów przerywa się na ich policzenie do tej głębokości, a potem rusza dalej od początku (pokazywane wyniki tylko się pogłębiają); wystarcza też zapamiętana analiza tej pozycji z co najmniej dwiema liniami i tej głębokości. Pierwsze `classification` przychodzi, gdy te analizy mają tę głębokość i jest odpowiedź bazy mistrzów, a następne, gdy pogłębianie zmienia kategorię lub stratę. Ruch kończący partię matem lub patem potrzebuje tylko analiz pozycji przed nim; gdy silnik nie zrobi pierwszej, strumień podaje sam wynik, a gdy nie zrobi tej z dwiema liniami, ruch jest oceniony bez niej. Przy ruchu, który nie kończy partii, awaria na dwóch liniach daje `classification` ocenione bez nich, a potem `error`. Błąd przeciwnika przed ruchem liczy się, gdy w chwili żądania zapamiętana jest analiza pozycji dwa półruchy wstecz o tej głębokości.

Pytanie do bazy mistrzów nie wstrzymuje analizy. Ścieżka z cache explorera dostaje odpowiedź od razu; o inną pyta osobny wątek, który zajmuje się tylko najnowszym żądaniem. `done` czeka na tę odpowiedź (i na dwie linie, gdy okażą się potrzebne), chyba że przyszło nowsze żądanie. Z parametrem `fen` innym niż pozycja początkowa nie wiadomo, jak powstała pozycja, więc ruch ma `book_unknown`.

Liczy się tylko ostatnie żądanie: przerywa trwającą analizę, a poprzedni strumień kończy zdarzeniem `done` bez dalszych wyników. Przerywa ją też zamknięcie połączenia. Po `done` i `error` klient zamyka strumień (`EventSource` sam by go wznowił). Zdarzenia `analysis` przychodzą najwyżej 5 razy na sekundę, z rosnącą głębokością. Pozycja odwiedzona ponownie od startu aplikacji dostaje od razu ostatni najgłębszy wynik dla tej liczby linii, a analiza zaczyna się od nowa i kolejne wyniki przychodzą, gdy są głębsze. Analiza na żywo nie zapisuje cache na dysku. Błędny parametr i nielegalny ruch dają 422.

`GET /api/analysis/defaults` zwraca wartości startowe `depth` i `lines` z konfiguracji; strona proponuje tę głębokość po wyłączeniu `bez limitu`, gdy limit nie był wcześniej wybrany.

Wyniki analiz procesu w tle są zapisywane w `data_dir/cache/engine` i używane ponownie. Po zmianie wersji Stockfisha usuń ten katalog.

## Repertuar

Repertuar to warianty debiutu zbudowane według rozdziału 4 specyfikacji z danych explorera i analiz Stockfisha (głębokość `engine.build_depth`).

| Żądanie | Działanie |
|---|---|
| `GET /api/openings` | debiuty; `repertoire` (puste przed zbudowaniem) i `build` (stan ostatniego budowania od startu aplikacji) |
| `POST /api/openings/{id}/build` z `{"refresh": false}` | budowanie w tle (202); `true` pobiera dane explorera od nowa; w trakcie innego budowania 409 |
| `GET /api/openings/{id}/build/events` | strumień SSE: `progress` (`stage`, `done`, `total`), potem `done` albo `error` (`message`); klient zamyka strumień po jednym z dwóch ostatnich |
| `GET /api/openings/{id}` | warianty z liniami, moimi ruchami (polecany, własny wybór, straty), błędami przeciwnika i zapisanymi wyborami (`choices`: `fen`, `move`, `assessment` ze stratą `loss` i ostrzeżeniem `warning`, puste do udanego budowania z tym wyborem); przed zbudowaniem 404 |
| `PUT /api/openings/{id}/choices` z `{"fen": ..., "move": ...}` | zapis własnego ruchu (UCI) albo jego usunięcie (`null`) i przebudowa (202) |

**Warianty z Twoich partii.** Do `repertoire.variant_count` wariantów wybranych z explorera budowanie dodaje każdy inny wariant, który ma w zbiorze co najmniej `catalog.min_own_games` partii tego debiutu (specyfikacja [partii i katalogu](docs/games-and-catalog-spec.md), rozdział 4.13); najpierw te z największą liczbą partii. W linii głównej takiego wariantu przeciwnik gra do ruchu `repertoire.split_move` to, co w tej pozycji najczęściej grali przeciwnicy w tych partiach, a Ty ruch repertuaru; dalej, a także od pozycji, do której żadna z tych partii nie doszła, linia jest przedłużana danymi explorera jak w pozostałych wariantach. Wariant ma `from_own_games: true`; jego udział to udział w drzewie explorera, a 0, gdy drzewo takiego wariantu nie ma (wtedy losowy wariant w ćwiczeniu go nie wybiera). Błędy przeciwnika, wyjaśnienia, ćwiczenie i eksport działają jak dla innych wariantów.

W postępie `stage` `tree` liczy procent partii rozdzielonych na warianty, a `lines` i `mistakes` gotowe warianty. W wariancie `ply` to liczba ruchów linii głównej zagranych przed daną pozycją.

Pierwsze budowanie debiutu trwa przy wartościach startowych kilka minut (cel: do 10), głównie przez czas silnika i odstępy między zapytaniami do explorera. Przebudowa bez zmian korzysta tylko z cache. Nieudane budowanie zostawia poprzedni repertuar. Naraz działa jedno budowanie, a zamknięcie aplikacji je przerywa.

Repertuary są zapisywane w `data_dir/repertoires`, a własne ruchy w `data_dir/choices` (osobno dla każdego debiutu, dla pozycji bez liczników ruchów, więc także przy transpozycji; obok ruchu zapisuje się numer ruchu partii, z którego strona numeruje ruchy w tej pozycji poza liniami wariantów). Wybór zapisany bez numeru, przez wcześniejszą wersję aplikacji, numeruje od 1, dopóki nie zapisze się go ponownie. Po zmianie progów w konfiguracji zbuduj debiut ponownie; po zmianie ruchów wyjściowych lub koloru stary repertuar nie jest pokazywany.

## Eksport PGN

Przycisk "Pobierz PGN" przy zbudowanym debiucie (`GET /api/openings/{id}/pgn`) pobiera plik `<id>.pgn` w UTF-8, po jednej partii na wariant. Partia prowadzi od pozycji początkowej linią główną do pozycji docelowej. Błędy przeciwnika są wariantami z komentarzem (udział i strata) i linią karzącą; błąd będący ruchem z linii głównej stoi jako wariant obok niej, a błąd w pozycji docelowej po powtórzonym ostatnim ruchu, bo wariant PGN potrzebuje ruchu, obok którego stoi. Zapisane wyjaśnienie Claude'a kończy partię wariantu jako komentarz. Przed zbudowaniem debiutu trasa zwraca 404. Eksport korzysta tylko z zapisanego repertuaru i zapisanych wyjaśnień, więc działa bez sieci.

## Czat z Claude'em

`POST /api/chat` z polami `message`, `fen` (wyświetlana pozycja) oraz opcjonalnymi `opening_id` i `variant_id` albo, w przeglądzie partii, `game_id` (`uuid` partii ze zbioru) odpowiada strumieniem zdarzeń SSE. Pytanie z katalogu ma `catalog: true`, wymaga `opening_id` i `variant_id` i wyklucza `game_id`. Dane każdego zdarzenia to JSON:

| Zdarzenie | Dane |
|---|---|
| `text` | `text`: kolejny fragment odpowiedzi (zwykły tekst) |
| `board` | linia do pokazania na szachownicy: `fen` (pozycja wyjściowa), `moves` (`uci`, `san` i `fen` po ruchu), `caption` |
| `error` | `kind` i `message` dla użytkownika |
| `done` | puste; odpowiedź jest pełna |

Strumień kończy się jednym zdarzeniem `done` albo `error`. Jedno pytanie do Claude'a może wykonać do 20 zapytań do modelu (wliczając te po wywołaniach narzędzi); gdy potrzebuje więcej, kończy się błędem `too_many_steps`. Wartości `kind`: `not_logged_in`, `not_subscription`, `rate_limited`, `unreachable`, `server_error`, `too_many_steps`, `timeout`, `interrupted`, `unavailable`, `unexpected_permissions`, `failed`. Błędna pozycja, nieznany debiut, wariant spoza repertuaru tego debiutu, pusta wiadomość, nieznana partia, `game_id` razem z `opening_id` lub `variant_id` oraz `catalog: true` bez debiutu albo wariantu lub z `game_id` dają 422, a nieczytelny plik wyborów debiutu partii i, przy pytaniu z katalogu, nieczytelny plik opisów 500.

Są trzy rozmowy, każda z własną instrukcją systemową. Pytania z `game_id` dotyczą jednej partii naraz (pytanie o inną partię zaczyna tę rozmowę od nowa). Pytania z `catalog: true` tworzą jedną rozmowę dla całego katalogu, która trwa przy zmianie wariantu i debiutu. Pozostałe pytania to rozmowa o repertuarze. Rozmowa trwa do `DELETE /api/chat` (z parametrem `catalog=true` kończy rozmowę katalogu, z `game_id=<uuid>` rozmowę o partiach, bez parametrów rozmowę o repertuarze; oba parametry naraz dają 422) albo zatrzymania aplikacji i nie jest zapisywana; po błędzie samej sesji (m.in. wygasłe logowanie) następna wiadomość zaczyna nową. Pytania jednej rozmowy są obsługiwane po jednym. Zamknięcie strumienia przez przeglądarkę przerywa odpowiedź, a rozmowa trwa dalej.

Claude ma wyłącznie narzędzia `get_study_context` (wyświetlana pozycja i wariant z linią główną i błędami przeciwnika), `get_game_context` (przeglądana partia: kolory i rankingi, tempo, wynik, ruchy z kategoriami, stratą i czasem z zegara, bieżący ruch, debiut i zejście z repertuaru; bez nazw graczy; poza rozmową o partii zwraca błąd), `analyze_position` (Stockfish), `opening_statistics` (explorer) i `show_line` (szachownica), w rozmowach także `find_position_games` (partie z wyświetlaną pozycją, opis niżej), a przy [opisie katalogowym](#katalog-opisy-pozycji) dodatkowo `record_catalog_description`: bez plików, terminala, sieci, innych serwerów MCP i ustawień użytkownika. Rozmowa katalogu nie ma `get_game_context`, a jej `get_study_context` podaje też `catalog_description`: [opis katalogowy](#katalog-opisy-pozycji) wariantu z chwili pytania (`fen`, czyli pierwsze cztery pola FEN pozycji, której dotyczą opis i pola jego figur, także gdy przy `outdated` nie jest to już pozycja katalogowa; `motifs`, `pieces`, `state`, `outdated`) albo `null`, gdy wariant go nie ma. Czat nie zmienia opisów. Działa na logowaniu zainstalowanego Claude Code, w pustym katalogu `data_dir/assistant`. Przed uruchomieniem Claude'a aplikacja usuwa ze swojego środowiska zmienne `ANTHROPIC_*` i `CLAUDE*` (poza `CLAUDE_CONFIG_DIR`), a bez logowania subskrypcją nie wysyła pytania. Korzystanie liczy się do limitów planu. Wersja `claude-agent-sdk` jest przypięta w `pyproject.toml`, bo zawarty w niej Claude Code egzekwuje te ograniczenia.

`find_position_games` szuka wyświetlanej pozycji w zebranych partiach, w których użytkownik grał kolorem debiutu, a w rozmowie o partii kolorem, którym grał w niej, bez niej samej; zasięg jest ten z `/api/settings/position-search` (specyfikacja [partii z pozycją](docs/position-games-and-categories-spec.md), rozdziały 4.1 i 4.6). Daje partie stronami po 50, od najnowszej; jedyne wejście to `page` (od 1, domyślnie 1), a strona dalsza niż ostatnia jest pusta. Zwraca pozycję, ustawienia, stan (`searched`, `initial_position`, `out_of_range`), brakujące miesiące, bilans wszystkich pasujących partii, ich liczbę (`matching_games`), numer strony, `has_next_page` oraz dla każdej partii strony datę (UTC), wynik, tempo, numer ruchu, dalszy ruch z kategorią i to, czy partia skończyła się na tej pozycji; bez nazw i rankingów przeciwników, identyfikatorów i adresów partii. Bez debiutu i bez partii zwraca błąd. Wyjaśnienie wariantu i opis katalogowy nie mają tego narzędzia.

## Wyjaśnienia wariantów

`POST /api/openings/{id}/variants/{variant_id}/explanation` z `{"regenerate": false}` odpowiada strumieniem zdarzeń czatu. Zapisane wyjaśnienie przychodzi od razu, bez pytania do Claude'a; gdy go nie ma albo przy `true`, Claude pisze nowe (sekcje: struktura pionów, rozstawienie figur, plan na dalszą grę, błędy przeciwnika) w osobnej rozmowie, niezależnej od czatu i `DELETE /api/chat`. Zapisywana jest tylko pełna odpowiedź, tuż przed zdarzeniem `done`: przerwany strumień, błąd i pusta odpowiedź zostawiają poprzednie wyjaśnienie. Nieudany zapis kończy strumień błędem `not_saved`. Nieznany albo niezbudowany debiut i nieznany wariant dają 404.

Wyjaśnienia są zapisywane w `data_dir/explanations`, razem z linią główną, której dotyczą. Gdy przebudowa zmieni linię główną, stare wyjaśnienie nie jest pokazywane ani eksportowane. `GET /api/openings/{id}` podaje aktualne wyjaśnienie w polu `explanation` wariantu.

## Zbiór partii

Aplikacja zbiera partie konta `chess_com.username` z publicznego API chess.com (archiwa miesięczne), bez logowania i bez tokenu. Specyfikacja: [docs/games-and-catalog-spec.md](docs/games-and-catalog-spec.md), rozdział 4.8.

- Po starcie, dopóki aplikacja działa, sprawdzany jest bieżący miesiąc (UTC) co `chess_com.poll_seconds`; po `chess_com.idle_after_minutes` bez nowej partii co `chess_com.idle_poll_seconds`. Nowa partia z bieżącego miesiąca (w jego pierwszej dobie także z poprzedniego) albo `POST /api/games/sync` przywraca krótki odstęp. W pierwszej dobie miesiąca sprawdzany jest też poprzedni.
- **Miesiące zasięgu** ([specyfikacja](docs/position-games-and-categories-spec.md), rozdział 4.4) to miesiące UTC, które nachodzą na ostatnie dni wstecz z [ustawień](#ustawienia). Miesiąc jest kompletny, gdy został pomyślnie pobrany co najmniej 24 h po swoim końcu (także na żądanie; odpowiedź 404 to miesiąc bez partii). Każde sprawdzenie pobiera po bieżącym miesiącu także niekompletne miesiące zasięgu, od najnowszego, więc po starcie i po zmianie dni (która zleca sprawdzenie od razu) dociągane są brakujące, a kompletnych aplikacja już nie pobiera. Nieudany miesiąc czeka na następne sprawdzenie, a jego błąd widać w stanie synchronizacji. Partie ze starszych miesięcy nie skracają odstępu; zmniejszenie zasięgu niczego nie usuwa. Przy nieczytelnym pliku ustawień starsze miesiące czekają na następny wybór zasięgu.
- Sprawdzenie wysyła `If-None-Match`, więc niezmieniony miesiąc kosztuje odpowiedź 304. Zapytania idą po jednym; po statusie 429 przez 60 s nic nie jest wysyłane, a dalsze miesiące czekają na następne sprawdzenie.
- Do zbioru trafiają partie z `rules = chess` rozpoczęte od zwykłej pozycji; partie się nie powtarzają (klucz `uuid`) i nie znikają. Gdy archiwum przynosi partię o zapisanym `uuid` z innymi danymi (którekolwiek pole poza debiutem, wariantem i analizą), dane z archiwum zastępują zapisane, a partia przechodzi do pliku miesiąca swojego `end_time`. Przy tych samych ruchach (UCI) zostają analiza, debiut i wariant; przy innych partia traci analizę i wariant, dostaje debiut od nowa i wraca do kolejki analizy. Zastąpienie nie jest nową partią (`added`), a lista i przegląd dostają zdarzenie `analysis_progress` jak po zmianie analizy. Partia z archiwum bez różnic nie powoduje zapisu pliku.
- Miesiące sprzed zasięgu, także te z przerwy w działaniu aplikacji, dociąga `POST /api/games/months`.
- **Wysłanie skończonej partii** ([specyfikacja](docs/finished-game-import-spec.md), rozdział 4.2): `POST /api/games/import` pobiera partię z nieoficjalnego adresu danych jej strony na chess.com (`https://www.chess.com/callback/live/game/<numer>`), bez czekania, aż trafi do archiwum miesięcznego (około 3 min, bywa dłużej). Przyjmowane są tylko adresy kart skończonej partii na żywo z `https://www.chess.com` (`/game/live/<numer>`, `/analysis/game/live/<numer>` z `/review` albo `/analysis`, `/live/game/<numer>`, `/game/<numer>`; po nich `/`, `?...` i `#...`); każdy inny adres, także `/game/daily/` (partie korespondencyjne), daje 422 bez zapytania do chess.com. Partia, której `url` (postać kanoniczna `https://www.chess.com/game/live/<numer>`) jest już w zbiorze, nie wywołuje zapytania: 200 z `added: false`. Pobranie to jedno zapytanie tym samym klientem co synchronizacja (po kolei, z tym samym `User-Agent` i z tą samą przerwą po 429); odpowiedzi nie są nigdzie zapisywane, a komunikaty i logi nie zawierają nazw graczy. Partia trafia do zbioru drogą archiwum, z tymi samymi polami, ruchami i zegarami (`[%clk]` z `moveTimestamps`) co rekord archiwum; dostaje od razu debiut (zdarzenie `game_added`) i idzie do kolejki analizy przed czekającymi, tak jak po **Analizuj ponownie**, bez przerywania partii analizowanej. Synchronizacja wraca do krótkiego odstępu. Gdy archiwum przyniesie tę partię później, w zbiorze zostaje jedna, z danymi z archiwum i zachowaną analizą (te same ruchy). `LocalOnlyMiddleware` przyjmuje na tej trasie, i tylko na niej (`POST`), także `Origin` rozszerzenia Chrome (`chrome-extension://ehgbdjmpihoglalecefjpjipgpchpdji`); na każdej innej trasie jest to obcy `Origin` (403, WebSocket 1008), podobnie `Origin` innego rozszerzenia. Odpowiedź nie potrzebuje nagłówków CORS.

Sekcja `Partie` pokazuje te partie od najnowszej: datę, przeciwnika z rankingiem, kolor i wynik użytkownika, tempo, debiut z konfiguracji albo „poza repertuarem”, liczbę przeoczeń, błędów i poważnych błędów użytkownika (po gotowej analizie) oraz stan analizy: w kolejce (także partia, o której analizie aplikacja nic nie mówi), w toku, gotowa, błąd albo bez analizy. Filtry tempa, koloru, wyniku i debiutu się łączą. Nad listą stoi stan synchronizacji (ostatnie sprawdzenie, wynik, następne sprawdzenie) z informacją o opóźnieniu chess.com, `Odśwież teraz` oraz `Pobierz miesiąc`. Dopóki sekcja jest na ekranie, strona słucha `GET /api/games/events`: nowe partie pojawiają się bez przeładowania, a po utracie połączenia strona łączy się ponownie i wczytuje listę jeszcze raz. Zdarzenie `analysis_progress` (`uuid`, `analysis_state`, `error_counts`) zmienia stan i liczniki w wierszu partii bez wczytywania listy. Strona nie odpytuje serwera cyklicznie.

| Żądanie | Działanie |
|---|---|
| `GET /api/games` z opcjonalnymi `time_class` (`bullet`, `blitz`, `rapid`, `daily`), `color` (`white`, `black`), `result` (`win`, `draw`, `loss`), `opening_id` (id debiutu albo `none`) | `games` od najnowszej (bez PGN; `color` i `result` dotyczą użytkownika) i `sync`, stan synchronizacji; filtry się łączą, nieznana wartość daje 422 |
| `GET /api/games/{uuid}` | partia z PGN, ruchami, [analizą](#analiza-partii) i zejściem z repertuaru; nieznana 404, nieczytelny plik wyborów 500 |
| `POST /api/games/{uuid}/analysis` | analiza partii od nowa, przed partiami w kolejce (202 z partią jak na liście); nieznana 404, nieudany zapis 500 |
| `GET /api/games/events` | strumień SSE: od razu `sync_status`, potem `game_added` (partia jak na liście), `sync_status` po każdym sprawdzeniu i `analysis_progress` w trakcie analizy partii |
| `POST /api/games/sync` | sprawdzenie od razu, w tle (202 ze stanem synchronizacji); w przerwie po 429 dopiero po niej |
| `POST /api/games/import` z `{"url": "<adres karty skończonej partii na żywo>"}` | zapis partii z danych jej strony chess.com: 201 `{"uuid", "added": true}` albo 200 `{"uuid", "added": false}`, gdy partia jest już w zbiorze (bez zapytania do chess.com). Odmowy mają pole `detail` dla użytkownika i zostawiają zbiór bez zmian: 422 dla adresu, który nie jest adresem skończonej partii na żywo, dla partii, w której nie gra `chess_com.username`, i dla innych zasad niż standardowe szachy albo pozycji początkowej innej niż zwykła; 409 dla partii w toku (`isFinished` różne od `true` albo bez tego pola) i dla odpowiedzi 404 z ciałem `Game is not found.`, jaką chess.com daje na stronę partii w toku albo nieznaną („Partia jeszcze trwa albo chess.com jej nie zna”), bez ruchów w odpowiedzi; 502 dla ruchów, których nie da się odczytać, dla odpowiedzi w nieoczekiwanym kształcie i dla błędu chess.com; 503 bez sieci; 429 w przerwie po 429 (wspólnej z synchronizacją, z czasem do następnej próby); 500, gdy nie można zapisać partii |
| `POST /api/games/months` z `{"year": 2026, "month": 10}` | pobranie całego miesiąca: `month`, `added` i `problem` (pominięte partie albo puste); 429 w limicie chess.com, 502, gdy chess.com nie odpowiada, odpowiada błędem lub w nieoczekiwanym kształcie albo nie zna użytkownika, 500, gdy nie można zapisać partii |

Stan synchronizacji (`sync`, `sync_status`): `checked_at`, `outcome` (`new_games`, `unchanged`, `error`; puste przed pierwszym sprawdzeniem), `added`, `message` i `next_check_at`. Błędy chess.com i brak sieci nie przeszkadzają reszcie aplikacji.

Partie są zapisywane w `data_dir/games`: plik `RRRR-MM.json` z partiami zakończonymi w tym miesiącu (UTC), razem z debiutem, wariantem i analizą każdej, i `sync.json` z ETag-ami, kompletnością miesięcy (`completed`) i ostatnim wynikiem. `sync.json` ma `schema_version` 2; w pliku wersji 1 żaden miesiąc nie jest kompletny, a pierwszy zapis tworzy wersję 2. Pliki z partiami mają `schema_version` 2 (nowe kategorie ruchów i `categories_version`, numer wersji reguł, w analizie; analiza bez niego pochodzi z wersji 1). Pliki wersji 1 aplikacja wczytuje, a pierwszy zapis tworzy wersję 2. Pliku z partiami, którego nie można odczytać, aplikacja nie nadpisuje. Przy pliku z nieznaną `schema_version` nie startuje i podaje jego ścieżkę. Po zmianie `chess_com.username` partie poprzedniego konta zostają w zbiorze.

## Analiza partii

Dopóki aplikacja działa, analizuje w tle zebrane partie bez zapisanej analizy (specyfikacja partii, rozdział 4.9) i [przelicza](#przeliczenie-analiz) analizy starszych reguł, jedne i drugie razem, od najnowszej partii. Każda pozycja partii jest analizowana raz, jedną linią na głębokości `games.analysis_depth`, na procesie w tle i z cache silnika na dysku, a pozycja przed ruchem, którego [kategoria](#kategorie-ruchów) może od tego zależeć, dodatkowo dwiema liniami na tej samej głębokości. Z tych analiz wynikają kategoria i strata każdego ruchu obu stron (progi `classification`), a z zapisu partii czas na zegarze po każdym ruchu. Ruchy książkowe i nazwy wariantów pochodzą z explorera, więc bez sieci i tokenu partia jest analizowana bez nich: ma `book_unknown`, a wariantu nie ma. Brakującego wariantu przeanalizowanej partii aplikacja szuka raz po następnym starcie, gdy żadna partia nie czeka na analizę ani przeliczenie (po zmianie `repertoire.split_move` inaczej, jak niżej). W trakcie budowania repertuaru analiza partii czeka, także z zapytaniami do explorera.

- **Debiut:** partia należy do debiutu o kolorze użytkownika, od którego ruchów się zaczyna (przy kilku do tego z największą liczbą ruchów). Dostaje go od razu po pobraniu; po zmianie `openings` w konfiguracji aplikacja przypisuje partie od nowa przy starcie, a partie, które trafiły do debiutu, analizuje ponownie.
- **Wariant:** klucz wariantu jak przy budowaniu repertuaru, liczony z pozycji partii do ruchu `repertoire.split_move`. Po zmianie tej wartości aplikacja przy starcie usuwa klucze policzone z inną i liczy je od nowa, przed partiami w kolejce, bez ponownej analizy silnika. Do tego czasu, a przy błędzie explorera do udanej próby po którymś z następnych startów, partia nie liczy się w katalogu ani w przebudowie, więc po zmianie przebuduj debiuty, gdy klucze są już policzone.
- **Partie przerwane** po zerze lub jednym półruchu mają stan `skipped`: bez analizy i bez zejścia z repertuaru.
- **Nieudana analiza** ma stan `failed` z przyczyną i jest powtarzana po następnym starcie albo przez `POST /api/games/{uuid}/analysis`. To żądanie powtarza też udaną analizę (np. po zmianie progów albo bez danych o teorii): pozycje z cache silnika nie są liczone od nowa. Partie zlecone tym żądaniem idą przed pozostałymi.

Na liście partia ma `analysis_state` (`queued`, `running`, `ready`, `failed`, `skipped`) i `error_counts`: liczby przeoczeń (`miss`), błędów (`mistake`) i poważnych błędów (`blunder`) użytkownika, puste poza stanem `ready`. Zdarzenie `analysis_progress` ma `uuid`, `analysis_state`, `error_counts` oraz, w stanie `running`, `analysed_positions` i `total_positions`.

`GET /api/games/{uuid}` zwraca pola z listy i ponadto `pgn`, `variant_key`, `depth`, `book_unknown`, `problem` oraz:

| Pole | Zawartość |
|---|---|
| `moves` | ruchy od pozycji początkowej: `uci`, `san`, `fen` po ruchu, `clock` (sekundy, puste bez zegara w zapisie), `category` i `loss` (puste poza stanem `ready`) |
| `positions` | w stanie `ready` ocena każdej pozycji, od początkowej (o jedną więcej niż ruchów): `score` (`cp` albo `mate`, z punktu widzenia białych) i `best`, najlepszy ruch silnika (`uci`, `san`); oba puste w pozycji z matem lub patem |
| `departure` | zejście z repertuaru albo puste: dla partii bez debiutu, debiutu niezbudowanego i partii przerwanej |

**Zejście z repertuaru** liczy się przy każdym odczycie, z aktualnego repertuaru i zapisanych wyborów, bez ponownej analizy. Pozycje repertuaru to pozycje linii głównych i pozycje z zapisanym wyborem. `kind`: `own_move` (inny ruch użytkownika niż wybór albo ruch polecany), `opponent_move` (ruch przeciwnika poza pozycje repertuaru) albo `followed` (partia została w repertuarze, dopóki sięgał on albo ona). Ruch polecany w ostatniej pozycji linii nie należy do linii: dalsza gra nie jest zejściem, chyba że ta pozycja ma zapisany wybór. `ply` to liczba ruchów partii od pierwszego, które zostają w repertuarze, a `move_number` numer ruchu, który z niego schodzi (przy `followed` ostatniego, który zostaje). `played` to ruch schodzący, `repertoire_move` ruch repertuaru przy `own_move`, a `reply` odpowiedź na ruch przeciwnika: linia karząca, gdy ruch jest na liście błędów wariantu (`reply_source`: `punishment`), w przeciwnym razie najlepszy ruch z analizy partii (`analysis`).

### Przeliczenie analiz

Zapisana analiza ma w `categories_version` numer wersji reguł [kategorii ruchów](#kategorie-ruchów) (stała w kodzie; teraz 3, a analiza bez tego pola pochodzi z wersji 1). Gotowe analizy starszej wersji aplikacja przelicza sama w tle, na zapisanej głębokości i z cache silnika (specyfikacja [partii z pozycją i kategorii](docs/position-games-and-categories-spec.md), rozdział 4.9). Do tego czasu partia pozostaje gotowa i pokazuje stare kategorie, a przeliczenie nie wysyła postępu; po nim przychodzi `analysis_progress` ze stanem `ready` i nowymi licznikami, a otwarty przegląd wczytuje partię ponownie.

- Gdy baza mistrzów jest niedostępna dla ruchu partii, która miała pełne dane o teorii (bez `book_unknown`), zostaje stara analiza. Zostaje ona także po innym błędzie przeliczenia (silnik, zapis, nieczytelny zapis partii), z wpisem w logu. Próbę aplikacja powtarza dopiero po następnym uruchomieniu.
- `POST /api/games/{uuid}/analysis` usuwa starą analizę i analizuje partię od nowa na `games.analysis_depth`, przed pozostałymi, także w trakcie jej przeliczania.
- Zmiana progów `classification` nie uruchamia przeliczenia.

## Przegląd partii

Wiersz listy otwiera przegląd partii (`#games/<uuid>`, więc odświeżenie strony do niej wraca; `← Lista partii` wraca na listę). Adres `#games/<uuid>/<półruch>` otwiera ją z szachownicą po tylu ruchach białych i czarnych (większa liczba pokazuje ostatnią pozycję); tak otwiera partię karta `Twoje partie z tej pozycji`. Specyfikacja partii, rozdział 4.11.

- **Wróć:** w przeglądzie otwartym z karty `Twoje partie z tej pozycji` przycisk po lewej nazywa miejsce, z którego przyszedłeś (repertuar, trening, katalog z nazwą wariantu, partia z datą), i przywraca je: ten sam widok i pozycję razem z linią i ruchami zagranymi poza nią, a w ćwiczeniu zakończone ćwiczenie. Skoki z partii do partii się piętrzą, a `Wróć` cofa po jednym. Tak samo działa przycisk Wstecz przeglądarki. Każde inne opuszczenie przeglądu (nawigacja u góry, `← Lista partii`) i przeładowanie strony czyści historię skoków. Skok i powrót kończą nagrywanie checkpointu. Gdy miejsca nie da się przywrócić (np. przebudowany repertuar nie ma już tej linii), otwiera się jego sekcja z komunikatem. Specyfikacja [partii z pozycją](docs/position-games-and-categories-spec.md), rozdział 4.5.
- **Szachownica** stoi od strony Twojego koloru, z paskiem oceny i analizą na żywo. Partię przechodzi się przyciskami, strzałkami w lewo i w prawo albo kliknięciem ruchu na liście; `Koniec partii` prowadzi do ostatniej pozycji.
- **Ruchy partii:** Twoje ruchy są wyróżnione. Kategorie ruchów partii obu stron pochodzą z jej [analizy w tle](#analiza-partii), więc przed jej końcem ich nie ma. Dowolny ruch zagrany z wyświetlanej pozycji, który nie jest następnym ruchem partii, stoi osobno pod miejscem, w którym ją opuszcza (`Poza partią`), dostaje kategorię na żywo, a `Wróć do partii` wraca do jej przebiegu. Napis pod przyciskami mówi, czy szachownica pokazuje przebieg partii.
- **Repertuar:** karta po lewej mówi, gdzie partia schodzi z repertuaru, a ruch zejścia jest oznaczony na liście (⤷ i przerywana ramka). Po zejściu przeciwnika `Pokaż na szachownicy` stawia na niej linię karzącą albo najlepszą odpowiedź z analizy, z pierwszym ruchem.
- **Karta partii:** gracze, wynik, tempo, debiut, odnośnik do partii na chess.com, stan analizy (z postępem) i `Analizuj ponownie` (po gotowej albo nieudanej analizie).
- **Zapisane linie** w karcie po lewej należą do tej partii. Linia, której checkpoint leży w repertuarze debiutu, jest widoczna także w Repertuarze.
- **Czat z Claude'em** pod nimi dotyczy tej partii i wyświetlanej pozycji (np. „Gdzie przegrałem tę partię?”) i działa jak w Repertuarze. Linia, którą pokazuje Claude, trafia na szachownicę partii (kończy nagrywanie), a `Wróć do partii` wraca tam, skąd się na nią przeszło. Czat widać przy partii, o której jest rozmowa: pytanie o inną partię zaczyna nową i zastępuje poprzednią, a otwarcie innej partii przerywa odpowiedź w toku. Rozmowa o partiach jest osobna od rozmowy w Repertuarze.

## Rozszerzenie Chrome

Przycisk na pasku Chrome wysyła skończoną partię z chess.com do aplikacji i otwiera jej przegląd, bez czekania, aż chess.com doda partię do archiwum miesięcznego. Rozszerzenie leży w katalogu `browser_extension/` i działa tylko w Chrome (nie w innych przeglądarkach, także tych na Chromium). Specyfikacja: [docs/finished-game-import-spec.md](docs/finished-game-import-spec.md), rozdział 4.1.

- **Instalacja:** w `chrome://extensions` włącz „Tryb programisty”, kliknij „Załaduj rozpakowane” i wskaż katalog `browser_extension/` z repozytorium. Nic się nie buduje. Rozszerzenie ma stały identyfikator (klucz publiczny w `manifest.json`), więc po ponownym załadowaniu nie zmienia się, a aplikacja rozpoznaje je po nim. Przypnij ikonę do paska, jeśli chcesz ją mieć pod ręką.
- **Opcje:** w opcjach rozszerzenia (prawy przycisk na ikonie, „Opcje”) wpisz jedno pole, „Adres aplikacji”: `http://127.0.0.1:<port>` albo `http://localhost:<port>`, gdzie port to `server.port` z `config.yaml` (8765, gdy go nie zmieniałeś). Pole nie ma wartości domyślnej i przyjmuje tylko te dwie postacie, bez ukośnika na końcu. Bez zapisanego adresu okienko mówi „Ustaw adres aplikacji” i nic nie wysyła.
- **Użycie:** po końcu partii, na jej stronie na chess.com, kliknij ikonę. Okienko wysyła `POST /api/games/import` z adresem karty i otwiera `<adres aplikacji>/#games/<uuid>`: przełącza na kartę aplikacji z tym adresem, jeśli jest otwarta, w przeciwnym razie otwiera nową. Przyjmowane są adresy skończonej partii na żywo (`/game/live/<numer>`, `/game/<numer>`, `/live/game/<numer>`, `/analysis/game/live/<numer>` z końcówką `/review` albo `/analysis`; specyfikacja, 5.1). Na innej stronie okienko mówi, że to nie jest strona partii. Gdy aplikacja odmawia (partia trwa, nie jest Twoja, nieobsługiwane zasady), okienko pokazuje jej komunikat i nic nie otwiera. Gdy aplikacja nie odpowiada, mówi, pod jakim adresem jej szukało.
- **Zasada Fair Play (specyfikacja, 2.1):** regulamin chess.com zabrania w trakcie gry rozszerzeń, wtyczek i automatycznej analizy partii w toku. Dlatego rozszerzenie niczego nie robi samo: nie ma skryptów treści (`content_scripts`), uprawnień do adresów chess.com, pracy w tle ani alarmów, a jego uprawnienia to dokładnie `activeTab` i `storage` oraz dostęp do `127.0.0.1` i `localhost` (sprawdza je test). Po kliknięciu ikony odczytuje wyłącznie adres aktywnej karty i wysyła najwyżej jedno żądanie do aplikacji. Aplikacja z kolei nie zapisuje, nie analizuje i nie pokazuje partii, która się nie skończyła. Klikaj po partii, nie w jej trakcie.
- **Aplikacja w Dockerze:** rozszerzenie łączy się z portem opublikowanym na `127.0.0.1` komputera (`CHESS_PORT`, domyślnie 8765), więc w opcjach wpisz ten adres. Dane strony partii pobiera kontener, przez swoją sieć.
- **Prośba Chrome o sieć lokalną:** w pomiarze na Chromium 159 `fetch` z okienka rozszerzenia z uprawnieniami do `127.0.0.1` i `localhost` nie wywołuje prośby o dostęp do sieci lokalnej. Rozszerzenie nie wymaga więc osobnej zgody.
- **Próba rozszerzenia:** zob. [TESTING.md](TESTING.md), „Rozszerzenie Chrome”.

## Wyszukiwanie pozycji w partiach

Które zebrane partie przeszły przez daną pozycję (specyfikacja [partii z pozycją](docs/position-games-and-categories-spec.md), rozdział 4.1). Pozycja to pierwsze cztery pola FEN: figury, strona na ruchu, prawa roszad i bicie w przelocie, gdy jest legalne, więc kolejność ruchów nie ma znaczenia. Wyszukiwanie czyta tylko zebrane partie: nie pyta sieci ani silnika.

`GET /api/position-games?fen=<FEN>&color=<white|black>` z opcjonalnym `exclude=<uuid>` (partia do pominięcia) przeszukuje partie, w których miałeś kolor `color`, zakończone najwyżej `days` razy 24 h temu, po półruchach od 1 do `2 * max_move`; `days` i `max_move` to [ustawienia zasięgu](#ustawienia). Odpowiada polami:

| Pole | Treść |
|---|---|
| `state` | `searched`; `initial_position` (pozycji początkowej się nie szuka) albo `out_of_range` (liczniki FEN stawiają pozycję za ruchem `max_move`), obie bez partii |
| `days`, `max_move` | użyty zasięg |
| `missing_months` | miesiące zasięgu (`RRRR-MM`) sprzed bieżącego, od najstarszego, które nie są jeszcze [kompletne](#zbiór-partii), więc partii może w nich brakować; bieżącego nie ma wśród nich nigdy, a poprzedni jest do upływu 24 h od końca i pomyślnego pobrania po nim |
| `record` | bilans `wins`, `draws`, `losses` zwróconych partii |
| `games` | od najnowszej: `uuid`, `end_time`, `time_class`, `opponent` (`username`, `rating`), `result` (Twój), `ply` i `move_number` pierwszego dojścia do pozycji, `next_move` (`san` i `category` z analizy partii, pusta bez gotowej analizy) i `ended` |

`next_move` jest puste, gdy partia skończyła się na tej pozycji (`ended: true`) albo jej zapisu nie da się dalej odczytać (`ended: false`). Błędny FEN i nieznany kolor dają 422, a nieczytelny plik ustawień 500. Pozycje partii aplikacja liczy przy pierwszym wyszukiwaniu, które je obejmuje, i trzyma w pamięci do zatrzymania.

## Katalog

Sekcja `Katalog` pokazuje po jednym debiucie, wybieranym u góry (specyfikacja [partii i katalogu](docs/games-and-catalog-spec.md), rozdział 4.14). Debiut niezbudowany ma tu przycisk `Zbuduj`. Gdy po ostatnim budowaniu wariant zebrał dość Twoich partii, nad kartami stoi `Przebuduj, aby dodać wariant X (N partii)` z przyciskiem `Przebuduj`.

- **Karta wariantu:** nazwa, udział, oznaczenie `z Twoich partii`, liczba Twoich partii i bilans (wygrane-remisy-porażki), ruchy do [pozycji katalogowej](#katalog-opisy-pozycji), szachownica z tą pozycją i jej opis. Silne figury mają na szachownicy zieloną obwódkę ze znakiem `+`, słabe czerwoną przerywaną ze znakiem `−`; komentarz pokazuje się po najechaniu na figurę i stoi na liście obok.
- **Opisy:** `Opisz pozycję` prosi Claude'a o opis jednego wariantu, `Opisz wszystkie` opisuje po kolei warianty bez opisu i zatrzymuje się na pierwszym błędzie. Tekst Claude'a widać, gdy powstaje, a `Przerwij` go zatrzymuje (też resztę kolejki). Pisze się jeden opis naraz; zmiana sekcji go nie przerywa, a przeładowanie strony przerywa. `Opisz od nowa` zastępuje opis, przy zmienionym lub zatwierdzonym dopiero po potwierdzeniu.
- **Zmiany:** `Edytuj` pozwala zmienić teksty motywów i komentarzy, usunąć wpis i dodać figurę (zajęte pole i rodzaj), potem `Zapisz` albo `Zapisz i zatwierdź`; `Zatwierdź` zatwierdza opis bez zmian. Opis, który `dotyczy poprzedniej pozycji`, nie ma obwódek i nie przyjmuje nowych figur.
- **Na szachownicy:** `Otwórz na szachownicy` pokazuje pozycję katalogową na linii głównej wariantu, z analizą na żywo, kategoriami ruchów, checkpointem i zapisanymi liniami debiutu; obwódki figur są na niej, dopóki stoi na niej ta pozycja. Można grać dowolne ruchy i przechodzić linię przyciskami i strzałkami; `Pozycja katalogowa` wraca do niej, `Wróć do wariantu` tam, skąd odeszło się od linii. Nagrywanie kończy się jak w Repertuarze, a `Pozycja katalogowa` zachowuje linię (z wcześniejszej pozycji linii głównej gra jej ruchy, więc są nagrywane). `Wróć do katalogu` też je kończy.
- **Czat z Claude'em** po lewej stronie szachownicy dotyczy debiutu, wariantu i wyświetlanej pozycji i działa jak w przeglądzie partii; Claude zna opis pozycji, ale go nie zmienia. Rozmowa jest jedna dla całego katalogu, osobna od rozmów w Repertuarze i o partiach: zostaje po zmianie wariantu i debiutu, zamknięciu szachownicy i zmianie sekcji, a kończy ją `Nowa rozmowa` albo zatrzymanie aplikacji (po przeładowaniu strony widać tylko nowe wiadomości, a Claude pamięta wcześniejsze). Linia z odpowiedzi o otwartym wariancie trafia od razu na szachownicę (kończy nagrywanie). Linia o innym wariancie czeka w rozmowie na kliknięcie, które otwiera tamten wariant z tą linią, także z innego debiutu; `Wróć do wariantu` wraca wtedy do jego pozycji katalogowej.

## Katalog: warianty i partie

`GET /api/catalog/{id}` opisuje zbudowany debiut (nieznany i niezbudowany dają 404, a nieczytelny plik opisów 500):

| Pole | Treść |
|---|---|
| `opening_id`, `name`, `color` | debiut |
| `variants` | warianty repertuaru: `id`, `name`, `share`, `from_own_games`, `games` (liczba Twoich partii w wariancie), `record` (`wins`, `draws`, `losses` z Twojej strony), `moves` (od pozycji początkowej do pozycji katalogowej), `fen` (pozycja katalogowa) i `description` (opis jak niżej albo `null`) |
| `rebuild_suggestions` | warianty spoza repertuaru z co najmniej `catalog.min_own_games` partiami (`name`, `games`): dodaje je przebudowa debiutu |

Partia należy do wariantu przez debiut i klucz wariantu zapisane w zbiorze; partie bez klucza nie są liczone.

## Katalog: opisy pozycji

Pozycja katalogowa wariantu to pozycja linii głównej po ruchu użytkownika numer `catalog.position_move` (numer ruchu w partii), a w krótszej linii jej ostatnia pozycja. Opis katalogowy to motywy oraz silne i słabe figury obu kolorów w tej pozycji.

| Żądanie | Działanie |
|---|---|
| `POST /api/catalog/{id}/variants/{variant_id}/description` z `{"regenerate": false}` | Claude pisze opis; odpowiedzią jest strumień zdarzeń czatu |
| `PUT /api/catalog/{id}/variants/{variant_id}/description` z `{"motifs": [...], "pieces": [{"square": ..., "kind": ..., "note": ...}], "approved": false}` | zapis całej wersji użytkownika; odpowiada opisem: `motifs`, `pieces`, `state`, `outdated` |

**Generowanie.** Każdy opis powstaje w osobnej rozmowie, w której Claude ma poza narzędziami czatu także `record_catalog_description` (`motifs`, `pieces`: `square`, `color` = `white` albo `black`, `kind` = `strong` albo `weak`, `note`). Opis zapisuje wyłącznie to narzędzie, w całości; tekst odpowiedzi nie jest zapisywany. Narzędzie odrzuca puste listy i teksty, nieznane pola, nieistniejące lub powtórzone pole szachownicy, pole, na którym nic nie stoi, i kolor inny niż kolor figury na tym polu, a Claude dostaje powód i może poprawić opis. Kolory nie są zapisywane: wynikają z pozycji, której dotyczy opis. Przerwany strumień niczego już nie zapisuje; opis zapisany przed przerwaniem lub błędem zostaje. Odpowiedź bez zapisanego opisu kończy się zdarzeniem `error` (`failed`, a `not_saved`, gdy poprawnego opisu nie dało się zapisać).

Gdy wariant ma już opis, `false` nie pyta Claude'a: opis wygenerowany daje samo `done`, a zmieniony lub zatwierdzony 409. `true` zastępuje zapisany opis, także zmieniony i zatwierdzony (to potwierdzenie użytkownika). Zmiana zrobiona w trakcie generowania zostaje, a strumień kończy się błędem `not_saved`.

**Zmiany użytkownika.** `state` to `generated` (od Claude'a), `edited` (zmieniony) albo `approved` (`approved: true`); zapis bez zmian i bez zatwierdzenia zostawia `generated`. Komentarz figury może być pusty, motyw nie. Błędne pole daje 422, a wariant bez opisu 404. Nieznany albo niezbudowany debiut i nieznany wariant dają 404 przy obu żądaniach.

Opisy są zapisywane w `data_dir/catalog`, osobno dla każdego debiutu, razem z pozycją, której dotyczą. Gdy przebudowa zmieni pozycję katalogową, opis zostaje przy tamtej pozycji z `outdated: true` (figury są sprawdzane względem niej) aż do nowego generowania. Plik, którego nie można odczytać, nie jest nadpisywany (500), a plik z nieznaną `schema_version` zatrzymuje start aplikacji z jego nazwą.

## Zapisane linie

Linia to ruchy od pozycji checkpointu. Należy do kontekstu, w którym powstała: debiutu (`{"opening_id": ...}`) albo partii (`{"game_id": ...}`).

| Żądanie | Działanie |
|---|---|
| `GET /api/saved-lines?opening_id=...` albo `?game_id=...` | linie kontekstu (`lines`): gwiazdkowane na górze, potem od najnowszej; potrzebny jest dokładnie jeden z parametrów, nieznany debiut daje 404 |
| `POST /api/saved-lines` z `{"context": ..., "path": [...], "moves": [...]}` | nowa linia (201); `path` to ruchy UCI od pozycji początkowej partii do checkpointu, `moves` ruchy po nim (co najmniej jeden) |
| `PATCH /api/saved-lines/{id}` z dowolnymi z `moves`, `name`, `note`, `starred` | zmiana podanych pól; `moves` zastępuje wszystkie ruchy po checkpoincie, a puste `name` przywraca nazwę domyślną |
| `DELETE /api/saved-lines/{id}` | usunięcie (204) |

Linia w odpowiedzi ma `id`, `context`, `path` i `moves` (każdy ruch z `uci`, `san` i `fen` po nim), `fen` pozycji checkpointu, `name`, `note`, `starred`, `created_at` i `game_over`: czy po ostatnim ruchu partia jest skończona (mat, pat, materiał niewystarczający do mata, 50 posunięć bez bicia i ruchu piona albo trzecie wystąpienie pozycji; bez reklamowania, liczone od pozycji początkowej). Nazwa domyślna to trzy pierwsze ruchy linii w SAN z numerami (`1...e5 2.Nc3 Nf6…`). Nielegalny ruch, linia bez ruchów i nieznany debiut w `context` dają 422, nieznana linia 404. Serwer zapisuje to, co dostał ostatnio, więc zmiany ruchów jednej linii wysyła się po kolei.

Kontekst partii obejmuje linie tej partii. Kontekst debiutu obejmuje linie debiutu oraz te linie partii, których pozycja checkpointu (pierwsze cztery pola FEN) leży na linii głównej wariantu zbudowanego repertuaru albo ma w tym debiucie zapisany wybór użytkownika.

Linie są zapisywane w `data_dir/saved-lines.json`.

## Ustawienia

**Silnik.** `GET /api/settings/engine` zwraca ostatnio wybraną liczbę linii `lines` (1-10) i głębokość `depth` (8-30 albo 0, czyli bez limitu), a `PUT /api/settings/engine` z oboma polami je zapisuje w `data_dir/settings.json`. Przed pierwszym zapisem obowiązują `engine.analysis_lines` i `engine.analysis_depth`.

**Zasięg wyszukiwania pozycji.** `GET /api/settings/position-search` zwraca `days` (1-90) i `max_move` (1-20), a `PUT /api/settings/position-search` z oboma polami zapisuje je w tym samym pliku. Przed pierwszym zapisem obowiązują `position_search.days` i `position_search.max_move`. Zmiana `days` zleca od razu sprawdzenie [synchronizacji](#zbiór-partii), bez skracania jej odstępu.

Oba wybory leżą w `settings.json` (`schema_version` 2; plik w wersji 1, z samymi ustawieniami silnika, jest nadal czytany, a zapis tworzy wersję 2). Nieczytelny plik daje błąd, dopóki następny wybór go nie zastąpi.

Gdy `saved-lines.json` albo `settings.json` ma nieznaną `schema_version`, aplikacja nie startuje i podaje plik.

## Testy

Zobacz [TESTING.md](TESTING.md).

## Biblioteki dołączone

`src/chess_analysis/web/static/vendor/cm-chessboard/` to [cm-chessboard](https://github.com/shaack/cm-chessboard) z paczki npm (wersja w jego `package.json`), bez plików SCSS i zestawu figur Staunty.

- Kod: MIT (plik `LICENSE` w tym katalogu).
- Figury `assets/pieces/standard.svg`: Wikimedia Commons, autorzy Cburnett i Rfc1394, zmienione przez autora biblioteki, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
