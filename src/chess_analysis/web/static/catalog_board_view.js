// A catalog position on a board of its own, with the live analysis and the checkpoint:
// the user walks the main line of the variant, tries moves from it and reads the
// description of the position beside the board. The board also shows the lines of
// Claude's from the conversation of the catalog.

import {createAnalysedBoard} from "./analysed_board.js"
import {descriptionMarks, descriptionParts} from "./catalog_description.js"
import {INITIAL_FEN, formatLine, positionKey, samePosition} from "./formatting.js"
import {categoryLegend} from "./move_categories.js"
import {createMoveList} from "./move_list.js"
import * as navigation from "./navigation.js"
import {createPieceMarks} from "./piece_marks.js"
import {createPositions} from "./positions.js"
import {createSavedLines} from "./saved_lines.js"

// Fills the `root` of the view. `settings` are those of engine_settings.js,
// `categories` is a memory of move_categories.js, `lineStore` the store of the saved
// lines, `positionGames(section)` makes a card of position_games.js, and `onClose()`
// is asked to leave the view.
export function createCatalogBoard(
    root, {settings, categories, lineStore, positionGames, onClose}) {
    const part = (name) => root.querySelector(`[data-${name}]`)
    const title = part("title")
    const line = part("line")
    const problem = part("problem")
    const description = part("description")
    const games = positionGames(part("position-games"))
    // Made when the view is first shown: a hidden board has no size.
    let board = null
    let marks = null
    // `{opening, repertoire, variant, catalogIndex, place}`: the variant as the
    // catalog gives it, the place of its position on the main line of the repertoire
    // and the place of the board, see navigation.js. Null while the view is closed.
    let shown = null
    // Position -> a path to it from the initial position, for the positions that the
    // board has shown.
    const shownPaths = new Map()
    const positions = createPositions(render, {askExplorer: false})
    const savedLines = createSavedLines(part("saved-lines"), {
        store: lineStore,
        onOpen: (saved) => replace(navigation.savedLinePlace(shown.place, saved)),
        // "Pozycja katalogowa" does so only past the position or off the line.
        keeping: ["Początek", "Wróć do wariantu"],
    })
    const renderMoves = createMoveList(part("moves"), {
        categories,
        onGoTo: (index) => navigate(navigation.goTo(shown.place, index)),
        onExplored: (count) => navigate(
            {...shown.place, explored: shown.place.explored.slice(0, count)}),
    })
    part("record").append(categoryLegend())

    function mainLinePlace(index) {
        const built = navigation.findVariant(shown.repertoire, shown.variant.id)
        return navigation.variantPlace(shown.repertoire, built, index)
    }

    // As on the study page: a control with `endsRecording(place)` true takes no move
    // back, though it may leave moves of a recorded line, which the line keeps.
    const controls = {
        first: {
            enabled: (place) => place.index > 0 || place.explored.length > 0,
            go: (place) => navigation.goTo(place, 0),
            endsRecording: () => true,
        },
        back: {enabled: navigation.canStepBack, go: navigation.stepBack},
        forward: {enabled: navigation.canStepForward, go: navigation.stepForward},
        position: {
            enabled: (place) => navigation.isOffVariant(place)
                || place.index !== shown.catalogIndex,
            go: () => mainLinePlace(shown.catalogIndex),
            // From earlier on the main line the moves to the position are played.
            endsRecording: (place) => navigation.isOffVariant(place)
                || place.index > shown.catalogIndex,
        },
        return: {
            enabled: navigation.isOffVariant,
            go: (place) => navigation.returnToVariant(shown.repertoire, place),
            endsRecording: () => true,
        },
    }

    function render() {
        if (shown === null) {
            return
        }
        const {opening, repertoire, variant, place} = shown
        const {fen} = navigation.currentPosition(place)
        board.show(opening.color, fen, navigation.pathOf(place))
        games.show({fen, color: opening.color})
        positions.show(fen)
        const {legalMoves, failure} = positions.get(fen)
        problem.hidden = failure === null
        problem.textContent = failure === null
            ? "" : `Nie udało się wczytać ruchów tej pozycji: ${failure}`
        for (const [name, control] of Object.entries(controls)) {
            root.querySelector(`[data-step="${name}"]`).disabled = !control.enabled(place)
        }
        renderMoves(repertoire, place, opening.fen)
        const path = navigation.boardPath(place)
        if (path !== null) {
            shownPaths.set(positionKey(fen), path)
        }
        savedLines.show({
            context: {opening_id: opening.id},
            subject: `catalog/${opening.id}/${variant.id}`,
            path,
            canMove: legalMoves.length > 0,
        })
        marks.show(opening.color, samePosition(fen, variant.fen)
            ? descriptionMarks(variant.fen, variant.description) : [])
    }

    // Scrolls the move list, and nothing else, so that the shown move is in sight.
    function revealCurrentMove() {
        const list = part("moves")
        const current = list.querySelector('[aria-current="step"]')
        if (current !== null) {
            const area = list.getBoundingClientRect()
            const move = current.getBoundingClientRect()
            list.scrollTop += Math.max(0, move.bottom - area.bottom)
                + Math.min(0, move.top - area.top)
        }
    }

    function navigate(place) {
        shown.place = place
        render()
        revealCurrentMove()
    }

    // Shows a place without taking moves back: a recording ends and keeps its moves.
    function replace(place) {
        savedLines.end()
        navigate(place)
    }

    function use(control) {
        const show = control.endsRecording?.(shown.place) ? replace : navigate
        show(control.go(shown.place))
    }

    for (const [name, control] of Object.entries(controls)) {
        root.querySelector(`[data-step="${name}"]`)
            .addEventListener("click", () => use(control))
    }
    part("close").addEventListener("click", onClose)

    return {
        // Shows the catalog position of `variant`, a variant of the catalog of
        // `opening`, whose repertoire is `repertoire`, in place of what the view
        // shows, or the board in the place `wanted`, one that it has been in. Throws
        // when the repertoire no longer leads to that position or place, and then
        // changes nothing. The view must be on the screen.
        open({opening, repertoire, variant, wanted = null}) {
            const built = navigation.findVariant(repertoire, variant.id)
            const catalogIndex = variant.moves.length - repertoire.opening_moves.length
            const atPosition = built === null
                ? null : navigation.variantPlace(repertoire, built, catalogIndex)
            if (atPosition === null
                || !samePosition(navigation.currentPosition(atPosition).fen, variant.fen)) {
                throw new Error("Repertuar zmienił się od wczytania katalogu.")
            }
            const place = wanted === null ? atPosition : navigation.placeIn(wanted, repertoire)
            if (place === null) {
                throw new Error("Repertuar zmienił się i nie ma już tej linii.")
            }
            board ??= createAnalysedBoard({
                row: root.querySelector(".board-row"),
                panel: part("analysis"),
                settings,
                categories,
                legalMoves: () => (shown === null ? [] : positions.get(
                    navigation.currentPosition(shown.place).fen).legalMoves),
                onMove: (move) => navigate(navigation.play(shown.place, move)),
            })
            // Over the board, which is in its container by now.
            marks ??= createPieceMarks(root.querySelector(".board"), {passive: true})
            // A recording of what was shown before keeps its moves.
            savedLines.end()
            shown = {opening, repertoire, variant, catalogIndex, place}
            title.textContent = variant.name
            line.textContent = `${opening.name} · `
                + formatLine(INITIAL_FEN, variant.moves.map((move) => move.san))
            description.replaceChildren(
                ...descriptionParts(variant.fen, variant.description))
            // Which lines of games the opening shows follows from its repertoire.
            savedLines.refresh()
            render()
            revealCurrentMove()
        },

        close() {
            savedLines.end()
            shown = null
            board?.conceal()
            games.conceal()
        },

        // Moves along the line as the control `name` does, "back" or "forward".
        step(name) {
            const control = controls[name]
            if (shown !== null && control.enabled(shown.place)) {
                use(control)
            }
        },

        isOpen: () => shown !== null,

        // `{variant, place}` of the open view: the variant as the catalog gives it
        // and the place of the board.
        capture: () => ({variant: shown.variant, place: shown.place}),

        // What a question about the board tells Claude besides its message, or null
        // while the view is closed.
        question() {
            if (shown === null) {
                return null
            }
            return {
                catalog: true,
                opening_id: shown.opening.id,
                variant_id: shown.variant.id,
                fen: navigation.currentPosition(shown.place).fen,
            }
        },

        // Whether the view shows the variant that the question `asked` was about.
        shows({opening_id: openingId, variant_id: variantId}) {
            return shown?.opening.id === openingId && shown.variant.id === variantId
        },

        // Puts a line of Claude's on the board of the shown variant.
        showLine(line) {
            const known = {shownPaths, repertoire: shown.repertoire}
            replace(navigation.claudePlace(shown.place, line, known))
        },
    }
}
