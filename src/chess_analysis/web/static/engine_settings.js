// How the user wants positions analysed, shared by every analysis panel: the number
// of lines and the depth, which the server remembers, and the live switch, which
// lasts as long as the page.

import {requestJson} from "./api.js"

// The depth that stands for "no limit".
export const UNLIMITED_DEPTH = 0

export function createEngineSettings() {
    const listeners = []
    // `{lines, depth}`; null until the server answered.
    let values = null
    // The depth to go back to when "no limit" is switched off.
    let limitedDepth = null
    let live = true
    // Why the settings could not be read, and why the latest ones were not saved.
    let loadFailure = null
    let saveFailure = null
    // What the server holds, as far as the page knows.
    let saved = null
    // Choices are saved one after another, so that the latest one arrives last.
    let saving = Promise.resolve()

    function notify() {
        for (const listener of listeners) {
            listener()
        }
    }

    function save() {
        saving = saving.then(async () => {
            const sent = values
            if (sent === saved) {
                return
            }
            try {
                await requestJson("/api/settings/engine", {method: "PUT", body: sent})
                saved = sent
                saveFailure = null
            } catch (error) {
                saveFailure = error.message
            }
            notify()
        })
    }

    return {
        current: () => ({values, live, limitedDepth, loadFailure, saveFailure}),

        // Calls `listener` after every change.
        subscribe(listener) {
            listeners.push(listener)
        },

        async load() {
            try {
                // The configured values: offered until the user chooses a depth.
                const defaults = await requestJson("/api/analysis/defaults")
                let chosen = defaults
                try {
                    chosen = await requestJson("/api/settings/engine")
                } catch (error) {
                    // The next choice replaces a file that cannot be read.
                    loadFailure = error.message
                }
                values = {lines: chosen.lines, depth: chosen.depth}
                saved = values
                limitedDepth = values.depth === UNLIMITED_DEPTH ? defaults.depth : values.depth
            } catch (error) {
                loadFailure = error.message
            }
            notify()
        },

        // Takes a valid `lines` or `depth` and saves both.
        choose(change) {
            values = {...values, ...change}
            if (values.depth !== UNLIMITED_DEPTH) {
                limitedDepth = values.depth
            }
            save()
            notify()
        },

        setLive(on) {
            live = on
            notify()
        },
    }
}
