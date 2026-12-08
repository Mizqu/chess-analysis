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
const ACCURACY = new Intl.NumberFormat("pl-PL", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
})
// A date without a time is read as midnight UTC, so it is written in UTC too.
const DATE = new Intl.DateTimeFormat("pl-PL", {dateStyle: "medium", timeZone: "UTC"})
// The calendar date of an instant where the user is.
const LOCAL_DATE = new Intl.DateTimeFormat("pl-PL", {dateStyle: "medium"})

// "1 ruch", "3 ruchy", "5 ruchów".
const PLURALS = new Intl.PluralRules("pl-PL")
const MOVE_FORMS = {one: "ruch", few: "ruchy", many: "ruchów"}

export function formatMoveCount(count) {
    return `${formatCount(count)} ${MOVE_FORMS[PLURALS.select(count)]}`
}

// "1 partia", "3 partie", "5 partii".
const GAME_FORMS = {one: "partia", few: "partie", many: "partii"}

export function formatGameCount(count) {
    return `${formatCount(count)} ${GAME_FORMS[PLURALS.select(count)]}`
}

export function formatShare(share) {
    return PERCENT.format(share)
}

export function formatCount(count) {
    return COUNT.format(count)
}

// An accuracy from 0 to 100, as "84,3"; nothing for a side that has none.
export function formatAccuracy(accuracy) {
    return accuracy === null || accuracy === undefined ? "" : ACCURACY.format(accuracy)
}

// A date written as "2026-11-28".
export function formatDate(date) {
    return DATE.format(new Date(date))
}

// The local date of a time written as "2026-11-28T23:30:00Z", or given in
// milliseconds since 1970.
export function formatLocalDate(timestamp) {
    return LOCAL_DATE.format(new Date(timestamp))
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

// A FEN without its move counters: positions with the same key are the same position.
export function positionKey(fen) {
    return fen.split(" ").slice(0, 4).join(" ")
}

export function samePosition(first, second) {
    return positionKey(first) === positionKey(second)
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
