// Practising a variant on a board of its own: the user plays their moves of the
// main line and the server judges them. The page learns a move only when it has
// been played, or as a hint after two mistakes. The engine stays out of sight until
// the exercise is over; then its moves can be walked through with the analysis and
// their categories.

import {createAnalysedBoard} from "./analysed_board.js"
import {requestJson} from "./api.js"
import {INITIAL_FEN, formatLine, numberedMove} from "./formatting.js"
import {categoryLegend, createMoveMarks} from "./move_categories.js"
import {button, element} from "./rendering.js"

// The `section` replaces the `study` part of the page while practising, `settings`
// are those of engine_settings.js, `categories` is a memory of move_categories.js,
// `positionGames(section)` makes a card of position_games.js, and `savedLines`
// records the moves that the exercise accepts.
// `onProgress(openingId, variantId, progress)` receives what was saved about a
// finished session.
export function createPracticeView(
    section, {study, settings, categories, positionGames, savedLines, onProgress}) {
    const part = (name) => section.querySelector(`[data-${name}]`)
    const variantName = part("variant")
    const status = part("status")
    const moves = part("moves")
    const repeat = part("repeat")
    const draw = part("draw")
    const walk = part("walk")
    const legend = part("legend")
    legend.append(categoryLegend())
    const mark = createMoveMarks(moves, categories)
    // The user's games would give the moves away, so it waits for the end.
    const games = positionGames(part("position-games"))
    // Control of the walk -> the number of moves on the board after it, which may
    // lie outside the exercise.
    const steps = {
        first: () => 0,
        back: (shown) => shown - 1,
        forward: (shown) => shown + 1,
        last: () => session.moves.length,
    }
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
    // How many moves of a finished exercise are on the board; null shows them all.
    let walked = null

    function shownMoves() {
        return walked ?? session.moves.length
    }

    // The number of moves on the board after the control `name`, within the exercise.
    function movesAfter(name) {
        return Math.min(Math.max(steps[name](shownMoves()), 0), session.moves.length)
    }

    function goTo(count) {
        walked = count
        render()
    }

    function message() {
        if (failure !== null) {
            return {text: failure, kind: "error"}
        }
        if (session === null) {
            return {text: "Wczytywanie ćwiczenia…", kind: "muted"}
        }
        if (session.finished) {
            const where = shownMoves() === session.moves.length
                ? "to jest pozycja docelowa wariantu"
                : "przeglądasz ruchy ćwiczenia"
            const end = `Koniec: ${where}. Błędy: ${session.mistakes}.`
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
        repeat.disabled = waiting || (session === null && asked.variantId === null)
        draw.disabled = waiting
        const finished = session?.finished ?? false
        walk.hidden = !finished
        legend.hidden = !finished
        if (!finished) {
            games.conceal()
        }
        if (session === null) {
            moves.replaceChildren()
            board.conceal()
        } else if (finished) {
            showWalked()
        } else {
            moves.textContent = formatLine(INITIAL_FEN, session.moves.map((move) => move.san))
            // Without a path: nothing of the engine shows during the exercise.
            board.show(session.color, session.fen, null)
        }
        if (session !== null) {
            showSavedLines()
        }
        board.highlight(session?.hint?.uci ?? null)
    }

    // The way to the position after `count` moves of the exercise.
    function pathAfter(count) {
        return {start: null, moves: session.moves.slice(0, count).map((move) => move.uci)}
    }

    // The position of the walk with its analysis, and the moves with it marked.
    function showWalked() {
        const shown = shownMoves()
        const fen = session.moves[shown - 1]?.fen ?? INITIAL_FEN
        board.show(session.color, fen, pathAfter(shown))
        games.show({fen, color: session.color})
        for (const control of walk.querySelectorAll("[data-step]")) {
            control.disabled = movesAfter(control.dataset.step) === shown
        }
        moves.replaceChildren(element("span", "walked-moves",
            ...session.moves.map((move, index) => {
                const before = session.moves[index - 1]?.fen ?? INITIAL_FEN
                const numbered = numberedMove(before, move.san)
                // Black's move stands after White's, without the number.
                const label = index % 2 === 0 ? numbered : move.san
                const choice = button("", label, () => goTo(index + 1))
                mark(choice, pathAfter(index + 1), numbered)
                if (index + 1 === shown) {
                    choice.setAttribute("aria-current", "step")
                }
                return choice
            })))
    }

    function showSavedLines() {
        const shown = shownMoves()
        savedLines.show({
            context: {opening_id: asked.openingId},
            subject: session.session_id,
            path: session.moves.slice(0, shown).map((move) => move.uci),
            // The user plays the exercise; after its end the walk goes forward.
            canMove: !session.finished || shown < session.moves.length,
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
        board ??= createAnalysedBoard({
            row: section.querySelector(".board-row"),
            panel: part("analysis"),
            settings,
            categories,
            legalMoves: () => (waiting || session === null ? [] : session.legal_moves),
            onMove: play,
        })
        asked = {openingId, variantId}
        savedLines.end()
        session = null
        walked = null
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
        board.conceal()
        games.conceal()
        section.hidden = true
        study.hidden = false
    }

    repeat.addEventListener("click",
        () => start(asked.openingId, session?.variant_id ?? asked.variantId))
    draw.addEventListener("click", () => start(asked.openingId, null))
    for (const control of walk.querySelectorAll("[data-step]")) {
        control.addEventListener("click", () => {
            // Going to the start takes no move back: a recording keeps its moves.
            if (control.dataset.step === "first") {
                savedLines.end()
            }
            goTo(movesAfter(control.dataset.step))
        })
    }
    part("close").addEventListener("click", close)

    return {
        start,
        close,

        // Moves through a finished exercise as the control `name` does, "back" or
        // "forward". Returns false while there is nothing to walk through.
        step(name) {
            if (!session?.finished) {
                return false
            }
            goTo(movesAfter(name))
            return true
        },

        // Whether the practice section is shown.
        active: () => !section.hidden,
    }
}
