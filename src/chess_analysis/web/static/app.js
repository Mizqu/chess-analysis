// The page: composes the study page (the opening list, the board and the panels
// around it) and the other sections.

import {createAnalysedBoard} from "./analysed_board.js"
import {requestJson} from "./api.js"
import {followBuild} from "./builds.js"
import {createCatalogView} from "./catalog_view.js"
import {createChatPanel} from "./chat_panel.js"
import {createEngineSettings} from "./engine_settings.js"
import {createExplanationPanel} from "./explanation_panel.js"
import {positionKey} from "./formatting.js"
import {createMistakeList} from "./mistake_list.js"
import {categoryLegend, createCategoryMemory} from "./move_categories.js"
import {createGamesView} from "./games_view.js"
import {createMoveList} from "./move_list.js"
import * as navigation from "./navigation.js"
import {createOpeningList} from "./opening_list.js"
import {createChoiceList, createOwnMovePanel, ownPositionAt} from "./own_move.js"
import {createPositionGames} from "./position_games.js"
import {createPositionSearchSettings} from "./position_search_settings.js"
import {createPositions} from "./positions.js"
import {createPracticeView} from "./practice_view.js"
import {createSavedLineStore} from "./saved_line_store.js"
import {createSavedLines} from "./saved_lines.js"
import {createSections} from "./sections.js"
import {createStatisticsTable} from "./statistics_table.js"
import {createTabs} from "./tabs.js"
import {createVariantList} from "./variant_list.js"
import {createVisitHistory} from "./visit_history.js"

// How long to wait before asking again after the connection to a build was lost.
const RECONNECT_MILLISECONDS = 2000

const state = {
    openings: [],
    openingId: null,
    // Of the selected opening; null while it is not built or not loaded.
    repertoire: null,
    // Why the repertoire of a built opening could not be loaded.
    repertoireFailure: null,
    // Where the board is, see navigation.js.
    place: null,
    // Opening id -> why the server did not start its build.
    refusals: new Map(),
    // Why a choice was not saved: `{fen, message}`.
    choiceFailure: null,
}
// Only the answer to the latest request for a repertoire is used.
let repertoireRequest = 0
const followed = new Set()
// Position -> a path to it from the initial position, for the positions that the
// board has shown.
const shownPaths = new Map()

const section = (id) => document.getElementById(id)
const statusLine = section("status")
const sections = createSections(document)
// The places that were left for a game of a position, to come back to.
const visits = createVisitHistory({
    button: document.querySelector("[data-visit-return]"),
    notice: section("visit-problem"),
    capture: capturePlace,
})
// What is listed beside the board: the moves, the mistakes or the statistics.
const record = createTabs(section("record"))
const positions = createPositions(render)
// Shared by the analysis panels of every board.
const engineSettings = createEngineSettings()
// The categories of the moves, shared by every board and move list.
const categories = createCategoryMemory()
// The range of the games of a position, shared by the card beside every board.
const searchSettings = createPositionSearchSettings()
// Puts the card of the games of a position into `section`. A chosen game opens its
// review at the position, from which the user can come back.
const positionGames = (section) => createPositionGames(section, {
    settings: searchSettings,
    onSelect: ({uuid, ply}) => visits.jump(`games/${uuid}/${ply}`),
})
const board = createAnalysedBoard({
    row: section("study").querySelector(".board-row"),
    panel: section("analysis"),
    settings: engineSettings,
    categories,
    legalMoves: () => positions.get(shownFen()).legalMoves,
    onMove: playMove,
})
const studyGames = positionGames(section("position-games-study"))
const renderOpenings = createOpeningList(section("openings"), {
    onSelect: selectOpening,
    onBuild: startBuild,
})
const renderVariants = createVariantList(section("variants"), {
    onSelect: (variantId) => replaceBoard(navigation.variantPlace(
        state.repertoire, navigation.findVariant(state.repertoire, variantId))),
    onPractise: (variantId) => {
        savedLines.end()
        practice.start(state.openingId, variantId)
    },
})
const lineStore = createSavedLineStore()
const savedLines = createSavedLines(section("saved-lines"),
    {store: lineStore, onOpen: showSavedLine, keeping: ["Początek", "Wróć do wariantu"]})
const games = createGamesView(document.querySelector('[data-section="games"]'),
    {settings: engineSettings, categories, lineStore, positionGames})
sections.follow((name, detail) => games.show(name === "games", detail))
const catalog = createCatalogView(document.querySelector('[data-section="catalog"]'), {
    settings: engineSettings,
    categories,
    lineStore,
    positionGames,
    onBuild: (openingId) => startBuild(openingId, false),
})
sections.follow((name) => catalog.show(name === "catalog"))
// Takes the place of the study page, which would give the moves away.
const practice = createPracticeView(section("practice"), {
    study: section("study"),
    settings: engineSettings,
    categories,
    positionGames,
    savedLines: createSavedLines(section("practice").querySelector("[data-saved-lines]"), {
        store: lineStore,
        // The line is stepped through on the board of the study page.
        onOpen: (line) => {
            practice.close()
            showSavedLine(line)
        },
    }),
    onProgress: (openingId, variantId, progress) => {
        const entry = opening(openingId)
        entry.practice = {...entry.practice, [variantId]: progress}
        render()
    },
})
const renderChoices = createChoiceList(section("choices"), {
    onShow: showChoice,
    onRestore: (fen) => saveChoice(fen, null),
})
section("record").append(categoryLegend())
const renderMoves = createMoveList(section("moves"), {
    categories,
    scroller: section("moves-tab"),
    onGoTo: (index) => navigate(navigation.goTo(state.place, index)),
    onExplored: (count) => navigate(
        {...state.place, explored: state.place.explored.slice(0, count)}),
})
const renderMistakes = createMistakeList(section("mistakes"), {
    onShow: (number) => replaceBoard(
        navigation.mistakePlace(state.repertoire, shownVariant(), number)),
})
const renderOwnMove = createOwnMovePanel(section("own-move"), {onChoose: saveChoice})
const renderStatistics = createStatisticsTable(section("statistics"), {
    onPlay: playMove,
    onRetry: () => {
        positions.retry()
        render()
    },
})
const explanation = createExplanationPanel(section("explanation"), {
    onSaved: async (openingId) => {
        if (openingId === state.openingId) {
            await loadRepertoire()
        }
    },
})
createChatPanel(section("chat"), {
    context: () => state.place === null
        ? null
        : {fen: shownFen(), opening_id: state.openingId, variant_id: state.place.variantId},
    // A line of an answer about another opening waits until the user asks for it.
    onLine: ({opening_id: openingId}, line) => {
        if (openingId === state.openingId) {
            showLine(line)
        }
    },
    onShowLine: async ({opening_id: openingId}, line) => {
        if (openingId !== state.openingId) {
            await selectOpening(openingId)
        }
        if (openingId === state.openingId) {
            showLine(line)
        }
    },
})

// A control with `endsRecording(place)` true takes no move back, though it may leave
// moves of a recorded line: the recording ends and the line keeps them.
const controls = {
    "to-start": {
        enabled: (place) => place.index > 0 || place.explored.length > 0,
        go: (place) => navigation.goTo(place, 0),
        endsRecording: () => true,
    },
    back: {enabled: navigation.canStepBack, go: navigation.stepBack},
    forward: {enabled: navigation.canStepForward, go: navigation.stepForward},
    "to-target": {
        enabled: (place) => shownVariant() !== null && (navigation.isOffVariant(place)
            || place.index < place.line.length - 1),
        go: () => navigation.variantPlace(state.repertoire, shownVariant(), Infinity),
        // On the main line the moves to the target are played, so they are recorded.
        endsRecording: navigation.isOffVariant,
    },
    return: {
        enabled: navigation.isOffVariant,
        go: (place) => navigation.returnToVariant(state.repertoire, place),
        endsRecording: () => true,
    },
}

// The sections besides the repertoire that have a board of their own.
function boardViews() {
    return {games, catalog}
}

// The place that shows, to come back to after a jump from it: `{name, restore}`, see
// visit_history.js.
function capturePlace() {
    const view = boardViews()[sections.shown()]
    if (view !== undefined) {
        return view.capture()
    }
    // A finished exercise stays as it is while it is off the screen.
    return practice.active() ? {name: "trening", restore: () => null} : captureStudy()
}

function captureStudy() {
    const left = {repertoire: state.repertoire, place: state.place}
    return {name: "repertuar", restore: () => restoreStudy(left)}
}

// Puts the board of the study page back in the `place` that it had at a jump from it,
// with the `repertoire` of then, or null. Resolves to why that cannot be done, or null.
async function restoreStudy({repertoire, place}) {
    if (repertoire !== null) {
        const openingId = state.openingId
        // The server may hold another repertoire by now.
        await loadRepertoire()
        // The user may have chosen another opening meanwhile.
        if (state.openingId !== openingId) {
            return null
        }
        if (state.repertoireFailure !== null) {
            return `Nie udało się wczytać repertuaru: ${state.repertoireFailure}`
        }
    }
    const found = state.repertoire === null
        ? place : navigation.placeIn(place, state.repertoire)
    if (found === null) {
        return "Repertuar zmienił się i nie ma już tej linii."
    }
    replaceBoard(found)
    return null
}

function opening(openingId = state.openingId) {
    return state.openings.find((entry) => entry.id === openingId)
}

function shownFen() {
    return navigation.currentPosition(state.place).fen
}

function shownVariant() {
    return navigation.findVariant(state.repertoire, state.place.variantId)
}

function render() {
    renderOpenings(
        {openings: state.openings, selectedId: state.openingId, refusals: state.refusals})
    catalog.showOpenings({openings: state.openings, refusals: state.refusals})
    if (state.place === null) {
        return
    }
    const {repertoire, place} = state
    const fen = shownFen()
    const building = state.openings.some((entry) => entry.build?.status === "running")
    const variant = shownVariant()
    const own = ownPositionAt(repertoire, variant, fen)

    board.show(opening().color, fen, navigation.pathOf(place))
    studyGames.show({fen, color: opening().color})
    positions.show(fen)
    const {legalMoves, statistics, failure} = positions.get(fen)

    let note = "Wczytywanie repertuaru…"
    if (opening().repertoire === null) {
        note = "Debiut nie jest jeszcze zbudowany. Zbuduj go, aby zobaczyć warianty."
    } else if (state.repertoireFailure !== null) {
        note = `Nie udało się wczytać repertuaru: ${state.repertoireFailure}`
    }
    renderVariants(repertoire, place.variantId, note, opening().practice)
    renderChoices(repertoire, building)
    for (const [id, control] of Object.entries(controls)) {
        section(id).disabled = !control.enabled(place)
    }
    renderMoves(repertoire, place, opening().fen)
    renderMistakes(repertoire, place.variantId, place.mistake)
    const choiceFailure = state.choiceFailure?.fen === fen ? state.choiceFailure.message : null
    renderOwnMove(repertoire, fen, own, legalMoves, building, choiceFailure)
    renderStatistics(statistics, legalMoves, failure, own, building)
    const path = navigation.boardPath(place)
    if (path !== null) {
        shownPaths.set(positionKey(fen), path)
    }
    savedLines.show({
        context: {opening_id: state.openingId},
        subject: `${state.openingId}/${place.variantId}`,
        path,
        canMove: legalMoves.length > 0,
    })
    explanation.show(state.openingId, variant)
}

function navigate(place) {
    state.place = place
    render()
}

// Shows a place without taking moves back: a recording ends and keeps its moves.
function replaceBoard(place) {
    savedLines.end()
    navigate(place)
}

function playMove(move) {
    navigate(navigation.play(state.place, move))
}

function showLine(line) {
    // The line's caption is above its moves.
    record.show("moves-tab")
    replaceBoard(navigation.claudePlace(state.place, line, knownWays()))
}

function showSavedLine(line) {
    record.show("moves-tab")
    replaceBoard(navigation.savedLinePlace(state.place, line))
}

// What tells the way to a position that is not reached by playing its moves.
function knownWays() {
    return {shownPaths, repertoire: state.repertoire}
}

function openingPlace() {
    const {fen, moves} = opening()
    return navigation.positionPlace(fen, {start: null, moves: moves.map((move) => move.uci)})
}

function selectOpening(openingId) {
    state.openingId = openingId
    state.repertoire = null
    state.repertoireFailure = null
    repertoireRequest += 1
    replaceBoard(openingPlace())
    return loadRepertoire()
}

// Loads the repertoire of the selected opening, keeping the board where it is
// when one is already shown.
async function loadRepertoire() {
    if (opening().repertoire === null) {
        return
    }
    repertoireRequest += 1
    const request = repertoireRequest
    try {
        const repertoire = await requestJson(`/api/openings/${state.openingId}`)
        if (request !== repertoireRequest) {
            return
        }
        const path = String(navigation.boardPath(state.place))
        if (state.repertoire !== null) {
            state.place = navigation.restorePlace(state.place, repertoire)
        } else if (repertoire.variants.length > 0) {
            state.place = navigation.variantPlace(repertoire, repertoire.variants[0])
        }
        // Another way to the position, which the user did not take, takes no move back.
        if (String(navigation.boardPath(state.place)) !== path) {
            savedLines.end()
        }
        state.repertoire = repertoire
        state.repertoireFailure = null
        // Which lines of games the opening shows follows from its repertoire.
        savedLines.refresh()
    } catch (error) {
        if (request !== repertoireRequest) {
            return
        }
        state.repertoireFailure = error.message
    }
    render()
}

async function loadOpenings() {
    const {openings} = await requestJson("/api/openings")
    state.openings = openings
    for (const entry of openings) {
        if (entry.build?.status === "running") {
            follow(entry.id)
        }
    }
}

function follow(openingId) {
    if (followed.has(openingId)) {
        return
    }
    followed.add(openingId)
    const over = () => {
        followed.delete(openingId)
        showBuildResult(openingId)
    }
    followBuild(openingId, {
        onProgress: (progress) => {
            const entry = opening(openingId)
            entry.build = {...entry.build, status: "running", progress}
            render()
        },
        onEnd: over,
        onLost: () => setTimeout(over, RECONNECT_MILLISECONDS),
    })
}

// Shows what a build left behind; follows it again if it still runs.
async function showBuildResult(openingId) {
    try {
        await loadOpenings()
    } catch {
        setTimeout(() => showBuildResult(openingId), RECONNECT_MILLISECONDS)
        return
    }
    state.refusals.clear()
    // A build may have fetched new explorer data.
    positions.forget()
    render()
    catalog.refresh(openingId)
    if (openingId === state.openingId) {
        await loadRepertoire()
    }
}

// Sends a request that starts a build, showing it as running at once so that a
// second one cannot be asked for. Resolves to why the server refused, or null.
async function requestBuild(openingId, url, options) {
    const previous = opening(openingId).build
    opening(openingId).build =
        {status: "running", progress: {stage: "tree", done: 0, total: 100}}
    render()
    try {
        const started = await requestJson(url, options)
        opening(openingId).build = started
    } catch (error) {
        opening(openingId).build = previous
        // Shows the build that stood in the way, if one runs.
        await loadOpenings().catch(() => {})
        return error.message
    }
    follow(openingId)
    return null
}

async function startBuild(openingId, refresh) {
    state.refusals.delete(openingId)
    const refusal = await requestBuild(
        openingId, `/api/openings/${openingId}/build`, {method: "POST", body: {refresh}})
    if (refusal !== null) {
        state.refusals.set(openingId, refusal)
    }
    render()
}

async function saveChoice(fen, move) {
    state.choiceFailure = null
    const openingId = state.openingId
    const refusal = await requestBuild(openingId,
        `/api/openings/${openingId}/choices`, {method: "PUT", body: {fen, move}})
    if (refusal !== null) {
        state.choiceFailure = {fen, message: refusal}
        state.refusals.set(openingId, refusal)
    }
    render()
    // The saved choices change at once, the variants when the build is over.
    if (openingId === state.openingId) {
        await loadRepertoire()
    }
}

function showChoice(choice) {
    const found = navigation.findOnMainLines(
        state.repertoire, choice.fen, state.place.variantId)
    replaceBoard(found === null
        ? navigation.positionPlace(
            choice.fen, navigation.leadTo(choice.fen, knownWays()))
        : navigation.variantPlace(state.repertoire, found.variant, found.index))
}

function use(control) {
    const show = control.endsRecording?.(state.place) ? replaceBoard : navigate
    show(control.go(state.place))
}

for (const [id, control] of Object.entries(controls)) {
    section(id).addEventListener("click", () => use(control))
}

const ARROW_KEYS = {ArrowLeft: "back", ArrowRight: "forward"}

document.addEventListener("keydown", (event) => {
    const name = ARROW_KEYS[event.key]
    const modified = event.altKey || event.ctrlKey || event.metaKey || event.shiftKey
    // In a field the arrows move the cursor or change the value.
    const inField = event.target.matches("input:not([type=checkbox]), select, textarea")
    if (name === undefined || modified || inField) {
        return
    }
    // The moves belong to the board of the shown section.
    const view = boardViews()[sections.shown()]
    if (view !== undefined) {
        if (view.step(name)) {
            event.preventDefault()
        }
        return
    }
    if (sections.shown() !== "repertoire") {
        return
    }
    // The practice view takes the board of the study page off the screen.
    if (practice.active()) {
        if (practice.step(name)) {
            event.preventDefault()
        }
        return
    }
    if (state.place === null) {
        return
    }
    const control = controls[name]
    event.preventDefault()
    if (control.enabled(state.place)) {
        use(control)
    }
})

async function start() {
    engineSettings.load()
    searchSettings.load()
    await loadOpenings()
    statusLine.hidden = true
    selectOpening(state.openings[0].id)
}

start().catch((error) => {
    catalog.showOpenings(
        {openings: state.openings, refusals: state.refusals, failure: error.message})
    statusLine.hidden = false
    statusLine.textContent = `Nie udało się wczytać debiutów: ${error.message}`
})
