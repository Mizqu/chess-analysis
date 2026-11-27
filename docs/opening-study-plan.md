---
version: 2
---

# Nauka debiutów: plan

Specyfikacja: [opening-study-spec.md](opening-study-spec.md).

## Podejście

Jedna aplikacja w Pythonie 3.12 (FastAPI) serwuje stronę i API. Zależności: `fastapi`, `uvicorn`, `chess` (python-chess), `httpx`, `pydantic`, `pyyaml`, `claude-agent-sdk`, `pytest`; środowisko `venv` i `pip`. Szachownica `cm-chessboard` dołączona do repozytorium. Reguły szachowe liczy tylko backend.

Repozytorium jest puste, więc nie ma modułów do ponownego użycia.

| Moduł (`src/chess_analysis/`) | Zdolność |
|---|---|
| `config` | wczytanie i walidacja konfiguracji |
| `engine` | analiza pozycji Stockfishem z cache |
| `move_quality` | oczekiwany wynik, strata ruchu, wykrywanie błędów |
| `explorer` | statystyki debiutowe z cache i limitem zapytań |
| `repertoire` | wybór ruchów i wariantów, budowanie, zapis |
| `practice` | przebieg i postęp ćwiczenia |
| `pgn_export` | repertuar do PGN |
| `assistant` | rozmowa z Claude'em i narzędzia szachowe |
| `web` | trasy HTTP, strumienie, pliki statyczne |

`engine`, `move_quality` i `explorer` posłużą też w etapie 2 (analiza partii).

## Przed rozpoczęciem

| Co | Kto |
|---|---|
| Token Lichess bez uprawnień w zmiennej `LICHESS_TOKEN` (potrzebny od T2) | użytkownik |
| Stockfish dla Windows, ścieżka w konfiguracji (potrzebny od T4) | użytkownik lub agent za zgodą |
| Claude Code zalogowany na plan Max (potrzebny od T3) | gotowe, T3 potwierdza |
| `git init`, `bd init`, pierwszy commit | przy tworzeniu epiku |

## `TESTING.md` (treść zatwierdzona 2026-11-28, tworzy ją T1)

| Sekcja | Treść |
|---|---|
| Wave check | `python -m pytest -m "not engine"` |
| Full check | `python -m pytest` (wymaga Stockfisha) |
| Targeted tests | `python -m pytest tests/<plik>` |
| Running the app | `python -m chess_analysis --config config.yaml`, adres `http://127.0.0.1:8765` |
| Known failures | brak |

## Fale

| Fala | Zadania | Zależności |
|---|---|---|
| 1 | T1, T2, T3 | brak |
| 2 | T4, T5 | T4: T1; T5: T1, T2 |
| 3 | T6, T7 | T6: T4, T5; T7: T3, T4, T5 |
| 4 | T8, T9 | T6 |
| 5 | T10, T11 | T10: T8; T11: T7, T8, T9 |

## Zadania

### T1. Szkielet aplikacji (AC1)

- **Cel:** struktura projektu, `config`, serwer na `127.0.0.1` z kontrolą `Host`/`Origin`, strona z szachownicą i listą debiutów (`GET /api/openings` w zakresie listy), `TESTING.md`, `README.md`, `.gitignore`.
- **Poza zakresem:** silnik, explorer, repertuar.
- **Gotowe, gdy:** komenda startu otwiera stronę z oboma debiutami; brakujący klucz konfiguracji kończy start komunikatem z jego nazwą.
- **Testy implementera:** poprawna konfiguracja i przypadki z jedną zmianą (brak klucza, zły typ, nielegalny ruch debiutu); odrzucenie obcego `Host` i `Origin`. Bez TDD, zadanie jest wąskie.
- **Na co patrzeć w przeglądzie:** brak wartości domyślnych w kodzie; nasłuch tylko lokalny.

### T2. Badanie: dane explorera i wybór wariantów (O1, AC2, AC3)

- **Cel:** prawdziwe zapytania z tokenem; jednorazowy skrypt (poza repozytorium) przechodzący 4.2 dla obu debiutów; w miejsce silnika w 4.1 najczęstszy ruch.
- **Wynik:** raport w `<artifacts_root>/chess_analysis/<epic_id>/research/explorer.md` (kształt odpowiedzi, zachowanie przy 401 i limitach, liczba zapytań, czasy, proponowane warianty i progi) oraz fixtures w repozytorium z poleceniem odtwarzającym.
- **Poza zakresem:** kod produkcyjny.
- **Gotowe, gdy:** użytkownik zaakceptował listy wariantów albo zmianę reguły 4.2 lub progów, a spec jest zaktualizowany.
- **Testy implementera:** brak; sprawdzenie, że fixtures nie zawierają nazw graczy ani tokenu.
- **Na co patrzeć w przeglądzie:** token nieobecny w plikach i raporcie.

### T3. Badanie: Claude przez Agent SDK (O2, AC8)

- **Cel:** jednorazowy skrypt poza repozytorium: logowanie subskrypcją bez kluczy API w środowisku, jedno własne narzędzie, wyłączone narzędzia wbudowane i cudze serwery MCP oraz ustawienia z `~/.claude`, strumień, kontynuacja rozmowy, błąd limitu lub brak logowania (na tyle, na ile da się wywołać).
- **Wynik:** raport `research/assistant.md` z działającą konfiguracją opcji, wersją SDK i tym, czego nie udało się sprawdzić.
- **Gotowe, gdy:** raport potwierdza, że wywołanie nie korzysta z klucza API i model nie ma narzędzi spoza listy; w przeciwnym razie blocker do użytkownika.
- **Testy implementera:** brak.
- **Na co patrzeć w przeglądzie:** dowód na zestaw dostępnych narzędzi.

### T4. Silnik i ocena ruchów (AC5, AC7)

- **Cel:** `engine` (N linii, głębokość, ocena wskazanych ruchów, cache, restart po awarii, `POST /api/analysis`) i `move_quality` (wzór `E`, strata, błąd, "tylko jeden ruch").
- **Poza zakresem:** interfejs w przeglądarce.
- **Gotowe, gdy:** analiza zwraca żądaną liczbę linii (lub liczbę legalnych ruchów), a powtórna korzysta z cache.
- **Testy implementera:** TDD dla `move_quality` (tabela z wartościami policzonymi ze wzoru, maty, perspektywa czarnych); testy `engine` z prawdziwym Stockfishem (marker `engine`): liczba linii, mat w 1, cache, restart.
- **Na co patrzeć w przeglądzie:** znak oceny dla czarnych; klucz cache obejmuje pozycję, głębokość, linie i ruchy; zamykanie procesu.

### T5. Klient explorera (AC2, AC12)

- **Cel:** `explorer` z filtrami, cache na dysku, zapytaniami po jednym, obsługą 401, 429 i braku sieci, `GET /api/positions`.
- **Poza zakresem:** wybór ruchów i wariantów.
- **Gotowe, gdy:** powtórne zapytanie nie idzie do sieci; błędy zachowują się jak w rozdz. 5.
- **Testy implementera:** na fixtures i zastępczym transporcie HTTP: parametry zapytania, cache, odświeżenie, 401, 429 (bez realnego czekania), brak sieci.
- **Na co patrzeć w przeglądzie:** token nie trafia do cache, logów ani odpowiedzi; zmiana filtrów nie czyta starego cache.

### T6. Budowanie repertuaru (AC3, AC4, AC5, AC12)

- **Cel:** `repertoire` według 4.1-4.5, zapis atomowy, wybory użytkownika, zadanie w tle z postępem, trasy `openings`, `build`, `choices`.
- **Poza zakresem:** interfejs w przeglądarce.
- **Gotowe, gdy:** oba debiuty budują się na prawdziwych danych w budżecie z rozdz. 8; zmierzone czasy w raporcie zadania.
- **Testy implementera:** TDD, bo reguły są złożone: małe drzewa budowane w teście dla każdej reguły 4.1-4.3 i 4.5 (w tym transpozycja, remisy, "mało danych", "spoza praktyki", mniej niż 5 grup), determinizm, nieudane budowanie nie niszczy poprzedniego, drugie budowanie odrzucone.
- **Na co patrzeć w przeglądzie:** perspektywa wyników i strat dla czarnych; liczba zapytań i analiz; warunki zakończenia rozwijania.

### T7. Asystent (AC8)

- **Cel:** `assistant` na podstawie raportu T3: narzędzia `analyze_position`, `opening_statistics` i `show_line`, instrukcja systemowa, usunięcie kluczy API z procesu, trasy `chat` ze strumieniem.
- **Poza zakresem:** interfejs, wyjaśnienia wariantów, `get_study_context` (T11, bo wymaga repertuaru z T6).
- **Gotowe, gdy:** prawdziwe pytanie przez HTTP wywołuje narzędzie i zwraca zdarzenia `text`, `board`, `done`.
- **Testy implementera:** z zastępczym klientem: narzędzia (w tym nielegalna linia), dokładny zbiór dozwolonych narzędzi, środowisko bez kluczy API, mapowanie błędów na zdarzenie `error`.
- **Na co patrzeć w przeglądzie:** granica uprawnień Claude'a; poprawne zamykanie sesji po przerwaniu strumienia.

### T8. Interfejs nauki (AC4, AC6, AC7)

- **Cel:** lista debiutów z budowaniem i postępem, widok wariantu (nawigacja, pozycja docelowa, błędy i kary, tabela ruchów, zmiana wyboru), panel analizy.
- **Poza zakresem:** czat, ćwiczenie.
- **Gotowe, gdy:** cały przepływ z rozdz. 4.4-4.6 działa w przeglądarce bez błędów w konsoli.
- **Testy implementera:** testy tras dodanych lub zmienionych w zadaniu; sprawdzenie w przeglądarce. Bez frameworka testów JS.
- **Na co patrzeć w przeglądzie:** spóźniona odpowiedź analizy nie nadpisuje nowej pozycji; orientacja szachownicy; powtarzane zapytania.

### T9. Eksport PGN (AC11)

- **Cel:** `pgn_export`, trasa i przycisk pobrania na liście debiutów. Format wyjaśnienia jako opcjonalne pole tekstowe wariantu; wypełnia je T11.
- **Poza zakresem:** import PGN.
- **Gotowe, gdy:** plik dla obu debiutów wczytuje się w `python-chess` bez błędów.
- **Testy implementera:** złoty wynik małego repertuaru zbudowanego w teście, sprawdzony ze specyfikacją 4.9; znaki `{}` w komentarzu; błąd na ruchu z linii głównej.
- **Na co patrzeć w przeglądzie:** poprawność wariantów w PGN i polskich znaków.

### T10. Ćwiczenie (AC10, AC12)

- **Cel:** `practice`, trasy sesji, interfejs z przeciąganiem figur, postęp na liście wariantów.
- **Poza zakresem:** karanie błędów przeciwnika, harmonogram powtórek.
- **Gotowe, gdy:** wariant da się przećwiczyć obydwoma kolorami przy odciętej sieci.
- **Testy implementera:** przebieg dobry, pierwszy i drugi błąd, promocja i roszada, losowanie ważone z ustalonym ziarnem, zapis postępu, nieznana sesja.
- **Na co patrzeć w przeglądzie:** brak podpowiedzi przed drugim błędem; przebudowa repertuaru w trakcie sesji.

### T11. Claude w interfejsie (AC8, AC9)

- **Cel:** narzędzie `get_study_context`, panel czatu, linie Claude'a na szachownicy z powrotem do wariantu, "Wyjaśnij plan" z zapisem i unieważnianiem, wyjaśnienie w eksporcie.
- **Poza zakresem:** zapamiętywanie rozmów.
- **Gotowe, gdy:** pytanie "co jeśli przeciwnik zagra inaczej" kończy się odpowiedzią i linią na szachownicy; wyjaśnienie wraca po przeładowaniu bez nowego zapytania.
- **Testy implementera:** `get_study_context` i dokładny zbiór czterech narzędzi; zapis, ponowne użycie i unieważnienie wyjaśnienia; trasa z zastępczym asystentem; eksport z wyjaśnieniem.
- **Na co patrzeć w przeglądzie:** tekst modelu wstawiany bez interpretacji HTML; przerwany strumień nie zapisuje niepełnego wyjaśnienia.

## Testy dymne

Na prawdziwym Stockfishu, explorerze i Claude, z pustym `data_dir` na początku.

| Nr | Akcja | Oczekiwany efekt |
|---|---|---|
| S1 | Start aplikacji i otwarcie strony | oba debiuty, brak błędów w konsoli, start poniżej 3 s |
| S2 | Zbudowanie Caro-Kann i angielskiej, potem ponowne zbudowanie | postęp; po 5 wariantów z liniami do ruchu 6-10; pierwsze do 10 min na debiut; ponowne poniżej 15 s bez zapytań do explorera i nowych analiz |
| S3 | Przejście wariantu do pozycji docelowej, otwarcie błędu przeciwnika, analiza z 3 liniami i głębokością 18 | pozycje i kara na szachownicy; 3 linie; ruch w widoku poniżej 200 ms |
| S4 | Zmiana własnego ruchu i przywrócenie polecanego | warianty przebudowane i wracają do poprzednich |
| S5 | "Wyjaśnij plan", potem pytanie "co jeśli przeciwnik zagra tu inaczej?" | strumień odpowiedzi po polsku, użycie narzędzi, linia na szachownicy; wyjaśnienie po przeładowaniu bez nowego zapytania |
| S6 | Ćwiczenie wariantu z jednym dobrym przejściem i dwoma błędami | zachowanie jak w 4.8, postęp na liście |
| S7 | Eksport PGN i wczytanie w analizie chess.com (krok ręczny użytkownika) | partie, warianty i komentarze widoczne; wynik rozstrzyga O3 |

## Ryzyka

| Ryzyko | Reakcja |
|---|---|
| Nazwy debiutów nie dają sensownych wariantów | T2 przed implementacją, decyzja użytkownika |
| Budowanie trwa za długo | pomiar w T2 i T6; użytkownik może zmniejszyć głębokość |
| Zmiana zasad użycia subskrypcji | Claude jest odizolowany w `assistant`; reszta działa bez niego |
| Chess.com gubi warianty | po S7: kary jako osobne partie |
