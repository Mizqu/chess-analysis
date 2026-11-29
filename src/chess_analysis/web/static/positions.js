// Legal moves and explorer statistics of positions.
//
// What the server has cached comes at once. The explorer is asked only about the
// displayed position, one request at a time, because every such request waits for
// its turn on the server and cannot be taken back.

import {requestJson} from "./api.js"

// How long a position has to stay displayed before the explorer is asked about it.
const SETTLE_MILLISECONDS = 300
const NO_MOVES = []

// With `askExplorer` false the explorer is never asked and only the cache is read:
// for a board that wants the legal moves and shows no statistics.
export function createPositions(onChange, {askExplorer = true} = {}) {
    // fen -> {legalMoves, statistics}; statistics is null until the explorer answered.
    let known = new Map()
    // Positions whose cached description is on its way.
    let loading = new Set()
    // fen -> why the statistics are missing; forgotten when another position is shown.
    const failures = new Map()
    let shown = null
    let asking = false
    let timer = null

    async function describe(fen, cachedOnly) {
        const query = new URLSearchParams({fen, cached_only: String(cachedOnly)})
        const answer = await requestJson(`/api/positions?${query}`)
        return {
            legalMoves: answer.legal_moves,
            statistics: answer.statistics,
            error: answer.error,
        }
    }

    async function loadCached(fen) {
        const [cache, requested] = [known, loading]
        if (requested.has(fen)) {
            return
        }
        requested.add(fen)
        try {
            const {legalMoves, statistics} = await describe(fen, true)
            // An answer about the whole explorer data may have arrived first.
            if (!cache.get(fen)?.statistics) {
                cache.set(fen, {legalMoves, statistics})
            }
        } catch (error) {
            failures.set(fen, error.message)
        } finally {
            requested.delete(fen)
        }
        schedule()
        onChange()
    }

    function schedule() {
        clearTimeout(timer)
        if (askExplorer) {
            timer = setTimeout(ask, SETTLE_MILLISECONDS)
        }
    }

    async function ask() {
        const [fen, cache] = [shown, known]
        const entry = cache.get(fen)
        if (asking || entry === undefined || entry.statistics !== null || failures.has(fen)) {
            return
        }
        asking = true
        try {
            const {legalMoves, statistics, error} = await describe(fen, false)
            if (error !== null) {
                failures.set(fen, error.message)
            } else {
                cache.set(fen, {legalMoves, statistics})
            }
        } catch (error) {
            failures.set(fen, error.message)
        } finally {
            asking = false
        }
        // Another position may be waiting for its statistics by now.
        schedule()
        onChange()
    }

    return {
        show(fen) {
            if (fen === shown) {
                return
            }
            shown = fen
            failures.clear()
            clearTimeout(timer)
            if (known.has(fen)) {
                schedule()
            } else {
                loadCached(fen)
            }
        },

        // What is known about a position now.
        get(fen) {
            const entry = known.get(fen)
            return {
                legalMoves: entry?.legalMoves ?? NO_MOVES,
                statistics: entry?.statistics ?? null,
                failure: failures.get(fen) ?? null,
            }
        },

        retry() {
            const fen = shown
            shown = null
            this.show(fen)
        },

        // Drops everything, after the explorer data on the server may have changed.
        forget() {
            known = new Map()
            loading = new Set()
            this.retry()
        },
    }
}
