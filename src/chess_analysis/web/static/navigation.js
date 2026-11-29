// Where the user is: a position of a variant's main line, of a line that punishes
// a mistake, of a line that Claude shows, or of moves tried from any of them.
//
// A place holds the `line` that is followed, the `index` of a position in it and
// the moves `explored` from that position. `lead` is the way to the first position
// of the line, as `pathOf` gives it. `variantId` is null while no variant is shown
// and `mistake` is the number of the shown mistake, or null on a main line. A place
// on a line of Claude's also holds `claude`: the line's `caption` and its `origin`,
// the place that was left for it.

import {samePosition} from "./formatting.js"

// A position by itself, outside any variant. `moves`, in UCI from the initial
// position, lead to it; without them the way is not known.
export function positionPlace(fen, moves = null) {
    return {
        variantId: null,
        mistake: null,
        line: [{fen, move: null}],
        lead: moves === null ? {start: fen, moves: []} : {start: null, moves},
        index: 0,
        explored: [],
    }
}

// The way to the position of the board: UCI `moves` from the position `start`, a
// FEN, or from the initial position when `start` is null.
export function pathOf(place) {
    const followed = [...place.line.slice(1, place.index + 1), ...place.explored]
    return {
        start: place.lead.start,
        moves: [...place.lead.moves, ...followed.map((entry) => entry.move.uci)],
    }
}

export function variantPlace(repertoire, variant, index = 0) {
    const line = mainLine(repertoire, variant)
    return {
        variantId: variant.id,
        mistake: null,
        line,
        lead: openingLead(repertoire),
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
        lead: openingLead(repertoire),
        index: mistake.ply + 1,
        explored: [],
    }
}

// Follows a line `{fen, moves, caption}` of Claude's, with its first move played.
// `repertoire` is that of the shown opening, or null.
export function claudePlace(previous, {fen, moves, caption}, repertoire) {
    // From one line of Claude's to the next, the way back stays the same.
    const origin = previous.claude?.origin ?? previous
    return {
        variantId: origin.variantId,
        mistake: null,
        line: [{fen, move: null}, ...moves.map(position)],
        lead: leadTo(fen, [previous, origin], repertoire),
        index: 1,
        explored: [],
        claude: {caption, origin},
    }
}

export function findVariant(repertoire, variantId) {
    return repertoire?.variants.find((variant) => variant.id === variantId) ?? null
}

// The position of the board: `{fen, move}`, with the move that led to it.
export function currentPosition(place) {
    return place.explored.at(-1) ?? place.line[place.index]
}

// Whether the board shows something else than a main line.
export function isOffVariant(place) {
    return place.claude !== undefined || place.mistake !== null || place.explored.length > 0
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
    if (place.claude !== undefined) {
        return returnToVariant(repertoire, place.claude.origin)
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
    // A line of Claude's stays on the board; only the way back follows the repertoire.
    if (previous.claude !== undefined) {
        const origin = restorePlace(previous.claude.origin, repertoire)
        return {...previous, variantId: origin.variantId, claude: {...previous.claude, origin}}
    }
    const base = previous.line[previous.index]
    // A position that was shown by itself stays so while no main line reaches it.
    if (previous.variantId === null && findOnMainLines(repertoire, base.fen) === null) {
        return previous
    }
    const variant = findVariant(repertoire, previous.variantId) ?? repertoire.variants[0]
    if (variant === undefined) {
        return positionPlace(repertoire.start_fen, openingLead(repertoire).moves)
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

function openingLead(repertoire) {
    return {start: null, moves: repertoire.opening_moves.map((move) => move.uci)}
}

// The way to the position `fen`: through one of the `places`, else along a main
// line of `repertoire`, else none, so that the position stands by itself.
function leadTo(fen, places, repertoire) {
    const matches = (entry) => samePosition(entry.fen, fen)
    for (const place of places) {
        // The followed line as far as the board, the tried moves, and then the rest
        // of the line, which is not on the way to the board.
        const walked = place.line.slice(0, place.index + 1).findIndex(matches)
        if (walked >= 0) {
            return pathOf({...place, index: walked, explored: []})
        }
        const tried = place.explored.findIndex(matches)
        if (tried >= 0) {
            return pathOf({...place, explored: place.explored.slice(0, tried + 1)})
        }
        const further = place.line.findIndex(matches)
        if (further >= 0) {
            return pathOf({...place, index: further, explored: []})
        }
    }
    const found = repertoire === null ? null : findOnMainLines(repertoire, fen)
    return found === null
        ? {start: fen, moves: []}
        : pathOf(variantPlace(repertoire, found.variant, found.index))
}

function mainLine(repertoire, variant) {
    return [{fen: repertoire.start_fen, move: null}, ...variant.moves.map(position)]
}

function position(move) {
    return {fen: move.fen, move: {uci: move.uci, san: move.san}}
}
