// Follow the progress of a running repertoire build.

// Calls `onProgress` with `{stage, done, total}`, then `onEnd` once the build is
// over. `onLost` is called instead when the connection to the build is lost.
export function followBuild(openingId, {onProgress, onEnd, onLost}) {
    const source = new EventSource(`/api/openings/${encodeURIComponent(openingId)}/build/events`)
    const finish = (report) => {
        // Otherwise the browser would connect again after the last event.
        source.close()
        report()
    }
    source.addEventListener("progress", (event) => onProgress(JSON.parse(event.data)))
    source.addEventListener("done", () => finish(onEnd))
    // A failed build sends this event with data; a lost connection raises it without.
    source.addEventListener("error", (event) => finish(event.data === undefined ? onLost : onEnd))
}
