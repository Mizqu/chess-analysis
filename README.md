# Opening study

A local, single-user app for studying chess openings. Specification: [docs/opening-study-spec.md](docs/opening-study-spec.md) (in Polish), plan: [docs/opening-study-plan.md](docs/opening-study-plan.md).

Current scope: a study page (building a repertoire, browsing variations and opponent mistakes, changing your own move, position analysis, practising variations, chat with Claude, variation explanations, PGN export) and APIs for positions (legal moves and statistics from the Lichess Opening Explorer), live analysis (Stockfish), repertoire building, practice, PGN export, chat and explanations.

## Features

- [Repertoire](docs/guide/repertoire.md): variations of each opening built from Lichess Opening Explorer data and Stockfish, opponent mistakes, your own move choices, PGN export and [variation explanations](docs/guide/repertoire.md#variation-explanations) by Claude.
- [Practice](docs/guide/practice.md): playing the variations of a repertoire from memory.
- [Live analysis](docs/guide/live-analysis.md) of the displayed position with Stockfish, and [move categories](docs/guide/move-categories.md) from book move to blunder.
- [Chat with Claude](docs/guide/chat.md) about the displayed position, variation or game.
- [Game collection](docs/guide/game-collection.md): your chess.com games, fetched automatically, with [game analysis](docs/guide/game-analysis.md) in the background and [game review](docs/guide/game-review.md).
- [Position search](docs/guide/position-search.md): which of your games passed through the displayed position.
- [Catalog](docs/guide/catalog.md): one described position per variation, as a cheat sheet.
- [Saved lines](docs/guide/saved-lines.md): lines recorded from a checkpoint.
- [Chrome extension](docs/guide/chrome-extension.md) that sends a finished chess.com game to the app, and the moves of the live game you are playing so that its analysis is prepared before it ends (read the [Fair Play warning](#chrome-extension)).

## Requirements

- Windows 11, Python 3.12.
- [Stockfish](https://stockfishchess.org/download/) for Windows.
- For chat and variation explanations: [Claude Code](https://code.claude.com/docs/en/setup) logged in with a Claude subscription (command `claude`, then `/login`). Without logging in, the rest of the app works.

For [running in Docker](docs/guide/installation-and-running.md#running-in-docker), Docker Desktop is enough: Python, Stockfish and Claude Code are in the image. You still create `config.yaml` and `.env` before the first start, as that section describes.

## Installation

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Copy `config.example.yaml` to `config.yaml` (your local file, which git ignores) and set at least `engine.path` (the Stockfish executable), `data_dir` (a directory outside the repository) and `chess_com.username` (your chess.com account) in it.

All keys are described in [Configuration](docs/guide/configuration.md).

## Running

```powershell
python -m chess_analysis --config config.yaml
```

Then open `http://127.0.0.1:8765` (the port from `server.port`). `Ctrl+C` stops the app.

In Docker, in the repository directory, once `config.yaml` and `.env` exist (see [Running in Docker](docs/guide/installation-and-running.md#running-in-docker)):

```powershell
docker compose up -d --build --wait
```

Logging in for chat, configuration, updates and the `LICHESS_TOKEN` variable are described in [Running in Docker](docs/guide/installation-and-running.md#running-in-docker).

## Chrome extension

The `browser_extension/` directory holds a Chrome extension. It is loaded unpacked and needs the app address in its options; see [Chrome extension](docs/guide/chrome-extension.md).

- **After a game:** a click on its toolbar button sends the finished game to the app and opens its review, without waiting for the chess.com monthly archive.
- **During a game:** while you play a live game of standard chess, the extension reads its move list on the chess.com page and sends it to the app after each move. The app analyses the positions in the background and shows nothing about the game, so that the review is ready sooner after it ends.

**Warning: this can get your chess.com account closed.** The chess.com [Fair Play policy](https://www.chess.com/legal/fair-play) forbids extensions and automatic analysis of a game in progress during play. This feature does both, even though nothing is shown to you. It is off in `config.example.yaml` (`engine.prepare_games_in_progress: false`); you turn it on by setting `true` in your `config.yaml`, at your own risk.

The key [`engine.prepare_games_in_progress`](docs/guide/configuration.md) in `config.yaml` decides whether the app takes and analyses the moves (`true`) or not (`false`, the value in `config.example.yaml`). `false` does not stop the extension from reading the game page and sending; for that, turn the extension off in `chrome://extensions` and reload the open chess.com tabs.

Extension permissions: `activeTab`, `storage`, access to `127.0.0.1` and `localhost`, a content script on `https://www.chess.com/play/online*` and `https://www.chess.com/game/*`, and a background service worker.

## Documentation

User documentation is in [docs/guide](docs/guide/README.md):

- [Installation and running](docs/guide/installation-and-running.md): the local server and running in Docker
- [Configuration](docs/guide/configuration.md): all `config.yaml` keys and the Lichess token
- [User interface](docs/guide/user-interface.md): sections, layout and theme
- [Repertoire](docs/guide/repertoire.md): the study page, building, PGN export and variation explanations
- [Practice](docs/guide/practice.md)
- [Live analysis](docs/guide/live-analysis.md)
- [Stockfish processes](docs/guide/engine-processes.md): the live and background processes and the engine cache
- [Move categories](docs/guide/move-categories.md)
- [Explorer data](docs/guide/explorer-data.md)
- [Chat with Claude](docs/guide/chat.md)
- [Game collection](docs/guide/game-collection.md)
- [Game analysis](docs/guide/game-analysis.md)
- [Game review](docs/guide/game-review.md)
- [Position search](docs/guide/position-search.md)
- [Catalog](docs/guide/catalog.md)
- [Saved lines](docs/guide/saved-lines.md)
- [Settings](docs/guide/settings.md)
- [Chrome extension](docs/guide/chrome-extension.md)
- [Bundled libraries](docs/guide/bundled-libraries.md)

## Tests

See [TESTING.md](TESTING.md) (in Polish).

## License

MIT, see [LICENSE](LICENSE).

## Bundled libraries

The board is [cm-chessboard](https://github.com/shaack/cm-chessboard) (MIT) with pieces under CC BY-SA 3.0; see [Bundled libraries](docs/guide/bundled-libraries.md).
