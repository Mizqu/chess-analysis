// Practising a variant on a board of its own: the user plays their moves of the
// main line and the server judges them. The page learns a move only when it has
// been played, or as a hint after two mistakes.

import {requestJson} from "./api.js"
import {createBoard} from "./board.js"
import {INITIAL_FEN, formatLine, numberedMove} from "./formatting.js"

// The `section` replaces the `study` part of the page while practising. `savedLines`
// records the moves that the exercise accepts. `onProgress(openingId, variantId,
// progress)` receives what was saved about a finished session.
export function createPracticeView(section, {study, savedLines, onProgress}) {
    const part = (name) => section.querySelector(`[data-${name}]`)
    const variantName = part("variant")
    const status = part("status")
    const moves = part("moves")
    const repeat = part("repeat")
    const draw = part("draw")
    // Made when the section is first shown: a hidden board has no size.
    let board = null
    // The opening and the variant asked for last; a null variant is drawn.
    let asked = null
    // The latest state of the session from the server; null while there is none.
    let session = null
    // Whether an answer of the server is awaited.
    let waiting = false
    // Why the latest request failed.
    let failure = null
    // Only the answer to the latest request is shown.
    let latest = 0

    function message() {
        if (failure !== null) {
            return {text: failure, kind: "error"}
        }
        if (session === null) {
            return {text: "Wczytywanie ćwiczenia…", kind: "muted"}
        }
        if (session.finished) {
            const end = "Koniec: to jest pozycja docelowa wariantu. "
                + `Błędy: ${session.mistakes}.`
            return session.progress_error === null
                ? {text: end, kind: "target"}
                : {text: `${end} ${session.progress_error}`, kind: "error"}
        }
        if (session.hint !== null) {
            const right = numberedMove(session.fen, session.hint.san)
            return {
                text: `To nie jest ruch z repertuaru. Właściwy ruch: ${right} `
                    + "(podświetlony na szachownicy).",
                kind: "error",
            }
        }
        if (session.correct === false) {
            return {text: "To nie jest ruch z repertuaru. Spróbuj jeszcze raz.", kind: "error"}
        }
        // It is the user's turn, so the latest move is the opponent's.
        const before = session.moves.at(-2)?.fen ?? INITIAL_FEN
        const reply = numberedMove(before, session.moves.at(-1).san)
        const praise = session.correct ? "Dobrze. " : ""
        return {text: `${praise}Przeciwnik zagrał ${reply}. Twój ruch.`, kind: ""}
    }

    function render() {
        const {text, kind} = message()
        status.className = kind
        status.textContent = text
        variantName.textContent = session?.variant_name ?? ""
        moves.textContent = session === null
            ? ""
            : formatLine(INITIAL_FEN, session.moves.map((move) => move.san))
        repeat.disabled = waiting || (session === null && asked.variantId === null)
        draw.disabled = waiting
        if (session !== null) {
            board.show(session.color, session.fen)
            showSavedLines()
        }
        board.highlight(session?.hint?.uci ?? null)
    }

    function showSavedLines() {
        savedLines.show({
            context: {opening_id: asked.openingId},
            subject: session.session_id,
            path: session.moves.map((move) => move.uci),
            canMove: !session.finished,
            // The lines of the opening may hold the moves that are being practised.
            concealed: !session.finished,
        })
    }

    async function ask(url, body) {
        latest += 1
        const request = latest
        waiting = true
        failure = null
        render()
        let answer = null
        let refusal = null
        try {
            answer = await requestJson(url, {method: "POST", body})
        } catch (error) {
            refusal = error.message
        }
        // A run is saved whether or not the user still looks at it.
        if (answer !== null && answer.progress !== null) {
            onProgress(answer.opening_id, answer.variant_id, answer.progress)
        }
        // The user may have started another session, or left, meanwhile.
        if (request !== latest) {
            return
        }
        waiting = false
        failure = refusal
        session = answer ?? session
        render()
        // The end of the exercise ends a recording, with the last moves in it.
        if (answer?.finished) {
            savedLines.end()
        }
        // Takes a wrong move back: the position of the session did not change.
        board.restore()
    }

    function start(openingId, variantId) {
        study.hidden = true
        section.hidden = false
        board ??= createBoard(part("board"), {
            legalMoves: () => (waiting || session === null ? [] : session.legal_moves),
            onMove: play,
        })
        asked = {openingId, variantId}
        savedLines.end()
        session = null
        ask("/api/practice/sessions", {opening_id: openingId, variant_id: variantId})
    }

    function play(move) {
        // A promotion can be chosen after the question lost its point.
        if (waiting || session === null) {
            board.restore()
            return
        }
        ask(`/api/practice/sessions/${session.session_id}/moves`, {move: move.uci})
    }

    // Leaves the exercise for the study page.
    function close() {
        latest += 1
        waiting = false
        savedLines.end()
        session = null
        section.hidden = true
        study.hidden = false
    }

    repeat.addEventListener("click",
        () => start(asked.openingId, session?.variant_id ?? asked.variantId))
    draw.addEventListener("click", () => start(asked.openingId, null))
    part("close").addEventListener("click", close)

    return {
        start,
        close,
        // Whether the practice section is shown.
        active: () => !section.hidden,
    }
}
