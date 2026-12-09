// Whether the app analyses the history of games again in the background: the
// analyses of earlier rules and the shallower ones (game accuracy specification 4.3).
// The server keeps the switch, and the line below it says how many games wait.

import {requestJson} from "./api.js"

const URL = "/api/settings/history-reanalysis"
// The count is read again at most this often while games are being analysed.
const REFRESH_GAP_MILLISECONDS = 3000

// "1 partia", "2 partie", "5 partii".
function games(count) {
    if (count === 1) {
        return "1 partia"
    }
    const last = count % 10
    const teen = count % 100 >= 12 && count % 100 <= 14
    return last >= 2 && last <= 4 && !teen ? `${count} partie` : `${count} partii`
}

// The line for the answer `{enabled, waiting}` of the server; empty when nothing is to say.
function describe({enabled, waiting}) {
    if (enabled) {
        return waiting === 0 ? "" : `Przeliczanie trwa, zostało ${waiting}`
    }
    return waiting === 0
        ? "Przeliczanie historii wstrzymane, żadna partia nie czeka"
        : `Przeliczanie historii wstrzymane, czeka ${games(waiting)}`
}

// `section` has the switch `[name=enabled]` and the lines `[data-state]` and `[data-problem]`.
export function createHistoryReanalysisPanel(section) {
    const toggle = section.querySelector("[name=enabled]")
    const state = section.querySelector("[data-state]")
    const problem = section.querySelector("[data-problem]")
    let timer = null
    let refreshedAt = -REFRESH_GAP_MILLISECONDS
    // While the choice is being saved, a reading of the older one is not shown.
    let saving = false

    function say(line, text) {
        line.textContent = text
        line.hidden = text === ""
    }

    function show(answer) {
        toggle.checked = answer.enabled
        toggle.disabled = false
        say(state, describe(answer))
        say(problem, "")
    }

    async function refresh() {
        clearTimeout(timer)
        timer = null
        refreshedAt = performance.now()
        try {
            const answer = await requestJson(URL)
            if (!saving) {
                show(answer)
            }
        } catch (error) {
            say(problem, `Nie udało się wczytać przeliczania historii: ${error.message}`)
        }
    }

    toggle.addEventListener("change", async () => {
        const wanted = toggle.checked
        saving = true
        toggle.disabled = true
        try {
            show(await requestJson(URL, {method: "PUT", body: {enabled: wanted}}))
        } catch (error) {
            toggle.checked = !wanted
            toggle.disabled = false
            say(problem, `Nie udało się zmienić przeliczania historii: ${error.message}`)
        }
        saving = false
    })

    return {
        // Reads the choice and the count now.
        refresh,

        // Reads them soon, but not more often than a while apart: each analysis
        // that ends asks for it.
        refreshSoon() {
            if (timer === null) {
                const wait = refreshedAt + REFRESH_GAP_MILLISECONDS - performance.now()
                timer = setTimeout(refresh, Math.max(0, wait))
            }
        },
    }
}
