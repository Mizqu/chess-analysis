// One streamed answer of Claude.

import {requestEvents} from "./api.js"

// Asks for an answer and reads it to its end: `onText` receives each next piece
// of its text and `onLine` each line `{fen, moves, caption}` that Claude shows.
// Rejects with the reason when the answer is not complete; aborting `signal`
// stops Claude. Texts of the model are plain text and are never read as HTML.
export async function readAnswer(url, {body, signal, onText, onLine = () => {}}) {
    for await (const {name, data} of requestEvents(url, {method: "POST", body, signal})) {
        if (name === "text") {
            onText(data.text)
        } else if (name === "board") {
            onLine(data)
        } else if (name === "error") {
            throw new Error(data.message)
        } else if (name === "done") {
            return
        }
    }
    throw new Error("Połączenie z aplikacją zostało przerwane przed końcem odpowiedzi.")
}
