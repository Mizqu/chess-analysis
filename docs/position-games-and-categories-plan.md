---
version: 1
---

# Partie z tą pozycją, czat w katalogu i nowe kategorie ruchów: plan

Specyfikacja: [position-games-and-categories-spec.md](position-games-and-categories-spec.md). Epik `chess-03p`.

## Podejście

Bez nowych zależności i bez frameworka JS. Wyszukiwanie trzyma w pamięci pozycje partii (ruchy partii się nie zmieniają, więc liczy się je raz na partię, przy pierwszym użyciu), bez indeksu na dysku: pomiar pokazał 0,75 s na 269 partii. Kategorie zostają w jednym module reguł, wspólnym dla analizy partii i na żywo.

Pliki danych w dwóch wersjach (spec 6.3) obsługuje jeden interfejs: `DataDocument(path, content, version=2, earlier_versions=(1,))`. T1 i T2 potrzebują go w tej samej fali i dodają go w tej postaci; scalenie zostawia jedną implementację.

### Moduły ponownie użyte

| Moduł | Użycie |
|---|---|
| `game_collection.storage`, `game_analysis.game_moves` | partie i ich ruchy dla wyszukiwania |
| `catalog.variant_games.record` | bilans wygrane-remisy-porażki |
| `settings`, `data_documents` | ustawienia zasięgu; obsługa dwóch wersji pliku |
| `game_collection.synchronization` | miesiące zasięgu i ich kompletność |
| `move_classification`, `move_quality` | nowe reguły |
| `engine`, `live_analysis`, `live_classification`, `game_analysis` | druga linia i przeliczenie |
| `assistant`, `web/chat` | narzędzie i rozmowa katalogu |
| `web/static`: `analysed_board`, `chat_panel`, `move_categories`, `game_events`, `navigation` | karta, czat, oznaczenia, powrót |

### Nowe moduły

| Moduł | Zdolność |
|---|---|
| `position_search` | partie, w których wystąpiła pozycja |
| `web/position_games` | trasa wyszukiwania |
| `web/static/position_games.js` | karta partii z pozycją (samodzielny komponent) |
| `web/static/position_search_settings.js` | zasięg wyszukiwania wspólny dla kart |
| `web/static/visit_history.js` | powrót do poprzedniego miejsca po skoku |

## Przed rozpoczęciem

| Co | Kto |
|---|---|
| `LICHESS_TOKEN` jak dotąd | gotowe |
| Sieć do api.chess.com i logowanie Claude Code dla testów dymnych | gotowe |
| Prawdziwy `data_dir` nie ma jeszcze partii (stan z 2026-11-30); próby biorą partie z chess.com do osobnego katalogu | agent |

## `TESTING.md`

Pełne sprawdzenie bez zmian. T4 dopisuje w "Running the app", że start pobiera też miesiące zasięgu wyszukiwania (a więc więcej partii do analizy w tle).

## Fale

| Fala | Zadania | Zależności |
|---|---|---|
| 1 | T1, T2 | brak |
| 2 | T3, T4, T5, T6 | T3: T1; T4: T2; T5: T2; T6: T2 |
| 3 | T7, T8, T9 | T7: T5; T8: T3; T9: T6 |

## Zadania

### T1. Reguły nowych kategorii i ich wygląd (AC8, spec 4.8.1-4.8.3, 4.8.5)

- **Cel:** wartości `brilliant`, `great`, `excellent`; reguły w `move_classification` z opcjonalną `A2(P)`; funkcja mówiąca, czy ruch potrzebuje `A2(P)` (4.8.4); pięć nowych kluczy konfiguracji z walidacją, `config.yaml`, README; nazwy, symbole, ikona, kolory motywu i legenda na stronie; `games/RRRR-MM.json` w wersji 2 przyjmującej też 1 (z `categories_version`), obsługa wielu wersji w `data_documents`.
- **Poza zakresem:** liczenie `A2(P)` w analizie i na żywo (T3), przeliczanie (T8). Do T3 "bardzo dobry" działa wszędzie, a "wspaniały" i "genialny" tylko tam, gdzie reguła nie wymaga `A2(P)`.
- **Gotowe, gdy:** tabela przypadków z 4.8 daje oczekiwane kategorie; stare dane wczytują się; nowe kategorie mają oznaczenia i legendę.
- **Testy implementera:** TDD, bo reguły mają wiele granic: tabela pozycji FEN z zastępczymi liniami (progi 0,02 / 0,10 / 0,50 / 0,90, wymiana na polu ze związaną figurą i biciem królem, ofiara jakości, ruch bijący równą figurę, figura wisząca drugi raz, odbicie, jedyny legalny ruch, brak `A2`, brak ścieżki, mat, pierwszeństwo książki); `needs second line` jako osobna tabela; walidacja konfiguracji; wczytanie pliku partii v1 i v2, odmowa v3.
- **Na co patrzeć w przeglądzie:** czy wymiana na polu liczy tylko legalne bicia; perspektywa strony w `E`; fałszywe "genialne"; brak literałów kolorów poza `theme.css`.

### T2. Wyszukiwanie pozycji i ustawienia zasięgu, zaplecze (AC1, AC3)

- **Cel:** `position_search` według 4.1; pamięć pozycji partii; `GET /api/position-games`; `position_search.days` i `max_move` w konfiguracji (README); `settings.json` w wersji 2 przyjmującej 1; `GET`/`PUT /api/settings/position-search`.
- **Poza zakresem:** `missing_months` zwraca tu pustą listę (wypełnia T4); interfejs (T5).
- **Gotowe, gdy:** trasa daje wynik według 4.1 i 6.1; ustawienia przeżywają ponowne uruchomienie; 800 partii spełnia czasy z rozdz. 8.
- **Testy implementera:** testy trasy na zbudowanych partiach: transpozycja, kolor, granica dni, granica `2N` (obie strony), pozycja początkowa, poza zakresem, powtórzenie w partii, dalszy ruch bez analizy i z analizą, koniec partii, nieczytelny zapis, pominięcie, en passant legalne i nielegalne, nowa partia po pierwszym wyszukiwaniu, 422; ustawienia: zakresy, v1 bez zasięgu. TDD dla dopasowania i granic.
- **Na co patrzeć w przeglądzie:** nieaktualna pamięć po nowych partiach i analizie; bezpieczeństwo wątków; koszt odczytu plików przy każdym zapytaniu.

### T3. Druga linia w analizie partii i na żywo (AC8, O2, spec 4.8.4)

- **Cel:** analiza partii i `live_classification`/`live_analysis` liczą `A2(P)` tylko dla kandydatów i przekazują ją do reguł; kategoria na żywo czeka na `A2(P)`.
- **Gotowe, gdy:** "wspaniały" i "genialny" pojawiają się w analizie partii i na szachownicy; pomiar na co najmniej 10 prawdziwych partiach (kopia, poza repozytorium) podaje czas przed i po oraz liczbę nowych kategorii na partię, z listą ruchów oznaczonych genialny i wspaniały.
- **Testy implementera:** zastępczy silnik: `A2` żądana wyłącznie dla kandydatów i na właściwej głębokości; na żywo kolejność wyników, przerwanie przez nowszą pozycję, zapamiętana analiza z jedną linią nie wystarcza jako `A2`; jeden test z prawdziwym Stockfishem (marker `engine`).
- **Na co patrzeć w przeglądzie:** wyścigi i spóźnione wyniki w procesie na żywo; pierwszeństwo budowania i Claude'a przed analizą partii; budżety czasu z rozdz. 8.

### T4. Miesiące obejmujące zasięg (AC4)

- **Cel:** kompletność miesiąca, pobieranie niekompletnych miesięcy zasięgu po starcie i po zmianie dni, `sync.json` w wersji 2 przyjmującej 1, `missing_months` w wyszukiwaniu, `TESTING.md`.
- **Gotowe, gdy:** zachowanie według 4.4 przy zastępczym transporcie i zegarze.
- **Testy implementera:** TDD: zbiór pusty, miesiąc pobrany przed końcem, granica 24 h, kompletny pomijany, błąd i ponowienie, 404, 429, zmiana dni, **Pobierz miesiąc**, starsze partie nie skracają odstępu, v1.
- **Na co patrzeć w przeglądzie:** liczba zapytań w spoczynku (jak dotąd, gdy miesiące kompletne); zapytania szeregowe; błąd starego miesiąca nie wstrzymuje bieżącego.

### T5. Karta "Twoje partie z tej pozycji" (AC2, AC3)

- **Cel:** komponent `position_games.js` i wspólne ustawienia; wstawienie przy czterech szachownicach według 4.2 i 4.3; wybór partii otwiera jej przegląd na dopasowanej pozycji (adres i otwarcie na półruchu).
- **Poza zakresem:** przycisk "Wróć" i historia skoków (T7).
- **Gotowe, gdy:** przepływy działają w przeglądarce przy 1440 i 1280 px bez błędów w konsoli.
- **Testy implementera:** testy ładowania nowych plików ze strony; reszta sprawdzona w przeglądarce (Playwright, skrypt poza repozytorium): cztery szachownice, trening bez zapytań przed końcem, spóźniona odpowiedź, zmiana ustawień, nowa partia. Bez TDD: interfejs.
- **Na co patrzeć w przeglądzie:** wyciek w treningu; liczba połączeń SSE (przeglądarka ma ich 6 na adres: karta korzysta ze wspólnej subskrypcji i tylko gdy widoczna); powtórne zapytania o tę samą pozycję; niezależność komponentu od widoku.

### T6. Narzędzie `find_position_games` w czatach repertuaru i partii (AC6)

- **Cel:** narzędzie według 4.6 na `position_search`, włączone w czatach repertuaru i partii, wyłączone w wyjaśnieniu i opisie; instrukcje czatów.
- **Gotowe, gdy:** zastępczy klient Claude'a dostaje właściwy zestaw narzędzi i wynik bez danych o przeciwnikach.
- **Testy implementera:** dokładny zbiór pól wyniku (według 4.6); kolor i pominięcie partii; brak koloru; stany pozycji; zestawy narzędzi każdej sesji (`test_assistant_permissions`). TDD niepotrzebne.
- **Na co patrzeć w przeglądzie:** żadne pole nie prowadzi do nazwy przeciwnika; kontrola uprawnień sesji.

### T7. Powrót po skoku (AC5)

- **Cel:** `visit_history.js`: stos skoków, przycisk "Wróć", przywracanie repertuaru, treningu, katalogu i partii, zachowanie przycisku Wstecz przeglądarki.
- **Gotowe, gdy:** scenariusze 4.5 działają w przeglądarce.
- **Testy implementera:** Playwright (poza repozytorium): każdy rodzaj celu z ruchami poza linią, dwa skoki, Wstecz przeglądarki, nawigacja czyści historię, nagrany checkpoint zostaje, przebudowany repertuar.
- **Na co patrzeć w przeglądzie:** stan widoków po powrocie; podwójne subskrypcje; strzałki klawiatury po powrocie.

### T8. Przeliczenie zapisanych analiz (AC9)

- **Cel:** wersja reguł, wspólna kolejka od najnowszej, przeliczenie na zapisanej głębokości według 4.9.
- **Gotowe, gdy:** zbiór z analizami v1 przelicza się po starcie, a stare kategorie są widoczne do podmiany.
- **Testy implementera:** TDD dla kolejki: kolejność, **Analizuj ponownie** pierwsze, brak teorii i błąd zostawiają starą analizę, przerwanie przy zamknięciu, brak ponownego przeliczania; lista i liczniki błędów w trakcie.
- **Na co patrzeć w przeglądzie:** żadna gotowa analiza nie ginie; brak pętli ponawiania; zdarzenia dla otwartego przeglądu.

### T9. Czat w katalogu (AC7, AC6)

- **Cel:** trzecia rozmowa na serwerze (`catalog` w `/api/chat`), opis katalogowy w `get_study_context`, narzędzia z `find_position_games`, panel czatu w widoku szachownicy katalogu według 4.7.
- **Gotowe, gdy:** rozmowa trwa po zmianie wariantu i debiutu, jest osobna od pozostałych, a linie trafiają na właściwą szachownicę.
- **Testy implementera:** testy API na zastępczym kliencie: osobne rozmowy, pamięć między wariantami, `DELETE`, 422, opis w kontekście (brak, nieaktualny), brak narzędzia zapisu opisu; przeglądarka: linie, przycisk czekającej linii, układ przy 1280 px.
- **Na co patrzeć w przeglądzie:** opis z chwili pytania; brak mieszania rozmów; układ trzech kolumn.

## Testy dymne

Aplikacja według "Próby" z `TESTING.md` (osobny `data_dir`, inny port), prawdziwy chess.com, Stockfish, explorer i Claude.

| Nr | Akcja | Oczekiwane | Wydajność | Wykonawca |
|---|---|---|---|---|
| S1 | start z pustym `data_dir`; potem "Dni wstecz" 90; restart | pobrane miesiące z 30 dni, potem z 90; po restarcie kompletne miesiące bez nowych pobrań | zapytania szeregowe, żadne 429; start do 3 s | agent |
| S2 | zbudować angielską, otworzyć wariant w katalogu, cofnąć do 2. ruchu, kliknąć partię, "Wróć" | lista z bilansem, partia otwarta na tej pozycji, powrót w to samo miejsce, konsola bez błędów | pierwsze wyszukiwanie do 5 s, następne do 0,5 s | agent |
| S3 | karta w repertuarze, w przeglądzie (skok do drugiej partii i dwa "Wróć") i w treningu do końca ćwiczenia | wyniki według pozycji, oglądana partia pominięta, w treningu karta dopiero po końcu | jedno zapytanie na zmianę pozycji | agent |
| S4 | zmienić "Dni wstecz" i "Do ruchu", restart, przejść poza zakres | ustawienia wracają; komunikat "poza zakresem" | — | agent |
| S5 | czat katalogu: pytanie o plan, inny wariant "a tutaj?", "jak mi tu szło?", "Nowa rozmowa"; to ostatnie pytanie także w czacie repertuaru i partii | Claude pamięta pierwszy wariant, pokazuje linię, używa `find_position_games`, nie zna nazw przeciwników | — | agent |
| S6 | na kopii zbioru z analizami starej wersji uruchomić aplikację; przejrzeć partię i zagrać na żywo ruchy | analizy przeliczają się od najnowszej; widać nowe kategorie w partii i na żywo | czas analizy partii przed i po (cel: najwyżej +50%); klasyfikacja do 2 s, z drugą linią do 3 s | agent |
| S7 | porównać na 3-5 własnych partiach ruchy "genialny", "wspaniały", "bardzo dobry" z Game Review na chess.com (agent podaje partie i listę ruchów) | użytkownik ocenia, czy progi pasują, albo podaje rozbieżne ruchy | — | użytkownik |

**Full check inputs:** brak (pełne sprawdzenie to `python -m pytest`).
