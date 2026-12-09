# Chrome extension

The extension does two things with your games on chess.com:

- a button on the Chrome toolbar sends a finished game to the app and opens its review, without waiting until chess.com adds the game to the monthly archive;
- while you play a live game, it sends the game's moves to the app, which [prepares the analysis](#preparing-the-analysis-during-a-game) before the game ends.

It is in the `browser_extension/` directory and works only in Chrome (not in other browsers, including Chromium-based ones). Specifications (in Polish): [finished game import](../finished-game-import-spec.md), section 4.1, and [game preparation](../game-preparation-spec.md).

## Fair Play warning

**Using the extension during a game can get your chess.com account closed.** The chess.com [Fair Play policy](https://www.chess.com/legal/fair-play) forbids extensions and automatic analysis of a game in progress during play. [Preparing the analysis during a game](#preparing-the-analysis-during-a-game) does both: the extension works on the page of the game you are playing, and the app analyses its positions before the game ends. This is so even though nothing is shown to you. It is off by default (`engine.prepare_games_in_progress: false` in `config.example.yaml`); you turn it on by setting `true` in your `config.yaml`, at your own risk.

Setting [`engine.prepare_games_in_progress`](configuration.md) to `false` stops the app from taking and analysing the moves, but not the extension: it still reads the game page and sends. To stop that, turn the extension off in `chrome://extensions` and reload the open chess.com tabs; the button is then unavailable too.

## Installation and sending a finished game

- **Installation:** in `chrome://extensions` turn on "Developer mode", click "Load unpacked" and select the `browser_extension/` directory from the repository. Nothing is built. The extension has a fixed ID (the public key in `manifest.json`), so the ID does not change after reloading, and the app recognises the extension by it. Pin the icon to the toolbar if you want it at hand. After the files in the directory change, reload the extension in `chrome://extensions` and then the open chess.com tabs.
- **Options:** in the extension's options (right-click the icon, "Options") fill in the single field, "Adres aplikacji" (App address): `http://127.0.0.1:<port>` or `http://localhost:<port>`, where the port is `server.port` from `config.yaml` (8765 if you have not changed it). The field has no default value and accepts only these two forms, without a trailing slash. Without a saved address, the popup says "Ustaw adres aplikacji" (Set the app address), and nothing is sent, neither a finished game nor the moves of a game in progress.
- **Usage:** after the game ends, on its page on chess.com, click the icon. The popup sends `POST /api/games/import` with the tab's URL and opens `<app address>/#games/<uuid>`: it switches to the app tab with this address if one is open, otherwise it opens a new one. Accepted are URLs of a finished live game (`/game/live/<number>`, `/game/<number>`, `/live/game/<number>`, `/analysis/game/live/<number>` ending in `/review` or `/analysis`; finished game import specification, 5.1). On any other page the popup says that this is not a game page. When the app refuses (the game is in progress, is not yours, unsupported rules), the popup shows the app's message and opens nothing. When the app does not respond, the popup says at which address it looked for it. The extension never sends a finished game by itself.
- **App in Docker:** the extension connects to the port published on the computer's `127.0.0.1` (`CHESS_PORT`, default 8765), so enter that address in the options. The container fetches the game page data, through its own network.
- **Chrome's local network prompt:** in a measurement on Chromium 159, a `fetch` from the extension popup with permissions for `127.0.0.1` and `localhost` does not trigger the prompt for local network access. The extension therefore needs no separate permission.
- **Trying out the extension:** see [TESTING.md](../../TESTING.md) (in Polish), section "Rozszerzenie Chrome" (Chrome extension).

## Preparing the analysis during a game

The point is a review that is ready sooner after the game. There is nothing to click while you play, and neither the extension nor the app shows anything about the game before it ends. Read the [warning](#fair-play-warning) first.

- **Which games:** only a live game of standard chess that you are playing yourself. Nothing is sent for a game you watch, a finished game, a variant such as Chess960, a daily (correspondence) game, a game against a bot or an analysis page. When the extension cannot tell for certain, or cannot read the whole move list, it sends nothing.
- **Where it runs:** on `https://www.chess.com/play/online*` and `https://www.chess.com/game/*`, from the moment such a page is loaded. A game opened without a page load from another page (a tournament, for example) is not seen. While the sidebar shows another tab than the game (chat, for example), there is no move list to read. The chess.com interface must be in Polish or English.
- **What it reads:** the move list, the game number from the tab's URL, and whether the game's tab in the sidebar, its close button and its game type icon are there (not their text). It does not read player names, evaluations, clocks or chat, and it inserts, changes and clicks nothing on the page.
- **What it sends:** after each change of the move list, one `POST <app address>/api/games/in-progress` with the game number and all the moves so far. A failed request is not repeated or queued: the next move carries the whole list again.
- **What the app does:** it keeps the moves of at most one game, in memory only, and once there are two plies it analyses every position of the list in the background, with one line at depth `games.analysis_depth`, into the [engine cache](engine-processes.md#engine-cache). The game does not appear in the games list, the review, the event stream or the response of any request, and the logs hold neither its moves nor its number. The app blocks nothing meanwhile: live analysis and chat work as always, and if you ask for an analysis of the same position yourself (Claude's `analyze_position` tool, building a repertoire), you get the cached result like any other.
- **After the game:** click the icon as [above](#installation-and-sending-a-finished-game). The analysis of the game takes the prepared positions from the engine cache and computes the rest: the positions not prepared, the two-line analyses, and the categories with their book moves.
- **When the app forgets the game:** when you send it (a click while chess.com says the game is still going on changes nothing), when another game is reported (with two games at once, only the last one reported is kept), after 15 minutes without a report, and when the app closes.

## Permissions

A test checks that the manifest has exactly these:

- `activeTab`: the URL of the active tab, when you click the icon;
- `storage`: the saved app address;
- access to `http://127.0.0.1/*` and `http://localhost/*`: the requests to the app;
- a content script on `https://www.chess.com/play/online*` and `https://www.chess.com/game/*`: reading the moves of the game you are playing;
- a background service worker: sending those moves to the app. It runs only on events, with no alarms.

It has no `tabs`, `scripting` or `webRequest` permission and no `host_permissions` for chess.com.
