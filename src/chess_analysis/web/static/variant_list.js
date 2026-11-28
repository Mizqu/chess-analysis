// The variants of a repertoire, with their shares.

import {formatShare} from "./formatting.js"
import {button, element, whenChanged} from "./rendering.js"

// `note` says why there is no repertoire to list.
export function createVariantList(container, {onSelect}) {
    return whenChanged((repertoire, selectedId, note) => {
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
            return element("li", "", choose)
        })
        container.replaceChildren(...summary, element("ul", "variants", ...items))
    })
}
