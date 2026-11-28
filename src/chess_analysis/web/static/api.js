// Requests to the application's own HTTP API.

// Resolves to a successful answer; otherwise rejects with an error whose message
// is the reason that the server gave.
export async function send(url, {method = "GET", body, signal} = {}) {
    const options = {method, signal}
    if (body !== undefined) {
        options.headers = {"Content-Type": "application/json"}
        options.body = JSON.stringify(body)
    }
    const response = await fetch(url, options)
    if (!response.ok) {
        throw new Error(await reason(response))
    }
    return response
}

// As `send`, resolving to the JSON of the answer.
export async function requestJson(url, options) {
    const response = await send(url, options)
    return response.json()
}

// As `send`, for an answer that streams server-sent events: yields each as
// `{name, data}` until the stream ends. Leaving the loop early closes the stream.
export async function* requestEvents(url, options) {
    const response = await send(url, options)
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffered = ""
    try {
        for (;;) {
            const {value, done} = await reader.read()
            if (done) {
                return
            }
            // The server ends every event with an empty line.
            const events = (buffered + value).split("\n\n")
            buffered = events.pop()
            yield* events.map(parseEvent)
        }
    } finally {
        // A stream that failed rejects its cancellation with the same error.
        reader.cancel().catch(() => {})
    }
}

// The server writes an event as an `event:` line and one `data:` line of JSON.
function parseEvent(event) {
    const [name, data] = event.split("\n")
    return {
        name: name.slice("event: ".length),
        data: JSON.parse(data.slice("data: ".length)),
    }
}

async function reason(response) {
    try {
        const {detail} = await response.json()
        if (typeof detail === "string") {
            return detail
        }
    } catch {
        // The answer holds no reason of the server's own.
    }
    return `HTTP ${response.status}`
}
