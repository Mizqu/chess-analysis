// Claude's explanation of the shown variant's plan: the saved one, or a new one
// as it is being written.

import {readAnswer} from "./claude_answer.js"
import {button, element} from "./rendering.js"

// `onSaved(openingId)` loads the repertoire again, which holds the new explanation.
export function createExplanationPanel(section, {onSaved}) {
    const container = section.querySelector("[data-content]")
    // Opening and variant -> `{controller, output, failure}` of a request that
    // runs, or that failed; `failure` is null while it runs.
    const requests = new Map()
    let openingId = null
    let variant = null

    const keyOf = (opening, variantId) => JSON.stringify([opening, variantId])

    function action(label, onClick) {
        return element("div", "actions", button("action", label, onClick))
    }

    function labelled(text) {
        return [element("h3", "", "Wyjaśnienie Claude'a"), text]
    }

    function draw() {
        section.hidden = variant === null
        if (section.hidden) {
            container.replaceChildren()
            return
        }
        const request = requests.get(keyOf(openingId, variant.id))
        if (request !== undefined && request.failure === null) {
            container.replaceChildren(
                element("p", "muted", "Claude pisze wyjaśnienie…"),
                ...labelled(request.output),
                action("Przerwij", () => request.controller.abort()),
            )
            return
        }
        const parts = []
        if (request !== undefined) {
            const failure = element("p", "error", request.failure)
            failure.setAttribute("role", "alert")
            parts.push(failure)
        }
        const [asked, variantId] = [openingId, variant.id]
        if (variant.explanation === null) {
            parts.push(action("Wyjaśnij plan", () => explain(asked, variantId, false)))
        } else {
            parts.push(
                ...labelled(element("p", "claude-text", variant.explanation)),
                action("Wygeneruj od nowa", () => explain(asked, variantId, true)),
            )
        }
        container.replaceChildren(...parts)
    }

    async function explain(asked, variantId, regenerate) {
        const key = keyOf(asked, variantId)
        const controller = new AbortController()
        const request = {controller, output: element("p", "claude-text"), failure: null}
        requests.set(key, request)
        draw()
        const url = `/api/openings/${encodeURIComponent(asked)}`
            + `/variants/${encodeURIComponent(variantId)}/explanation`
        try {
            await readAnswer(url, {
                body: {regenerate},
                signal: controller.signal,
                onText: (piece) => request.output.append(piece),
            })
            // The server decides whether it still belongs to the variant's main line.
            await onSaved(asked)
            requests.delete(key)
        } catch (error) {
            if (controller.signal.aborted) {
                requests.delete(key)
            } else {
                request.failure = error.message
            }
        }
        draw()
    }

    return {
        // The variant on the board, of the opening `shownOpeningId`, or null.
        show(shownOpeningId, shownVariant) {
            if (shownOpeningId === openingId && shownVariant === variant) {
                return
            }
            openingId = shownOpeningId
            variant = shownVariant
            draw()
        },
    }
}
