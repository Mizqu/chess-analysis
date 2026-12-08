# Próbki stron partii chess.com (lista ruchów)

Fragmenty stron zapisanych w Chrome użytkownika 2026-12-08 (klient `play` 2026.12.3, interfejs po polsku, notacja z figurkami). Reguła odczytu i rozpoznania: `docs/game-preparation-spec.md`, 5.2.

Każdy plik zawiera tylko pasek boczny: kartę partii (ikona i przycisk zamknięcia), puste karty obok niej i listę ruchów. Nie ma nazw graczy, rankingów, czatu ani tekstu spoza listy ruchów; czasy ruchów zastąpiono stałą `1.0s`, numery partii sztucznymi (`900000000018`-`900000000021`).

| Plik | Stan strony | Wysyłanie według 5.2 |
|---|---|---|
| `live_game_finished.html` | własna partia na żywo tuż po końcu | nic (przycisk zamknięcia) |
| `live_game_promotion.html` | własna skończona partia: obie roszady, promocja (`=H` na stronie), mat, ujednoznacznienie | nic (przycisk zamknięcia) |
| `watched_game_finished.html` | cudza skończona partia | nic (przycisk zamknięcia) |
| `chess960_game_finished.html` | cudza skończona partia Chess960 | nic (przycisk zamknięcia i ikona `game-type-960-live`) |
| `computer_game_in_progress.html` | własna partia z botem w trakcie | nic (brak karty partii i numeru) |

`expected.json`: dla każdej próbki adres karty i ruchy w SAN, które daje odczyt listy. Ruchy partii na żywo pochodzą z rekordów archiwum chess.com, nie z odczytu strony; ruchy partii z botem przepisano ze strony i sprawdzono ich legalność.

Strony partii na żywo w trakcie gry nie zapisano. Przypadek "użytkownik gra" test buduje z `live_game_finished.html` jedną zmianą: usunięciem `button.tabs-close`. Podstawą jest kod klienta chess.com, który tworzy ten przycisk tylko dla partii skończonej albo oglądanej.
