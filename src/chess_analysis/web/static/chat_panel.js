// The conversation with Claude beside the board.

import {send} from "./api.js"
import {readAnswer} from "./claude_answer.js"
import {formatLine} from "./formatting.js"
import {button, element} from "./rendering.js"

// How near the end of the conversation, in pixels, its view follows a growing answer.
const FOLLOW_PIXELS = 40

// `context()` tells what the user looks at: `{fen, opening_id, variant_id}`, or
// null while no position is shown. `onLine(openingId, line)` receives a line as
// Claude shows it, and `onShowLine(openingId, line)` one that the user asks to
// see again; `openingId` is the opening that the question was asked about.
export function createChatPanel(section, {context, onLine, onShowLine}) {
    const messages = section.querySelector("[data-messages]")
    const form = section.querySelector("form")
    const input = form.querySelector("[name=message]")
    const submit = form.querySelector("[type=submit]")
    const stop = form.querySelector("[data-stop]")
    const restart = form.querySelector("[data-new]")
    // Of the answer that is being read, or null.
    let controller = null
    let restarting = false

    function update() {
        submit.disabled = controller !== null || restarting
        stop.hidden = controller === null
        restart.disabled = restarting
    }

    // Changes the conversation, keeping its end in view if it was in view.
    function grow(change) {
        const rest = messages.scrollHeight - messages.scrollTop - messages.clientHeight
        change()
        if (rest < FOLLOW_PIXELS) {
            messages.scrollTop = messages.scrollHeight
        }
    }

    function lineButton(openingId, line) {
        const moves = formatLine(line.fen, line.moves.map((move) => move.san))
        const show = button("claude-line", "", () => onShowLine(openingId, line))
        show.title = "Pokaż linię na szachownicy"
        show.append(element("strong", "", line.caption), element("span", "", moves))
        return show
    }

    async function ask(message, asked) {
        controller = new AbortController()
        const {signal} = controller
        const status = element("p", "muted", "Claude odpowiada…")
        // Texts and lines, in the order in which they come.
        const content = element("div", "claude-answer")
        let text = null
        grow(() => messages.append(
            element("li", "message user", element("p", "claude-text", message)),
            element("li", "message", element("strong", "", "Claude"), content, status),
        ))
        messages.scrollTop = messages.scrollHeight
        update()
        try {
            await readAnswer("/api/chat", {
                body: {message, ...asked},
                signal,
                onText: (piece) => grow(() => {
                    if (text === null) {
                        text = element("p", "claude-text")
                        content.append(text)
                    }
                    text.append(piece)
                }),
                onLine: (line) => {
                    // Text that follows a line comes below it.
                    text = null
                    grow(() => content.append(lineButton(asked.opening_id, line)))
                    onLine(asked.opening_id, line)
                },
            })
            status.remove()
        } catch (error) {
            if (signal.aborted) {
                status.textContent = "Przerwano."
            } else {
                grow(() => {
                    status.className = "error"
                    status.setAttribute("role", "alert")
                    status.textContent = error.message
                })
            }
        } finally {
            // A new conversation may have replaced this answer already.
            if (controller?.signal === signal) {
                controller = null
            }
            update()
        }
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault()
        const message = input.value.trim()
        const asked = context()
        if (message === "" || asked === null || submit.disabled) {
            return
        }
        input.value = ""
        ask(message, asked)
    })
    input.addEventListener("keydown", (event) => {
        // Enter sends; with Shift it starts a new line.
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault()
            form.requestSubmit()
        }
    })
    stop.addEventListener("click", () => controller?.abort())
    restart.addEventListener("click", async () => {
        controller?.abort()
        controller = null
        restarting = true
        messages.replaceChildren()
        update()
        try {
            // A question sent before this answer would be stopped by it.
            await send("/api/chat", {method: "DELETE"})
        } catch (error) {
            const failure = element("li", "error",
                `Nie udało się rozpocząć nowej rozmowy: ${error.message}`)
            failure.setAttribute("role", "alert")
            messages.append(failure)
        } finally {
            restarting = false
            update()
        }
    })
    update()
}
