// The card of a variant in the catalog: what is known about it, a board with its
// catalog position and the description of that position, which Claude writes and the
// user changes and approves.

import {createDiagram} from "./board.js"
import {descriptionMarks, descriptionParts} from "./catalog_description.js"
import {createDescriptionForm} from "./description_form.js"
import {INITIAL_FEN, formatCount, formatLine, formatShare} from "./formatting.js"
import {createPieceMarks} from "./piece_marks.js"
import {button, element} from "./rendering.js"

const DECIDED = {edited: "zmieniony", approved: "zatwierdzony"}

// `color` is the colour at the bottom of the board. `onDescribe()` asks Claude for a
// description, `onReplace()` for one that the user has agreed to replace their own,
// `onStop()` stops Claude, `onSave(change)` saves the user's `{motifs, pieces,
// approved}` and `onOpen()` shows the position on a board; the last two resolve once
// done and reject with the reason.
export function createCatalogCard(
    {color, onDescribe, onReplace, onStop, onSave, onOpen}) {
    // The variant as the catalog gives it, and what is being done with it.
    let variant = null
    let activity = null
    let editing = false
    // Whether the user is asked if their description may be replaced.
    let asking = false
    // Why the latest approval or opening failed.
    let refusal = null
    // What the description on the card was drawn from.
    let drawn = null
    let board = null
    let marks = null

    const name = element("h3", "")
    const own = element("span", "badge own-games", "z Twoich partii")
    const facts = element("p", "muted")
    const moves = element("p", "catalog-moves")
    const diagram = element("div", "catalog-diagram")
    const description = element("div", "catalog-description")
    const progress = element("p", "muted")
    progress.setAttribute("role", "status")
    const output = element("div", "catalog-output")
    const problem = element("p", "error")
    problem.setAttribute("role", "alert")

    const describe = button("primary", "", () => {
        refusal = null
        onDescribe()
    })
    const stop = button("", "Przerwij", onStop)
    const edit = button("", "Edytuj", startEditing)
    const approve = button("", "Zatwierdź", () => {
        const {motifs, pieces} = variant.description
        attempt(approve, "Nie udało się zatwierdzić opisu",
            () => onSave({motifs, pieces, approved: true}))
    })
    const open = button("catalog-open", "Otwórz na szachownicy",
        () => attempt(open, "Nie udało się otworzyć pozycji", onOpen))
    const actions = element("div", "actions", describe, stop, edit, approve, open)

    const question = element("span", "")
    const keep = button("", "Anuluj", () => {
        asking = false
        render()
        describe.focus()
    })
    const confirmation = element("div", "actions confirmation", question,
        button("confirm-replacement", "Zastąp opis", () => {
            asking = false
            render()
            onReplace()
        }), keep)

    const card = element("li", "card catalog-card",
        element("div", "catalog-card-head", name, own),
        facts, moves,
        element("div", "catalog-card-body",
            element("div", "board-frame wood", diagram),
            element("div", "", description, progress, output)),
        confirmation, actions, problem)

    function startEditing() {
        editing = true
        asking = false
        refusal = null
        const form = createDescriptionForm({
            fen: variant.fen,
            description: variant.description,
            onSave: async (change) => {
                await onSave(change)
                leaveForm()
            },
            onCancel: leaveForm,
        })
        description.replaceChildren(form)
        render()
        form.querySelector("textarea, button").focus()
    }

    function leaveForm() {
        editing = false
        drawn = null
        render()
        edit.focus()
    }

    // Does what `act` does with `control` disabled, and shows why it failed.
    async function attempt(control, failure, act) {
        refusal = null
        control.disabled = true
        render()
        try {
            await act()
        } catch (error) {
            refusal = `${failure}: ${error.message}`
        }
        control.disabled = false
        render()
    }

    function render() {
        const saved = variant.description
        name.textContent = variant.name
        own.hidden = !variant.from_own_games
        const {wins, draws, losses} = variant.record
        facts.textContent = `Udział ${formatShare(variant.share)} · `
            + `Twoje partie: ${formatCount(variant.games)} · `
            + `bilans ${wins}-${draws}-${losses} (wygrane-remisy-porażki)`
        moves.textContent = formatLine(INITIAL_FEN, variant.moves.map((move) => move.san))

        const key = JSON.stringify([variant.fen, saved])
        if (!editing && key !== drawn) {
            drawn = key
            description.replaceChildren(...descriptionParts(variant.fen, saved))
            board.show(variant.fen)
            marks.show(color, descriptionMarks(variant.fen, saved))
        }

        const {writing, queued, busy} = activity
        progress.hidden = writing === null && !queued
        progress.textContent = writing === null
            ? "W kolejce do opisania."
            : "Claude pisze opis…"
        // The same element as long as the answer grows, so that it keeps its text.
        if (output.firstChild !== writing) {
            output.replaceChildren(...(writing === null ? [] : [writing]))
        }
        output.hidden = writing === null

        const reason = refusal ?? activity.failure
        problem.hidden = reason === null
        problem.textContent = reason ?? ""

        asking &&= !busy && !editing && saved !== null && saved.state in DECIDED
        confirmation.hidden = !asking
        if (asking) {
            question.textContent =
                `Ten opis jest ${DECIDED[saved.state]}. Nowy opis go zastąpi.`
        }
        actions.hidden = editing || asking
        describe.textContent = saved === null ? "Opisz pozycję" : "Opisz od nowa"
        describe.hidden = writing !== null
        describe.disabled = busy
        describe.title = busy ? "Claude pisze teraz inny opis" : ""
        stop.hidden = writing === null
        // While Claude writes, the user's change would stand in its way.
        edit.hidden = saved === null || writing !== null
        approve.hidden = saved === null || writing !== null || saved.state === "approved"
    }

    return {
        element: card,

        // Shows `shownVariant` of the catalog. `shownActivity` is `{writing, queued,
        // busy, failure}`: the element that receives Claude's answer about this
        // variant or null, whether it waits for its turn, whether any description is
        // being written, and why the latest one for this variant failed, or null.
        show(shownVariant, shownActivity) {
            variant = shownVariant
            activity = shownActivity
            if (board === null) {
                board = createDiagram(diagram, color, variant.fen)
                marks = createPieceMarks(diagram)
            }
            render()
        },

        // Asks whether the user's description may be replaced.
        askReplacement() {
            asking = true
            render()
            keep.focus()
        },

        focus() {
            open.focus()
        },
    }
}
