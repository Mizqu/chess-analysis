// The synchronisation of the games with chess.com: how it goes, a check on request
// and the fetching of an older month.

import {requestJson} from "./api.js"
import {element} from "./rendering.js"

// The year from which chess.com has games.
const FIRST_YEAR = 2007
const MOMENT = new Intl.DateTimeFormat("pl-PL", {dateStyle: "medium", timeStyle: "medium"})
const TIME = new Intl.DateTimeFormat("pl-PL", {timeStyle: "medium"})
const MONTH_NAME = new Intl.DateTimeFormat("pl-PL", {month: "long", timeZone: "UTC"})
const OUTCOMES = {
    new_games: ({added}) => `nowe partie: ${added}`,
    unchanged: () => "brak zmian",
    // A check of two months can fail for one and bring games of the other.
    error: ({added}) => added > 0 ? `błąd; nowe partie: ${added}` : "błąd",
}

// `statusSection` shows the state and asks for a check, `monthForm` fetches a month
// and `monthResult` says what that brought.
export function createSynchronizationPanel({statusSection, monthForm, monthResult}) {
    const part = (name) => statusSection.querySelector(`[data-${name}]`)
    const [checked, message, next, connection, check, request] =
        ["checked", "message", "next", "connection", "check", "request"].map(part)
    // The `checked_at` of the status shown when a check was asked for; undefined
    // while none is awaited.
    let awaitedAfter
    let status = null

    function say(line, text, failed = false) {
        line.textContent = text
        line.hidden = !text
        line.classList.toggle("error", failed)
    }

    function showStatus(latest) {
        status = latest
        const failed = status.outcome === "error"
        say(checked, status.checked_at === null
            ? "Jeszcze nie sprawdzono."
            : `Ostatnie sprawdzenie: ${MOMENT.format(new Date(status.checked_at))}`
                + ` · ${OUTCOMES[status.outcome](status)}`)
        say(message, status.message ?? "", failed)
        say(next, `${failed ? "Następna próba" : "Następne sprawdzenie"}: `
            + TIME.format(new Date(status.next_check_at)))
        if (awaitedAfter !== undefined && status.checked_at !== awaitedAfter) {
            awaitedAfter = undefined
            say(request, "")
        }
    }

    check.addEventListener("click", async () => {
        const asked = status?.checked_at ?? null
        awaitedAfter = asked
        say(request, "Zlecono sprawdzenie…")
        check.disabled = true
        try {
            await requestJson("/api/games/sync", {method: "POST"})
        } catch (error) {
            awaitedAfter = undefined
            say(request, `Nie udało się zlecić sprawdzenia: ${error.message}`, true)
        }
        check.disabled = false
    })

    const {month, year} = monthForm.elements
    const fetchButton = monthForm.querySelector("button")
    for (let number = 1; number <= 12; number += 1) {
        month.append(new Option(MONTH_NAME.format(Date.UTC(2000, number - 1)), number))
    }
    // chess.com divides the games into months of UTC. The current one is synchronised
    // anyway, so the one before it is proposed.
    const today = new Date()
    const proposed = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() - 1))
    month.value = proposed.getUTCMonth() + 1
    year.min = FIRST_YEAR
    year.max = today.getUTCFullYear()
    year.value = proposed.getUTCFullYear()

    monthForm.addEventListener("submit", async (event) => {
        event.preventDefault()
        const wanted = {year: Number(year.value), month: Number(month.value)}
        const name = `${String(wanted.month).padStart(2, "0")}.${wanted.year}`
        fetchButton.disabled = true
        monthResult.replaceChildren(element("p", "muted", `Pobieram miesiąc ${name}…`))
        try {
            const {added, problem} = await requestJson(
                "/api/games/months", {method: "POST", body: wanted})
            const brought = added > 0 ? `nowe partie: ${added}` : "brak nowych partii"
            monthResult.replaceChildren(element("p", "", `Miesiąc ${name}: ${brought}.`))
            if (problem !== null) {
                monthResult.append(element("p", "error", problem))
            }
        } catch (error) {
            monthResult.replaceChildren(element("p", "error",
                `Nie udało się pobrać miesiąca ${name}: ${error.message}`))
        }
        fetchButton.disabled = false
    })

    return {
        showStatus,
        // Without a connection to the application the shown state goes stale.
        showConnection(connected) {
            say(connection, connected
                ? ""
                : "Brak połączenia z aplikacją. Łączę ponownie…", true)
        },
    }
}
