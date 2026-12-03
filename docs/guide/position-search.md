# Position search

Which collected games passed through a given position ([position games](../position-games-and-categories-spec.md) specification (in Polish), section 4.1). A position is the first four FEN fields: pieces, side to move, castling rights and the en passant square when the capture is legal, so the move order does not matter. The search reads only the collected games: it asks neither the network nor the engine.

## Card next to the board

**Twoje partie z tej pozycji (Your games from this position):** a card in the right panel next to the board of Repertuar, of practice, of the [game review](game-review.md) and of the [catalog](catalog.md), below the engine analysis and the move list (in Repertuar also below `Mój ruch` (My move); there the move list ends within the window and scrolls to the shown move, so to reach the card you scroll the right panel), shows the [collected games that passed through the displayed position](#api), from the side of the opening's colour (in review: your colour in the game being reviewed, excluding that game itself). The header has the number of games and the record (wins-draws-losses); below it are the `Dni wstecz` (Days back) and `Do ruchu` (Up to move) fields and a list from the newest: date, opponent with rating, result, time control, move number and the next move with its category or "koniec partii" (end of game). Clicking a game opens its review at this position. A change of the fields is saved in the [settings](settings.md#position-search-range) and applies at all boards; a value out of range is not accepted. The card can be collapsed (on all boards, until the page is reloaded). A new game and a finished analysis appear on the visible card without reloading; the card queries only when it is on screen, and in practice it appears only after the practice ends.

## API

`GET /api/position-games?fen=<FEN>&color=<white|black>` with optional `exclude=<uuid>` (a game to skip) searches the games in which you had the colour `color`, finished at most `days` times 24 h ago, at plies from 1 to `2 * max_move`; `days` and `max_move` are the [range settings](settings.md#position-search-range). It answers with the fields:

| Field | Content |
|---|---|
| `state` | `searched`; `initial_position` (the starting position is not searched for) or `out_of_range` (the FEN counters put the position beyond move `max_move`), both without games |
| `days`, `max_move` | the range used |
| `missing_months` | range months (`YYYY-MM`) before the current one, from the oldest, that are not yet [complete](game-collection.md#synchronization), so games may be missing from them; the current month is never among them, and the previous one is among them until 24 h have passed since its end and it has been successfully fetched after that |
| `record` | record `wins`, `draws`, `losses` of the returned games |
| `games` | from the newest: `uuid`, `end_time`, `time_class`, `opponent` (`username`, `rating`), `result` (yours), `ply` and `move_number` of the first time the position was reached, `next_move` (`san` and `category` from the game analysis, empty without a finished analysis) and `ended` |

`next_move` is empty when the game ended at this position (`ended: true`) or its record cannot be read further (`ended: false`). An invalid FEN and an unknown colour give 422, and an unreadable settings file 500. The app computes the games' positions at the first search that covers them and keeps them in memory until it stops.
