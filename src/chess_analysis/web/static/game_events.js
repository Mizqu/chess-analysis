// Follow what happens to the collection of games, for as long as the page asks.
//
// One connection serves everyone who follows, because a browser holds only a few to
// one address. It opens with the first follower and closes with the last one.

// How long to wait before connecting again when the browser has given up.
const RECONNECT_MILLISECONDS = 3000

// Each follower is the handlers that it gave to `followGames`.
const followers = new Set()
// The shared connection, `{source, retry, state, status}`: `state` is "connecting",
// "open" or "lost", and `status` the state of the synchronisation that it told last.
// Null while nobody follows.
let connection = null

function tell(handler, ...values) {
    // A handler may stop following, or start to, while the others are told.
    for (const follower of [...followers]) {
        if (followers.has(follower)) {
            follower[handler]?.(...values)
        }
    }
}

function connect() {
    const source = new EventSource("/api/games/events")
    connection.source = source
    source.addEventListener("open", () => {
        connection.state = "open"
        tell("onConnected")
    })
    source.addEventListener("sync_status", (event) => {
        connection.status = JSON.parse(event.data)
        tell("onStatus", connection.status)
    })
    source.addEventListener("game_added", () => tell("onAdded"))
    source.addEventListener("analysis_progress",
        (event) => tell("onProgress", JSON.parse(event.data)))
    source.addEventListener("error", () => {
        connection.state = "lost"
        // The browser connects again by itself, except after an answer that is not
        // a stream of events.
        if (source.readyState === EventSource.CLOSED) {
            connection.retry = setTimeout(connect, RECONNECT_MILLISECONDS)
        }
        tell("onLost")
    })
}

// Tells a follower that joins a connection what it has missed of it.
function catchUp(follower) {
    if (!followers.has(follower)) {
        return
    }
    if (connection.state === "open") {
        follower.onConnected?.()
    }
    if (connection.status !== null) {
        follower.onStatus?.(connection.status)
    }
    if (connection.state === "lost") {
        follower.onLost?.()
    }
}

// Calls `onConnected` on every connection, also a later one: what happened without
// one is not sent again. `onStatus` gets the state of the synchronisation,
// `onAdded` is told of a new game, `onProgress` gets `{uuid, analysis_state,
// error_counts}` of a game whose analysis moved on and `onLost` is told that the
// connection is gone. Each is optional. Returns the function that stops following.
export function followGames(handlers) {
    const follower = {...handlers}
    followers.add(follower)
    if (connection === null) {
        connection = {source: null, retry: null, state: "connecting", status: null}
        connect()
    } else {
        // After the caller has the function that stops following.
        queueMicrotask(() => catchUp(follower))
    }
    return () => {
        if (followers.delete(follower) && followers.size === 0) {
            clearTimeout(connection.retry)
            connection.source.close()
            connection = null
        }
    }
}
