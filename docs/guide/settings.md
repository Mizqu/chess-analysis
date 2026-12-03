# Settings

## Engine

`GET /api/settings/engine` returns the last chosen number of lines `lines` (1-10) and depth `depth` (8-30 or 0, i.e. no limit), and `PUT /api/settings/engine` with both fields saves them in `data_dir/settings.json`. Before the first save, `engine.analysis_lines` and `engine.analysis_depth` apply.

## Position search range

`GET /api/settings/position-search` returns `days` (1-90) and `max_move` (1-20), and `PUT /api/settings/position-search` with both fields saves them in the same file. Before the first save, `position_search.days` and `position_search.max_move` apply. A change of `days` immediately triggers a [sync](game-collection.md#synchronization) check, without shortening its interval.

## Settings file

Both choices are in `settings.json` (`schema_version` 2; a version 1 file, with only the engine settings, is still read, and saving creates version 2). An unreadable file gives an error until the next choice replaces it.

When `saved-lines.json` or `settings.json` has an unknown `schema_version`, the app does not start and names the file.
