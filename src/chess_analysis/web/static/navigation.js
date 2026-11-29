// Where the user is: a position of a variant's main line, of a line that punishes
// a mistake, of a line shown from outside the repertoire (one of Claude's or a saved
// one), or of moves tried from any of them.
//
// A place holds the `line` that is followed, the `index` of a position in it and
// the moves `explored` from that position. `path` leads, in UCI, from the initial
// position to the first position of the line, and is null when that way is unknown.
// `variantId` is null while no variant is shown and `mistake` is the number of the
// shown mistake, or null on a main line. A place on a line from outside also holds
// `outside`: its `title` and `caption`, what its first position is (`start`, in the
// genitive) and its `origin`, the place that was left for it.

import {samePosition} from "./formatting.js"

// A position by itself, outside any variant.
export function positionPlace(fen, path = null) {
    return {
        variantId: null,
        mistake: null,
        line: [{fen, move: null}],
        path,
        index: 0,
        explored: [],
    }
}

export function variantPlace(repertoire, variant, index = 0) {
    const line = mainLine(repertoire, variant)
    return {
        variantId: variant.id,
        mistake: null,
        line,
        path: openingPath(repertoire),
        index: Math.min(index, line.length - 1),
        explored: [],
    }
}

// Shows the position after the mistake; the line continues with its punishment.
export function mistakePlace(repertoire, variant, number) {
    const mistake = variant.mistakes[number]
    const line = [
        ...mainLine(repertoire, variant).slice(0, mistake.ply + 1),
        ...[mistake.move, ...mistake.punishment].map(position),
    ]
    return {
        variantId: variant.id,
        mistake: number,
        line,
        path: openingPath(repertoire),
        index: mistake.ply + 1,
        explored: [],
    }
}

// Follows a line `{fen, moves, caption}` of Claude's, with its first move played.
// `path` leads to `fen`.
export function claudePlace(previous, {fen, moves, caption}, path) {
    const shown = {title: "Linia Claude'a", caption, start: "początku linii Claude'a"}
    return outsidePlace(previous, {fen, moves, path, index: 1}, shown)
}

// Shows the checkpoint of a saved line, to step through the line from there.
export function savedLinePlace(previous, {path, fen, moves, name}) {
    const shown = {title: "Zapisana linia", caption: name, start: "pozycji checkpointu"}
    const way = path.map((move) => move.uci)
    return outsidePlace(previous, {fen, moves, path: way, index: 0}, shown)
}

export function findVariant(repertoire, variantId) {
    return repertoire?.variants.find((variant) => variant.id === variantId) ?? null
}

// The position of the board: `{fen, move}`, with the move that led to it.
export function currentPosition(place) {
    return place.explored.at(-1) ?? place.line[place.index]
}

// The UCI moves from the initial position to the shown one, or null when unknown.
export function boardPath(place) {
    if (place.path === null) {
        return null
    }
    const moves = [...place.line.slice(1, place.index + 1), ...place.explored]
    return [...place.path, ...moves.map((entry) => entry.move.uci)]
}

// A path to the position `fen` along a line of the repertoire, or null.
export function repertoirePath(repertoire, fen) {
    const found = findOnMainLines(repertoire, fen)
    if (found !== null) {
        return boardPath(variantPlace(repertoire, found.variant, found.index))
    }
    for (const variant of repertoire.variants) {
        for (let number = 0; number < variant.mistakes.length; number += 1) {
            const place = mistakePlace(repertoire, variant, number)
            const index = place.line.findIndex((entry) => samePosition(entry.fen, fen))
            if (index >= 0) {
                return boardPath({...place, index})
            }
        }
    }
    return null
}

// Whether the board shows something else than a main line.
export function isOffVariant(place) {
    return place.outside !== undefined || place.mistake !== null || place.explored.length > 0
}

export function canStepBack(place) {
    return place.explored.length > 0 || place.index > 0
}

export function canStepForward(place) {
    return place.explored.length === 0 && place.index < place.line.length - 1
}

export function stepBack(place) {
    if (place.explored.length > 0) {
        return {...place, explored: place.explored.slice(0, -1)}
    }
    return {...place, index: Math.max(place.index - 1, 0)}
}

export function stepForward(place) {
    return canStepForward(place) ? {...place, index: place.index + 1} : place
}

export function goTo(place, index) {
    return {...place, index, explored: []}
}

// Plays a legal move `{uci, san, fen}` from the current position.
export function play(place, move) {
    const next = place.line[place.index + 1]
    if (canStepForward(place) && next.move.uci === move.uci) {
        return stepForward(place)
    }
    return {...place, explored: [...place.explored, position(move)]}
}

// Back to the main line, to the position where it was left.
export function returnToVariant(repertoire, place) {
    if (place.outside !== undefined) {
        return returnToVariant(repertoire, place.outside.origin)
    }
    const variant = findVariant(repertoire, place.variantId)
    if (variant === null || place.mistake === null) {
        return {...place, explored: []}
    }
    // A mistake's line leaves the main line after the position in which it is played.
    const left = Math.min(place.index, variant.mistakes[place.mistake].ply)
    return variantPlace(repertoire, variant, left)
}

// The position of a main line that equals `fen`, in the preferred variant if it has one.
export function findOnMainLines(repertoire, fen, preferredId = null) {
    const preferred = findVariant(repertoire, preferredId)
    const variants = preferred === null ? repertoire.variants : [preferred, ...repertoire.variants]
    for (const variant of variants) {
        const index = mainLine(repertoire, variant)
            .findIndex((entry) => samePosition(entry.fen, fen))
        if (index >= 0) {
            return {variant, index}
        }
    }
    return null
}

// The place in a newly built repertoire that corresponds to `previous`: the same
// position where it still exists.
export function restorePlace(previous, repertoire) {
    // A line from outside stays on the board; only the way back follows the repertoire.
    if (previous.outside !== undefined) {
        const origin = restorePlace(previous.outside.origin, repertoire)
        return {...previous, variantId: origin.variantId, outside: {...previous.outside, origin}}
    }
    const base = previous.line[previous.index]
    // A position that was shown by itself stays so while no main line reaches it.
    if (previous.variantId === null && findOnMainLines(repertoire, base.fen) === null) {
        return previous
    }
    const variant = findVariant(repertoire, previous.variantId) ?? repertoire.variants[0]
    if (variant === undefined) {
        return positionPlace(repertoire.start_fen, openingPath(repertoire))
    }
    if (previous.mistake !== null) {
        const shown = previous.line.slice(0, previous.index + 1)
        for (let number = 0; number < variant.mistakes.length; number += 1) {
            const place = mistakePlace(repertoire, variant, number)
            if (shown.every((entry, ply) => samePosition(entry.fen, place.line[ply]?.fen ?? ""))) {
                return {...place, index: previous.index, explored: previous.explored}
            }
        }
    }
    const found = findOnMainLines(repertoire, base.fen, variant.id)
    if (found !== null) {
        return {
            ...variantPlace(repertoire, found.variant, found.index),
            explored: previous.explored,
        }
    }
    return variantPlace(repertoire, variant, previous.index)
}

// A line from outside the repertoire, with the way back to what was shown before.
function outsidePlace(previous, {fen, moves, path, index}, shown) {
    // From one line from outside to the next, the way back stays the same.
    const origin = previous.outside?.origin ?? previous
    return {
        variantId: origin.variantId,
        mistake: null,
        line: [{fen, move: null}, ...moves.map(position)],
        path,
        index,
        explored: [],
        outside: {...shown, origin},
    }
}

function openingPath(repertoire) {
    return repertoire.opening_moves.map((move) => move.uci)
}

function mainLine(repertoire, variant) {
    return [{fen: repertoire.start_fen, move: null}, ...variant.moves.map(position)]
}

function position(move) {
    return {fen: move.fen, move: {uci: move.uci, san: move.san}}
}
