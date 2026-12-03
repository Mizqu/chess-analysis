# Saved lines

A line is the moves from the checkpoint position. It belongs to the context in which it was created: an opening (`{"opening_id": ...}`) or a game (`{"game_id": ...}`).

## Recording

`Checkpoint` (in the `Zapisane linie` (Saved lines) card, in Repertuar, in practice, in game review and on the catalog board) records every following move from the displayed position and saves the line after each move; a line without moves is not created. Recording is ended by taking back a move (`Wstecz` (Back), the left arrow key, an earlier move in the list; taken-back moves drop out of the line, so taking back all of them deletes the line), and, without removing moves from the line, by: `Zakończ` (Finish), checkmate, stalemate or a draw by rule, `Początek` (Start), `Wróć do wariantu` (Back to variation), `Wróć do partii` (Back to game), `Pozycja docelowa` (Target position) off the variation (in a game, `Koniec partii` (End of game) off its course), `Pozycja katalogowa` (Catalog position) off the line or from beyond that position, `Wróć do katalogu` (Back to catalog), the repertoire departure line, a move from the list that lies on a different path from the one being recorded, choosing a variation, opening or game, going to an opponent mistake, `Twoje ruchy` (Your moves), a Claude line or a saved line, changing the section, and the start, end and leaving of practice. In practice, the moves the practice accepted are recorded together with the app's replies, and the list of lines waits there behind a button, because it could give away moves. After practice ends, the checkpoint records, from the position being viewed, the moves stepped forward. Starred lines are at the top; `Edytuj` (Edit) changes the name and the note, and clicking a line shows its checkpoint on the study board (in game review on the game board, and in the catalog on the catalog board), from which you step through the line move by move. You cannot record from a position to which the page does not know the path from the start of the game (e.g. a Claude line from a position you have not viewed).

## API

| Request | Action |
|---|---|
| `GET /api/saved-lines?opening_id=...` or `?game_id=...` | the context's lines (`lines`): starred at the top, then from the newest; exactly one of the parameters is required, an unknown opening gives 404 |
| `POST /api/saved-lines` with `{"context": ..., "path": [...], "moves": [...]}` | a new line (201); `path` is the UCI moves from the game's starting position to the checkpoint, `moves` the moves after it (at least one) |
| `PATCH /api/saved-lines/{id}` with any of `moves`, `name`, `note`, `starred` | changes the given fields; `moves` replaces all moves after the checkpoint, and an empty `name` restores the default name |
| `DELETE /api/saved-lines/{id}` | deletion (204) |

A line in a response has `id`, `context`, `path` and `moves` (each move with `uci`, `san` and `fen` after it), the `fen` of the checkpoint position, `name`, `note`, `starred`, `created_at` and `game_over`: whether the game is over after the last move (checkmate, stalemate, insufficient material to mate, 50 moves without a capture or a pawn move, or the third occurrence of a position; without claiming, counted from the starting position). The default name is the first three moves of the line in SAN with move numbers (`1...e5 2.Nc3 Nf6…`). An illegal move, a line without moves and an unknown opening in `context` give 422, an unknown line 404. The server saves what it received last, so changes to the moves of one line are sent one after another.

A game context includes the lines of that game. An opening context includes the opening's lines and those game lines whose checkpoint position (first four FEN fields) lies on the main line of a variation of the built repertoire or has a saved user choice in this opening.

Lines are saved in `data_dir/saved-lines.json`.
