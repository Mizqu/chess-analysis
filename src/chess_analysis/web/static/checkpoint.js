// The checkpoint of a board: records the moves played from the shown position as a
// saved line, until the game ends, a move is taken back, the board goes another way,
// the user ends the recording or the board turns to something else. Only taking a
// move back removes it from the line.
//
// Taking back is showing a position on the way to the one shown before. A control
// that does so and keeps the line calls `end()` before it turns the board. `keeping`
// are the names of the board's controls that do, which the card tells the user.
//
// What the board shows is `{context, subject, path, canMove}`: the context of the
// lines (`{opening_id}` or `{game_id}`), a name of what the board is about (a
// variant, a game, an exercise) whose change ends a recording, the UCI moves from
// the initial position to the shown one (null when unknown), and whether a move can
// be played from it.

import {formatMoveCount} from "./formatting.js"
import {button, element} from "./rendering.js"

export function createCheckpoint(container, {store, keeping}) {
    const keeps = keeping.length === 1
        ? `${keeping[0]} kończy je i zachowuje linię.`
        : `${keeping.join(" i ")} kończą je i zachowują linię.`
    let board = null
    // The latest recording, `{context, subject, path, moves, line, running}`: `path`
    // leads to the checkpoint and `moves` follow it. Null before the first one.
    let latest = null

    const start = button("checkpoint-start primary", "Checkpoint", begin)
    const stop = button("checkpoint-stop", "Zakończ", () => {
        end()
        // The button gives way to the one that starts the next recording.
        start.focus()
    })
    const status = element("p", "checkpoint-status")
    status.setAttribute("role", "status")
    const hint = element("p", "muted")
    const failure = element("span", "")
    const retry = button("", "Spróbuj ponownie", () => latest.line.save(latest.moves))
    const problem = element("p", "error", failure, " ", retry)
    problem.setAttribute("role", "alert")
    container.append(element("div", "actions", start, stop, status), hint, problem)

    function begin() {
        latest = {
            context: board.context,
            subject: board.subject,
            path: board.path,
            moves: [],
            line: store.record(board.context, board.path),
            running: true,
        }
        render()
        stop.focus()
    }

    function end() {
        if (latest?.running) {
            latest.running = false
            render()
        }
    }

    function keep(moves) {
        latest.moves = moves
        latest.line.save(moves)
    }

    // Takes what the board shows now into the running recording.
    function follow(next) {
        if (next.subject !== latest.subject || next.path === null) {
            end()
            return
        }
        const recorded = [...latest.path, ...latest.moves]
        let common = 0
        while (common < recorded.length && recorded[common] === next.path[common]) {
            common += 1
        }
        if (common === recorded.length) {
            if (next.path.length > recorded.length) {
                keep(next.path.slice(latest.path.length))
            }
            return
        }
        // The board left the recorded way. It took moves back if it shows a position
        // on that way, and those moves leave the line. Another way takes none back.
        if (common === next.path.length) {
            keep(latest.moves.slice(0, Math.max(common - latest.path.length, 0)))
        }
        end()
    }

    function outcome() {
        const {line, moves} = latest
        if (line.removed) {
            return "Linia została usunięta."
        }
        if (moves.length === 0) {
            return "Nagrywanie zakończone. Linia bez ruchów nie jest zapisywana."
        }
        const reason = line.gameOver ? "Partia się skończyła (mat, pat lub remis). " : ""
        return `${reason}Nagrywanie zakończone. Linia: ${formatMoveCount(moves.length)}.`
    }

    function render() {
        const running = latest?.running ?? false
        start.hidden = running
        start.disabled = board === null || board.path === null || !board.canMove
        stop.hidden = !running
        status.classList.toggle("recording", running)
        if (running) {
            status.textContent = `Nagrywanie: ${formatMoveCount(latest.moves.length)}`
            hint.textContent = "Każdy ruch zapisuje się od razu. Cofnięcie (Wstecz, "
                + "strzałka w lewo, wcześniejszy ruch na liście) kończy nagrywanie i usuwa "
                + `cofnięte ruchy. ${keeps}`
        } else {
            status.textContent = latest === null ? "" : outcome()
            hint.textContent = board?.path === null
                ? "Stąd nie można nagrywać: nieznana jest droga do tej pozycji od początku partii."
                : "Zapisze linię, którą zagrasz od tej pozycji."
        }
        const reason = latest?.line.removed ? null : latest?.line.failure ?? null
        problem.hidden = reason === null
        failure.textContent = reason === null ? "" : `Nie udało się zapisać linii: ${reason}`
    }

    store.subscribe(() => {
        // The line may have reached the end of a game, or been deleted.
        if (latest?.running && (latest.line.gameOver || latest.line.removed)) {
            if (latest.line.gameOver) {
                latest.moves = latest.moves.slice(0, latest.line.length)
            }
            latest.running = false
        }
        render()
    })
    // Another section of the page took the board off the screen. The listener of the
    // sections, added before this one, has changed what is shown by now.
    window.addEventListener("hashchange", () => {
        if (!container.checkVisibility()) {
            end()
        }
    })
    render()

    return {
        // Shows the checkpoint of what the board shows now, recording its new moves.
        show(next) {
            if (latest?.running) {
                follow(next)
            } else if (latest !== null
                && JSON.stringify(next.context) !== JSON.stringify(latest.context)) {
                latest = null
            }
            board = next
            render()
        },

        // The board turns to something else, or goes back without taking moves back:
        // the line keeps the moves it has.
        end,
    }
}
