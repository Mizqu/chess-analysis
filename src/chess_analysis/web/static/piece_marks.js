// The strong and weak pieces of a position: their names, and the rings around them
// on a board.

import {element} from "./rendering.js"

export const KINDS = {
    // A symbol besides the colour of the ring, so that the kinds differ without it.
    strong: {name: "silna", heading: "Silne figury", symbol: "+"},
    weak: {name: "słaba", heading: "Słabe figury", symbol: "−"},
}

// FEN letter -> the piece in Polish, and whether its name is feminine.
const PIECES = {
    k: {name: "król"},
    q: {name: "hetman"},
    r: {name: "wieża", feminine: true},
    b: {name: "goniec"},
    n: {name: "skoczek"},
    p: {name: "pion"},
}
const COLORS = {
    white: {masculine: "biały", feminine: "biała"},
    black: {masculine: "czarny", feminine: "czarna"},
}

// The squares that hold a piece in the position `fen`, from a8 to h1, with the name
// of the piece on each: square -> "biały skoczek".
export function piecesOf(fen) {
    const found = new Map()
    fen.split(" ")[0].split("/").forEach((row, fromTop) => {
        let file = 0
        for (const letter of row) {
            const piece = PIECES[letter.toLowerCase()]
            if (piece === undefined) {
                // A digit counts empty squares.
                file += Number(letter)
                continue
            }
            const color = COLORS[letter === letter.toLowerCase() ? "black" : "white"]
            const adjective = color[piece.feminine ? "feminine" : "masculine"]
            found.set(`${"abcdefgh"[file]}${8 - fromTop}`, `${adjective} ${piece.name}`)
            file += 1
        }
    })
    return found
}

// The round sign of a kind, as it stands on a ring and beside the name in a list.
export function kindSign(kind) {
    const sign = element("span", `piece-sign ${kind}`, KINDS[kind].symbol)
    sign.setAttribute("aria-hidden", "true")
    return sign
}

// Rings over the board in `container`, which holds the squares and nothing else
// around them. With `passive` the pointer goes through them to the board; otherwise
// a ring tells its `label` under the pointer.
export function createPieceMarks(container, {passive = false} = {}) {
    const layer = element("div", passive ? "piece-marks passive" : "piece-marks")
    container.append(layer)

    return {
        // `marks` are `{square, kind, label}`; `orientation` is the colour at the
        // bottom of the board.
        show(orientation, marks) {
            const white = orientation === "white"
            layer.replaceChildren(...marks.map(({square, kind, label}) => {
                const file = square.charCodeAt(0) - "a".charCodeAt(0)
                const rank = Number(square[1]) - 1
                const mark = element("div", `piece-mark ${kind}`, kindSign(kind))
                // Counted from the left and from the top of the board.
                mark.style.setProperty("--column", white ? file : 7 - file)
                mark.style.setProperty("--row", white ? 7 - rank : rank)
                mark.dataset.square = square
                mark.title = label
                mark.setAttribute("role", "img")
                mark.setAttribute("aria-label", label)
                return mark
            }))
        },
    }
}
