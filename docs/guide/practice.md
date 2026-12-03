# Practice

`Ćwicz` (Practise) next to a variation or `Ćwicz losowy wariant` (Practise a random variation) (a more frequent variation comes up more often) replaces the study page with a practice board. The app plays the starting moves and the opponent's moves from the main line, and you make your own moves by dragging or clicking. After the first mistake in a position you try again; from the second one on, the correct move is highlighted. During practice there is no evaluation bar or analysis panel, and the engine does not compute. At the end of the line you see the target position and the number of mistakes; the bar and the analysis panel appear, and the practice moves can be stepped through with the buttons, the left and right arrow keys or by clicking a move. For the variation, the number of run-throughs, the mistakes of the last one and its date are saved (`data_dir/practice`). Practice uses only the saved repertoire, so it works without a network, Stockfish and Claude (without Stockfish the analysis panel after practice shows an engine error).

| Request | Action |
|---|---|
| `POST /api/practice/sessions` with `{"opening_id": ..., "variant_id": ...}` | new practice session (201); without `variant_id` the variation is drawn according to its share; an unknown or unbuilt opening and an unknown variation give 404 |
| `POST /api/practice/sessions/{id}/moves` with `{"move": ...}` | evaluation of the move (UCI); an illegal move gives 422 and does not count as a mistake, an unknown session 404, a finished one 409 |

Both answer with the state of the practice session: moves played, position and legal moves, and the correct move (`hint`) only after the second mistake in a position. Practice sessions live until the app is stopped. When a repertoire rebuild changes the line of the variation being practised, the next move gives 409 and the practice has to be started again; a rebuild that does not change the line does not interfere.
