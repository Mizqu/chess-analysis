// The chessboard: shows a position from one side and reports the moves played on it.

import {COLOR, FEN, INPUT_EVENT_TYPE, Chessboard} from "./vendor/cm-chessboard/src/Chessboard.js"
import {
    PROMOTION_DIALOG_RESULT_TYPE,
    PromotionDialog,
} from "./vendor/cm-chessboard/src/extensions/promotion-dialog/PromotionDialog.js"

const ORIENTATIONS = {white: COLOR.white, black: COLOR.black}
// Short, so that stepping through a line feels immediate.
const ANIMATION_MILLISECONDS = 150

// `legalMoves` gives the legal moves of the shown position, `{uci, san, fen}`, and
// `onMove` receives the one that the user plays.
export function createBoard(container, {legalMoves, onMove}) {
    const board = new Chessboard(container, {
        position: FEN.start,
        assetsUrl: "/static/vendor/cm-chessboard/assets/",
        style: {animationDuration: ANIMATION_MILLISECONDS},
        extensions: [{class: PromotionDialog}],
    })
    let shown = null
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
        if (moves.length === 1) {
            onMove(moves[0])
        } else {
            // A promotion: one legal move for every piece that the pawn can become.
            board.showPromotionDialog(event.squareTo, event.piece.charAt(0), (result) => {
                if (result.type === PROMOTION_DIALOG_RESULT_TYPE.pieceSelected) {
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
            redraw()
        },
    }
}
