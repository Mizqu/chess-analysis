# Game analysis

While the app is running, it analyses in the background the collected games without a saved analysis (games specification, section 4.9) and [recomputes](#recomputing-analyses) analyses made with older rules or at a depth smaller than `games.analysis_depth`, after the games without an analysis ([order](#recomputing-analyses)). Each position of a game is analysed once, with one line at depth `games.analysis_depth`, on a background process and with the engine cache on disk, and the position before a move whose [category](move-categories.md) may depend on it is additionally analysed with two lines at the same depth. These analyses give the category and the loss of every move of both sides (`classification` thresholds), and the game record gives the clock time after each move. Book moves and variation names come from the explorer, so without a network and a token the game is analysed without them: it has `book_unknown`, and it has no variation. The app looks for the missing variation of an analysed game once after the next startup, when no game is waiting for analysis or recomputation (after a change of `repertoire.split_move` it works differently, as below). While a repertoire is being built, game analysis waits, including its requests to the explorer. Positions [prepared while the game was played](chrome-extension.md#preparing-the-analysis-during-a-game) are already in the engine cache and are not computed again.

- **Opening:** a game belongs to the opening of the user's colour whose moves it starts with (with several, to the one with the most moves). It gets the opening immediately after being fetched; after a change of `openings` in the configuration the app assigns games again at startup, and analyses again the games that were assigned to an opening.
- **Variation:** the variation key as in repertoire building, computed from the game's positions up to move `repertoire.split_move`. After a change of this value, the app at startup removes keys computed with another value and computes them again, ahead of the games in the queue, without a new engine analysis. Until then, and on an explorer error until a successful attempt after one of the following startups, the game does not count in the catalog or in a rebuild, so after the change rebuild the openings once the keys have been computed.
- **Aborted games** after zero or one ply have the state `skipped`: no analysis and no repertoire departure.
- **A failed analysis** has the state `failed` with a reason and is repeated after the next startup or via `POST /api/games/{uuid}/analysis`. This request also repeats a successful analysis (e.g. after a change of thresholds, or one made without theory data): positions in the engine cache are not computed again. Games requested this way go ahead of the others.

## Analysis state

In the list, a game has `analysis_state` (`queued`, `running`, `ready`, `failed`, `skipped`) and `error_counts`: the numbers of the user's misses (`miss`), mistakes (`mistake`) and blunders (`blunder`), empty outside the `ready` state. It also has [`accuracy`](#accuracy), and `chess_com_accuracy`, the [accuracy that chess.com gives](game-collection.md#synchronization), whatever the state. The `analysis_progress` event has `uuid`, `analysis_state`, `error_counts`, `accuracy`, `chess_com_accuracy` and, in the `running` state, `analysed_positions` and `total_positions`.

## Accuracy

`accuracy` says how accurately each side played: `white` and `black`, each a number from 5 to 100, not rounded, or empty for a side that made no move. The whole field is empty outside the `ready` state. The app computes it on every read from the saved evaluations of the positions, without the engine, and does not save it; while a game is being [recomputed](#recomputing-analyses), it comes from the old analysis.

The formula, in short ([game accuracy specification](../game-accuracy-spec.md) (in Polish), section 4.1):

1. An evaluation, seen from the side that moves, gives its win percentage, `100 / (1 + exp(-0.00241 * cp))`, with `cp` limited to ±1000; a mate counts as ±1000, and a final position as checkmate (±1000) or stalemate (0).
2. A move with a loss of `d` points of win percentage has the accuracy `100 * exp(-0.124 * d)`.
3. A side has the power mean, with exponent 0.18, of the accuracies of all its moves, none counted as less than 5.

The numbers are constants in the code (`game_accuracy`). They are close to the accuracy of chess.com but do not equal it: chess.com does not publish its formula and uses another engine depth and version.

## Game details

`GET /api/games/{uuid}` returns the fields from the list and in addition `pgn`, `variant_key`, `depth`, `book_unknown`, `problem` and:

| Field | Content |
|---|---|
| `moves` | moves from the starting position: `uci`, `san`, `fen` after the move, `clock` (seconds, empty without a clock in the record), `spent` (seconds spent on the move, below), `category` and `loss` (empty outside the `ready` state) |
| `positions` | in the `ready` state, the evaluation of every position, from the starting one (one more than there are moves): `score` (`cp` or `mate`, from White's point of view) and `best`, the engine's best move (`uci`, `san`); both empty in a position with checkmate or stalemate |
| `departure` | the repertoire departure, or empty: for a game without an opening, with an unbuilt opening and for an aborted game |

**Time spent on a move.** `spent` is the number of seconds the mover thought over the move: the mover's clock after their previous move, minus the clock after this move, plus the increment of the game's `time_control` (`600+5` gives 5; a time control without an increment, such as `600`, and a daily one, such as `1/86400`, give 0), and never below 0. A player's first move has 0. For example, with `600+5` and clocks of 590 before and 585 after the move, `spent` is 10 (590 - 585 + 5). `spent` is empty when the move has no clock, when the player's previous move has none, or when `time_control` cannot be read (the increment is not guessed; the first moves of the players still have 0). The app computes it on every read from the saved record, and does not save it.

**Repertoire departure** is computed on every read, from the current repertoire and the saved choices, without a new analysis. The repertoire positions are the positions of the main lines and the positions with a saved choice. `kind`: `own_move` (a user move other than the choice or the recommended move), `opponent_move` (an opponent move leading outside the repertoire positions) or `followed` (the game stayed in the repertoire for as long as the repertoire or the game lasted). The recommended move in the last position of a line does not belong to the line: further play is not a departure, unless that position has a saved choice. `ply` is the number of the game's moves, from the first, that stay in the repertoire, and `move_number` the number of the move that leaves it (with `followed`, of the last move that stays). `played` is the departing move, `repertoire_move` the repertoire move with `own_move`, and `reply` the reply to the opponent's move: the punishing line when the move is in the variation's list of mistakes (`reply_source`: `punishment`), otherwise the best move from the game analysis (`analysis`).

## Recomputing analyses

A saved analysis has in `categories_version` the version number of the [move category](move-categories.md) rules (a constant in the code; currently 3, and an analysis without this field comes from version 1). The app recomputes by itself in the background, with the engine cache, the finished analyses of an older version ([position games and categories](../position-games-and-categories-spec.md) specification (in Polish), section 4.9) and those whose `depth` is smaller than `games.analysis_depth` ([game accuracy](../game-accuracy-spec.md) specification (in Polish), section 4.3). The new analysis is made at `games.analysis_depth`, or at the saved depth when that is greater; an analysis that is both older and shallower is made once. Until then the game stays ready and shows the old analysis, and the recomputation sends no progress; after it, `analysis_progress` arrives with the `ready` state and the new counters, and an open review loads the game again.

The queue takes the requested games first (`POST /api/games/{uuid}/analysis`, or a game sent from its page), then the games without an analysis, then the analyses of an older version, then the shallower ones; each of the last three groups goes from the newest game. A recomputation that has started is finished before a game that arrives meanwhile.

**After an increase of `games.analysis_depth`** the app analyses every finished game again from the next start; this can take many hours. A position takes about five times longer at depth 20 than at 16 (measured: about 2 s against 0.4 s with Stockfish 19, 4 threads and 1 process; about 10 hours for 299 games), and a new game is ready at depth 20 in about 2 minutes. A decrease analyses nothing again: the deeper analyses stay, and only new games get the smaller depth.

- When the masters database is unavailable for a move of a game that had full theory data (without `book_unknown`), the old analysis is kept. It is also kept after another recomputation error (engine, save, unreadable game record), with a log entry. The app tries again only after the next start.
- `POST /api/games/{uuid}/analysis` removes the old analysis and analyses the game again at `games.analysis_depth`, ahead of the others, also while it is being recomputed.

### Pausing the recalculation

Recomputing the whole history takes the engine for hours. The switch "Przeliczanie historii" on the Games page (`PUT /api/settings/history-reanalysis`, see [settings](settings.md#recalculation-of-the-history)) pauses it without a restart, for example while you play:

- **Paused** (off): the two last groups of the queue, analyses of an older version and shallower ones, are not queued. The game being recomputed at that moment is finished, not interrupted; the queue then takes only what is still allowed. The old analyses stay visible and unchanged.
- **Still running while paused:** the analysis of games without an analysis (new ones too), `POST /api/games/{uuid}/analysis` ("analyse again"), games sent from their page, and the opening assignment.
- **Resumed** (on): the queue goes back to recomputing at once, in the same order.
- The line under the switch says `Przeliczanie historii wstrzymane, czeka N partii` when paused and `Przeliczanie trwa, zostało N` when on and something waits; `N` is the number of games of the two groups. The choice is remembered after a restart; before the first one `games.reanalyse_history` (default `true` in `config.example.yaml`) applies.
- A change of the `classification` thresholds does not trigger a recomputation.
