// The user's own move: what the repertoire plays in a position, and the choices
// that change it.

import {formatShare, numberedMove, samePosition, sideToMove} from "./formatting.js"
import {findOnMainLines} from "./navigation.js"
import {button, element, whenChanged} from "./rendering.js"

// What the repertoire says about the user's move in a position of the variant's
// main line, or null for any other position.
export function ownPositionAt(repertoire, variant, fen) {
    if (variant === null) {
        return null
    }
    return variant.own_positions.find((own) => samePosition(fen,
        own.ply === 0 ? repertoire.start_fen : variant.moves[own.ply - 1].fen)) ?? null
}

function lossWarning() {
    return element("p", "warning",
        "Uwaga: ten ruch traci więcej, niż repertuar dopuszcza dla polecanego.")
}

// `onChoose(fen, uci)` saves a move of the user's own; a null move restores the
// recommended one.
export function createOwnMovePanel(section, {onChoose}) {
    const container = section.querySelector("[data-content]")
    // The move picked in the list, kept while its position stays on the board.
    let picked = null

    function position(own) {
        const lines = []
        const recommended = own.candidates.find((move) => move.uci === own.recommended.uci)
        const line = element("p", "", "Polecany: ", element("strong", "", own.recommended.san))
        if (recommended !== undefined) {
            line.append(` · strata ${formatShare(recommended.loss)}`)
        }
        if (own.out_of_practice) {
            const badge = element("span", "badge", "spoza praktyki")
            badge.title = "Żaden często grany ruch nie jest dość dobry; to ruch silnika."
            line.append(" ", badge)
        }
        lines.push(line)
        if (own.chosen !== null) {
            lines.push(element("p", "", "Twój wybór: ", element("strong", "", own.chosen.san),
                ` · strata ${formatShare(own.loss)}`))
        }
        if (own.warning) {
            lines.push(lossWarning())
        }
        return lines
    }

    return whenChanged((repertoire, fen, own, legalMoves, building, failure) => {
        section.hidden = repertoire === null || sideToMove(fen) !== repertoire.color
        if (section.hidden) {
            container.replaceChildren()
            return
        }
        const saved = repertoire.choices.find((choice) => samePosition(choice.fen, fen)) ?? null
        const parts = own === null
            ? [element("p", "muted", "Ta pozycja nie leży na linii pokazanego wariantu.")]
            : position(own)
        // The variants follow the saved choices only after a build that succeeds.
        const remedy = building ? "" : " Zbuduj debiut ponownie."
        if (saved !== null && saved.move.uci !== own?.chosen?.uci) {
            const {assessment} = saved
            const loss = assessment === null ? "" : ` · strata ${formatShare(assessment.loss)}`
            let pending = ""
            if (own !== null) {
                pending = ` Repertuar jeszcze go nie uwzględnia.${remedy}`
            } else if (assessment === null) {
                pending = ` Strata nie jest jeszcze policzona.${remedy}`
            }
            parts.push(element("p", "notice",
                `Zapisany wybór: ${saved.move.san}${loss}.${pending}`))
            if (assessment?.warning) {
                parts.push(lossWarning())
            }
        } else if (saved === null && own !== null && own.chosen !== null) {
            parts.push(element("p", "notice",
                `Wybór jest usunięty, ale repertuar jeszcze go uwzględnia.${remedy}`))
        }

        const select = element("select", "")
        const sorted = [...legalMoves].sort((a, b) => a.san.localeCompare(b.san, "en"))
        select.append(...sorted.map((move) => {
            const option = element("option", "", move.san)
            option.value = move.uci
            return option
        }))
        const preferred = [
            picked !== null && samePosition(picked.fen, fen) ? picked.uci : null,
            saved?.move.uci,
            own?.recommended.uci,
        ].find((uci) => legalMoves.some((move) => move.uci === uci))
        if (preferred !== undefined) {
            select.value = preferred
        }
        select.addEventListener("change", () => {
            picked = {fen, uci: select.value}
        })
        const choose = button("action", "Ustaw jako mój ruch", () => onChoose(fen, select.value))
        choose.disabled = building || legalMoves.length === 0
        const actions = element("div", "actions",
            element("label", "", "Mój ruch: ", select), choose)
        if (saved !== null) {
            const restore = button("action", "Przywróć polecany", () => onChoose(fen, null))
            restore.disabled = building
            actions.append(restore)
        }
        if (legalMoves.length > 0 || own !== null) {
            parts.push(actions)
        }
        if (building) {
            parts.push(element("p", "muted", "Wybór można zmienić po zakończeniu budowania."))
        }
        if (failure !== null) {
            const message = element("p", "error", failure)
            message.setAttribute("role", "alert")
            parts.push(message)
        }
        container.replaceChildren(...parts)
    })
}

// Every saved choice, also one that no main line passes through any more.
export function createChoiceList(section, {onShow, onRestore}) {
    const container = section.querySelector("[data-content]")
    return whenChanged((repertoire, building) => {
        section.hidden = repertoire === null || repertoire.choices.length === 0
        if (section.hidden) {
            container.replaceChildren()
            return
        }
        const items = repertoire.choices.map((choice) => {
            const found = findOnMainLines(repertoire, choice.fen)
            let where = "poza liniami wariantów"
            if (found !== null) {
                const {variant, index} = found
                const after = index === 0
                    ? "pozycja wyjściowa"
                    : `po ${numberedMove(index === 1
                        ? repertoire.start_fen
                        : variant.moves[index - 2].fen, variant.moves[index - 1].san)}`
                where = `${variant.name}, ${after}`
            }
            const restore = button("action", "Przywróć polecany", () => onRestore(choice.fen))
            restore.disabled = building
            const {assessment} = choice
            const loss = assessment === null
                ? "strata jeszcze niepoliczona"
                : `strata ${formatShare(assessment.loss)}`
            const entry = element("li", "",
                element("p", "", element("strong", "", choice.move.san), ` · ${where} · ${loss}`))
            if (assessment?.warning) {
                entry.append(lossWarning())
            }
            entry.append(element("div", "actions",
                button("action", "Pokaż", () => onShow(choice)), restore))
            return entry
        })
        container.replaceChildren(element("ul", "choices", ...items))
    })
}
