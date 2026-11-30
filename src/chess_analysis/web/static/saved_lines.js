// The saved lines beside a board: its checkpoint, and the lines of the shown context,
// which can be opened, renamed, annotated, starred and deleted.

import {createCheckpoint} from "./checkpoint.js"
import {formatLine, formatLocalDate, formatMoveCount} from "./formatting.js"
import {button, element} from "./rendering.js"

// Fills `section`. `onOpen(line)` shows a saved line on a board: `path`, `fen`,
// `moves` and `name` as the server gives them. `keeping` names the controls of the
// board that end a recording and keep its moves, see checkpoint.js.
export function createSavedLines(section, {store, onOpen, keeping = ["Początek"]}) {
    const recorder = element("div", "checkpoint")
    const summary = element("summary", "",
        "Pokaż zapisane linie (mogą zdradzić ruchy ćwiczenia)")
    const note = element("p", "muted")
    const list = element("ul", "saved-line-list")
    const disclosure = element("details", "saved-line-disclosure", summary, note, list)
    section.append(recorder, disclosure)
    const checkpoint = createCheckpoint(recorder, {store, keeping})
    // The context whose lines are listed.
    let context = null
    let concealed = null
    // Only the answer to the latest request for the lines is shown.
    let latest = 0
    // Line id -> its entry, kept so that a list that changes leaves the open forms be.
    const entries = new Map()

    // Opening a line turns the board to it.
    function open(line) {
        checkpoint.end()
        onOpen(line)
    }

    async function load() {
        latest += 1
        const request = latest
        let lines = null
        let reason = null
        try {
            lines = await store.list(context)
        } catch (error) {
            reason = `Nie udało się wczytać zapisanych linii: ${error.message}`
        }
        if (request !== latest) {
            return
        }
        note.className = reason === null ? "muted" : "error"
        note.textContent = reason ?? (lines.length === 0 ? "Brak zapisanych linii." : "")
        note.hidden = note.textContent === ""
        if (lines !== null) {
            showLines(lines)
        }
    }

    function showLines(lines) {
        const listed = new Set(lines.map((line) => line.id))
        for (const [id, entry] of entries) {
            if (!listed.has(id)) {
                entry.element.remove()
                entries.delete(id)
            }
        }
        lines.forEach((line, position) => {
            let entry = entries.get(line.id)
            if (entry === undefined) {
                entry = createEntry(line.id, {store, onOpen: open})
                entries.set(line.id, entry)
            }
            entry.show(line)
            // Only what is out of place moves: a moved field would lose the focus.
            if (list.children[position] !== entry.element) {
                list.insertBefore(entry.element, list.children[position] ?? null)
            }
        })
    }

    store.subscribe(() => {
        if (context !== null) {
            load()
        }
    })

    return {
        // Shows what belongs to a board, see checkpoint.js. With `concealed` the lines
        // wait until the user asks for them.
        show(board) {
            checkpoint.show(board)
            if (concealed !== (board.concealed ?? false)) {
                concealed = board.concealed ?? false
                disclosure.open = !concealed
                summary.hidden = !concealed
            }
            if (JSON.stringify(board.context) !== JSON.stringify(context)) {
                context = board.context
                entries.clear()
                list.replaceChildren()
                note.className = "muted"
                note.textContent = "Wczytywanie zapisanych linii…"
                note.hidden = false
                load()
            }
        },

        // The board turns to something else, or goes back without taking moves back:
        // a recording ends and keeps the moves it has. Called before the next `show`.
        end: checkpoint.end,

        // Lists the lines again, after what the context holds may have changed.
        refresh() {
            if (context !== null) {
                load()
            }
        },
    }
}

function createEntry(id, {store, onOpen}) {
    // As listed last.
    let line = null
    // What the fields of the form held before the user changed them.
    let before = null

    const star = button("star", "", () => attempt(
        () => store.change(id, {starred: !line.starred})))
    const name = element("strong", "")
    const details = element("span", "muted")
    const moves = element("span", "saved-line-moves")
    const openLine = button("saved-line-open", "", () => onOpen(line))
    openLine.title = "Pokaż linię na szachownicy"
    openLine.append(name, moves, details)
    const note = element("p", "claude-text saved-line-note")

    const edit = button("", "Edytuj", () => {
        nameField.value = line.name
        noteField.value = line.note
        before = {name: nameField.value, note: noteField.value}
        arrange(form)
        nameField.focus()
    })
    const remove = button("", "Usuń", () => {
        arrange(confirmation)
        cancelRemoval.focus()
    })
    const actions = element("div", "actions", edit, remove)

    const nameField = element("input", "")
    nameField.type = "text"
    nameField.placeholder = "Puste pole przywraca nazwę z ruchów"
    const noteField = element("textarea", "")
    noteField.rows = 3
    const submit = element("button", "primary", "Zapisz")
    submit.type = "submit"
    const form = element("form", "saved-line-form",
        element("label", "", "Nazwa", nameField),
        element("label", "", "Notatka", noteField),
        element("div", "actions", submit, button("", "Anuluj", () => arrange(actions))))
    form.addEventListener("submit", async (event) => {
        event.preventDefault()
        const changes = {}
        // An unchanged default name stays the default and follows the moves.
        if (nameField.value !== before.name) {
            changes.name = nameField.value
        }
        if (noteField.value !== before.note) {
            changes.note = noteField.value
        }
        if (await attempt(() => store.change(id, changes))) {
            arrange(actions)
        }
    })

    const cancelRemoval = button("", "Anuluj", () => arrange(actions))
    const confirmation = element("div", "actions",
        element("span", "", "Usunąć tę linię?"),
        button("confirm-removal", "Usuń linię", () => attempt(() => store.remove(id))),
        cancelRemoval)

    const problem = element("p", "error")
    problem.setAttribute("role", "alert")
    const item = element("li", "saved-line",
        element("div", "saved-line-head", star, openLine),
        note, actions, form, confirmation, problem)

    // Shows one of the row of actions, the form and the question about deleting.
    function arrange(wanted) {
        for (const part of [actions, form, confirmation]) {
            part.hidden = part !== wanted
        }
        problem.hidden = true
    }

    // Resolves to whether the change was made; otherwise shows why not.
    async function attempt(change) {
        problem.hidden = true
        try {
            await change()
        } catch (error) {
            problem.textContent = error.message
            problem.hidden = false
            return false
        }
        return true
    }

    arrange(actions)

    return {
        element: item,
        show(listed) {
            line = listed
            star.textContent = line.starred ? "★" : "☆"
            star.setAttribute("aria-pressed", String(line.starred))
            star.setAttribute("aria-label", `Gwiazdka: ${line.name}`)
            star.title = line.starred ? "Usuń gwiazdkę" : "Oznacz gwiazdką"
            name.textContent = line.name
            moves.textContent = formatLine(line.fen, line.moves.map((move) => move.san))
            // The default name of a short line is its moves.
            moves.hidden = moves.textContent === line.name
            const from = line.context.game_id === undefined ? "" : " · z partii"
            details.textContent = `${formatMoveCount(line.moves.length)} · `
                + `${formatLocalDate(line.created_at)}${from}`
            note.textContent = line.note
            note.hidden = line.note === ""
        },
    }
}
