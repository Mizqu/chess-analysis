// The bar beside a board: how much of the expected result is White's and how much
// Black's, with the evaluation from White's point of view.

import {formatBarEvaluation, formatResult} from "./formatting.js"
import {element} from "./rendering.js"

// White's share of each result of a finished game.
const SHARE_OF_RESULT = {"1-0": 1, "0-1": 0, "1/2-1/2": 0.5}
const EVEN = 0.5

export function createEvaluationBar(container) {
    const white = element("div", "evaluation-white")
    const number = element("span", "evaluation-number")
    const bar = element("div", "evaluation-bar", white, number)
    bar.setAttribute("role", "img")
    container.append(bar)

    function fill(share) {
        white.style.height = `${share * 100}%`
        // The number stands at the end of the side that is ahead, on its colour.
        bar.dataset.ahead = share < EVEN ? "black" : "white"
    }

    function write(status, text, label) {
        bar.dataset.evaluation = status
        number.textContent = text
        bar.setAttribute("aria-label", label)
    }

    fill(EVEN)

    return {
        // `bottom` is the colour at the bottom of the board, "white" or "black".
        // `state` is a state of live_stream.js, `{status: "off"}`, or null to hide
        // the bar.
        show(bottom, state) {
            bar.dataset.bottom = bottom
            const analysis = state?.analysis ?? null
            if (analysis !== null) {
                const text = formatBarEvaluation(analysis.score)
                fill(analysis.white_expected_score)
                write("evaluated", text, `Ocena silnika: ${text}`)
            } else if (state?.status === "over") {
                const text = formatResult(state.result)
                fill(SHARE_OF_RESULT[state.result])
                write("over", text, `Koniec partii: ${text}`)
            } else if (state !== null && ["waiting", "analysing"].includes(state.status)) {
                // The level of the position before stays until the first result, so
                // that the bar moves once instead of jumping through the middle.
                write("waiting", "", "Analizuję…")
            } else {
                fill(EVEN)
                if (state === null) {
                    write("hidden", "", "")
                } else if (state.status === "off") {
                    write("off", "analiza wyłączona", "analiza wyłączona")
                } else {
                    write("unknown", "", "Brak oceny")
                }
            }
        },
    }
}
