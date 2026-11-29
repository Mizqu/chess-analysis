// The form in which the user changes a catalog description: the texts of its motifs
// and pieces, which entries it keeps, and pieces added by square and kind.

import {pieceTitle} from "./catalog_description.js"
import {KINDS, piecesOf} from "./piece_marks.js"
import {button, element} from "./rendering.js"

// `description` and `fen` are as in catalog_description.js. `onSave(change)` saves
// `{motifs, pieces, approved}` and resolves once that is done, or rejects with the
// reason; `onCancel()` leaves the form. Returns the form's element.
export function createDescriptionForm({fen, description, onSave, onCancel}) {
    // The pieces that can be added stand in the catalog position, which an outdated
    // description is not about.
    const names = description.outdated ? new Map() : piecesOf(fen)
    // The fields of the kept entries, in their order.
    const motifs = []
    const pieces = []
    const motifList = element("ul", "form-entries")
    const pieceList = element("ul", "form-entries")

    function entry(list, kept, fields, removal, ...parts) {
        const remove = button("", "Usuń", () => {
            kept.splice(kept.indexOf(fields), 1)
            item.remove()
            offerSquares()
        })
        remove.setAttribute("aria-label", removal)
        const item = element("li", "", ...parts, remove)
        kept.push(fields)
        list.append(item)
    }

    function textField(label, text) {
        const field = element("textarea", "")
        field.rows = 2
        field.value = text
        field.setAttribute("aria-label", label)
        return field
    }

    function kindField(label, kind) {
        const field = element("select", "",
            ...Object.entries(KINDS).map(([value, {name}]) => new Option(name, value)))
        field.value = kind
        field.setAttribute("aria-label", label)
        return field
    }

    function addMotif(text) {
        const field = textField("Motyw", text)
        entry(motifList, motifs, field, "Usuń motyw", field)
        return field
    }

    function addPiece({square, kind, note}) {
        const title = pieceTitle(square, names)
        const fields = {
            square,
            kind: kindField(`Rodzaj: ${title}`, kind),
            note: textField(`Komentarz: ${title}`, note),
        }
        entry(pieceList, pieces, fields, `Usuń: ${title}`,
            element("div", "form-piece", element("strong", "", title), fields.kind, fields.note))
        return fields
    }

    const square = element("select", "")
    square.setAttribute("aria-label", "Pole nowej figury")
    const kind = kindField("Rodzaj nowej figury", "strong")
    const add = button("", "Dodaj figurę", () => {
        const added = addPiece({square: square.value, kind: kind.value, note: ""})
        offerSquares()
        added.note.focus()
    })

    // The occupied squares that the description does not name yet.
    function offerSquares() {
        const chosen = square.value
        const taken = new Set(pieces.map((piece) => piece.square))
        const free = [...names].filter(([name]) => !taken.has(name))
        square.replaceChildren(new Option("wybierz pole", ""),
            ...free.map(([name, piece]) => new Option(`${name}: ${piece}`, name)))
        square.value = taken.has(chosen) ? "" : chosen
        add.disabled = square.value === ""
    }

    square.addEventListener("change", () => {
        add.disabled = square.value === ""
    })

    description.motifs.forEach(addMotif)
    description.pieces.forEach(addPiece)
    offerSquares()

    const addition = description.outdated
        ? element("p", "muted",
            "Nowe figury można dodać dopiero do opisu obecnej pozycji katalogowej.")
        : element("div", "actions", square, kind, add)

    const save = element("button", "primary", "Zapisz")
    save.type = "submit"
    const approve = button("", "Zapisz i zatwierdź", () => submit(true))
    const cancel = button("", "Anuluj", onCancel)
    const problem = element("p", "error")
    problem.setAttribute("role", "alert")
    problem.hidden = true

    const form = element("form", "description-form",
        element("h4", "", "Motywy"), motifList,
        element("div", "actions", button("", "Dodaj motyw", () => addMotif("").focus())),
        element("h4", "", "Figury"), pieceList, addition)
    if (description.state === "approved") {
        form.append(element("p", "muted", "„Zapisz” po zmianie zdejmuje zatwierdzenie."))
    }
    form.append(element("div", "actions", save, approve, cancel), problem)

    async function submit(approved) {
        const change = {
            // An emptied motif is a removed one.
            motifs: motifs.map((field) => field.value.trim()).filter((text) => text !== ""),
            pieces: pieces.map((piece) => (
                {square: piece.square, kind: piece.kind.value, note: piece.note.value})),
            approved,
        }
        problem.hidden = true
        save.disabled = approve.disabled = true
        try {
            await onSave(change)
        } catch (error) {
            problem.textContent = `Nie udało się zapisać opisu: ${error.message}`
            problem.hidden = false
        } finally {
            save.disabled = approve.disabled = false
        }
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault()
        submit(false)
    })

    return form
}
