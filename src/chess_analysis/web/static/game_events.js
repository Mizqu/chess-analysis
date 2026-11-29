// Follow what happens to the collection of games, for as long as the page asks.

// How long to wait before connecting again when the browser has given up.
const RECONNECT_MILLISECONDS = 3000

// Calls `onConnected` on every connection, also a later one: what happened without
// one is not sent again. `onStatus` gets the state of the synchronisation,
// `onAdded` is told of a new game, `onProgress` gets `{uuid, analysis_state,
// error_counts}` of a game whose analysis moved on and `onLost` is told that the
// connection is gone. Returns the function that stops following.
export function followGames({onConnected, onStatus, onAdded, onProgress, onLost}) {
    let source = null
    let retry = null

    function connect() {
        source = new EventSource("/api/games/events")
        source.addEventListener("open", () => onConnected())
        source.addEventListener("sync_status", (event) => onStatus(JSON.parse(event.data)))
        source.addEventListener("game_added", () => onAdded())
        source.addEventListener("analysis_progress",
            (event) => onProgress(JSON.parse(event.data)))
        source.addEventListener("error", () => {
            onLost()
            // The browser connects again by itself, except after an answer that is
            // not a stream of events.
            if (source.readyState === EventSource.CLOSED) {
                retry = setTimeout(connect, RECONNECT_MILLISECONDS)
            }
        })
    }

    connect()
    return () => {
        clearTimeout(retry)
        source.close()
    }
}
