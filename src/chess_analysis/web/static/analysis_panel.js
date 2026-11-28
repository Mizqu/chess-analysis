// Engine analysis of the shown position.
//
// Only the analysis of the shown position with the chosen settings is wanted. A
// request for anything else is aborted, which also ends the search on the server,
// and its answer is never shown.

import {requestJson} from "./api.js"
import {formatEvaluation, formatLine} from "./formatting.js"
import {element} from "./rendering.js"

// How long the position and the settings have to stay before the engine is asked.
const SETTLE_MILLISECONDS = 250

export function createAnalysisPanel(section) {
    const enabled = section.querySelector("[name=enabled]")
    const lines = section.querySelector("[name=lines]")
    const depth = section.querySelector("[name=depth]")
    const status = section.querySelector("[data-status]")
    const result = section.querySelector("[data-result]")
    // Finished analyses of this visit of the page, by what was asked.
    const finished = new Map()
    let fen = null
    let building = false
    // What is wanted now, or null while the analysis is off.
    let wanted = null
    let waiting = false
    let timer = null
    let controller = null

    function showStatus(text, kind = "muted") {
        status.className = kind
        status.textContent = text
    }

    function showWaiting() {
        showStatus(building
            ? "Analizuję… Trwa budowanie, więc silnik może być zajęty około minuty."
            : "Analizuję…")
    }

    function showAnalysis(analysis) {
        waiting = false
        showStatus(analysis.lines.length === 0
            ? "Partia w tej pozycji jest skończona."
            : `Głębokość ${analysis.depth}. Oceny z punktu widzenia białych.`)
        result.replaceChildren(...analysis.lines.map((line) => element("li", "",
            element("strong", "score", formatEvaluation(line.score)),
            element("span", "", formatLine(analysis.fen, line.moves.map((move) => move.san))),
        )))
    }

    async function request(key, body) {
        controller = new AbortController()
        const {signal} = controller
        try {
            const analysis = await requestJson(
                "/api/analysis", {method: "POST", body, signal})
            finished.set(key, analysis)
            if (!signal.aborted) {
                showAnalysis(analysis)
            }
        } catch (error) {
            if (!signal.aborted) {
                waiting = false
                showStatus(`Analiza nie powiodła się: ${error.message}`, "error")
            }
        }
    }

    function update() {
        const valid = [lines, depth].every((input) => input.value !== "" && input.checkValidity())
        const body = {fen, depth: depth.valueAsNumber, lines: lines.valueAsNumber}
        let key = null
        if (enabled.checked && fen !== null) {
            key = valid ? JSON.stringify(body) : "invalid"
        }
        if (key === wanted) {
            return
        }
        wanted = key
        waiting = false
        clearTimeout(timer)
        controller?.abort()
        result.replaceChildren()
        if (key === null) {
            showStatus("")
        } else if (!valid) {
            showStatus(`Podaj liczbę linii od ${lines.min} do ${lines.max} `
                + `i głębokość od ${depth.min} do ${depth.max}.`, "error")
        } else if (finished.has(key)) {
            showAnalysis(finished.get(key))
        } else {
            waiting = true
            showWaiting()
            timer = setTimeout(() => request(key, body), SETTLE_MILLISECONDS)
        }
    }

    for (const input of [enabled, lines, depth]) {
        input.addEventListener("input", update)
    }

    return {
        // The depth and the number of lines to start with.
        setDefaults(defaults) {
            lines.value = defaults.lines
            depth.value = defaults.depth
            enabled.disabled = false
            update()
        },

        fail(message) {
            showStatus(`Analiza jest niedostępna: ${message}`, "error")
        },

        show(shownFen, buildRuns) {
            fen = shownFen
            const changed = building !== buildRuns
            building = buildRuns
            update()
            if (changed && waiting) {
                showWaiting()
            }
        },
    }
}
