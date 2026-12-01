// The range in which the games are searched for a position, shared by every card of
// the games of a position: the days back and the move up to which positions count,
// which the server remembers, and whether the cards are collapsed, which lasts as
// long as the page.

import {requestJson} from "./api.js"

const SETTINGS_URL = "/api/settings/position-search"

export function createPositionSearchSettings() {
    const listeners = []
    // What the server holds, `{days, max_move}`; null until it answered, and while
    // its file cannot be read.
    let saved = null
    // A choice that is being saved. It may lack one of the two while nothing is
    // saved to take it from.
    let chosen = null
    // Counts the changes of the saved range.
    let revision = 0
    let collapsed = false
    // Whether the first request for the saved range is over, and why it failed.
    let loaded = false
    let loadFailure = null
    // Why the latest choice was not saved.
    let saveFailure = null
    // Choices are saved one after another, so that the latest one arrives last.
    let saving = Promise.resolve()

    function notify() {
        for (const listener of listeners) {
            listener()
        }
    }

    function save() {
        saving = saving.then(async () => {
            const sent = chosen
            // Saved with an earlier choice already, or one of the two is missing.
            if (sent === null || sent.days === undefined || sent.max_move === undefined) {
                return
            }
            try {
                await requestJson(SETTINGS_URL, {method: "PUT", body: sent})
                if (sent.days !== saved?.days || sent.max_move !== saved?.max_move) {
                    revision += 1
                }
                saved = sent
                loadFailure = null
                saveFailure = null
            } catch (error) {
                saveFailure = error.message
            }
            // A later choice stays until its own request is over.
            if (chosen === sent) {
                chosen = null
            }
            notify()
        })
    }

    return {
        // `values` are those to show, `{days, max_move}` or a part of it, or null.
        // `revision` changes whenever the server holds another range.
        current: () => ({
            values: chosen ?? saved, revision, collapsed, loaded, loadFailure, saveFailure,
        }),

        // Calls `listener` after every change.
        subscribe(listener) {
            listeners.push(listener)
        },

        async load() {
            try {
                saved = await requestJson(SETTINGS_URL)
            } catch (error) {
                // The next choice replaces a file that cannot be read.
                loadFailure = error.message
            }
            loaded = true
            notify()
        },

        // Takes a valid `days` or `max_move` and saves both, once both are known.
        choose(change) {
            chosen = {...(chosen ?? saved), ...change}
            saveFailure = null
            save()
            notify()
        },

        setCollapsed(wanted) {
            collapsed = wanted
            notify()
        },
    }
}
