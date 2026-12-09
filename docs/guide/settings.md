# Settings

## Engine

`GET /api/settings/engine` returns the last chosen number of lines `lines` (1-10) and depth `depth` (8-30 or 0, i.e. no limit), and `PUT /api/settings/engine` with both fields saves them in `data_dir/settings.json`. Before the first save, `engine.analysis_lines` and `engine.analysis_depth` apply.

## Position search range

`GET /api/settings/position-search` returns `days` (1-90) and `max_move` (1-20), and `PUT /api/settings/position-search` with both fields saves them in the same file. Before the first save, `position_search.days` and `position_search.max_move` apply. A change of `days` immediately triggers a [sync](game-collection.md#synchronization) check, without shortening its interval.

## Recalculation of the history

`GET /api/settings/history-reanalysis` returns `enabled` and `waiting`, the number of games whose analysis waits for [recomputation](game-analysis.md#pausing-the-recalculation) (an older version of the rules or a depth smaller than `games.analysis_depth`; games whose recomputation failed are not counted). `PUT /api/settings/history-reanalysis` with `{"enabled": true|false}` saves the choice in the same file and returns the same two fields; on `true` the background queue is woken at once, with no restart. Before the first save, `games.reanalyse_history` applies. The switch and the line `Przeliczanie historii wstrzymane, czeka N partii` (or `Przeliczanie trwa, zostało N`) are on the Games page.

## Settings file

All three choices are in `settings.json` (`schema_version` 3; files of versions 1, with only the engine settings, and 2, without the recalculation of the history, are still read, and saving creates version 3). An unreadable file gives an error until the next choice replaces it; meanwhile the queue uses `games.reanalyse_history` and logs a warning.

When `saved-lines.json` or `settings.json` has an unknown `schema_version`, the app does not start and names the file.
