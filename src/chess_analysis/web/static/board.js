// The chessboard: shows a position from one side and reports the moves played on it,
// or only shows it.

import {COLOR, FEN, INPUT_EVENT_TYPE, Chessboard} from "./vendor/cm-chessboard/src/Chessboard.js"
import {Markers} from "./vendor/cm-chessboard/src/extensions/markers/Markers.js"
import {
    PROMOTION_DIALOG_RESULT_TYPE,
    PromotionDialog,
} from "./vendor/cm-chessboard/src/extensions/promotion-dialog/PromotionDialog.js"
import {element} from "./rendering.js"

const ORIENTATIONS = {white: COLOR.white, black: COLOR.black}
const ASSETS = "/static/vendor/cm-chessboard/assets/"
// theme.css and app.css give the squares of this style their wood.
const STYLE_CLASS = "wood-grain"
// Short enough for the whole move, drawn to its end, to take less than 200 ms.
const ANIMATION_MILLISECONDS = 100
// A highlighted square; app.css gives it its colour.
const HIGHLIGHT = {class: "marker-highlight", slice: "markerSquare"}

// A board that only shows a position: no moves are played on it.
export function createDiagram(container, orientation, fen) {
    const board = new Chessboard(container, {
        position: fen,
        orientation: ORIENTATIONS[orientation],
        assetsUrl: ASSETS,
        style: {cssClass: STYLE_CLASS},
    })

    return {
        // The side at the bottom stays.
        show(shownFen) {
            board.setPosition(shownFen)
        },
    }
}

// `legalMoves` gives the legal moves of the shown position, objects with a `uci`, and
// `onMove` receives the one that the user plays.
export function createBoard(container, {legalMoves, onMove}) {
    const board = new Chessboard(container, {
        position: FEN.start,
        assetsUrl: ASSETS,
        style: {cssClass: STYLE_CLASS, animationDuration: ANIMATION_MILLISECONDS},
        // No markers of the library's own during a move: only `highlight` marks squares.
        extensions: [{class: PromotionDialog}, {class: Markers, props: {autoMarkers: null}}],
    })
    let shown = null
    // The badge on a square, in a place of its own over the board.
    const corner = element("div", "square-badge")
    corner.hidden = true
    container.append(corner)
    // What still has to be drawn; positions that were passed by meanwhile are skipped.
    let pending = null
    let drawing = false

    async function draw() {
        if (drawing) {
            return
        }
        drawing = true
        try {
            // Lets the board finish a move of its own before another position replaces it.
            await null
            while (pending !== null) {
                const {orientation, fen} = pending
                pending = null
                // A board that has just come back on the screen draws itself again for
                // its size a moment later, which would cut into the move being drawn;
                // it does so now instead.
                board.view.handleResize()
                if (board.getOrientation() !== ORIENTATIONS[orientation]) {
                    await board.setOrientation(ORIENTATIONS[orientation])
                }
                await board.setPosition(fen, true)
            }
        } finally {
            drawing = false
        }
    }

    function redraw() {
        pending = shown
        draw()
    }

    function movesBetween(from, to) {
        return legalMoves().filter((move) => move.uci.startsWith(from + to))
    }

    board.enableMoveInput((event) => {
        if (event.type === INPUT_EVENT_TYPE.moveInputStarted) {
            return legalMoves().some((move) => move.uci.startsWith(event.squareFrom))
        }
        if (event.type !== INPUT_EVENT_TYPE.validateMoveInput) {
            return true
        }
        const moves = movesBetween(event.squareFrom, event.squareTo)
        if (moves.length === 0) {
            return false
        }
        // The piece is placed at once: while the library animates a clicked move, a click
        // elsewhere leaves it with no target square to finish on.
        event.animate = false
        if (moves.length === 1) {
            onMove(moves[0])
        } else {
            // A promotion: one legal move for every piece that the pawn can become.
            const asked = shown
            board.showPromotionDialog(event.squareTo, event.piece.charAt(0), (result) => {
                // The choice counts only for the position in which it was asked for.
                const wanted = result.type === PROMOTION_DIALOG_RESULT_TYPE.pieceSelected
                    && shown === asked
                if (wanted) {
                    const piece = result.piece.charAt(1)
                    onMove(moves.find((move) => move.uci.endsWith(piece)))
                } else {
                    redraw()
                }
            })
        }
        return true
    })

    return {
        show(orientation, fen) {
            if (shown?.orientation === orientation && shown.fen === fen) {
                return
            }
            shown = {orientation, fen}
            // An open promotion question belongs to the position that was shown before.
            if (board.isPromotionDialogShown()) {
                board.getExtension(PromotionDialog).setDisplayState("hidden")
            }
            redraw()
        },

        // Takes back a move that was made on the board but not in the shown position.
        restore: redraw,

        // Puts `badge` at the corner of the square, e.g. "e4", of the shown position;
        // a null square removes the badge.
        badge(square, badge) {
            corner.hidden = square === null
            if (square === null) {
                corner.replaceChildren()
                return
            }
            const file = square.charCodeAt(0) - "a".charCodeAt(0)
            const rank = Number(square[1]) - 1
            const white = shown.orientation === "white"
            // Counted from the left and from the top of the board.
            corner.style.setProperty("--column", white ? file : 7 - file)
            corner.style.setProperty("--row", white ? 7 - rank : rank)
            corner.replaceChildren(badge)
        },

        // Highlights the squares of a move in UCI; null removes the highlight.
        highlight(uci) {
            board.removeMarkers()
            if (uci !== null) {
                board.addMarker(HIGHLIGHT, uci.slice(0, 2))
                board.addMarker(HIGHLIGHT, uci.slice(2, 4))
            }
        },
    }
}
