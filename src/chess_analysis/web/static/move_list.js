// The moves of the followed line or game, with the position on the board marked.

import {formatClock, formatMoveClock, formatMoveTime} from "./clock_format.js"
import {
    INITIAL_FEN, formatLine, formatShare, numberedMove, samePosition, sideToMove,
} from "./formatting.js"
import {createMoveMarks} from "./move_categories.js"
import {findVariant, pathOf} from "./navigation.js"
import {button, element, whenChanged} from "./rendering.js"

// `onGoTo(index)` shows a position of the line; `onExplored(count)` goes back to
// the position after that many tried moves. Each move carries its category once
// `categories`, a memory of move_categories.js, knows it. The rendered `startFen` is
// the start position of the opening. A `scroller`, the box around the moves that
// scrolls, unless null follows the shown move: it keeps it in sight when the board
// goes to another position and when the box or the moves change their size.
export function createMoveList(container, {categories, scroller = null, onGoTo, onExplored}) {
    const mark = createMoveMarks(container, categories)
    const actions = {mark, onGoTo, onExplored}

    function lineMoves(repertoire, place, startFen) {
        if (place.outside !== undefined) {
            return outsideLine(place, startFen, actions)
        }
        const variant = findVariant(repertoire, place.variantId)
        if (variant === null) {
            return triedMoves(place, startFen, actions)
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
        return parts
    }

    function reveal() {
        const current = container.querySelector("[aria-current=step]")
        if (scroller !== null && current !== null) {
            keepInSight(scroller, current)
        }
    }

    if (scroller !== null) {
        // The cards around the list, a tab that comes back or the window change its room.
        const sizes = new ResizeObserver(reveal)
        sizes.observe(scroller)
        sizes.observe(container)
    }
    // The line that the list shows.
    let shownLine = null

    return whenChanged((repertoire, place, startFen) => {
        container.replaceChildren(...lineMoves(repertoire, place, startFen))
        // Another line, or its start, is read from the heading, as far as the shown
        // move allows.
        const atStart = place.index === 0 && place.explored.length === 0
        if (scroller !== null && (atStart || place.line !== shownLine)) {
            scroller.scrollTop = 0
        }
        shownLine = place.line
        reveal()
    })
}

// The moves of a game, with the user's moves and the one that leaves the repertoire
// marked, and the moves tried on the board under the row of the move after which they
// leave the game. A line from outside the game takes the place of its moves. As
// `createMoveList` otherwise; the rendered `game` is as the server gives it, and the
// parent of `container` scrolls to keep the shown move in sight. A move that has a
// clock in the game shows the time left to the mover and how long the move took.
export function createGameMoveList(container, {categories, onGoTo, onExplored}) {
    const mark = createMoveMarks(container, categories)
    const actions = {mark, onGoTo, onExplored}

    function gameMoves(game, place) {
        const onTried = place.explored.length > 0
        const departed = game.departure === null || game.departure.kind === "followed"
            ? null
            : game.departure.ply + 1
        const start = button("move", "Pozycja początkowa", () => onGoTo(0))
        // The button of the position in which the board is, or left the game.
        let reached = start
        const moves = place.line.slice(1).map((entry, previous) => {
            const index = previous + 1
            const before = place.line[previous].fen
            const note = index === departed ? "zejście z repertuaru" : null
            const move = lineMove(place, index, "move", entry.move.san, actions,
                joinNotes(note, describeTime(game.moves[previous])))
            addTime(move, game.moves[previous])
            move.classList.toggle("own", sideToMove(before) === game.color)
            if (note !== null) {
                move.classList.add("departure")
                move.title = "Zejście z repertuaru"
            }
            if (index === place.index) {
                reached = move
            }
            return {before, move: markCurrent(move, !onTried && place.index === index)}
        })
        const sheet = scoreSheet(markCurrent(start, !onTried && place.index === 0), moves)
        if (onTried) {
            reached.closest("li").after(element("li", "variation",
                ...triedMoves(place, INITIAL_FEN, actions, "Poza partią")))
        }
        return [sheet]
    }

    return whenChanged((game, place) => {
        container.replaceChildren(...(place.outside === undefined
            ? gameMoves(game, place)
            : outsideLine(place, INITIAL_FEN, actions)))
        const current = container.querySelector("[aria-current=step]")
        if (current !== null) {
            keepInSight(container.parentElement, current)
        }
    })
}

// The time of `played`, a move of the game, beside its button; nothing for a move that
// has no clock. The name of the button says it, so it is hidden from who hears the name.
function addTime(move, played) {
    const text = formatMoveClock(played.clock, played.spent)
    if (text !== "") {
        const time = element("span", "move-time", text)
        time.setAttribute("aria-hidden", "true")
        move.append(time)
    }
}

// What a move's time says in the name of its button, or null.
function describeTime({clock, spent}) {
    const told = []
    if (typeof clock === "number") {
        told.push(`zostało ${formatClock(clock)}`)
    }
    if (typeof spent === "number") {
        told.push(`ruch ${formatMoveTime(spent)}`)
    }
    return told.length === 0 ? null : told.join(", ")
}

// The notes that are not null, as one.
function joinNotes(...notes) {
    const told = notes.filter((note) => note !== null)
    return told.length === 0 ? null : told.join(", ")
}

// Scrolls `panel`, and nothing around it, as little as shows the whole of `target`.
// In whole pixels, rounded up: a scroll position may drop a fraction.
function keepInSight(panel, target) {
    const room = panel.getBoundingClientRect()
    const wanted = target.getBoundingClientRect()
    if (wanted.top < room.top) {
        panel.scrollTop -= Math.ceil(room.top - wanted.top)
    } else if (wanted.bottom > room.bottom) {
        panel.scrollTop += Math.ceil(wanted.bottom - room.bottom)
    }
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

// `left` says what the tried moves have left.
function triedMoves(place, startFen, {mark, onExplored}, left = "Poza linią") {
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
    return [element("p", "muted", `${left}, ${base}:`), scoreSheet(null, moves)]
}

// What the first position of the followed line is, in the genitive.
function describeLineStart(place, startFen) {
    if (samePosition(place.line[0].fen, startFen)) {
        return "pozycji wyjściowej"
    }
    return place.outside === undefined ? "pokazanej pozycji" : place.outside.start
}

// The move of the followed line that leads to its position `index`, shown as `san`;
// `note`, unless null, is said after its name.
function lineMove(place, index, className, san, {mark, onGoTo}, note = null) {
    const before = place.line[index - 1].fen
    const move = moveButton(className, before, san, () => onGoTo(index))
    const name = numberedMove(before, san)
    mark(move, pathOf({...place, index, explored: []}),
        note === null ? name : `${name}, ${note}`)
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
