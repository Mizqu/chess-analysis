// The section of the catalog: the chosen opening, a card for each of its variants,
// the variants that a rebuild would add, the descriptions that Claude writes, and a
// board for a catalog position with a conversation with Claude beside it.

import {requestJson} from "./api.js"
import {createCatalogBoard} from "./catalog_board_view.js"
import {createCatalogCard} from "./catalog_card.js"
import {createChatPanel} from "./chat_panel.js"
import {createDescriptionRuns} from "./description_runs.js"
import {formatGameCount} from "./formatting.js"
import {formatBuildProgress} from "./opening_list.js"
import {button, element} from "./rendering.js"

// `settings`, `categories`, `lineStore` and `positionGames` are those of the boards
// of the page, and `onBuild(openingId)` starts a build of an opening's repertoire.
export function createCatalogView(
    section, {settings, categories, lineStore, positionGames, onBuild}) {
    const part = (name) => section.querySelector(`[data-${name}]`)
    const list = part("list")
    const openingChoice = part("openings")
    const describeAll = part("describe-all")
    const stop = part("stop")
    const runStatus = part("run")
    const notice = part("notice")
    const note = part("note")
    const suggestions = part("suggestions")
    const buildProgress = part("build-progress")
    const buildFailure = part("build-failure")
    const build = part("build")
    const cardList = part("cards")
    const boardRoot = part("board-view")

    // The openings, why builds were refused and why the openings are missing, as the
    // page knows them, see `showOpenings`.
    let openings = []
    let refusals = new Map()
    let openingsFailure = null
    // Opening id -> its button.
    const choices = new Map()
    let selected = null
    // The catalog of the selected opening, or null before it is loaded.
    let catalog = null
    // Why the latest load of the catalog failed, or null.
    let failure = null
    // Only the answer to the latest request for the catalog is shown.
    let latest = 0
    let visible = false
    // Variant id -> its card, of the opening `selected`.
    const cards = new Map()
    // The variant whose position was opened last, and where the list was scrolled.
    let left = null
    // Counts the lines of Claude's that were asked for, the places that were put back
    // and the closings of the board: a variant that is awaited for a line or a place
    // opens only if none of them came after it.
    let turns = 0

    const board = createCatalogBoard(boardRoot,
        {settings, categories, lineStore, positionGames, onClose: closeBoard})
    const runs = createDescriptionRuns({
        onChange: draw,
        onAnswered: async (openingId) => {
            if (openingId === selected) {
                await load()
            }
        },
    })

    const selectedOpening = () => openings.find((opening) => opening.id === selected)
    const findVariant = (variantId) =>
        catalog?.variants.find((variant) => variant.id === variantId)

    async function load() {
        latest += 1
        const request = latest
        const opening = selectedOpening()
        // An opening that is not built has no catalog.
        if (opening === undefined || opening.repertoire === null) {
            catalog = null
            failure = null
            draw()
            return
        }
        let answer = null
        let reason = null
        try {
            answer = await requestJson(`/api/catalog/${encodeURIComponent(opening.id)}`)
        } catch (error) {
            reason = error.message
        }
        if (request !== latest) {
            return
        }
        failure = reason
        catalog = answer ?? catalog
        draw()
    }

    function select(openingId) {
        selected = openingId
        catalog = null
        failure = null
        cards.clear()
        cardList.replaceChildren()
        list.scrollTop = 0
        draw()
        load()
    }

    // Asks Claude about one variant. A description that the user changed or approved
    // is replaced only after they agree.
    async function describe(variantId) {
        const openingId = selected
        // The saved description may be a newer one than the card shows.
        await load()
        const variant = findVariant(variantId)
        if (openingId !== selected || failure !== null || variant === undefined) {
            return
        }
        const saved = variant.description
        if (saved !== null && saved.state !== "generated") {
            cards.get(variantId).askReplacement()
        } else {
            runs.start(openingId, [variantId], {regenerate: saved !== null})
        }
    }

    function undescribed() {
        return (catalog?.variants ?? []).filter((variant) => variant.description === null)
    }

    async function describeMissing() {
        const openingId = selected
        await load()
        if (openingId === selected && failure === null) {
            runs.start(openingId, undescribed().map((variant) => variant.id))
        }
    }

    async function save(openingId, variantId, change) {
        const url = `/api/catalog/${encodeURIComponent(openingId)}`
            + `/variants/${encodeURIComponent(variantId)}/description`
        const description = await requestJson(url, {method: "PUT", body: change})
        if (catalog?.opening_id === openingId) {
            const variants = catalog.variants.map((variant) => variant.id === variantId
                ? {...variant, description}
                : variant)
            catalog = {...catalog, variants}
            draw()
        }
        // Also replaces an answer about the catalog that is older than the change.
        load()
    }

    const requestRepertoire = (openingId) =>
        requestJson(`/api/openings/${encodeURIComponent(openingId)}`)

    async function openPosition(variantId) {
        const opening = selectedOpening()
        const variant = findVariant(variantId)
        const repertoire = await requestRepertoire(opening.id)
        // The user may have turned to something else meanwhile.
        if (!visible || opening.id !== selected || board.isOpen()) {
            return
        }
        left = {variantId, scroll: list.scrollTop}
        list.hidden = true
        boardRoot.hidden = false
        try {
            board.open({opening, repertoire, variant})
        } catch (error) {
            closeBoard()
            throw error
        }
    }

    // The opening as the server holds it now: its repertoire and its catalog.
    const requestOpening = (openingId) => Promise.all([
        requestRepertoire(openingId),
        requestJson(`/api/catalog/${encodeURIComponent(openingId)}`),
    ])

    // Puts the board of a catalog position, `kept` as `board.capture` gave it, back as
    // it was at a jump from it, with the opening as the server holds it now. Resolves
    // to why that cannot be done, or null.
    async function restoreBoard(openingId, kept) {
        turns += 1
        const turn = turns
        // The user may turn to something else while the opening is awaited.
        const overtaken = () => turn !== turns || !visible
        try {
            const [repertoire, answer] = await requestOpening(openingId)
            if (overtaken()) {
                return null
            }
            const variant = answer.variants.find((entry) => entry.id === kept.variant.id)
            if (variant === undefined) {
                throw new Error("Repertuar zmienił się i nie ma już tego wariantu.")
            }
            catalog = answer
            failure = null
            draw()
            board.open({opening: selectedOpening(), repertoire, variant, wanted: kept.place})
        } catch (error) {
            if (overtaken()) {
                return null
            }
            closeBoard()
            return error.message
        }
        return null
    }

    // Puts a line of an answer about the variant `asked` on its board, opening that
    // variant in place of the shown one first.
    async function showAskedLine(asked, line) {
        turns += 1
        if (board.shows(asked)) {
            board.showLine(line)
            return
        }
        const turn = turns
        const {opening_id: openingId, variant_id: variantId} = asked
        const [repertoire, answer] = await requestOpening(openingId)
        // The user may have turned to something else meanwhile.
        if (turn !== turns || !visible) {
            return
        }
        const opening = openings.find((entry) => entry.id === openingId)
        const variant = answer.variants.find((entry) => entry.id === variantId)
        if (variant === undefined) {
            throw new Error("Tego wariantu nie ma już w repertuarze debiutu.")
        }
        board.open({opening, repertoire, variant})
        // "Wróć do katalogu" leads to the card of the variant that is shown now.
        if (openingId === selected) {
            left = {...left, variantId}
        } else {
            left = {variantId, scroll: 0}
            select(openingId)
        }
        board.showLine(line)
    }

    function closeBoard() {
        turns += 1
        board.close()
        boardRoot.hidden = true
        list.hidden = false
        list.scrollTop = left.scroll
        cards.get(left.variantId)?.focus()
        load()
    }

    function createCard(openingId, color, variantId) {
        return createCatalogCard({
            color,
            onDescribe: () => describe(variantId),
            onReplace: () => runs.start(openingId, [variantId], {regenerate: true}),
            onStop: runs.stop,
            onSave: (change) => save(openingId, variantId, change),
            onOpen: () => openPosition(variantId),
        })
    }

    function drawChoices() {
        for (const opening of openings) {
            if (!choices.has(opening.id)) {
                const choice = button("", opening.name, () => {
                    if (opening.id !== selected) {
                        select(opening.id)
                    }
                })
                choices.set(opening.id, choice)
                openingChoice.append(choice)
            }
            choices.get(opening.id)
                .setAttribute("aria-pressed", String(opening.id === selected))
        }
    }

    // What stands above the cards: why there are none, and the build of the opening.
    function drawNotice() {
        const opening = selectedOpening()
        const unbuilt = opening !== undefined && opening.repertoire === null
        let text = ""
        let broken = false
        if (openingsFailure !== null) {
            text = `Nie udało się wczytać debiutów: ${openingsFailure}`
            broken = true
        } else if (opening === undefined) {
            text = "Wczytywanie debiutów…"
        } else if (unbuilt) {
            text = "Debiut nie jest jeszcze zbudowany. Zbuduj go, aby zobaczyć katalog."
        } else if (failure !== null) {
            text = `Nie udało się wczytać katalogu: ${failure}`
            broken = true
        } else if (catalog === null) {
            text = "Wczytywanie katalogu…"
        }
        note.textContent = text
        note.hidden = text === ""
        note.classList.toggle("error", broken)

        const missing = unbuilt ? [] : catalog?.rebuild_suggestions ?? []
        suggestions.replaceChildren(...missing.map(({name, games}) => element("li", "",
            `Przebuduj, aby dodać wariant ${name} (${formatGameCount(games)})`)))
        suggestions.hidden = missing.length === 0

        const running = openings.find((entry) => entry.build?.status === "running")
        const building = running !== undefined && running.id === selected
        buildProgress.hidden = !building
        buildProgress.textContent = building
            ? `Trwa budowanie. ${formatBuildProgress(running.build.progress)}` : ""
        let reason = refusals.get(selected) ?? ""
        if (reason === "" && opening?.build?.status === "failed") {
            reason = `Budowanie nie powiodło się: ${opening.build.error}`
        }
        buildFailure.textContent = reason
        buildFailure.hidden = reason === ""
        build.hidden = !unbuilt && missing.length === 0
        build.textContent = unbuilt ? "Zbuduj" : "Przebuduj"
        // One build runs at a time.
        build.disabled = running !== undefined
        build.title = running === undefined
            ? "" : `Trwa budowanie debiutu „${running.name}”.`
        notice.hidden = note.hidden && suggestions.hidden && buildProgress.hidden
            && buildFailure.hidden && build.hidden
    }

    function drawRun() {
        const run = runs.current()
        const missing = undescribed().length
        describeAll.disabled = run !== null || missing === 0
        describeAll.title = catalog !== null && missing === 0
            ? "Każdy wariant ma już opis"
            : "Claude opisze po kolei warianty bez opisu"
        stop.hidden = run === null
        let text = ""
        if (run === null) {
            const ended = runs.ended()
            text = ended?.openingId === selected ? ended.text : ""
        } else {
            const what = run.variantIds.length === 1
                ? "Claude pisze opis"
                : `Claude opisuje wariant ${run.done + 1} z ${run.variantIds.length}`
            const elsewhere = openings.find((opening) => opening.id === run.openingId)
            const where = run.openingId === selected
                ? "" : ` w debiucie „${elsewhere.name}”`
            text = `${what}${where}…`
        }
        runStatus.textContent = text
    }

    function drawCards() {
        const variants = catalog?.variants ?? []
        const listed = new Set(variants.map((variant) => variant.id))
        for (const [id, card] of cards) {
            if (!listed.has(id)) {
                card.element.remove()
                cards.delete(id)
            }
        }
        const run = runs.current()
        const mine = run?.openingId === selected
        variants.forEach((variant, position) => {
            let card = cards.get(variant.id)
            if (card === undefined) {
                card = createCard(selected, catalog.color, variant.id)
                cards.set(variant.id, card)
            }
            // Only what is out of place moves: a moved field would lose the focus.
            if (cardList.children[position] !== card.element) {
                cardList.insertBefore(card.element, cardList.children[position] ?? null)
            }
            const writing = mine && run.variantId === variant.id
            const turn = mine ? run.variantIds.indexOf(variant.id) : -1
            card.show(variant, {
                writing: writing ? run.output : null,
                queued: mine && turn > run.variantIds.indexOf(run.variantId),
                busy: run !== null,
                failure: runs.failure(selected, variant.id),
            })
        })
    }

    function draw() {
        if (!visible) {
            return
        }
        drawChoices()
        drawNotice()
        drawRun()
        drawCards()
    }

    // One conversation for the whole catalog: it stays while the board turns to other
    // variants and openings, and while the view is closed.
    createChatPanel(boardRoot.querySelector("[data-chat]"), {
        context: board.question,
        conversation: {catalog: true},
        // A line of an answer about another variant waits until the user asks for it.
        onLine: (asked, line) => {
            if (board.shows(asked)) {
                board.showLine(line)
            }
        },
        onShowLine: showAskedLine,
    })

    describeAll.addEventListener("click", describeMissing)
    stop.addEventListener("click", runs.stop)
    build.addEventListener("click", () => onBuild(selected))

    return {
        show(shown) {
            if (shown === visible) {
                return
            }
            visible = shown
            if (visible) {
                draw()
                // Games, their variants and the descriptions may be others by now.
                load()
            }
        },

        // What the page knows about the openings now: `openings` as the server lists
        // them, `refusals` of builds by opening id, and why they could not be loaded.
        showOpenings(known) {
            openings = known.openings
            refusals = known.refusals
            openingsFailure = known.failure ?? null
            if (selected === null && openings.length > 0) {
                selected = openings[0].id
                if (visible) {
                    load()
                }
            }
            draw()
        },

        // A build of the opening is over.
        refresh(openingId) {
            if (openingId === selected && visible) {
                load()
            }
        },

        // The board of the opened position, to put it back after a jump from it:
        // `{name, restore}`, see visit_history.js.
        capture() {
            const openingId = selected
            const kept = board.capture()
            return {
                name: `katalog, ${kept.variant.name}`,
                restore: () => restoreBoard(openingId, kept),
            }
        },

        // Moves along the line of an opened position as the control `name` does,
        // "back" or "forward". Returns false while no position is open.
        step(name) {
            if (!board.isOpen()) {
                return false
            }
            board.step(name)
            return true
        },
    }
}
