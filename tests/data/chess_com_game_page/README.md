# Dane strony partii chess.com

Odpowiedzi `https://www.chess.com/callback/live/game/<numer>` (`<numer>.page.json`) i rekord tej samej partii z archiwum miesięcznym `api.chess.com` (`<numer>.archive.json`), pobrane 2026-12-01 i 2026-12-02. Rekord archiwum jest oczekiwanym wynikiem odwzorowania z `docs/finished-game-import-spec.md`, 4.2 pkt 6.

- `<numer>.page.json` zawiera obiekt `game` bez pól, których odwzorowanie nie czyta, i bez bloku `players`. Z `pgnHeaders` zostały tylko nagłówki używane przy budowie PGN.
- `<numer>.archive.json` zawiera pola `ArchiveGame` (`chess_analysis.chess_com`) bez pól, których aplikacja nie czyta.
- Nazwy przeciwników są zastąpione: `Opponent` w partiach konta `Test-Player`, `OpponentWhite` i `OpponentBlack` w partiach spoza zbioru użytkownika.
- 12 partii konta `Test-Player`: każdy kod wyniku ze zbioru (wygrana i przegrana przez `resigned`, `checkmated`, `timeout`, `abandoned`; remisy `agreed`, `insufficient`, `repetition`, `stalemate`), kontrole czasu `600+5`, `300+3`, `300`, partia z promocją, partia po 3 półruchach.
- 5 partii z publicznych archiwów, których użytkownik nie rozegrał (odmowa "To nie jest partia konta"): `900000000015` (`chess960`, odmowa zasad), `900000000017` (`doubleforfeit`, w archiwum `aborted`), `900000000014` (bez ruchów, `timeout`), `900000000009` (`50move`), `900000000001` (`timevsinsufficient`).
- Partii w toku nie ma: chess.com odpowiada na takie zapytanie statusem 404 z ciałem `{"message":"Game is not found."}`.
