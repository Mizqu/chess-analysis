# Configuration

The configuration is `config.yaml` in the repository directory, a local file that git ignores: create it by copying `config.example.yaml` and set your own values, at least `data_dir`, `engine.path` and `chess_com.username`. Start the app with `--config config.yaml`.

All keys in `config.yaml` are required; the code has no default values. With a missing, unknown or invalid key the app does not start and names the key.

| Key | Meaning |
|---|---|
| `server.port` | server port (1-65535) |
| `data_dir` | directory for the app's data |
| `engine.path` | Stockfish executable; must exist |
| `engine.live.threads`, `engine.live.hash_mb` | threads and memory (MB) of the live process, which analyses the displayed position |
| `engine.background.processes` | number of background Stockfish processes (positive integer); game analysis submits the positions of one game in parallel, at most as many at once as there are processes |
| `engine.background.threads`, `engine.background.hash_mb` | threads and memory (MB) of each background process: repertoire building, Claude's analysis tool, game analysis and the preparation of a game in progress |
| `engine.build_depth` | analysis depth when building the repertoire |
| `engine.analysis_depth` (8-30), `engine.analysis_lines` (1-10) | initial values for the analysis of the displayed position |
| `engine.prepare_games_in_progress` | `true`: the app takes the moves of the game you are playing (`POST /api/games/in-progress`, sent by the [Chrome extension](chrome-extension.md#preparing-the-analysis-during-a-game)) and analyses its positions in the background at depth `games.analysis_depth`, before the game ends. It keeps the moves in memory only, for one game, until you send the finished game, another game is reported or 15 minutes pass without a report, and shows nothing of them. This breaks the chess.com Fair Play policy and can get your account closed: read the [warning](chrome-extension.md#fair-play-warning). `false` (the value in `config.example.yaml`): that route answers 404; the extension still reads the game page and sends. Set `true` only if you accept the risk |
| `explorer.url` | address of the Lichess Opening Explorer |
| `explorer.ratings` | Lichess rating bands: 0, 1000, 1200, 1400, 1600, 1800, 2000, 2200, 2500 |
| `explorer.speeds` | time controls: `ultraBullet`, `bullet`, `blitz`, `rapid`, `classical`, `correspondence` |
| `explorer.request_interval_seconds` | minimum interval in seconds between requests to the explorer (greater than 0) |
| `repertoire.variant_count` | number of variations per opening |
| `repertoire.split_move` | move number up to which the tree branches |
| `repertoire.min_move`, `repertoire.target_move` | minimum and target line length in moves; `min_move` not greater than `target_move` |
| `repertoire.min_branch_share`, `repertoire.min_own_move_share` | minimum share of an opponent move and of an own move (0-1) |
| `repertoire.min_path_share` | smallest path probability at which a position is still expanded (0-1) |
| `repertoire.max_own_move_loss` | largest acceptable loss of an own move (0-1) |
| `repertoire.min_mistake_share`, `repertoire.opponent_mistake_loss` | opponent mistake thresholds: share and loss (0-1) |
| `repertoire.min_move_games`, `repertoire.min_position_games` | minimum number of games for a move and for a position |
| `catalog.position_move` | number of the user's move after which the main line gives the catalog position; from `repertoire.min_move` to `repertoire.target_move` |
| `catalog.min_own_games` | number of your games in a variation from which the build adds the variation to the repertoire |
| `classification.excellent_max_loss`, `classification.good_max_loss`, `classification.inaccuracy_max_loss`, `classification.mistake_max_loss` | largest loss (0-1) of an excellent move, a good move, an inaccuracy and a mistake; must be non-decreasing |
| `classification.great_min_gap` | by how much (0-1) the expected score of the best move must exceed the second for the move to be great |
| `classification.brilliant_min_sacrifice` | smallest sacrifice (in pawns, integer from 1) of a brilliant move |
| `classification.brilliant_min_result` | smallest expected score (0-1) of the side after a brilliant move |
| `classification.brilliant_max_alternative` | a move is brilliant only if the alternative gives an expected score (0-1) lower than this |
| `classification.material_loss_points` | smallest material loss (in pawns) at which a large loss is a blunder |
| `classification.miss_material_gain` | smallest unexploited material gain (in pawns) that makes a miss |
| `classification.material_horizon_plies` | number of plies of the engine line after which material is counted (an exchange in progress is counted to its end) |
| `classification.min_depth` | smallest depth of both analyses when classifying a move on the board |
| `classification.book_min_games` | smallest number of master games at which a move is a book move |
| `openings` | list of openings: `id` (lowercase letters, digits, hyphens), `name`, `moves` (moves in SAN from the starting position), `color` (`white` or `black`) |
| `assistant.model` | Claude model |
| `chess_com.username` | name of the chess.com account whose games go into the collection (letters, digits, `_`, `-`) |
| `chess_com.user_agent` | `User-Agent` header of requests to chess.com (ASCII): the tool name without personal data; you may add contact details |
| `chess_com.poll_seconds` | interval in seconds between checks of the current month (integer from 1) |
| `chess_com.idle_poll_seconds` | longer interval in seconds when there has been no new game for a long time (integer from 1) |
| `chess_com.idle_after_minutes` | after how many minutes without a new game the longer interval applies (integer from 1) |
| `games.analysis_depth` | analysis depth for each position of a collected game, and of the positions [prepared](chrome-extension.md#preparing-the-analysis-during-a-game) while a game is played (integer from 1); after an increase the app [analyses the shallower games again](game-analysis.md#recomputing-analyses) |
| `games.reanalyse_history` (`true` or `false`) | initial state of the [recalculation of the history](game-analysis.md#pausing-the-recalculation): whether the app recomputes in the background the analyses of older move-category rules and the shallower ones. The switch on the Games page changes it while the app runs and the choice is remembered in `data_dir`, so this value applies only until the first choice. Required, like every key; `config.example.yaml` has `true` |
| `position_search.days` (1-90), `position_search.max_move` (1-20) | initial values for [position search in games](position-search.md): how many days back and up to which move of the game; the days back are also the range whose [months the app fetches](game-collection.md#synchronization) |

## Lichess token

The Lichess token is not part of the configuration: the app reads it at startup from the `LICHESS_TOKEN` environment variable (a token without any permissions, created in the Lichess account settings). Without a token the app starts and answers from the cache, and a question about a new position ends with a message about the token.
