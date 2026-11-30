// The table of games: one row for each, with the state of its analysis and what
// the user missed and got wrong in it.

import {element} from "./rendering.js"

const MOMENT = new Intl.DateTimeFormat("pl-PL", {dateStyle: "medium", timeStyle: "short"})
const NUMBER = new Intl.NumberFormat("pl-PL")
const SECONDS_PER_MINUTE = 60
const SECONDS_PER_DAY = 86400
export const COLORS = {white: "białe", black: "czarne"}
// The label and the badge class of the user's result.
export const RESULTS = {
    win: ["wygrana", "won"],
    draw: ["remis", "drawn"],
    loss: ["przegrana", "lost"],
}
// A game too short to be analysed is skipped.
const ANALYSIS_STATES = {
    queued: "w kolejce",
    running: "w toku",
    ready: "gotowa",
    failed: "błąd",
    skipped: "bez analizy",
}
// The categories of the user's moves that the list counts.
const COUNTED = ["miss", "mistake", "blunder"]

// chess.com writes "180" or "180+2" in seconds, and "1/86400" for daily games,
// with the seconds for one move.
function formatTimeControl(timeControl) {
    const [moves, perMove] = timeControl.split("/")
    if (perMove !== undefined) {
        const days = Number(perMove) / SECONDS_PER_DAY
        return `${NUMBER.format(days)} ${days === 1 ? "dzień" : "dni"} na ruch`
    }
    const [base, increment] = moves.split("+").map(Number)
    if (base < SECONDS_PER_MINUTE) {
        return increment === undefined ? `${base} s` : `${base} s + ${increment}`
    }
    const minutes = NUMBER.format(base / SECONDS_PER_MINUTE)
    return increment === undefined ? `${minutes} min` : `${minutes}+${increment}`
}

// When a game ended.
export function formatEnd(game) {
    return MOMENT.format(new Date(game.end_time * 1000))
}

export function formatTempo(game) {
    return `${game.time_class} · ${formatTimeControl(game.time_control)}`
}

// What the application says about the analysis of a game, in an entry of the list
// and in an event about its progress. A game that it has said nothing about waits
// for its analysis.
function analysisOf({analysis_state: state = "queued", error_counts: counts = null}) {
    return {state, counts}
}

// `game` with the analysis that `progress` tells of; `game` itself when it says
// the same already.
export function withProgress(game, progress) {
    if (JSON.stringify(analysisOf(game)) === JSON.stringify(analysisOf(progress))) {
        return game
    }
    const {analysis_state, error_counts} = progress
    return {...game, analysis_state, error_counts}
}

// `openingName` is null for a game of no configured opening.
function gameRow(game, openingName) {
    const opponent = game.color === "white" ? game.black : game.white
    const review = element("a", "game-link", opponent.username)
    // The address of the review of the game, see games_view.js.
    review.href = `#games/${game.uuid}`
    review.title = "Przegląd partii"
    const name = element("th", "", review, " ",
        element("span", "muted", `(${opponent.rating})`))
    name.scope = "row"
    const [result, badge] = RESULTS[game.result]
    const {state, counts} = analysisOf(game)
    const cells = COUNTED.map((category) => {
        // There are counts once the analysis is ready.
        const count = counts?.[category]
        return element("td", count > 0 ? "number" : "number muted", String(count ?? "–"))
    })
    return element("tr", "",
        element("td", "game-date", formatEnd(game)),
        name,
        element("td", "",
            element("span", `side-mark ${game.color}`), COLORS[game.color]),
        element("td", "", element("span", `badge ${badge}`, result)),
        element("td", "", formatTempo(game)),
        element("td", openingName === null ? "muted" : "",
            openingName ?? "poza repertuarem"),
        ...cells,
        element("td", state === "failed" ? "error" : "", ANALYSIS_STATES[state] ?? "–"),
    )
}

// Renders games into the body of a table, in the order given. A click on a row opens
// the review of its game.
export function createGameList(body) {
    // uuid -> `{described, row}`; a row is built again only when what it says changed.
    let rows = new Map()

    body.addEventListener("click", (event) => {
        // A link acts by itself, and selecting text in a row opens nothing.
        if (!event.target.closest("a") && window.getSelection().isCollapsed) {
            event.target.closest("tr")?.querySelector("a").click()
        }
    })

    // `openingNames` maps the id of a configured opening to its name.
    return function render(games, openingNames) {
        const kept = new Map()
        const ordered = games.map((game) => {
            const openingName = game.opening_id === null
                ? null
                : openingNames.get(game.opening_id) ?? game.opening_id
            const described = JSON.stringify([game, openingName])
            let entry = rows.get(game.uuid)
            if (entry?.described !== described) {
                entry = {described, row: gameRow(game, openingName)}
            }
            kept.set(game.uuid, entry)
            return entry.row
        })
        rows = kept
        body.replaceChildren(...ordered)
    }
}
