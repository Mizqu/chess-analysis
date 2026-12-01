// Where the user is: a position of a variant's main line, of a line that punishes
// a mistake, of a game, of a line shown from outside them (one of Claude's, a saved
// one or one that answers a move of a game), or of moves tried from any of them.
//
// A place holds the `line` that is followed, the `index` of a position in it and
// the moves `explored` from that position. `lead` is the way to the first position
// of the line, as `pathOf` gives it. `variantId` is null while no variant is shown
// and `mistake` is the number of the shown mistake, or null on a main line. A place
// on a line from outside also holds `outside`: its `title` and `caption`, what its
// first position is (`start`, in the genitive) and its `origin`, the place that was
// left for it.

import {INITIAL_FEN, positionKey, samePosition} from "./formatting.js"

// A position by itself, outside any variant, with the way to it where one is known.
export function positionPlace(fen, lead = {start: fen, moves: []}) {
    return {
        variantId: null,
        mistake: null,
        line: [{fen, move: null}],
        lead,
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

// A game, shown before its first move: `moves` `{uci, san, fen}` from the initial
// position.
export function gamePlace(moves) {
    return {
        variantId: null,
        mistake: null,
        line: [{fen: INITIAL_FEN, move: null}, ...moves.map(position)],
        lead: fromInitialPosition([]),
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
// `known` is what `leadTo` searches besides the places on the way here.
export function claudePlace(previous, {fen, moves, caption}, known) {
    const places = [previous, previous.outside?.origin ?? previous]
    const lead = leadTo(fen, {...known, places})
    const shown = {title: "Linia Claude'a", caption, start: "początku linii Claude'a"}
    return outsidePlace(previous, {fen, moves, lead, index: 1}, shown)
}

// Follows a line that answers a move of a game, with its first move played. `path`
// are the UCI moves from the initial position to the position `fen`.
export function replyPlace(previous, {path, fen, moves, title, caption}) {
    const shown = {title, caption, start: "pozycji po ruchu przeciwnika"}
    const lead = fromInitialPosition(path)
    return outsidePlace(previous, {fen, moves, lead, index: 1}, shown)
}

// Shows the checkpoint of a saved line, to step through the line from there.
export function savedLinePlace(previous, {path, fen, moves, name}) {
    const shown = {title: "Zapisana linia", caption: name, start: "pozycji checkpointu"}
    const lead = fromInitialPosition(path.map((move) => move.uci))
    return outsidePlace(previous, {fen, moves, lead, index: 0}, shown)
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
    const {start, moves} = pathOf(place)
    return start === null ? moves : null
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

// Whether the board shows something else than a main line or a game.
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

// Back to the main line or the game, to the position where it was left. A game needs
// no repertoire: it is given as null.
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
        return positionPlace(repertoire.start_fen, openingLead(repertoire))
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

// The place `previous` as `repertoire` holds it now, with the same position and the
// same way to it, or null when the repertoire no longer has them. A line from outside
// and a position by itself do not depend on the repertoire.
export function placeIn(previous, repertoire) {
    const alone = previous.variantId === null && previous.outside === undefined
    if (alone) {
        return previous
    }
    const restored = restorePlace(previous, repertoire)
    if (previous.outside !== undefined) {
        return restored
    }
    const same = restored.variantId === previous.variantId
        && (restored.mistake === null) === (previous.mistake === null)
        && JSON.stringify(pathOf(restored)) === JSON.stringify(pathOf(previous))
    return same ? restored : null
}

// The way, as `pathOf` gives it, to the position `fen`. From the initial position
// where that is known: as the board has shown it (`shownPaths`, position key -> UCI
// moves), through one of the `places`, or along a line of `repertoire`, which may be
// null. Else from where the line of one of the places starts, else none, so that the
// position stands by itself.
export function leadTo(fen, {places = [], shownPaths, repertoire}) {
    if (shownPaths.has(positionKey(fen))) {
        return fromInitialPosition(shownPaths.get(positionKey(fen)))
    }
    if (samePosition(fen, INITIAL_FEN)) {
        return fromInitialPosition([])
    }
    const through = places.map((place) => leadThrough(place, fen)).filter((lead) => lead !== null)
    const complete = through.find((lead) => lead.start === null)
    if (complete !== undefined) {
        return complete
    }
    const path = repertoire === null ? null : repertoirePath(repertoire, fen)
    if (path !== null) {
        return fromInitialPosition(path)
    }
    return through[0] ?? {start: fen, moves: []}
}

// The way to the position `fen` through the positions of a place, or null.
function leadThrough(place, fen) {
    const matches = (entry) => samePosition(entry.fen, fen)
    // The followed line as far as the board, the tried moves, and then the rest of
    // the line, which is not on the way to the board.
    const walked = place.line.slice(0, place.index + 1).findIndex(matches)
    if (walked >= 0) {
        return pathOf({...place, index: walked, explored: []})
    }
    const tried = place.explored.findIndex(matches)
    if (tried >= 0) {
        return pathOf({...place, explored: place.explored.slice(0, tried + 1)})
    }
    const further = place.line.findIndex(matches)
    return further >= 0 ? pathOf({...place, index: further, explored: []}) : null
}

// A line from outside the repertoire, with the way back to what was shown before.
function outsidePlace(previous, {fen, moves, lead, index}, shown) {
    // From one line from outside to the next, the way back stays the same.
    const origin = previous.outside?.origin ?? previous
    return {
        variantId: origin.variantId,
        mistake: null,
        line: [{fen, move: null}, ...moves.map(position)],
        lead,
        index,
        explored: [],
        outside: {...shown, origin},
    }
}

function fromInitialPosition(moves) {
    return {start: null, moves}
}

function openingLead(repertoire) {
    return fromInitialPosition(repertoire.opening_moves.map((move) => move.uci))
}

function mainLine(repertoire, variant) {
    return [{fen: repertoire.start_fen, move: null}, ...variant.moves.map(position)]
}

function position(move) {
    return {fen: move.fen, move: {uci: move.uci, san: move.san}}
}
