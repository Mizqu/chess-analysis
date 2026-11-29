// Text for positions, moves and numbers.

export const INITIAL_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

const PERCENT = new Intl.NumberFormat("pl-PL", {style: "percent", maximumFractionDigits: 1})
const COUNT = new Intl.NumberFormat("pl-PL")
const PAWNS = new Intl.NumberFormat("pl-PL", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
})
const SHORT_PAWNS = new Intl.NumberFormat("pl-PL", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
    signDisplay: "exceptZero",
})
// A date without a time is read as midnight UTC, so it is written in UTC too.
const DATE = new Intl.DateTimeFormat("pl-PL", {dateStyle: "medium", timeZone: "UTC"})

export function formatShare(share) {
    return PERCENT.format(share)
}

export function formatCount(count) {
    return COUNT.format(count)
}

// A date written as "2026-11-28".
export function formatDate(date) {
    return DATE.format(new Date(date))
}

// An evaluation from White's point of view: pawns, or the moves to mate.
export function formatEvaluation({cp, mate}) {
    if (mate === null) {
        return PAWNS.format(cp / 100)
    }
    return `${mate < 0 ? "-" : "+"}M${Math.abs(mate)}`
}

// As `formatEvaluation`, as short as chess.com writes it on its bar: "+0,8", "-M2".
export function formatBarEvaluation({cp, mate}) {
    if (mate === null) {
        return SHORT_PAWNS.format(cp / 100)
    }
    return `${mate < 0 ? "-" : ""}M${Math.abs(mate)}`
}

// A result as in PGN, with a draw written as it is read.
export function formatResult(result) {
    return result === "1/2-1/2" ? "½-½" : result
}

export function sideToMove(fen) {
    return fen.split(" ")[1] === "w" ? "white" : "black"
}

// Positions that differ only in their move counters are the same position.
export function samePosition(first, second) {
    const placement = (fen) => fen.split(" ").slice(0, 4).join(" ")
    return placement(first) === placement(second)
}

// A move with its number, as played from the position `fen`: "3.Nf3" or "3...a6".
export function numberedMove(fen, san) {
    const number = fen.split(" ")[5]
    return `${number}${sideToMove(fen) === "white" ? "." : "..."}${san}`
}

// Moves played one after another from `fen`, numbered where White moves.
export function formatLine(fen, sans) {
    let number = Number(fen.split(" ")[5])
    let white = sideToMove(fen) === "white"
    return sans.map((san, index) => {
        let text = san
        if (white) {
            text = `${number}.${san}`
        } else if (index === 0) {
            text = `${number}...${san}`
        }
        if (!white) {
            number += 1
        }
        white = !white
        return text
    }).join(" ")
}
