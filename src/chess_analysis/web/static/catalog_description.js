// A catalog description as the page shows it: its state, its motifs and its strong
// and weak pieces. The texts, Claude's and the user's, are shown as they were
// written and are never read as HTML.
//
// A description `{motifs, pieces, state, outdated}` is as the server gives it, its
// pieces `{square, kind, note}`. `fen` is the catalog position of the variant; the
// squares of an outdated description do not belong to it.

import {KINDS, kindSign, piecesOf} from "./piece_marks.js"
import {element} from "./rendering.js"

const STATES = {generated: "wygenerowany", edited: "zmieniony", approved: "zatwierdzony"}

// The piece on `square`, by name where `names`, of `piecesOf`, has one.
export function pieceTitle(square, names) {
    const name = names.get(square)
    return name === undefined ? `figura na ${square}` : `${name} ${square}`
}

function namesIn(fen, description) {
    return description.outdated ? new Map() : piecesOf(fen)
}

// The marks of piece_marks.js for the description: none once it is outdated.
export function descriptionMarks(fen, description) {
    if (description === null || description.outdated) {
        return []
    }
    const names = namesIn(fen, description)
    return description.pieces.map(({square, kind, note}) => {
        const title = `${pieceTitle(square, names)}: ${KINDS[kind].name}`
        return {square, kind, label: note === "" ? title : `${title}. ${note}`}
    })
}

// The elements that show the description, or that there is none.
export function descriptionParts(fen, description) {
    if (description === null) {
        return [element("p", "muted", "Brak opisu.")]
    }
    const state = element("p", "description-state",
        element("span", `badge description-${description.state}`, STATES[description.state]))
    const parts = [state]
    if (description.outdated) {
        state.append(" ", element("span", "badge outdated", "dotyczy poprzedniej pozycji"))
        parts.push(element("p", "notice",
            "Pozycja katalogowa zmieniła się po przebudowie, więc figury nie są rysowane. "
            + "Wygeneruj opis od nowa."))
    }
    if (description.motifs.length > 0) {
        parts.push(element("h4", "", "Motywy"), element("ul", "motifs",
            ...description.motifs.map((motif) => element("li", "claude-text", motif))))
    }
    const names = namesIn(fen, description)
    for (const [kind, {heading}] of Object.entries(KINDS)) {
        const pieces = description.pieces.filter((piece) => piece.kind === kind)
        if (pieces.length === 0) {
            continue
        }
        parts.push(element("h4", "", heading), element("ul", "marked-pieces",
            ...pieces.map(({square, note}) => {
                const text = element("div", "",
                    element("strong", "", pieceTitle(square, names)))
                if (note !== "") {
                    text.append(element("p", "claude-text", note))
                }
                return element("li", "", kindSign(kind), text)
            })))
    }
    if (description.motifs.length === 0 && description.pieces.length === 0) {
        parts.push(element("p", "muted", "Opis nie ma motywów ani figur."))
    }
    return parts
}
