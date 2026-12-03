# Live analysis

## On the board

The engine analyses the displayed position live. The bar to the left of the board shows the evaluation from White's point of view (`+0,8`, `-1,5`, `M3`, `-M2`, after the end of the game `1-0`, `0-1` or `½-½`); its split corresponds to White's expected score, and it flips together with the board. The panel on the right shows the depth reached and the engine lines. The `na żywo` (live) switch turns the analysis off until the page is reloaded; the bar and the panel then say "analiza wyłączona" (analysis off). The app remembers the number of lines, the depth and `bez limitu` (no limit). The engine computes only while the page shows this board (another section of the app stops the analysis). The app analyses for one window at a time: the others show that another window has taken over the analysis.

## API

`GET /api/live?moves=<moves>&lines=<1-10>&depth=<0 or 8-30>` analyses, ever deeper, the position after the moves `moves` from the starting position (UCI, comma-separated; without moves, the starting position) and answers with a stream of SSE events. With the parameter `fen=<FEN>` the moves are counted from that position (for a position whose path is not known). `depth=0` is analysis without a limit.

| Event | Data |
|---|---|
| `analysis` | `fen`, `depth` (depth reached), `score` (evaluation of the first line), `white_expected_score` (White's expected score 0-1 according to this evaluation), `lines` (from the best: `score` and `moves` in UCI and SAN). The evaluation is from White's point of view: `cp` in hundredths of a pawn or `mate`, the number of moves to mate, negative when Black mates |
| `done` | `fen`, `reason` and `result`. `reason`: `completed` (requested depth reached), `game_over` (no legal moves; `result` is `1-0`, `0-1` or `1/2-1/2`, otherwise `null`), `superseded` (a newer request arrived) |
| `classification` | category of the last move in `moves` (games specification, sections 4.4 and 4.5): `ply` (number of this move in `moves`, from 1), `category` (`book`, `brilliant`, `great`, `best`, `excellent`, `good`, `inaccuracy`, `mistake`, `blunder`, `miss`), `loss` (loss of expected score 0-1), `book_unknown` (move evaluated without theory data) |
| `error` | `message` for the user (engine failure); the next request starts the process again |

## Live classification

When a move from `moves` leads to the position, the position before that move is first analysed with one line to depth `classification.min_depth`, unless such a result (with any number of lines) is already stored; only then is the displayed position analysed. That analysis searches at least to `classification.min_depth`, even with a smaller `depth`, but the `analysis` events do not go beyond the requested depth. When the move's category may depend on [two lines](move-categories.md#rules) of the position before it, the analysis of the displayed position, after reaching `classification.min_depth` and after the masters database has answered, pauses to compute them to that depth, and then starts again from the beginning (the results shown only get deeper); a stored analysis of that position with at least two lines and that depth is also enough. The first `classification` arrives when these analyses have this depth and the masters database has answered, and the next ones when deepening changes the category or the loss. A move that ends the game with checkmate or stalemate needs only the analyses of the position before it; when the engine does not complete the first one, the stream gives only the result, and when it does not complete the one with two lines, the move is evaluated without it. For a move that does not end the game, a failure on the two lines gives a `classification` evaluated without them, followed by `error`. An opponent mistake before the move is taken into account when, at the time of the request, an analysis of the position two plies back at this depth is stored.

The query to the masters database does not hold up the analysis. A path in the explorer cache gets its answer immediately; for any other, a separate thread asks, and it deals only with the latest request. `done` waits for this answer (and for the two lines, when they turn out to be needed), unless a newer request has arrived. With a `fen` parameter other than the starting position, it is not known how the position arose, so the move has `book_unknown`.

## Requests and streams

Only the latest request counts: it interrupts the running analysis and ends the previous stream with a `done` event without further results. Closing the connection also interrupts it. After `done` and `error` the client closes the stream (`EventSource` would reopen it by itself). `analysis` events arrive at most 5 times per second, with increasing depth. A position visited again since the app started gets the last deepest result for that number of lines immediately, the analysis starts again, and further results arrive when they are deeper. Live analysis does not write a cache to disk. An invalid parameter and an illegal move give 422.

`GET /api/analysis/defaults` returns the initial `depth` and `lines` values from the configuration; the page proposes this depth after `bez limitu` is turned off, when no limit was chosen before.
