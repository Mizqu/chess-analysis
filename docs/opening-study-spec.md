---
version: 8
---

# Nauka debiutów: specyfikacja

## 1. Cel

Lokalna aplikacja dla jednego użytkownika, która uczy najlepszych pozycji po 6-10 ruchach w najczęstszych wariantach wybranych debiutów. Dane o tym, co grają ludzie, pochodzą z Lichess Opening Explorer, oceny ze Stockfisha, a wyjaśnienia od Claude'a (subskrypcja Claude Max użytkownika).

Użytkownik gra na chess.com, ranking około 1070.

Debiuty na start:

| Debiut | Ruchy wyjściowe | Kolor użytkownika |
|---|---|---|
| Partia angielska | `1.c4` | białe |
| Obrona Caro-Kann | `1.e4 c6` | czarne |

## 2. Zakres

**W zakresie:** budowanie repertuaru, przeglądanie wariantów, analiza pozycji, zmiana własnego ruchu, wyjaśnienia i czat z Claude'em, tryb ćwiczenia, eksport PGN.

**Poza zakresem (etap 2, osobne planowanie):** import partii z chess.com, analiza i klasyfikacja ruchów w partiach, przegląd partii z Claude'em, wykrywanie odejść od wariantów w partiach.

**Poza zakresem:** Maia i inne modele przewidujące ruchy, pozycje z kursów, wiele kont, dostęp spoza własnego komputera, ćwiczenie karania błędów, zapamiętywanie rozmów po restarcie.

## 3. Pojęcia

| Pojęcie | Znaczenie |
|---|---|
| Debiut | nazwa, ruchy wyjściowe i kolor użytkownika (z konfiguracji) |
| Mój ruch / ruch przeciwnika | ruch strony użytkownika / strony przeciwnej |
| Udział ruchu | partie z tym ruchem / suma partii dla wszystkich ruchów w pozycji |
| Oczekiwany wynik `E` | szansa na wynik z punktu widzenia strony na ruchu: `E = 1 / (1 + exp(-0.00368208 * cp))`; wygrywający mat `E = 1`, przegrywający `E = 0` |
| Strata ruchu | `E(najlepszy ruch silnika) - E(ten ruch)`, oba z tej samej analizy |
| Wariant | grupa linii o wspólnej nazwie wariantu debiutu, z jedną linią główną |
| Pozycja docelowa | ostatnia pozycja linii głównej |
| Repertuar | warianty zbudowane dla debiutu wraz z wybranymi moimi ruchami |

Stała `0.00368208` to wzór szansy na wygraną używany przez Lichess.

## 4. Zachowanie

### 4.1 Wybór mojego ruchu

Dla pozycji, w której ruch należy do użytkownika:

1. Jeśli użytkownik zapisał własny wybór dla tej pozycji, obowiązuje on.
2. Kandydaci: ruchy z explorera mające co najmniej `min_move_games` partii i udział co najmniej `min_own_move_share`.
3. Stockfish ocenia kandydatów razem ze swoim najlepszym ruchem.
4. Dopuszczalni są kandydaci ze stratą nie większą niż `max_own_move_loss`.
5. Wygrywa dopuszczalny o najwyższym wyniku w partiach `(wygrane użytkownika + 0,5 × remisy) / partie`. Remis rozstrzyga większa liczba partii, potem kolejność alfabetyczna UCI.
6. Gdy żaden nie jest dopuszczalny, wybierany jest najlepszy ruch silnika z oznaczeniem "spoza praktyki".

Reguła nie mierzy "łatwości zrozumienia". Jeśli ruch jest dla użytkownika niewygodny, zmienia go (4.5) albo pyta Claude'a o prostszą alternatywę.

### 4.2 Wybór wariantów

1. Od pozycji wyjściowej drzewo rozwija się do ruchu numer `split_move`. W pozycjach przeciwnika bierze się ruchy o udziale co najmniej `min_branch_share` i liczbie partii co najmniej `min_move_games`; w pozycjach użytkownika jeden ruch według 4.1. Ruch przeciwnika niespełniający któregoś z tych dwóch progów kończy ścieżkę na pozycji po tym ruchu, a jego prawdopodobieństwo wlicza się do wariantu tej ścieżki. Pozycja jest rozwijana tylko wtedy, gdy prawdopodobieństwo jej ścieżki wynosi co najmniej `min_path_share`; w przeciwnym razie ścieżka kończy się na niej.
2. Prawdopodobieństwo ścieżki to iloczyn udziałów ruchów przeciwnika.
3. Nazwa ścieżki to pierwsza na niej nazwa debiutu z explorera zawierająca dwukropek; gdy takiej nie ma, najgłębsza niepusta nazwa. Nazwę pozycji nierozwiniętej daje pole `opening` ruchu, który do niej prowadzi.
4. Klucz wariantu to nazwa obcięta przed pierwszym przecinkiem. Jeśli nie ma w niej części po dwukropku (sama rodzina debiutu) albo nazwy brak, kluczem jest rodzina i pierwszy ruch przeciwnika po pozycji wyjściowej.
5. Prawdopodobieństwa ścieżek o tym samym kluczu się sumują. Wybierane jest `variant_count` (5) kluczy o największej sumie; przy remisie decyduje nazwa alfabetycznie.
6. Linia główna wariantu zaczyna się w pozycji wyjściowej. W pozycji przeciwnika brane są pod uwagę ruchy spełniające progi `min_branch_share` i `min_move_games`, pod którymi jest co najmniej jedna ścieżka wariantu niezakończona ruchem poniżej progów; wybierany jest ten z nich, pod którym ścieżki wariantu mają największą sumę prawdopodobieństw (remis: alfabetycznie UCI). W pozycji użytkownika wybierany jest ruch według 4.1. Od końca rozwiniętej ścieżki linia jest przedłużana do ruchu `target_move`: przeciwnik gra najczęstszy ruch (remis: alfabetycznie UCI), użytkownik ruch według 4.1. Linia kończy się wcześniej, gdy w pozycji jest mniej niż `min_position_games` partii. Gdy wszystkie ścieżki wariantu kończą się ruchem poniżej progów, linią główną jest jego najbardziej prawdopodobna ścieżka (remis: alfabetycznie UCI), przedłużona w ten sam sposób.
7. Linia krótsza niż `min_move` pełnych ruchów ma oznaczenie "mało danych".
8. Aplikacja pokazuje udział każdego wariantu i łączne pokrycie pięciu wariantów.

Gdy grup jest mniej niż `variant_count`, repertuar ma tyle wariantów, ile grup, i pokazuje tę informację.

Ta sama konfiguracja, te same wybory i te same dane w cache dają ten sam repertuar.

### 4.3 Błędy przeciwnika

W każdej pozycji linii głównej, w której rusza przeciwnik:

- błąd to ruch o udziale co najmniej `min_mistake_share`, liczbie partii co najmniej `min_move_games` i stracie co najmniej `opponent_mistake_loss`;
- błędem może być też ruch z linii głównej;
- dla błędu zapisuje się udział, stratę i linię karzącą (główny wariant silnika, do 6 półruchów);
- błąd ma oznaczenie "tylko jeden ruch", gdy druga najlepsza odpowiedź traci co najmniej 0,10 wobec najlepszej albo gdy na błąd istnieje dokładnie jedna legalna odpowiedź;
- lista wariantu jest posortowana malejąco po `udział × strata` i ma najwyżej 5 pozycji.

### 4.4 Budowanie i przeglądanie

- Użytkownik uruchamia budowanie debiutu przyciskiem. Widzi postęp. Naraz działa jedno budowanie.
- Nieudane budowanie zostawia poprzedni repertuar bez zmian i pokazuje przyczynę.
- "Odśwież dane" buduje repertuar z pominięciem cache explorera.
- Dla wariantu widać: nazwę, udział, listę ruchów, szachownicę z przechodzeniem po ruchach (przyciski i strzałki klawiatury), skok do pozycji docelowej, błędy przeciwnika z pokazaniem linii karzącej na szachownicy.
- Szachownica jest ustawiona od strony koloru użytkownika.
- W każdej pozycji widać tabelę ruchów z explorera: udział, liczba partii, wyniki; w pozycjach użytkownika z linii wariantu także stratę kandydatów i polecany ruch.

### 4.5 Zmiana mojego ruchu

- W pozycji użytkownika można wskazać dowolny legalny ruch jako własny wybór albo przywrócić polecany.
- Wybór jest zapisywany dla pozycji (obowiązuje też przy transpozycji), a repertuar budowany ponownie.
- Wybór ze stratą większą niż `max_own_move_loss` jest dozwolony i oznaczony ostrzeżeniem.
- Każdy zapisany wybór, także w pozycji spoza linii wariantów, ma po udanym budowaniu stratę i w razie potrzeby ostrzeżenie. Poza liniami głównymi stratę liczy silnik (najlepszy ruch i wybrany w jednej analizie, głębokość `engine.build_depth`), bez zapytania do explorera. Do tego czasu strona pokazuje, że strata nie jest jeszcze policzona.
- Z wyborem zapisuje się numer ruchu pozycji, w której go zapisano (przy transpozycji obowiązuje ostatni zapis), więc ruchy pokazane od tej pozycji mają numery z partii.

### 4.6 Analiza pozycji

- Dla wyświetlanej pozycji użytkownik włącza analizę silnika z wyborem liczby linii (1-10) i głębokości (8-30). Wartości startowe pochodzą z konfiguracji.
- Wynik: ocena z punktu widzenia białych i linie w notacji SAN.
- Można grać dowolne legalne ruchy z wyświetlanej pozycji i wrócić do wariantu jednym przyciskiem.
- Zmiana pozycji porzuca analizę poprzedniej, tak samo zmiana liczby linii, głębokości i wyłączenie analizy: przeglądarka przerywa żądanie i nie pokazuje jego wyniku, a serwer po zerwaniu żądania przerywa przeszukiwanie albo, gdy ono jeszcze czeka na silnik, nie zaczyna go. Niedokończony wynik nie trafia do cache. Analizy potrzebne do budowania repertuaru nie są przerywane.

### 4.7 Claude

**Czat** obok szachownicy:
- każda wiadomość niesie wyświetlaną pozycję i kontekst wariantu;
- odpowiedź pojawia się strumieniowo;
- Claude ma wyłącznie narzędzia z 6.2; nie ma dostępu do plików, terminala ani sieci;
- Claude może pokazać linię na szachownicy; nielegalna linia nie trafia na szachownicę, a narzędzie zwraca mu błąd;
- instrukcja systemowa nakazuje brać oceny, warianty i statystyki wyłącznie z narzędzi i odpowiadać po polsku;
- "Nowa rozmowa" czyści kontekst.

**Wyjaśnienie wariantu** (przycisk "Wyjaśnij plan"):
- sekcje: struktura pionów, rozstawienie figur, plan na dalszą grę, błędy przeciwnika;
- oznaczone jako wyjaśnienie Claude'a;
- zapisane i pokazywane ponownie bez nowego zapytania; można wygenerować od nowa;
- gdy po przebudowie zmieni się linia główna, stare wyjaśnienie nie jest pokazywane.

**Dostęp:** aplikacja używa logowania zainstalowanego Claude Code (subskrypcja). Proces Claude'a nie dostaje zmiennych `ANTHROPIC_API_KEY` ani `ANTHROPIC_AUTH_TOKEN`, więc nie nalicza opłat API. Brak logowania lub wyczerpany limit daje czytelny komunikat, a reszta aplikacji działa.

### 4.8 Ćwiczenie

- Użytkownik wybiera wariant albo "losowy" (losowanie ważone udziałem wariantów).
- Aplikacja gra ruchy wyjściowe i ruchy przeciwnika z linii głównej, użytkownik wykonuje swoje.
- Poprawny jest ruch z repertuaru.
- Pierwszy błąd w pozycji: komunikat i ponowna próba. Drugi: podświetlenie właściwego ruchu.
- Na końcu: pozycja docelowa i liczba błędów.
- Dla wariantu zapisuje się liczbę przejść, błędy z ostatniego przejścia i datę; lista wariantów to pokazuje.
- Ćwiczenie działa bez Lichess, Stockfisha i Claude'a.

### 4.9 Eksport PGN

- Pobranie jednego pliku `.pgn` na debiut, jedna partia na wariant.
- Nagłówek `Event`: nazwa debiutu i wariantu; `Result`: `*`.
- Linia główna; błędy przeciwnika jako warianty z komentarzem (udział, strata) i linią karzącą; komentarz przy pozycji docelowej; zapisane wyjaśnienie Claude'a jako komentarz końcowy.
- Komentarze po polsku. Plik wczytuje się poprawnie w `python-chess`.

## 5. Przypadki brzegowe

| Sytuacja | Zachowanie |
|---|---|
| Brak lub zły token Lichess (401) | aplikacja startuje; budowanie kończy się komunikatem o tokenie |
| Limit zapytań (429) | 60 s przerwy i jedna ponowna próba, potem błąd |
| Brak sieci | zbudowane repertuary, ćwiczenie i eksport działają |
| Pozycja bez partii w explorerze | linia się kończy; tabela pokazuje brak danych |
| Mat lub pat w linii | linia się kończy |
| Brak Stockfisha pod ścieżką z konfiguracji | aplikacja nie startuje i podaje ścieżkę |
| Brakujący lub błędny klucz konfiguracji | aplikacja nie startuje i podaje klucz |
| Debiut jeszcze niezbudowany | lista pokazuje przycisk budowania; ćwiczenie i eksport niedostępne |
| Drugie budowanie w trakcie pierwszego | odrzucone z komunikatem |
| Awaria procesu Stockfisha | bieżąca operacja kończy się błędem, następna uruchamia silnik ponownie |

## 6. Interfejsy

Serwer nasłuchuje na `127.0.0.1` i odrzuca żądania z obcym nagłówkiem `Host` lub `Origin`.

### 6.1 HTTP

| Metoda i ścieżka | Działanie |
|---|---|
| `GET /api/openings` | debiuty, stan repertuaru, postęp ćwiczeń |
| `POST /api/openings/{id}/build` (`refresh`) | start budowania |
| `GET /api/openings/{id}/build/events` | postęp (SSE: `progress`, `done`, `error`) |
| `GET /api/openings/{id}` | warianty, linie, błędy przeciwnika, zapisane wybory (`choices`: `fen`, `move`, `assessment` z `loss` i `warning` albo `null`) |
| `PUT /api/openings/{id}/choices` (`fen`, `move` lub `null`) | zapis lub usunięcie wyboru i przebudowa |
| `GET /api/positions` (`fen`, `cached_only` opcjonalnie) | legalne ruchy i statystyki explorera; z `cached_only` odpowiedź od razu, statystyki tylko z cache |
| `GET /api/analysis/defaults` | wartości startowe analizy: `depth`, `lines` |
| `POST /api/analysis` (`fen`, `depth`, `lines`) | analiza silnika; zerwanie żądania ją przerywa |
| `POST /api/practice/sessions` (`opening_id`, `variant_id` opcjonalnie) | nowe ćwiczenie |
| `POST /api/practice/sessions/{id}/moves` (`move`) | ruch w ćwiczeniu |
| `GET /api/openings/{id}/pgn` | eksport |
| `POST /api/chat` (`message`, `fen`, `opening_id`, `variant_id`) | odpowiedź (SSE: `text`, `board`, `error`, `done`) |
| `DELETE /api/chat` | nowa rozmowa |
| `POST /api/openings/{id}/variants/{variant_id}/explanation` (`regenerate`) | wyjaśnienie (SSE jak czat) |

Ruchy w interfejsie są w UCI; odpowiedzi do wyświetlenia zawierają też SAN. Pozycje to FEN.

### 6.2 Narzędzia Claude'a

| Narzędzie | Wejście | Wynik |
|---|---|---|
| `get_study_context` | brak | wyświetlana pozycja, wariant, linia główna, błędy |
| `analyze_position` | `fen`, `depth`, `lines` | oceny i linie silnika |
| `opening_statistics` | `fen` | ruchy, udziały i wyniki z explorera |
| `show_line` | `fen`, `moves`, `caption` | linia na szachownicy albo błąd |

### 6.3 Pliki danych

Katalog z konfiguracji (`data_dir`), pliki JSON z polem `schema_version`: repertuary, wybory użytkownika, wyjaśnienia, postęp ćwiczeń, cache explorera i silnika. Zapis jest atomowy.

| Plik | `schema_version` | Wcześniejsza wersja |
|---|---|---|
| repertuar | 2: zawiera ocenę każdego zapisanego wyboru (`assessed_choices`) | 1 jest wczytywany bez ocen; daje je następne budowanie |
| wybory użytkownika | 2: dla pozycji ruch (`move`) i numer ruchu (`move_number`) | 1 (sam ruch) jest wczytywany z nieznanym numerem (`null`), pokazywanym jako 1 do ponownego zapisania wyboru; zapis wyboru tworzy plik w wersji 2 |

## 7. Konfiguracja i sekrety

`config.yaml`; kod nie ma wartości domyślnych.

| Klucz | Wartość startowa |
|---|---|
| `server.port` | 8765 |
| `data_dir` | poza repozytorium, np. `D:/chess_analysis_data` |
| `engine.path` | ścieżka do Stockfisha |
| `engine.threads`, `engine.hash_mb` | 8, 1024 |
| `engine.build_depth` | 19 |
| `engine.analysis_depth`, `engine.analysis_lines` | 20, 3 |
| `explorer.url` | `https://explorer.lichess.org` |
| `explorer.ratings` | `[1200, 1400]` |
| `explorer.speeds` | `[blitz, rapid]` |
| `explorer.request_interval_seconds` | 2.5 |
| `repertoire.variant_count` | 5 |
| `repertoire.split_move` | 5 |
| `repertoire.min_move`, `repertoire.target_move` | 6, 10 |
| `repertoire.min_branch_share` | 0.05 |
| `repertoire.min_path_share` | 0.01 |
| `repertoire.min_own_move_share` | 0.05 |
| `repertoire.max_own_move_loss` | 0.03 |
| `repertoire.min_mistake_share` | 0.03 |
| `repertoire.opponent_mistake_loss` | 0.05 |
| `repertoire.min_move_games` | 100 |
| `repertoire.min_position_games` | 50 |
| `openings` | lista: `id`, `name`, `moves`, `color` |
| `assistant.model` | `claude-sonnet-5-5` |

Przedziały rankingowe Lichess `1200` i `1400` odpowiadają w przybliżeniu rankingowi 1070 z chess.com. To szacunek, który użytkownik może zmienić.

Sekret: token Lichess (bez żadnych uprawnień) w zmiennej środowiskowej `LICHESS_TOKEN`. Nie trafia do konfiguracji, repozytorium, logów ani przeglądarki.

## 8. Wymagania niefunkcjonalne

- Python 3.12, Windows 11. Frontend: HTML, CSS i moduły ES bez frameworka, npm i budowania; biblioteki dołączone lokalnie, bez CDN.
- Start aplikacji poniżej 3 s.
- Ruch w przeglądaniu i ćwiczeniu: odpowiedź poniżej 200 ms. Limit obejmuje szachownicę i pozycje z cache. Ruch figury odpowiada od razu, a tabela ruchów pozycji spoza cache explorera doładowuje się osobno i może trwać dłużej, bo zapytania z przeglądania też zachowują odstęp między zapytaniami do explorera.
- Zapytania do explorera idą po jednym, w odstępie co najmniej `explorer.request_interval_seconds`, i są buforowane.
- Pierwsze budowanie debiutu przy wartościach startowych: cel do 10 minut (do potwierdzenia pomiarem).
- Ponowne budowanie bez zmian: zero zapytań do explorera, zero nowych analiz silnika, poniżej 15 s.

## 9. Dane testowe

- Odpowiedzi explorera zapisane z prawdziwego API (bez list partii z nazwami graczy), w `tests/fixtures/explorer/`, z poleceniem je odtwarzającym.
- Testy repertuaru, ćwiczenia, eksportu i asystenta używają zastępczego silnika, explorera i klienta Claude'a budowanych w teście.
- Testy modułu silnika używają prawdziwego Stockfisha.

## 10. Kryteria akceptacji

| Nr | Kryterium |
|---|---|
| AC1 | Aplikacja startuje jedną komendą, pokazuje debiuty z konfiguracji i odrzuca błędną konfigurację (rozdz. 5, 7). |
| AC2 | Statystyki z explorera są filtrowane według rankingu i tempa, buforowane i pobierane z obsługą błędów (rozdz. 5, 8). |
| AC3 | Budowanie tworzy warianty według 4.2 z liniami do `target_move` i pokryciem. |
| AC4 | Mój ruch wynika z 4.1, a zmiana wyboru działa według 4.5. |
| AC5 | Błędy przeciwnika i linie karzące są zgodne z 4.3. |
| AC6 | Warianty można przeglądać według 4.4. |
| AC7 | Analiza pozycji respektuje wybraną głębokość i liczbę linii (4.6). |
| AC8 | Czat działa na subskrypcji, tylko z narzędziami z 6.2, i steruje szachownicą (4.7). |
| AC9 | Wyjaśnienie wariantu powstaje, zapisuje się i unieważnia według 4.7. |
| AC10 | Ćwiczenie działa według 4.8. |
| AC11 | Eksport PGN jest zgodny z 4.9. |
| AC12 | Zbudowany repertuar, ćwiczenie i eksport działają bez sieci. |

## 11. Otwarte kwestie

| Nr | Pytanie | Rozstrzyga |
|---|---|---|
| O1 | Czy nazwy z explorera dają według 4.2 sensowne 5 wariantów dla obu debiutów? Czy wartości startowe progów są dobre? | rozstrzygnięte 2026-11-28 (T2): 4.2 zmienione, listy wariantów obu debiutów zaakceptowane (z nazwą "Main Line" dla wariantu klasycznego Caro-Kann), progi zostają przy wartościach startowych; progów zależnych od silnika (`min_own_move_share`, `max_own_move_loss`, `min_mistake_share`, `opponent_mistake_loss`) nie sprawdzono |
| O2 | Jak Agent SDK zachowuje się na subskrypcji: własne narzędzia, wyłączenie wbudowanych, strumień, błędy limitu? | zadanie T3 |
| O3 | Czy chess.com zachowuje warianty i komentarze z importowanego PGN? | test dymny S7 |

## 12. Źródła

- [Lichess Opening Explorer API](https://github.com/lichess-org/api/tree/master/doc/specs/tags/openingexplorer)
- [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview)
- [Agent SDK a plan Claude](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- [Zasady uwierzytelniania](https://code.claude.com/docs/en/legal-and-compliance): subskrypcja służy tu wyłącznie prywatnemu narzędziu właściciela; aplikacji nie udostępnia się innym na tym logowaniu. Zasady nie opisują wprost takiego narzędzia, a twórcom produktów każą używać kluczy API.
- [cm-chessboard](https://github.com/shaack/cm-chessboard): kod MIT; licencje zestawów figur są osobne (m.in. niekomercyjna CC BY-NC-SA).
