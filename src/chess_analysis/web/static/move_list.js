// The moves of the followed line, with the position on the board marked.

import {
    INITIAL_FEN, formatLine, formatShare, numberedMove, samePosition, sideToMove,
} from "./formatting.js"
import {createMoveMarks} from "./move_categories.js"
import {findVariant, pathOf} from "./navigation.js"
import {button, element, whenChanged} from "./rendering.js"

// `onGoTo(index)` shows a position of the line; `onExplored(count)` goes back to
// the position after that many tried moves. Each move carries its category once
// `categories`, a memory of move_categories.js, knows it. The rendered `startFen` is
// the start position of the opening.
export function createMoveList(container, {categories, onGoTo, onExplored}) {
    const mark = createMoveMarks(container, categories)
    const actions = {mark, onGoTo, onExplored}

    return whenChanged((repertoire, place, startFen) => {
        if (place.outside !== undefined) {
            container.replaceChildren(...outsideLine(place, startFen, actions))
            return
        }
        const variant = findVariant(repertoire, place.variantId)
        if (variant === null) {
            container.replaceChildren(...triedMoves(place, startFen, actions))
            return
        }
        const heading = element("h2", "", `${variant.name} `,
            element("span", "muted", formatShare(variant.share)))
        if (variant.low_data) {
            heading.append(" ", element("span", "badge", "mało danych"))
        }
        const parts = [heading]
        const mistake = place.mistake === null ? null : variant.mistakes[place.mistake]
        if (mistake !== null) {
            const move = numberedMove(place.line[mistake.ply].fen, mistake.move.san)
            parts.push(element("p", "notice", `Błąd przeciwnika ${move}? i linia karząca`))
        }

        const onTried = place.explored.length > 0
        const opening = formatLine(INITIAL_FEN, repertoire.opening_moves.map((move) => move.san))
        const start = button("move", opening, () => onGoTo(0))
        start.title = "Pozycja wyjściowa debiutu"
        // It stands for the opening's moves, so it carries the category of the last one.
        mark(start, pathOf({...place, index: 0, explored: []}), opening)
        const moves = place.line.slice(1).map((entry, previous) => {
            const index = previous + 1
            const before = place.line[previous].fen
            const suffix = mistake !== null && index === mistake.ply + 1 ? "?" : ""
            const move = lineMove(place, index, "move", entry.move.san + suffix, actions)
            move.classList.toggle("own", sideToMove(before) === repertoire.color)
            move.classList.toggle("off-line", mistake !== null && index > mistake.ply)
            return {before, move: markCurrent(move, !onTried && place.index === index)}
        })
        parts.push(scoreSheet(markCurrent(start, !onTried && place.index === 0), moves),
            ...triedMoves(place, startFen, actions))

        const atTarget = place.mistake === null && !onTried
            && place.index === place.line.length - 1
        if (atTarget) {
            parts.push(element("p", "target", "Pozycja docelowa wariantu"))
        }
        container.replaceChildren(...parts)
    })
}

// A line from outside the repertoire: one of Claude's or a saved one.
function outsideLine(place, startFen, actions) {
    const {onGoTo} = actions
    const onTried = place.explored.length > 0
    const start = button("move", "Początek linii", () => onGoTo(0))
    const moves = place.line.slice(1).map((entry, previous) => {
        const index = previous + 1
        const before = place.line[previous].fen
        const move = lineMove(place, index, "move off-line", entry.move.san, actions)
        return {before, move: markCurrent(move, !onTried && place.index === index)}
    })
    return [
        element("h2", "", place.outside.title),
        element("p", "notice", place.outside.caption),
        scoreSheet(markCurrent(start, !onTried && place.index === 0), moves),
        ...triedMoves(place, startFen, actions),
    ]
}

function triedMoves(place, startFen, {mark, onExplored}) {
    if (place.explored.length === 0) {
        return []
    }
    let from = place.line[place.index].fen
    const moves = place.explored.map((entry, index) => {
        const before = from
        const move = moveButton("move off-line", before, entry.move.san,
            () => onExplored(index + 1))
        const explored = place.explored.slice(0, index + 1)
        mark(move, pathOf({...place, explored}), numberedMove(before, entry.move.san))
        from = entry.fen
        return {before, move: markCurrent(move, index === place.explored.length - 1)}
    })
    const base = place.index === 0
        ? `od ${describeLineStart(place, startFen)}`
        : `po ${numberedMove(place.line[place.index - 1].fen, place.line[place.index].move.san)}`
    return [element("p", "muted", `Poza linią, ${base}:`), scoreSheet(null, moves)]
}

// What the first position of the followed line is, in the genitive.
function describeLineStart(place, startFen) {
    if (samePosition(place.line[0].fen, startFen)) {
        return "pozycji wyjściowej"
    }
    return place.outside === undefined ? "pokazanej pozycji" : place.outside.start
}

// The move of the followed line that leads to its position `index`, shown as `san`.
function lineMove(place, index, className, san, {mark, onGoTo}) {
    const before = place.line[index - 1].fen
    const move = moveButton(className, before, san, () => onGoTo(index))
    mark(move, pathOf({...place, index, explored: []}), numberedMove(before, san))
    return move
}

// A move played in the position `before`. Its number stands in the row, so the name
// of the button carries it for who cannot see the row.
function moveButton(className, before, san, onClick) {
    const move = button(className, san, onClick)
    move.setAttribute("aria-label", numberedMove(before, san))
    return move
}

function markCurrent(move, current) {
    if (current) {
        move.setAttribute("aria-current", "step")
    }
    return move
}

// A score sheet: a row for every move number, with White's move beside Black's.
// `start` is the button of the position before the moves, or null; each of `moves`
// is `{before, move}`: the FEN it is played in and its button.
function scoreSheet(start, moves) {
    const rows = start === null ? [] : [element("li", "line-start", start)]
    // The row that waits for Black's move.
    let open = null
    for (const {before, move} of moves) {
        const white = sideToMove(before) === "white"
        if (white || open === null) {
            const number = element("span", "move-number", `${before.split(" ")[5]}.`)
            number.setAttribute("aria-hidden", "true")
            open = element("li", "", number)
            if (!white) {
                open.append(element("span", "no-move", "…"))
            }
            rows.push(open)
        }
        open.append(move)
        if (!white) {
            open = null
        }
    }
    return element("ol", "moves", ...rows)
}
