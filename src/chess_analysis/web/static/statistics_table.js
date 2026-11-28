// What people play in the shown position, from the explorer.

import {formatCount, formatShare} from "./formatting.js"
import {button, element, whenChanged} from "./rendering.js"

// `onPlay(move)` plays a legal move on the board; `onRetry` asks the explorer again.
export function createStatisticsTable(section, {onPlay, onRetry}) {
    const container = section.querySelector("[data-content]")

    function table(statistics, legalMoves, own) {
        const headings = ["Ruch", "Udział", "Partie", "Białe / remis / czarne"]
        if (own !== null) {
            headings.push("Strata")
        }
        const losses = new Map(own?.candidates.map((move) => [move.uci, move.loss]))
        const rows = statistics.moves.map((row) => {
            const move = legalMoves.find((legal) => legal.uci === row.uci)
            const play = button("san", row.san, () => onPlay(move))
            play.title = "Zagraj ten ruch na szachownicy"
            play.disabled = move === undefined
            const name = element("th", "", play)
            name.scope = "row"
            if (own?.recommended.uci === row.uci) {
                name.append(element("span", "badge recommended", "polecany"))
            }
            if (own?.chosen?.uci === row.uci) {
                name.append(element("span", "badge chosen", "twój wybór"))
            }
            const cells = [
                element("td", "number", formatShare(row.share)),
                element("td", "number", formatCount(row.games)),
                element("td", "", results(row)),
            ]
            if (own !== null) {
                cells.push(element("td", "number",
                    losses.has(row.uci) ? formatShare(losses.get(row.uci)) : "–"))
            }
            return element("tr", "", name, ...cells)
        })
        const head = element("tr", "", ...headings.map((heading) => {
            const cell = element("th", "", heading)
            cell.scope = "col"
            return cell
        }))
        return element("table", "", element("thead", "", head), element("tbody", "", ...rows))
    }

    return whenChanged((statistics, legalMoves, failure, own, building) => {
        if (failure !== null) {
            const message = element("p", "error", failure)
            message.setAttribute("role", "alert")
            container.replaceChildren(message, button("action", "Spróbuj ponownie", onRetry))
        } else if (statistics === null) {
            const waiting = building
                ? "Wczytuję dane explorera… Trwa budowanie, więc zapytanie czeka w kolejce."
                : "Wczytuję dane explorera…"
            container.replaceChildren(element("p", "muted", waiting))
        } else if (statistics.moves.length === 0) {
            container.replaceChildren(element("p", "muted",
                "Brak danych: explorer nie ma ruchów zagranych w tej pozycji."))
        } else {
            const name = statistics.opening === null ? "" : `${statistics.opening.name} · `
            container.replaceChildren(
                element("p", "muted", `${name}partie: ${formatCount(statistics.games)}`),
                element("div", "table-scroll", table(statistics, legalMoves, own)),
            )
        }
    })
}

function results({white, draws, black, games}) {
    const parts = [["white", white], ["draws", draws], ["black", black]]
    const bar = element("span", "results", ...parts.map(([kind, count]) => {
        const part = element("span", kind)
        part.style.flexGrow = String(count)
        return part
    }))
    bar.setAttribute("aria-hidden", "true")
    const text = parts.map(([, count]) => formatShare(count / games)).join(" / ")
    return element("div", "", bar, element("span", "results-text", text))
}
