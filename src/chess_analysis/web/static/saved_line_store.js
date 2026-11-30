// The saved lines on the server, and the writes that keep a recorded line there.
//
// The server keeps the moves that it received last, so the writes of one line are
// sent one after another, each with what the line holds by then.

import {requestJson, send} from "./api.js"

export function createSavedLineStore() {
    const listeners = new Set()
    // Line id -> the recording that writes that line.
    const recordings = new Map()

    function changed() {
        for (const listener of listeners) {
            listener()
        }
    }

    async function remove(id) {
        await send(`/api/saved-lines/${id}`, {method: "DELETE"})
        changed()
    }

    // A line that is recorded after the checkpoint at the end of `path`, the UCI
    // moves from the initial position. Nothing is saved before it has a move.
    function record(context, path) {
        // The moves after the checkpoint, as the line should be and as the server has it.
        let wanted = []
        let saved = []
        // Of the line on the server; null while there is none.
        let id = null
        let queue = Promise.resolve()

        const recording = {
            // As saved now.
            get length() {
                return saved.length
            },
            // Why the latest write failed, or null.
            failure: null,
            // The game ends by its rules after the last of the saved moves.
            gameOver: false,
            // The user deleted the line.
            removed: false,

            // Makes `moves` the moves of the line; without any, the line is deleted.
            // Resolves when the write is over, whether or not it succeeded.
            save(moves) {
                if (!recording.removed) {
                    wanted = moves
                }
                queue = queue.then(write)
                return queue
            },

            // Deletes the line; rejects with the reason if the server keeps it.
            async remove() {
                const kept = wanted
                const deleted = recording.save([])
                // No move that is recorded from now on brings the line back.
                recording.removed = true
                await deleted
                if (recording.failure !== null) {
                    recording.removed = false
                    wanted = kept
                    changed()
                    throw new Error(recording.failure)
                }
                changed()
            },
        }

        async function write() {
            const moves = wanted
            if (moves.join() === saved.join()) {
                // An earlier write that failed has nothing left to bring to the server.
                if (recording.failure !== null) {
                    recording.failure = null
                    changed()
                }
                return
            }
            let line = null
            try {
                if (moves.length === 0) {
                    await send(`/api/saved-lines/${id}`, {method: "DELETE"})
                    recordings.delete(id)
                    id = null
                } else if (id === null) {
                    line = await requestJson(
                        "/api/saved-lines", {method: "POST", body: {context, path, moves}})
                    id = line.id
                    recordings.set(id, recording)
                } else {
                    line = await requestJson(
                        `/api/saved-lines/${id}`, {method: "PATCH", body: {moves}})
                }
            } catch (error) {
                recording.failure = error.message
                changed()
                return
            }
            saved = moves
            recording.failure = null
            // Moves recorded while this write was under way do not follow the end of
            // a game; a line that was shortened meanwhile has not ended yet.
            const extended = wanted.length >= moves.length
                && wanted.slice(0, moves.length).join() === moves.join()
            recording.gameOver = line !== null && line.game_over && extended
            if (recording.gameOver) {
                wanted = moves
            }
            changed()
        }

        return recording
    }

    return {
        record,

        // Resolves to the lines of a context, `{opening_id}` or `{game_id}`.
        async list(context) {
            const {lines} = await requestJson(
                `/api/saved-lines?${new URLSearchParams(context)}`)
            return lines
        },

        // Changes any of `name`, `note` and `starred`.
        async change(id, changes) {
            await requestJson(`/api/saved-lines/${id}`, {method: "PATCH", body: changes})
            changed()
        },

        async remove(id) {
            const recording = recordings.get(id)
            // A line that is being written is deleted after the writes before.
            await (recording === undefined ? remove(id) : recording.remove())
        },

        // `listener()` runs after every change of the saved lines.
        subscribe(listener) {
            listeners.add(listener)
        },
    }
}
