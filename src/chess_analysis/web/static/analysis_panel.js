// The panel beside a board: the live switch, the engine settings, the evaluation of
// the shown position and the lines of the engine.

import {UNLIMITED_DEPTH} from "./engine_settings.js"
import {formatEvaluation, formatLine, formatResult} from "./formatting.js"
import {element} from "./rendering.js"

// Fills `section` from the template of the page. `settings` are those of
// engine_settings.js, which every panel shares.
export function createAnalysisPanel(section, settings) {
    const template = document.getElementById("analysis-panel")
    section.append(template.content.cloneNode(true))
    const field = (name) => section.querySelector(`[name=${name}]`)
    const part = (name) => section.querySelector(`[data-analysis-${name}]`)
    const live = field("live")
    const lines = field("lines")
    const depth = field("depth")
    const unlimited = field("unlimited")
    const summary = part("summary")
    const score = part("score")
    const status = part("status")
    const list = part("lines")
    const problem = part("problem")
    // The values that the fields were last filled with.
    let filled = null
    // Why the latest input was not taken.
    let invalid = null

    function drawSettings() {
        const {values, live: on, loadFailure, saveFailure} = settings.current()
        live.checked = on
        for (const input of [lines, depth, unlimited]) {
            input.disabled = values === null
        }
        // Only a new choice replaces what stands in the fields, which may be typed in.
        if (values !== filled) {
            filled = values
            invalid = null
            lines.value = values.lines
            unlimited.checked = values.depth === UNLIMITED_DEPTH
            depth.value = unlimited.checked ? settings.current().limitedDepth : values.depth
        }
        depth.disabled ||= unlimited.checked
        let text = invalid
        if (text === null && saveFailure !== null) {
            text = `Nie udało się zapisać ustawień: ${saveFailure}`
        } else if (text === null && loadFailure !== null && values !== null) {
            text = `Nie udało się wczytać ustawień, obowiązują startowe: ${loadFailure}`
        }
        problem.textContent = text ?? ""
        problem.hidden = text === null
    }

    function describeDepth(reached) {
        const {depth: wanted} = settings.current().values
        if (wanted === UNLIMITED_DEPTH) {
            return `Głębokość ${reached} (bez limitu)`
        }
        return reached < wanted
            ? `Głębokość ${reached} z ${wanted}`
            : `Głębokość ${reached}`
    }

    function describe(state) {
        const analysis = state.analysis ?? null
        if (state.status === "off") {
            return "analiza wyłączona"
        }
        if (state.status === "failed") {
            return `Analiza nie powiodła się: ${state.message}`
        }
        if (state.status === "over") {
            return `Koniec partii: ${formatResult(state.result)}.`
        }
        if (state.status === "superseded") {
            const taken = "Analizę przejęło inne okno aplikacji."
            return analysis === null ? taken : `${describeDepth(analysis.depth)}. ${taken}`
        }
        return analysis === null ? "Analizuję…" : describeDepth(analysis.depth)
    }

    // Writes into the rows that are there, so that a deeper result does not rebuild them.
    function drawLines(rows) {
        while (list.children.length > rows.length) {
            list.lastElementChild.remove()
        }
        while (list.children.length < rows.length) {
            list.append(element("li", "",
                element("strong", "score"), element("span", "line-moves")))
        }
        rows.forEach((row, index) => {
            const [evaluation, moves] = list.children[index].children
            evaluation.textContent = row.score
            moves.textContent = row.moves
            moves.title = row.moves
        })
    }

    function linesOf(state) {
        const analysis = state.analysis ?? null
        if (analysis !== null) {
            return analysis.lines.map((line) => ({
                score: formatEvaluation(line.score),
                moves: formatLine(analysis.fen, line.moves.map((move) => move.san)),
            }))
        }
        const {values} = settings.current()
        if (["waiting", "analysing"].includes(state.status) && values !== null) {
            // Empty rows keep what stands below the panel in its place.
            return Array.from({length: values.lines}, () => ({score: "…", moves: ""}))
        }
        return []
    }

    function take(input) {
        if (input.value === "" || !input.checkValidity()) {
            invalid = `Podaj liczbę linii od ${lines.min} do ${lines.max} `
                + `i głębokość od ${depth.min} do ${depth.max}.`
            drawSettings()
            return
        }
        invalid = null
        settings.choose({[input.name]: input.valueAsNumber})
    }

    live.addEventListener("change", () => settings.setLive(live.checked))
    lines.addEventListener("change", () => take(lines))
    depth.addEventListener("change", () => take(depth))
    unlimited.addEventListener("change", () => {
        invalid = null
        settings.choose({
            depth: unlimited.checked ? UNLIMITED_DEPTH : settings.current().limitedDepth,
        })
    })

    return {
        // `state` is a state of live_stream.js, `{status: "off"}`, or null to hide
        // the panel.
        show(state) {
            section.hidden = state === null
            if (state === null) {
                return
            }
            drawSettings()
            const analysis = state.analysis ?? null
            const result = state.status === "over" ? formatResult(state.result) : null
            const evaluation = analysis === null ? result : formatEvaluation(analysis.score)
            score.textContent = evaluation ?? "…"
            score.hidden = ["off", "failed"].includes(state.status)
            const text = describe(state)
            // Written only when it changes, so that it is announced once.
            if (status.textContent !== text) {
                status.textContent = text
            }
            summary.classList.toggle("error", state.status === "failed")
            drawLines(linesOf(state))
            // Another position starts at the best line; a deeper result leaves the
            // scroll of the lines where it is.
            if (analysis === null) {
                list.scrollTop = 0
            }
        },
    }
}
