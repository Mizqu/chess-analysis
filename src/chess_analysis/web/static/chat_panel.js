// The conversation with Claude beside the board.

import {send} from "./api.js"
import {readAnswer} from "./claude_answer.js"
import {formatLine} from "./formatting.js"
import {button, element} from "./rendering.js"

// How near the end of the conversation, in pixels, its view follows a growing answer.
const FOLLOW_PIXELS = 40

// `context()` tells what the user looks at, as the fields of a question besides its
// message: `{fen, opening_id, variant_id}` beside a repertoire, the same with
// `catalog: true` beside the catalog's board and `{fen, game_id}` beside a game, or
// null while no position is shown. `onLine(asked, line)` receives a line as Claude
// shows it, and `onShowLine(asked, line)` one that the user asks to see, which may
// reject with why it cannot be shown; `asked` is what `context` told when the
// question was asked. `conversation` holds the parameters that name the panel's
// conversation to the server when the user ends it; a panel beside games or beside a
// repertoire has none of its own.
//
// A panel beside games holds the conversation of one game, as the server does: it
// shows beside that game only, and a question about another one replaces it.
export function createChatPanel(
    section, {context, onLine, onShowLine, conversation = {}}) {
    const messages = section.querySelector("[data-messages]")
    const form = section.querySelector("form")
    const input = form.querySelector("[name=message]")
    const submit = form.querySelector("[type=submit]")
    const stop = form.querySelector("[data-stop]")
    const restart = form.querySelector("[data-new]")
    // Of the answer that is being read, or null.
    let controller = null
    let restarting = false
    // The game beside the panel, and the one of the listed conversation; both stay
    // null beside a repertoire.
    let game = null
    let listed = null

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

    // Empties the panel for a conversation about the game beside it.
    function clear() {
        messages.replaceChildren()
        listed = game
        messages.hidden = false
    }

    // Says below the conversation what could not be done.
    function report(text) {
        const failure = element("li", "error", text)
        failure.setAttribute("role", "alert")
        grow(() => messages.append(failure))
    }

    function lineButton(asked, line) {
        const moves = formatLine(line.fen, line.moves.map((move) => move.san))
        const show = button("claude-line", "", async () => {
            try {
                await onShowLine(asked, line)
            } catch (error) {
                report(`Nie udało się pokazać linii: ${error.message}`)
            }
        })
        show.title = "Pokaż linię na szachownicy"
        show.append(element("strong", "", line.caption), element("span", "", moves))
        return show
    }

    async function ask(message, asked) {
        if (listed !== game) {
            clear()
        }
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
                    grow(() => content.append(lineButton(asked, line)))
                    onLine(asked, line)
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
        clear()
        update()
        const query = String(new URLSearchParams(
            game === null ? conversation : {game_id: game}))
        try {
            // A question sent before this answer would be stopped by it.
            await send(query === "" ? "/api/chat" : `/api/chat?${query}`, {method: "DELETE"})
        } catch (error) {
            report(`Nie udało się rozpocząć nowej rozmowy: ${error.message}`)
        } finally {
            restarting = false
            update()
        }
    })
    update()

    return {
        // The game `uuid` is beside the panel now. An answer about another game
        // stops, and its conversation is out of sight until its game is back.
        show(uuid) {
            game = uuid
            if (listed !== game) {
                controller?.abort()
            }
            messages.hidden = listed !== game
        },
    }
}
