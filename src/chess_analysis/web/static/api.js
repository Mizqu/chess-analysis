// Requests to the application's own HTTP API.

// Resolves to the JSON of a successful answer; otherwise rejects with an error
// whose message is the reason that the server gave.
export async function requestJson(url, {method = "GET", body, signal} = {}) {
    const options = {method, signal}
    if (body !== undefined) {
        options.headers = {"Content-Type": "application/json"}
        options.body = JSON.stringify(body)
    }
    const response = await fetch(url, options)
    if (!response.ok) {
        throw new Error(await reason(response))
    }
    return response.json()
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
