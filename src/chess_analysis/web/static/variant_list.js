// The variants of a repertoire, with their shares and the practice progress.

import {formatDate, formatShare} from "./formatting.js"
import {button, element, whenChanged} from "./rendering.js"

// `onSelect(variantId)` shows a variant and `onPractise(variantId)` practises it,
// or a drawn one when the id is null. `note` says why there is no repertoire to
// list and `progress` maps a variant id to what was saved about practising it.
export function createVariantList(container, {onSelect, onPractise}) {
    return whenChanged((repertoire, selectedId, note, progress) => {
        if (repertoire === null) {
            container.replaceChildren(element("p", "muted", note))
            return
        }
        const count = repertoire.variants.length
        const summary = [
            element("p", "muted", `Pokrycie wariantów: ${formatShare(repertoire.coverage)}`),
        ]
        if (count < repertoire.requested_variants) {
            summary.push(element("p", "notice",
                `Liczba wariantów: ${count} z ${repertoire.requested_variants}. `
                + "Dane explorera nie mają więcej grup."))
        }
        if (count > 0) {
            const draw = button("action", "Ćwicz losowy wariant", () => onPractise(null))
            draw.title = "Losuje wariant; częstszy wariant wypada częściej"
            summary.push(element("div", "actions", draw))
        }
        const items = repertoire.variants.map((variant) => {
            const choose = button("variant", "", () => onSelect(variant.id))
            choose.setAttribute("aria-pressed", String(variant.id === selectedId))
            choose.append(
                element("span", "variant-name", variant.name),
                element("span", "variant-share", formatShare(variant.share)),
            )
            if (variant.low_data) {
                choose.append(element("span", "badge", "mało danych"))
            }
            const practise = button("action", "Ćwicz", () => onPractise(variant.id))
            practise.setAttribute("aria-label", `Ćwicz: ${variant.name}`)
            const saved = element("span", "muted", progressText(progress[variant.id]))
            return element("li", "", choose,
                element("div", "variant-practice", saved, practise))
        })
        container.replaceChildren(...summary, element("ul", "variants", ...items))
    })
}

function progressText(progress) {
    if (progress === undefined) {
        return "Jeszcze niećwiczony"
    }
    return `Przejścia: ${progress.runs} · błędy ostatnio: ${progress.last_mistakes} · `
        + formatDate(progress.last_date)
}
