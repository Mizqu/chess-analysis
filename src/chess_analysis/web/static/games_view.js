// The section of games: the synchronisation and the list with its filters, kept up
// to date while they show, and the review of the game that the address names:
// `#games/<uuid>`, or `#games/<uuid>/<ply>` for the position after that many of its
// moves, White's and Black's.

import {requestJson} from "./api.js"
import {followGames} from "./game_events.js"
import {createGameList, withProgress} from "./game_list.js"
import {createGameReview} from "./game_review.js"
import {createHistoryReanalysisPanel} from "./history_reanalysis_panel.js"
import {createSynchronizationPanel} from "./synchronization_panel.js"

// New games can come many at a time; the list is loaded for them at most this often.
const RELOAD_GAP_MILLISECONDS = 1000
// The ply of an address.
const PLY = /^\d+$/

// `shared` is what the review shares with the other boards, see game_review.js.
export function createGamesView(section, shared) {
    const listPage = section.querySelector("[data-game-list]")
    const part = (selector) => listPage.querySelector(selector)
    const filters = part("#game-filters")
    const count = part("[data-count]")
    const note = part("[data-note]")
    const table = part("table")
    const renderList = createGameList(table.tBodies[0])
    const synchronization = createSynchronizationPanel({
        statusSection: part("#synchronization"),
        monthForm: part("#month-fetch"),
        monthResult: part("#month-result"),
    })
    const historyReanalysis = createHistoryReanalysisPanel(part("#history-reanalysis"))
    // Id of a configured opening -> its name.
    let openingNames = new Map()
    let openingsRequested = false
    // The games of the filters `listed`, or null before they are loaded.
    let games = null
    let listed = null
    // Why the latest load of the list failed, or null.
    let failure = null
    // The request for the list that runs, whether games were added since it was made,
    // and what has been told since then about the analysis of games, by their uuid.
    let request = null
    let addedSince = false
    const progressSince = new Map()
    let timer = null
    let loadedAt = -RELOAD_GAP_MILLISECONDS
    // Stops following the events; null while the list does not show.
    let stopFollowing = null
    const review = createGameReview(section.querySelector("[data-game-review]"), {
        ...shared,
        openingName: (id) => openingNames.get(id) ?? id,
    })

    // The chosen filters as the query of the list.
    function chosenFilters() {
        const chosen = [...new FormData(filters)].filter(([, value]) => value !== "")
        return new URLSearchParams(chosen).toString()
    }

    function draw() {
        let text = ""
        if (failure !== null) {
            text = `Nie udało się wczytać listy partii: ${failure}`
        } else if (games === null) {
            text = "Wczytywanie partii…"
        } else if (games.length === 0) {
            text = listed === ""
                ? "W zbiorze nie ma jeszcze partii."
                : "Żadna partia nie pasuje do filtrów."
        }
        note.textContent = text
        note.hidden = text === ""
        note.classList.toggle("error", failure !== null)
        count.textContent = games === null ? "" : `Liczba partii: ${games.length}`
        table.hidden = !games?.length
        renderList(games ?? [], openingNames)
    }

    function cancelLoading() {
        clearTimeout(timer)
        timer = null
        request?.abort()
        request = null
    }

    // Loads the list now, in place of any load that waits or runs.
    async function load() {
        cancelLoading()
        const own = new AbortController()
        request = own
        addedSince = false
        progressSince.clear()
        const wanted = chosenFilters()
        try {
            const answer = await requestJson(`/api/games?${wanted}`, {signal: own.signal})
            if (request !== own) {
                return
            }
            // The answer may be older than what an event has told meanwhile.
            games = answer.games.map((game) => progressSince.has(game.uuid)
                ? withProgress(game, progressSince.get(game.uuid))
                : game)
            listed = wanted
            failure = null
        } catch (error) {
            if (request !== own) {
                return
            }
            // Games of other filters would be taken for the answer to these.
            if (wanted !== listed) {
                games = null
            }
            failure = error.message
        }
        request = null
        loadedAt = performance.now()
        draw()
        if (addedSince) {
            refresh()
        }
    }

    // Loads the list again soon: one load for all the games added until it starts.
    function refresh() {
        if (request !== null) {
            addedSince = true
        } else if (timer === null) {
            const wait = loadedAt + RELOAD_GAP_MILLISECONDS - performance.now()
            timer = setTimeout(load, Math.max(0, wait))
        }
    }

    // An event about the analysis of a game says all that changes in its row, so the
    // list is not loaded for it.
    function showProgress(progress) {
        if (request !== null) {
            progressSince.set(progress.uuid, progress)
        }
        const index = games?.findIndex((game) => game.uuid === progress.uuid) ?? -1
        if (index < 0) {
            return
        }
        const changed = withProgress(games[index], progress)
        if (changed !== games[index]) {
            games = games.with(index, changed)
            draw()
        }
    }

    async function loadOpenings() {
        if (openingsRequested) {
            return
        }
        openingsRequested = true
        try {
            const {openings} = await requestJson("/api/openings")
            openingNames = new Map(openings.map((opening) => [opening.id, opening.name]))
        } catch {
            // Asked again on the next connection.
            openingsRequested = false
            return
        }
        // Before the choice of the games of no opening, which closes the list.
        const select = filters.elements.opening_id
        const last = select.options[select.options.length - 1]
        for (const [id, name] of openingNames) {
            select.add(new Option(name, id), last)
        }
        draw()
        review.render()
    }

    function follow() {
        synchronization.showConnection(true)
        stopFollowing = followGames({
            onConnected: () => {
                synchronization.showConnection(true)
                loadOpenings()
                load()
                historyReanalysis.refresh()
            },
            onStatus: synchronization.showStatus,
            onAdded: refresh,
            onProgress: (progress) => {
                showProgress(progress)
                // The end of an analysis changes how many games wait.
                if (progress.analysis_state !== "running") {
                    historyReanalysis.refreshSoon()
                }
            },
            onLost: () => {
                synchronization.showConnection(false)
                // The list does not wait for the events to be shown the first time.
                if (games === null && failure === null && request === null) {
                    load()
                }
            },
        })
    }

    filters.addEventListener("change", () => {
        // Other games are read from the start of their list.
        table.parentElement.scrollTop = 0
        load()
    })
    filters.addEventListener("submit", (event) => event.preventDefault())
    draw()

    return {
        // `visible` is whether the section shows, and `detail` is what the address
        // asks to review, a game with or without a ply of it, or null for the list.
        // The events of the list are followed only while it is on the screen.
        show(visible, detail) {
            const reviewed = visible ? detail : null
            const listing = visible && reviewed === null
            if (visible) {
                listPage.hidden = !listing
                // The review names the opening of its game too.
                loadOpenings()
            }
            if (listing && stopFollowing === null) {
                follow()
            } else if (!listing && stopFollowing !== null) {
                stopFollowing()
                stopFollowing = null
                cancelLoading()
            }
            if (reviewed === null) {
                review.close()
            } else {
                const [uuid, ply = ""] = reviewed.split("/")
                review.open(uuid, PLY.test(ply) ? Number(ply) : null)
            }
        },

        // The shown review, to put it back after a jump from it, see game_review.js.
        capture: () => review.capture(),

        // Moves through the reviewed game as the control `name` does, "back" or
        // "forward". Returns false while no game is on the screen.
        step: (name) => review.step(name),
    }
}
