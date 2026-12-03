# Repertoire

A repertoire is the variations of an opening, built according to section 4 of the specification from explorer data and Stockfish analyses (depth `engine.build_depth`).

## Study page

The `Repertuar` (Repertoire) section of the page:

- **Openings:** `Zbuduj` (Build) builds the repertoire and shows progress; `Zbuduj ponownie` (Build again) uses the cache, and `Odśwież dane` (Refresh data) fetches the explorer data again. During a build, the build and move-change buttons are disabled. After a failed build the previous repertoire remains, and the reason is shown under the opening.
- **Variation:** you step through the moves with the buttons and the left and right arrow keys; `Pozycja docelowa` (Target position) leads to the end of the main line. An opponent mistake shows that move and the punishing line on the board.
- **Board:** from the displayed position you can play any legal move (by clicking or dragging, including choosing the piece on promotion); `Wróć do wariantu` (Back to variation) returns to where you left the line.
- **Move table:** positions from the cache appear immediately. The page asks the explorer about others only once the position stays on the board, and asks one such question at a time.
- **My move:** in a position of the user's you can save any legal move or restore the recommended one; the repertoire is then built again. The `Twoje ruchy` (Your moves) list shows all saved choices, including those that no line passes through any more, with the loss of each. A choice that loses more than `repertoire.max_own_move_loss` has a warning. The loss is computed by the build, so it appears after the build completes successfully.
- **Variation plan:** `Wyjaśnij plan` (Explain plan) asks Claude to explain the shown variation; a saved explanation appears immediately, also after reloading the page, and `Wygeneruj od nowa` (Generate again) replaces it with a new one.

## Building

| Request | Action |
|---|---|
| `GET /api/openings` | openings; `repertoire` (empty before building) and `build` (state of the last build since the app started) |
| `POST /api/openings/{id}/build` with `{"refresh": false}` | build in the background (202); `true` fetches the explorer data again; during another build 409 |
| `GET /api/openings/{id}/build/events` | SSE stream: `progress` (`stage`, `done`, `total`), then `done` or `error` (`message`); the client closes the stream after one of the last two |
| `GET /api/openings/{id}` | variations with lines, my moves (recommended, own choice, losses), opponent mistakes and saved choices (`choices`: `fen`, `move`, `assessment` with the loss `loss` and the warning `warning`, empty until a successful build with this choice); before building 404 |
| `PUT /api/openings/{id}/choices` with `{"fen": ..., "move": ...}` | saving an own move (UCI) or removing it (`null`), and rebuilding (202) |

**Variations from your games.** To the `repertoire.variant_count` variations chosen from the explorer, the build adds every other variation that has at least `catalog.min_own_games` games of this opening in the collection ([games and catalog](../games-and-catalog-spec.md) specification (in Polish), section 4.13); those with the most games first. In the main line of such a variation, up to move `repertoire.split_move`, the opponent plays what the opponents in these games most often played in that position, and you play the repertoire move; beyond that, and also from a position that none of these games reached, the line is extended with explorer data as in the other variations. The variation has `from_own_games: true`; its share is its share in the explorer tree, and 0 when the tree has no such variation (then the random variation in practice never picks it). Opponent mistakes, explanations, practice and export work as for other variations.

In the progress, for `stage` `tree` the count is the percentage of games split into variations, and for `lines` and `mistakes` the finished variations. In a variation, `ply` is the number of main-line moves played before the given position.

The first build of an opening takes a few minutes with the initial values (target: up to 10), mainly because of engine time and the intervals between explorer requests. A rebuild without changes uses only the cache. A failed build leaves the previous repertoire. One build runs at a time, and closing the app interrupts it.

Repertoires are saved in `data_dir/repertoires`, and own moves in `data_dir/choices` (separately for each opening, for the position without move counters, so also under transposition; next to the move, the game move number is saved from which the page numbers the moves in this position outside the variation lines). A choice saved without a number, by an earlier version of the app, numbers from 1 until it is saved again. After changing thresholds in the configuration, build the opening again; after changing the starting moves or the colour, the old repertoire is not shown.

## PGN export

The "Pobierz PGN" (Download PGN) button next to a built opening (`GET /api/openings/{id}/pgn`) downloads a `<id>.pgn` file in UTF-8, one game per variation. The game leads from the starting position along the main line to the target position. Opponent mistakes are PGN variations with a comment (share and loss) and the punishing line; a mistake that is a main-line move stands as a variation next to it, and a mistake in the target position stands after a repeated last move, because a PGN variation needs a move to stand next to. The saved Claude explanation ends the variation's game as a comment. Before the opening is built, the route returns 404. Export uses only the saved repertoire and the saved explanations, so it works without a network.

## Variation explanations

`POST /api/openings/{id}/variants/{variant_id}/explanation` with `{"regenerate": false}` answers with a stream of chat events. A saved explanation arrives immediately, without a question to Claude; when there is none, or with `true`, Claude writes a new one (sections: pawn structure, piece placement, plan for further play, opponent mistakes) in a separate conversation, independent of the chat and of `DELETE /api/chat`. Only a complete answer is saved, just before the `done` event: an interrupted stream, an error and an empty answer leave the previous explanation. A failed save ends the stream with the `not_saved` error. An unknown or unbuilt opening and an unknown variation give 404.

Explanations are saved in `data_dir/explanations`, together with the main line they refer to. When a rebuild changes the main line, the old explanation is neither shown nor exported. `GET /api/openings/{id}` gives the current explanation in the variation's `explanation` field.
