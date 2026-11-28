// The opponent's mistakes of a variant, each with the line that punishes it.

import {formatLine, formatShare, numberedMove, sideToMove} from "./formatting.js"
import {findVariant, mistakePlace} from "./navigation.js"
import {button, element, whenChanged} from "./rendering.js"

// `onShow(number)` puts the mistake and its punishment on the board.
export function createMistakeList(section, {onShow}) {
    const container = section.querySelector("[data-content]")
    return whenChanged((repertoire, variantId, shown) => {
        const variant = findVariant(repertoire, variantId)
        section.hidden = variant === null
        if (variant === null) {
            return
        }
        if (variant.mistakes.length === 0) {
            container.replaceChildren(
                element("p", "muted", "Brak częstych błędów w tym wariancie."))
            return
        }
        const items = variant.mistakes.map((mistake, number) => {
            const {line} = mistakePlace(repertoire, variant, number)
            const before = line[mistake.ply].fen
            const show = button("mistake", "", () => onShow(number))
            show.setAttribute("aria-pressed", String(number === shown))
            show.append(
                element("strong", "", `${numberedMove(before, mistake.move.san)}?`),
                element("span", "", `udział ${formatShare(mistake.share)} · `
                    + `strata ${formatShare(mistake.loss)}`),
            )
            if (mistake.only_move) {
                show.append(element("span", "badge", "tylko jeden ruch"))
            }
            const punishment = formatLine(
                mistake.move.fen, mistake.punishment.map((move) => move.san))
            const answer = sideToMove(mistake.move.fen) === repertoire.color ? "Kara" : "Dalej"
            show.append(element("span", "punishment",
                punishment ? `${answer}: ${punishment}` : "Ten ruch kończy partię."))
            return element("li", "", show)
        })
        container.replaceChildren(element("ol", "mistakes", ...items))
    })
}
