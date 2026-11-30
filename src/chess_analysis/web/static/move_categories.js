// The categories of the moves played on a board: what the page has learnt about
// them since it was loaded, their badges, and the legend of the badges.

import {element} from "./rendering.js"

const NAMES = {
    book: "książkowy",
    brilliant: "genialny",
    great: "wspaniały",
    best: "najlepszy",
    excellent: "bardzo dobry",
    good: "dobry",
    inaccuracy: "niedokładność",
    mistake: "błąd",
    blunder: "poważny błąd",
    miss: "przeoczenie",
}

// The categories by the way to the position after the move, a `{start, moves}` as
// `pathOf` of navigation.js gives it, so that a move keeps its category while the
// user steps back and forth.
export function createCategoryMemory() {
    // Key of a path -> `{category, bookUnknown}` of its last move.
    const known = new Map()
    const listeners = new Set()
    const keyOf = ({start, moves}) => JSON.stringify([start, moves])

    return {
        // `classification` is the data of a `classification` event about the last
        // move of `path`.
        remember(path, {category, book_unknown: bookUnknown}) {
            const key = keyOf(path)
            const before = known.get(key)
            if (before?.category === category && before.bookUnknown === bookUnknown) {
                return
            }
            known.set(key, {category, bookUnknown})
            for (const listener of listeners) {
                listener()
            }
        },

        // The category of the last move of `path`, `{category, bookUnknown}`, or null.
        of: (path) => known.get(keyOf(path)) ?? null,

        // `listener` is called after each change.
        subscribe(listener) {
            listeners.add(listener)
        },
    }
}

// The categories on a board that shows a game: of the game's moves those of its
// analysis, which `fix` gives, and of any other move what `memory` knows. Used like
// a memory of its own.
export function createGameCategories(memory) {
    // The UCI moves of the game from the initial position, and their categories as
    // `of` gives them, null where the analysis has none.
    let game = {moves: [], categories: []}
    const listeners = new Set()

    function notify() {
        for (const listener of listeners) {
            listener()
        }
    }

    // Whether `path` leads to a position of the game, past its first move at least.
    function inGame({start, moves}) {
        return start === null && moves.length > 0
            && moves.every((move, index) => move === game.moves[index])
    }

    memory.subscribe(notify)

    return {
        fix(moves, categories) {
            game = {moves, categories}
            notify()
        },

        remember: memory.remember,
        of: (path) => (inGame(path) ? game.categories[path.moves.length - 1] : memory.of(path)),

        subscribe(listener) {
            listeners.add(listener)
        },
    }
}

export function describeCategory({category, bookUnknown}) {
    return bookUnknown ? `${NAMES[category]}, bez danych o teorii` : NAMES[category]
}

// The badge of a category that the memory gives, see move_categories.css.
export function categoryBadge(known) {
    const badge = element("span", `move-category ${known.category}`)
    badge.classList.toggle("without-theory", known.bookUnknown)
    badge.title = describeCategory(known)
    return badge
}

// The legend of the badges, from the template of the page.
export function categoryLegend() {
    return document.getElementById("category-legend").content.cloneNode(true)
}

// Returns `mark(button, path, name)`, which puts on a move button of `container` the
// category of the move that leads along `path`, and names the button with it after
// `name`. The marked buttons follow what the memory learns later.
export function createMoveMarks(container, memory) {
    // Button -> `{path, name}`.
    const marked = new WeakMap()

    function draw(button) {
        const {path, name} = marked.get(button)
        const known = memory.of(path)
        if (known === null) {
            button.querySelector(".move-category")?.remove()
            button.setAttribute("aria-label", name)
            return
        }
        const label = `${name}, ${describeCategory(known)}`
        // A badge that says the same stays, under a pointer that may be on it.
        if (button.getAttribute("aria-label") === label) {
            return
        }
        button.querySelector(".move-category")?.remove()
        const badge = categoryBadge(known)
        badge.setAttribute("aria-hidden", "true")
        button.append(badge)
        button.setAttribute("aria-label", label)
    }

    memory.subscribe(() => {
        for (const button of container.querySelectorAll("[data-marked-move]")) {
            draw(button)
        }
    })

    return (button, path, name) => {
        button.dataset.markedMove = ""
        marked.set(button, {path, name})
        draw(button)
    }
}
