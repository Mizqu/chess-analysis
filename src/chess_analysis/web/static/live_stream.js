// The server's live analysis of one position at a time, as server-sent events.

// A request that is taken over this soon after it was sent was most likely overtaken
// by an earlier one of the same page, which is then asked again. Later, another page
// has asked for an analysis, and it keeps it.
const OVERTAKEN_MILLISECONDS = 1000
const RETRIES = 2

// `onState(state)` receives what is known about the followed position, and nothing
// about any other:
//   {status: "waiting"}
//   {status: "analysing" | "completed" | "superseded", analysis}
//   {status: "over", result}
//   {status: "failed", message}
// `analysis` is the data of the latest `analysis` event, or null before the first one.
export function createLiveStream(onState) {
    // `{url, source}` of the followed analysis, or null.
    let current = null

    function open(url, onClassification, retries) {
        const stream = {url, source: new EventSource(url)}
        const opened = performance.now()
        let analysis = null
        current = stream

        function report(state) {
            if (current === stream) {
                onState(state)
            }
        }

        stream.source.addEventListener("analysis", (event) => {
            analysis = JSON.parse(event.data)
            report({status: "analysing", analysis})
        })
        stream.source.addEventListener("classification", (event) => {
            if (current === stream) {
                onClassification(JSON.parse(event.data))
            }
        })
        stream.source.addEventListener("done", (event) => {
            // Otherwise the browser would connect again and take the analysis back.
            stream.source.close()
            const {reason, result} = JSON.parse(event.data)
            if (reason === "game_over") {
                report({status: "over", result})
            } else if (reason === "completed") {
                report({status: "completed", analysis})
            } else if (current === stream && retries > 0
                && performance.now() - opened < OVERTAKEN_MILLISECONDS) {
                open(url, onClassification, retries - 1)
            } else {
                report({status: "superseded", analysis})
            }
        })
        // The server sends this event with data; a lost connection raises it without.
        stream.source.addEventListener("error", (event) => {
            stream.source.close()
            const message = event.data === undefined
                ? "Utracono połączenie z analizą."
                : JSON.parse(event.data).message
            report({status: "failed", message})
        })
    }

    return {
        // Follows the analysis at `url`, or none for null. Closing the stream of an
        // earlier one stops its search on the server. `onClassification` receives the
        // data of each `classification` event while this analysis is followed.
        follow(url, onClassification) {
            if (url === (current?.url ?? null)) {
                return
            }
            current?.source.close()
            current = null
            if (url !== null) {
                onState({status: "waiting"})
                open(url, onClassification, RETRIES)
            }
        },
    }
}
