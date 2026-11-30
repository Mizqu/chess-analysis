// The configured openings: the state of their repertoires and the buttons that build them.

import {INITIAL_FEN, formatLine, formatShare} from "./formatting.js"
import {pgnDownloadLink} from "./pgn_download.js"
import {button, element} from "./rendering.js"

const COLOR_NAMES = {white: "białe", black: "czarne"}
const STAGES = {
    tree: ({done, total}) => `Podział na warianty: ${formatShare(done / total)}`,
    lines: ({done, total}) => `Linie główne: ${done} z ${total}`,
    mistakes: ({done, total}) => `Błędy przeciwnika: ${done} z ${total}`,
}

// How far a running build is, from its `{stage, done, total}`.
export function formatBuildProgress(progress) {
    return STAGES[progress.stage](progress)
}

// `onSelect(openingId)` and `onBuild(openingId, refresh)` act on the user's wishes.
export function createOpeningList(container, {onSelect, onBuild}) {
    // One card per opening, updated in place: progress changes several times a second.
    const cards = new Map()

    function createCard(opening) {
        const select = button("opening", "", () => onSelect(opening.id))
        const moves = formatLine(INITIAL_FEN, opening.moves.map((move) => move.san))
        select.append(
            element("span", "opening-name", opening.name),
            element("span", "opening-details", `${moves} · ${COLOR_NAMES[opening.color]}`),
        )
        const state = element("p", "opening-state")
        const build = button("action", "Zbuduj", () => onBuild(opening.id, false))
        const refresh = button("action", "Odśwież dane", () => onBuild(opening.id, true))
        const download = pgnDownloadLink(opening)
        const actions = element("div", "actions", build, refresh, download)
        const bar = element("progress")
        const stage = element("span")
        const progress = element("div", "build-progress", bar, stage)
        const failure = element("p", "error")
        failure.setAttribute("role", "alert")
        container.append(element("li", `opening-card side-${opening.color}`,
            select, state, actions, progress, failure))
        return {select, state, build, refresh, download, bar, stage, progress, failure}
    }

    // `refusals` maps an opening to why the server did not start its build.
    return function render({openings, selectedId, refusals}) {
        const running = openings.find((opening) => opening.build?.status === "running")
        for (const opening of openings) {
            if (!cards.has(opening.id)) {
                cards.set(opening.id, createCard(opening))
            }
            const card = cards.get(opening.id)
            const {repertoire, build} = opening
            card.select.setAttribute("aria-pressed", String(opening.id === selectedId))
            card.state.textContent = repertoire === null
                ? "Niezbudowany"
                : `Warianty: ${repertoire.variant_count} · `
                    + `pokrycie ${formatShare(repertoire.coverage)}`
            card.build.textContent = repertoire === null ? "Zbuduj" : "Zbuduj ponownie"
            card.refresh.hidden = repertoire === null
            // There is a file to download once the opening is built.
            card.download.hidden = repertoire === null
            // One build runs at a time.
            const busy = running === undefined ? "" : `Trwa budowanie debiutu „${running.name}”.`
            card.build.disabled = card.refresh.disabled = running !== undefined
            card.build.title = busy
            card.refresh.title = busy
                || "Buduje repertuar od nowa, pobierając dane explorera jeszcze raz"

            const building = build?.status === "running"
            card.progress.hidden = !building
            if (building) {
                card.bar.max = build.progress.total || 1
                card.bar.value = build.progress.done
                card.stage.textContent = formatBuildProgress(build.progress)
            }

            let failure = refusals.get(opening.id) ?? ""
            if (!failure && build?.status === "failed") {
                const kept = repertoire === null ? "" : " Poprzedni repertuar zostaje bez zmian."
                failure = `Budowanie nie powiodło się: ${build.error}${kept}`
            }
            card.failure.textContent = failure
            card.failure.hidden = !failure
        }
    }
}
