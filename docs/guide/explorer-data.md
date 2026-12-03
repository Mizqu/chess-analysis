# Explorer data

Explorer responses are saved in `data_dir/explorer_cache` and do not expire. An entry's key covers the position, `explorer.url`, `explorer.ratings` and `explorer.speeds`, so after a change of filters the data is fetched again. Book moves come from the masters game database (`explorer.url` with the path `/masters`); its entries are in the same directory and do not depend on the filters. Requests to both databases go one at a time, with a shared interval and the same token; after a 429 status the app waits 60 s and tries once more.

`GET /api/positions?fen=<FEN>` returns the legal moves (with the position after each) and statistics. With the parameter `cached_only=true` it answers without a request to the explorer, and for a position not in the cache `statistics` is empty. An explorer error goes into the `error` field, and the legal moves are returned despite it.
