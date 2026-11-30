// The card of the games of a position: which collected games of the user went through
// the shown position, how they ended and what was played in them next, in the range
// that the user chose.
//
// It asks only while it is on the screen, one request at a time about the latest
// position, and follows the events of the games then, so that a new game and a
// finished analysis show.

import {requestJson} from "./api.js"
import {formatGameCount, formatLocalDate, positionKey} from "./formatting.js"
import {followGames} from "./game_events.js"
import {RESULTS} from "./game_list.js"
import {categoryBadge, describeCategory} from "./move_categories.js"
import {button, element, whenChanged} from "./rendering.js"

// Many games can arrive at a time; the card asks again for them at most this often.
const REFRESH_GAP_MILLISECONDS = 1000
// The states of an analysis after which a game shows other categories.
const CHANGED_CATEGORIES = ["ready", "queued"]
// What a field of the range asks for, by its name.
const WANTED = {days: "liczbę dni", max_move: "numer ruchu"}

// Fills `section` from the template of the page. `settings` are those of
// position_search_settings.js, which every card shares, and `onSelect({uuid, ply})`
// is told which game the user chose, and after how many of its moves, White's and
// Black's, it first reached the position.
export function createPositionGames(section, {settings, onSelect}) {
    const template = document.getElementById("position-games")
    section.append(template.content.cloneNode(true))
    const part = (name) => section.querySelector(`[data-${name}]`)
    const toggle = part("toggle")
    const summary = part("summary")
    const body = part("body")
    const problem = part("settings-problem")
    const missing = part("missing")
    const message = part("message")
    const list = part("list")
    const fields = [...section.querySelectorAll("input[name]")]
    // The position to show, `{fen, color, exclude}`; null while the card is concealed.
    let wanted = null
    // Names what has to be asked: the position, the colour, the excluded game and the
    // saved range.
    let key = null
    // The answer about `key`, `{result}` or `{failure}`; null until it is there.
    let answer = null
    // The answer about `key` has to be asked for, or again.
    let stale = false
    // The request that runs, and when the latest one was answered.
    let request = null
    let answeredAt = -REFRESH_GAP_MILLISECONDS
    let timer = null
    // Stops following the events of the games; null while the card is off the screen.
    let stopFollowing = null
    // Whether the connection of the events has been made or has failed. Asking before
    // could miss a game that arrives in between.
    let reached = false
    // When chess.com was last asked, as the events told; undefined before they did.
    let checkedAt
    // The values that the fields were last filled with.
    let filled = null
    // Why the latest input was not taken.
    let invalid = null

    function keyOf({fen, color, exclude}) {
        // The number of the move says whether the position is in the range.
        return JSON.stringify([positionKey(fen), fen.split(" ")[5], color, exclude,
            settings.current().revision])
    }

    function listed() {
        return answer?.result?.games ?? []
    }

    async function ask() {
        if (!stale || !reached || request !== null) {
            return
        }
        stale = false
        const asked = key
        const own = new AbortController()
        request = own
        const query = new URLSearchParams({fen: wanted.fen, color: wanted.color})
        if (wanted.exclude !== null) {
            query.set("exclude", wanted.exclude)
        }
        let answered = null
        try {
            const result = await requestJson(
                `/api/position-games?${query}`, {signal: own.signal})
            answered = {result}
        } catch (error) {
            answered = {failure: error.message}
        }
        // The card has left the screen since.
        if (request !== own) {
            return
        }
        request = null
        answeredAt = performance.now()
        // An answer about a position that is no longer shown is dropped.
        if (asked === key) {
            answer = answered
        }
        // The next position may have been waiting for this request to end.
        ask()
        draw()
    }

    // Asks again soon about the shown position, whose games may have changed.
    function refreshSoon() {
        if (timer !== null) {
            return
        }
        const wait = answeredAt + REFRESH_GAP_MILLISECONDS - performance.now()
        timer = setTimeout(() => {
            timer = null
            stale = true
            ask()
        }, Math.max(0, wait))
    }

    function cancelRefresh() {
        clearTimeout(timer)
        timer = null
    }

    // A past month that lacks games may be complete after the next check of
    // chess.com, even if that brings no game. The current month stays as it is.
    function lacksPastMonths() {
        const current = new Date().toISOString().slice(0, "YYYY-MM".length)
        return answer?.result?.missing_months.some((month) => month < current) ?? false
    }

    function follow() {
        return followGames({
            // Also a later connection: what happened without one is not sent again.
            onConnected: () => {
                reached = true
                stale = true
                ask()
            },
            onLost: () => {
                reached = true
                ask()
            },
            onAdded: refreshSoon,
            // An analysis changes no list, only what stands beside a listed game. An
            // answer on its way may be older than the event.
            onProgress: ({uuid, analysis_state: state}) => {
                if (CHANGED_CATEGORIES.includes(state)
                    && (request !== null || listed().some((game) => game.uuid === uuid))) {
                    refreshSoon()
                }
            },
            onStatus: ({checked_at: latest}) => {
                const before = checkedAt
                checkedAt = latest
                if (before !== undefined && before !== latest && lacksPastMonths()) {
                    refreshSoon()
                }
            },
        })
    }

    function stopAsking() {
        stopFollowing?.()
        stopFollowing = null
        request?.abort()
        request = null
        cancelRefresh()
        reached = false
        checkedAt = undefined
    }

    // Brings the card up to what it is to show, if it is on the screen.
    function update() {
        if (wanted === null || !section.checkVisibility()) {
            stopAsking()
            return
        }
        const next = keyOf(wanted)
        if (next !== key) {
            key = next
            answer = null
            stale = true
            cancelRefresh()
        }
        stopFollowing ??= follow()
        ask()
        draw()
    }

    function drawSettings() {
        const {values, loaded, loadFailure, saveFailure} = settings.current()
        // Only another range replaces what stands in the fields, which may be typed in.
        if (values !== filled) {
            filled = values
            invalid = null
            for (const field of fields) {
                field.value = values?.[field.name] ?? ""
            }
        }
        for (const field of fields) {
            field.disabled = !loaded
        }
        let text = invalid
        if (text === null && saveFailure !== null) {
            text = `Nie udało się zapisać ustawień: ${saveFailure}`
        } else if (text === null && loadFailure !== null) {
            text = "Podaj obie wartości, aby zapisać ustawienia od nowa. Nie udało się ich "
                + `wczytać: ${loadFailure}`
        }
        problem.textContent = text ?? ""
        problem.hidden = text === null
    }

    // What stands in place of the list, or "" where there are games to list.
    function describeAnswer() {
        if (answer === null) {
            return "Wczytywanie partii…"
        }
        if (answer.failure !== undefined) {
            return `Nie udało się wyszukać partii: ${answer.failure}`
        }
        const {state, days, max_move: maxMove, games} = answer.result
        if (state === "initial_position") {
            return "Pozycja początkowa nie jest przeszukiwana."
        }
        if (state === "out_of_range") {
            return `Pozycja poza zakresem: partie są przeszukiwane do ${maxMove}. ruchu.`
        }
        if (games.length > 0) {
            return ""
        }
        const range = days === 1 ? "ostatnim dniu" : `ostatnich ${days} dniach`
        return `Brak partii z tą pozycją w ${range}.`
    }

    const renderGames = whenChanged((described) => {
        list.replaceChildren(...JSON.parse(described).map((game) => entry(game, onSelect)))
    })

    function draw() {
        const {collapsed} = settings.current()
        toggle.setAttribute("aria-expanded", String(!collapsed))
        body.hidden = collapsed
        drawSettings()

        const result = answer?.result
        let count = ""
        if (result?.state === "searched") {
            const {wins, draws, losses} = result.record
            count = `${formatGameCount(result.games.length)} · `
                + `bilans ${wins}-${draws}-${losses}`
        }
        summary.textContent = count

        const months = result?.missing_months ?? []
        missing.textContent = months.length === 0 ? "" : "Brakujące miesiące zasięgu: "
            // "2026-11" as the page writes a month, "11.2026".
            + `${months.map((month) => month.split("-").reverse().join(".")).join(", ")}.`
        missing.hidden = months.length === 0

        const text = describeAnswer()
        // Written only when it changes, so that it is announced once.
        if (message.textContent !== text) {
            message.textContent = text
        }
        message.hidden = text === ""
        message.classList.toggle("error", answer?.failure !== undefined)
        // A list that says the same stays, with its scroll and its focus.
        renderGames(JSON.stringify(listed()))
        list.hidden = listed().length === 0
    }

    function take(field) {
        if (field.value === "" || !field.checkValidity()) {
            invalid = `Podaj ${WANTED[field.name]} od ${field.min} do ${field.max}.`
            // A value that is not taken gives way to the saved one.
            field.value = settings.current().values?.[field.name] ?? ""
            draw()
            return
        }
        invalid = null
        settings.choose({[field.name]: field.valueAsNumber})
    }

    toggle.addEventListener("click",
        () => settings.setCollapsed(!settings.current().collapsed))
    for (const field of fields) {
        field.addEventListener("change", () => take(field))
    }
    settings.subscribe(update)
    // Tells when the card leaves the screen and when it comes back. Later, because
    // the card changes its size while it is brought up to date.
    new ResizeObserver(() => setTimeout(update)).observe(section)

    return {
        // Shows the games of the position `fen` in which the user had `color`, without
        // the game `exclude`, a uuid or null.
        show({fen, color, exclude = null}) {
            wanted = {fen, color, exclude}
            section.hidden = false
            update()
        },

        // Hides the card, which asks nothing until the next `show`.
        conceal() {
            wanted = null
            key = null
            answer = null
            section.hidden = true
            stopAsking()
        },
    }
}

// A listed game: a button that chooses it.
function entry(game, onSelect) {
    const [result, badge] = RESULTS[game.result]
    const {username, rating} = game.opponent
    const first = element("span", "position-game-line",
        element("span", `badge ${badge}`, result),
        element("span", "position-game-opponent", `${username} `,
            element("span", "muted", `(${rating})`)),
        element("span", "muted", formatLocalDate(game.end_time * 1000)))
    const second = element("span", "position-game-line muted",
        `${game.time_class} · ruch ${game.move_number}`)
    const next = game.next_move
    if (next !== null) {
        // The move after the first `ply` moves of the game.
        const number = Math.floor(game.ply / 2) + 1
        const dots = game.ply % 2 === 0 ? "." : "..."
        const move = element("span", "position-game-next", "· dalej ",
            element("strong", "", `${number}${dots}${next.san}`))
        if (next.category !== null) {
            const known = {category: next.category, bookUnknown: false}
            const mark = categoryBadge(known)
            mark.setAttribute("role", "img")
            mark.setAttribute("aria-label", describeCategory(known))
            move.append(mark)
        }
        second.append(move)
    } else if (game.ended) {
        second.append(element("span", "position-game-next", "· koniec partii"))
    }
    const chosen = button("position-game", "",
        () => onSelect({uuid: game.uuid, ply: game.ply}))
    chosen.title = "Otwórz przegląd partii na tej pozycji"
    chosen.append(first, second)
    return element("li", "", chosen)
}
