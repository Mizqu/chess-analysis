// A chessboard with the evaluation bar on its left and the analysis panel of the
// shown position.
//
// The live analysis follows the shown position, and only while the board is on the
// screen: a board that a section or a view takes off it stops the engine.

import {createAnalysisPanel} from "./analysis_panel.js"
import {createBoard} from "./board.js"
import {createEvaluationBar} from "./evaluation_bar.js"
import {createLiveStream} from "./live_stream.js"

// `row` holds the places of the bar (`.evaluation-slot`) and of the board (`.board`),
// `panel` is the section of the analysis panel, and `settings` are those of
// engine_settings.js. `legalMoves` and `onMove` are as in board.js.
export function createAnalysedBoard({row, panel, settings, legalMoves, onMove}) {
    const board = createBoard(row.querySelector(".board"), {legalMoves, onMove})
    const bar = createEvaluationBar(row.querySelector(".evaluation-slot"))
    const analysisPanel = createAnalysisPanel(panel, settings)
    let bottom = "white"
    // The way to the shown position, `{start, moves}`; null while it is not analysed.
    let path = null
    // The latest state of the followed analysis.
    let streamed = null
    const stream = createLiveStream((state) => {
        streamed = state
        draw()
    })

    // What the bar and the panel tell, or null while they are hidden.
    function state() {
        if (path === null) {
            return null
        }
        const {values, live, loadFailure} = settings.current()
        if (!live) {
            return {status: "off"}
        }
        if (values === null) {
            return loadFailure === null
                ? {status: "waiting"}
                : {status: "failed", message: loadFailure}
        }
        return streamed ?? {status: "waiting"}
    }

    function draw() {
        const shown = state()
        bar.show(bottom, shown)
        analysisPanel.show(shown)
    }

    function update() {
        const {values, live} = settings.current()
        const onScreen = row.getClientRects().length > 0
        const wanted = path !== null && live && values !== null && onScreen
        const url = wanted ? liveUrl(path, values) : null
        if (url === null) {
            // What was analysed last may be about another position by the next time.
            streamed = null
        }
        stream.follow(url)
        draw()
    }

    settings.subscribe(update)
    // Also tells when the board leaves the screen and when it comes back.
    new ResizeObserver(update).observe(row)

    return {
        // Shows the position `fen` with `color` at the bottom. `shownPath` leads to it:
        // UCI `moves` from the position `start`, a FEN, or from the initial position
        // for null. Without a path nothing is analysed, and bar and panel are hidden.
        show(color, fen, shownPath) {
            board.show(color, fen)
            bottom = color
            path = shownPath
            update()
        },

        // Stops and hides the analysis until the next `show` with a path.
        conceal() {
            path = null
            update()
        },

        restore: board.restore,
        highlight: board.highlight,
    }
}

function liveUrl({start, moves}, {lines, depth}) {
    const query = new URLSearchParams({moves: moves.join(","), lines, depth})
    if (start !== null) {
        query.set("fen", start)
    }
    return `/api/live?${query}`
}
