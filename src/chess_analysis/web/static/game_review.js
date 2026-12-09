// The review of a collected game: its board from the user's side with the live
// analysis, its moves with the categories of its analysis, the other games of the
// shown position, where it leaves the repertoire, the lines saved in it and the
// conversation with Claude about it. Moves played on the board beside the game are
// judged live, and "Wróć do partii" goes back to the game.

import {createAnalysedBoard} from "./analysed_board.js"
import {requestJson} from "./api.js"
import {clocksAfter, createBoardClocks} from "./board_clocks.js"
import {createChatPanel} from "./chat_panel.js"
import {
    INITIAL_FEN, formatAccuracy, formatLine, formatLocalDate, numberedMove, positionKey,
} from "./formatting.js"
import {followGames} from "./game_events.js"
import {RESULTS, formatEnd, formatTempo, withProgress} from "./game_list.js"
import {categoryLegend, createGameCategories} from "./move_categories.js"
import {createGameMoveList} from "./move_list.js"
import * as navigation from "./navigation.js"
import {createPositions} from "./positions.js"
import {button, element, whenChanged} from "./rendering.js"
import {createSavedLines} from "./saved_lines.js"
import {createTimeChart} from "./time_chart.js"

// The title of a line that answers the opponent's departing move, by its source, and
// where it comes from.
const REPLIES = {
    punishment: ["Linia karząca", "z błędów przeciwnika w repertuarze"],
    analysis: ["Najlepsza odpowiedź", "według analizy partii"],
}

// A control with `endsRecording(place)` true takes no move back, though it may leave
// moves of a recorded line: the recording ends and the line keeps them.
const CONTROLS = {
    first: {
        enabled: (place) => place.index > 0 || place.explored.length > 0,
        go: (place) => navigation.goTo(place, 0),
        endsRecording: () => true,
    },
    back: {enabled: navigation.canStepBack, go: navigation.stepBack},
    forward: {enabled: navigation.canStepForward, go: navigation.stepForward},
    last: {
        enabled: (place) => navigation.isOffVariant(place)
            || place.index < place.line.length - 1,
        go: (place) => {
            const game = navigation.returnToVariant(null, place)
            return navigation.goTo(game, game.line.length - 1)
        },
        // On the game the moves to its end are played, so they are recorded.
        endsRecording: navigation.isOffVariant,
    },
    return: {
        enabled: navigation.isOffVariant,
        go: (place) => navigation.returnToVariant(null, place),
        endsRecording: () => true,
    },
}

// Fills `root`, the part of the page for a review. `settings` are those of
// engine_settings.js, `categories` is a memory of move_categories.js, `lineStore` a
// store of saved_line_store.js, `positionGames(section)` makes a card of
// position_games.js, and `openingName(id)` names a configured opening.
export function createGameReview(
    root, {settings, categories, lineStore, positionGames, openingName}) {
    const part = (name) => root.querySelector(`[data-${name}]`)
    const note = part("review-note")
    const row = root.querySelector(".board-row")
    const clocks = createBoardClocks(row)
    const state = part("analysis-state")
    const bookUnknown = part("book-unknown")
    const requestProblem = part("request-problem")
    const analyse = part("analyse")
    const position = part("position")
    // What shows once the game is loaded, besides the board; the board shows and hides
    // the analysis.
    const loadedParts = [part("game"), part("departure"), part("saved-lines"),
        part("chat"), part("walk"), position, part("record")]
    // The uuid of the reviewed game; null before the first one.
    let uuid = null
    // The game as the server gives it, and where the board is, see navigation.js;
    // both null until it is loaded.
    let game = null
    let place = null
    // After how many moves of the game its board is to show it once it is loaded;
    // null to leave the board where it is.
    let wantedPly = null
    // Why the latest load of the game failed.
    let failure = null
    // The request for the game that runs, the latest event about the game since that
    // request was made, and whether one has told since then that an analysis ended.
    let request = null
    let toldSince = null
    let endedSince = false
    // The latest event about a running analysis of the game.
    let progress = null
    // Whether the answer to "Analizuj ponownie" is awaited, and why it was refused.
    let asking = false
    let refusal = null
    // Stops following the events of the games; null while the review does not show.
    let stopFollowing = null
    let connected = true
    // Made when a game is first shown: a hidden board has no size.
    let board = null
    // Position -> a path to it from the initial position, for the positions that the
    // board has shown in this game.
    const shownPaths = new Map()

    const gameCategories = createGameCategories(categories)
    const otherGames = positionGames(part("position-games"))
    const positions = createPositions(render, {askExplorer: false})
    const savedLines = createSavedLines(part("saved-lines"), {
        store: lineStore,
        onOpen: (line) => turn(navigation.savedLinePlace(place, line)),
        keeping: ["Początek", "Wróć do partii"],
    })
    const renderMoves = createGameMoveList(part("moves"), {
        categories: gameCategories,
        onGoTo: (index) => navigate(navigation.goTo(place, index)),
        onExplored: (count) => navigate(
            {...place, explored: place.explored.slice(0, count)}),
    })
    const renderTimes = createTimeChart(part("time-chart"), {
        onGoTo: (index) => navigate(navigation.goTo(place, index)),
    })
    part("record").append(categoryLegend())
    const chat = createChatPanel(part("chat"), {
        context: () => (game === null ? null : {fen: shownFen(), game_id: game.uuid}),
        // An answer may end after another game has taken the place of its own.
        onLine: ({game_id: asked}, line) => showClaudeLine(asked, line),
        onShowLine: ({game_id: asked}, line) => showClaudeLine(asked, line),
    })
    const renderSummary = whenChanged((shown, opening) => {
        part("summary").replaceChildren(...describeGame(shown, opening))
    })
    const renderDeparture = whenChanged((shown) => {
        part("departure").querySelector("[data-content]")
            .replaceChildren(...describeDeparture(shown, showReply))
    })

    function shownFen() {
        return navigation.currentPosition(place).fen
    }

    function render() {
        if (root.hidden) {
            return
        }
        let text = ""
        if (failure !== null) {
            text = `Nie udało się wczytać partii: ${failure}`
        } else if (game === null) {
            text = "Wczytywanie partii…"
        } else if (!connected) {
            text = "Utracono połączenie z aplikacją: stan analizy może być nieaktualny."
        }
        note.textContent = text
        note.hidden = text === ""
        note.classList.toggle("error", failure !== null)
        for (const shown of loadedParts) {
            shown.hidden = game === null
        }
        // Out of sight but in its place: a board that gets its size back draws itself
        // again, over the move to another position that is being drawn.
        row.classList.toggle("awaiting", game === null)
        if (game === null) {
            clocks.hide()
            return
        }

        renderSummary(game, game.opening_id === null
            ? "poza repertuarem"
            : openingName(game.opening_id))
        const analysis = describeAnalysis(game, progress)
        // Written only when it changes, so that it is announced once.
        if (state.textContent !== analysis) {
            state.textContent = analysis
        }
        state.classList.toggle("error", game.analysis_state === "failed")
        bookUnknown.hidden = !game.book_unknown
        requestProblem.textContent = refusal === null
            ? ""
            : `Nie udało się zlecić analizy: ${refusal}`
        requestProblem.hidden = refusal === null
        analyse.hidden = game.analysis_state === "skipped"
        analyse.disabled = asking || ["queued", "running"].includes(game.analysis_state)
        renderDeparture(game)

        board ??= createAnalysedBoard({
            row,
            panel: part("analysis"),
            settings,
            categories: gameCategories,
            legalMoves: () => (place === null ? [] : positions.get(shownFen()).legalMoves),
            onMove: (move) => navigate(navigation.play(place, move)),
        })
        const fen = shownFen()
        board.show(game.color, fen, navigation.pathOf(place))
        showClocks()
        otherGames.show({fen, color: game.color, exclude: game.uuid})
        positions.show(fen)
        const {legalMoves, failure: noMoves} = positions.get(fen)
        for (const control of root.querySelectorAll("[data-step]")) {
            control.disabled = !CONTROLS[control.dataset.step].enabled(place)
        }
        position.textContent = noMoves === null
            ? describePosition(place)
            : `Nie udało się wczytać ruchów tej pozycji: ${noMoves}`
        position.classList.toggle("off-game", navigation.isOffVariant(place))
        position.classList.toggle("error", noMoves !== null)
        const path = navigation.boardPath(place)
        if (path !== null) {
            shownPaths.set(positionKey(fen), path)
        }
        savedLines.show({
            context: {game_id: game.uuid},
            subject: game.uuid,
            path,
            canMove: legalMoves.length > 0,
        })
        renderMoves(game, place)
        renderTimes(game, place)
    }

    // The clocks of the game's position; none for a position outside the game or a game
    // without clocks.
    function showClocks() {
        const shown = navigation.isOffVariant(place) ? null : clocksAfter(game, place.index)
        if (shown === null) {
            clocks.hide()
        } else {
            clocks.show(game.color, shown)
        }
    }

    function navigate(next) {
        place = next
        render()
    }

    // Shows a place without taking moves back: a recording ends and keeps its moves.
    function turn(next) {
        savedLines.end()
        navigate(next)
    }

    function use(control) {
        const show = control.endsRecording?.(place) ? turn : navigate
        show(control.go(place))
    }

    // Puts the position after `wantedPly` moves of the game, `moves` as the server
    // gives them, on the board.
    function showWantedPly(moves) {
        if (wantedPly === null) {
            return
        }
        const start = navigation.gamePlace(moves)
        place = navigation.goTo(start, Math.min(wantedPly, start.line.length - 1))
        wantedPly = null
    }

    // Puts a line of Claude's about the game `asked` on its board.
    function showClaudeLine(asked, line) {
        if (asked === uuid && place !== null) {
            turn(navigation.claudePlace(place, line, {shownPaths, repertoire: null}))
        }
    }

    // Puts the answer to the opponent's departing move on the board.
    function showReply() {
        const {ply, played, reply, reply_source: source} = game.departure
        const moves = game.moves.slice(0, ply + 1)
        const [title, origin] = REPLIES[source]
        const departing = numberedMove(positionBefore(game, ply), played.san)
        turn(navigation.replyPlace(place, {
            path: moves.map((move) => move.uci),
            fen: moves.at(-1).fen,
            moves: reply,
            title,
            caption: `Po ${departing}, ${origin}`,
        }))
    }

    function take(answer) {
        game = answer
        failure = null
        // The moves of a game never change, so the board stays where it is, unless
        // a position of it was asked for.
        showWantedPly(answer.moves)
        place ??= navigation.gamePlace(answer.moves)
        gameCategories.fix(
            answer.moves.map((move) => move.uci),
            answer.moves.map((move) => (move.category === null
                ? null
                : {category: move.category, bookUnknown: false})),
        )
    }

    // Loads the game now, in place of a load that runs.
    async function load() {
        request?.abort()
        const own = new AbortController()
        request = own
        toldSince = null
        endedSince = false
        try {
            const answer = await requestJson(
                `/api/games/${encodeURIComponent(uuid)}`, {signal: own.signal})
            if (request !== own) {
                return
            }
            take(answer)
        } catch (error) {
            if (request !== own) {
                return
            }
            failure = error.message
        }
        request = null
        render()
        // The answer may be older than what an event has told meanwhile.
        if (game !== null && toldSince !== null
            && (endedSince || withProgress(game, toldSince) !== game)) {
            load()
        }
    }

    // An event tells how far an analysis is. What it found comes with the game, which
    // is loaded again when the event says what the shown game does not, such as another
    // state of the analysis or a new chess.com accuracy, and when an analysis ends: a
    // recalculation replaces that of a game that stays ready.
    function showProgress(event) {
        if (event.uuid !== uuid) {
            return
        }
        progress = event.analysis_state === "running" ? event : null
        const ended = event.analysis_state === "ready"
        if (request !== null) {
            toldSince = event
            endedSince ||= ended
        } else if (ended || game === null || withProgress(game, event) !== game) {
            load()
            return
        }
        render()
    }

    function follow() {
        connected = true
        return followGames({
            // Also a later connection: what happened without one is not sent again.
            onConnected: () => {
                connected = true
                load()
            },
            onStatus: () => {},
            onAdded: () => {},
            onProgress: showProgress,
            onLost: () => {
                connected = false
                // The game does not wait for the events to be shown the first time.
                if (game === null && failure === null && request === null) {
                    load()
                }
                render()
            },
        })
    }

    function stopLoading() {
        request?.abort()
        request = null
    }

    analyse.addEventListener("click", async () => {
        const asked = uuid
        asking = true
        refusal = null
        render()
        let reason = null
        try {
            await requestJson(
                `/api/games/${encodeURIComponent(asked)}/analysis`, {method: "POST"})
        } catch (error) {
            reason = error.message
        }
        // Another game may be reviewed by now.
        if (asked !== uuid) {
            return
        }
        asking = false
        refusal = reason
        if (reason === null && !root.hidden) {
            progress = null
            load()
        }
        render()
    })
    for (const control of root.querySelectorAll("[data-step]")) {
        control.addEventListener("click", () => use(CONTROLS[control.dataset.step]))
    }

    return {
        // Shows the game `wanted`: after `ply` of its moves, White's and Black's, or,
        // for null, where its board was if it was the last one shown.
        open(wanted, ply) {
            const another = wanted !== uuid
            if (another) {
                savedLines.end()
                stopLoading()
                uuid = wanted
                game = null
                place = null
                failure = null
                progress = null
                asking = false
                refusal = null
                shownPaths.clear()
                chat.show(wanted)
                board?.conceal()
                otherGames.conceal()
            }
            wantedPly = ply
            if (game !== null && ply !== null) {
                // The board turns elsewhere: a recording ends and keeps its moves.
                savedLines.end()
                showWantedPly(game.moves)
            }
            root.hidden = false
            if (stopFollowing === null) {
                stopFollowing = follow()
            } else if (another) {
                load()
            }
            render()
        },

        // Takes the review off the screen.
        close() {
            if (root.hidden) {
                return
            }
            savedLines.end()
            stopFollowing()
            stopFollowing = null
            stopLoading()
            board?.conceal()
            root.hidden = true
        },

        render,

        // The board of the shown game, to put it back after a jump to another game:
        // `{name, restore}`, see visit_history.js.
        capture() {
            const left = place
            return {
                name: `partia z ${formatLocalDate(game.end_time * 1000)}`,
                // The address has opened the game again by now. The review itself says
                // why a game cannot be loaded.
                restore() {
                    wantedPly = null
                    place = left
                    render()
                    return null
                },
            }
        },

        // Moves through the game as the control `name` does, "back" or "forward".
        // Returns false while no game is on the screen.
        step(name) {
            if (root.hidden || game === null) {
                return false
            }
            if (CONTROLS[name].enabled(place)) {
                use(CONTROLS[name])
            }
            return true
        },
    }
}

// The players of a game, its result and where it was played.
function describeGame(game, opening) {
    const player = (color) => {
        const {username, rating} = game[color]
        const line = element("p", "review-player",
            element("span", `side-mark ${color}`), `${username} `,
            element("span", "muted", `(${rating})`))
        if (game.color === color) {
            line.append(" ", element("span", "badge", "Ty"))
        }
        return line
    }
    const [result, badge] = RESULTS[game.result]
    const parts = [
        player("white"),
        player("black"),
        element("p", "", element("span", `badge ${badge}`, result), ` ${formatEnd(game)}`),
        element("p", "muted", `${formatTempo(game)} · ${opening}`),
        ...describeAccuracy(game),
    ]
    // An address of the web only: it comes from outside the application.
    if (game.url.startsWith("https://")) {
        const link = element("a", "review-link", "Partia na chess.com ↗")
        link.href = game.url
        link.target = "_blank"
        link.rel = "noopener noreferrer"
        parts.push(element("p", "", link))
    }
    return parts
}

// The accuracy of both players: the application's, which a game has once its analysis
// is ready, and under it the one that chess.com gives. Nothing without either.
function describeAccuracy(game) {
    const given = [["Dokładność", game.accuracy], ["chess.com", game.chess_com_accuracy]]
        .filter(([, accuracy]) => accuracy)
    if (given.length === 0) {
        return []
    }
    return [element("dl", "review-accuracy", ...given.flatMap(([label, accuracy]) => [
        element("dt", "muted", label),
        ...["white", "black"].map((color) => element("dd", "",
            element("span", `side-mark ${color}`),
            element("span", "", game[color].username), " ",
            element("span", "value", formatAccuracy(accuracy[color])))),
    ]))]
}

// `progress` is the latest event about a running analysis, or null.
function describeAnalysis(game, progress) {
    switch (game.analysis_state) {
    case "queued":
        return "Analiza: w kolejce. Kategorie ruchów pojawią się po niej."
    case "running":
        return progress === null || progress.total_positions === null
            ? "Analiza: w toku."
            : `Analiza: w toku (${progress.analysed_positions} z `
                + `${progress.total_positions} pozycji).`
    case "ready":
        return `Analiza: gotowa (głębokość ${game.depth}).`
    case "failed":
        return `Analiza nie powiodła się: ${game.problem}`
    default:
        return "Bez analizy: partia przerwana po 0-1 ruchach."
    }
}

// The position before the move with the index `ply` among those of the game.
function positionBefore(game, ply) {
    return ply === 0 ? INITIAL_FEN : game.moves[ply - 1].fen
}

// Where the game leaves the repertoire. `onReply` shows the answer to a departing
// move of the opponent.
function describeDeparture(game, onReply) {
    const {departure} = game
    if (departure === null) {
        let reason = "Debiut nie jest zbudowany, więc nie wiadomo, gdzie partia schodzi "
            + "z repertuaru."
        if (game.opening_id === null) {
            reason = "Partia poza repertuarem: nie ma zejścia z repertuaru."
        } else if (game.analysis_state === "skipped") {
            reason = "Partia przerwana po 0-1 ruchach: bez zejścia z repertuaru."
        }
        return [element("p", "muted", reason)]
    }
    if (departure.kind === "followed") {
        return [element("p", "", `Zgodnie z repertuarem do ruchu ${departure.move_number}.`)]
    }
    const before = positionBefore(game, departure.ply)
    const played = numberedMove(before, departure.played.san)
    if (departure.kind === "own_move") {
        const expected = numberedMove(before, departure.repertoire_move.san)
        return [element("p", "notice",
            `Zszedłeś z repertuaru: zagrałeś ${played}, repertuar ${expected}.`)]
    }
    const parts = [element("p", "notice", `Przeciwnik zszedł z repertuaru: ${played}.`)]
    if (departure.reply.length > 0) {
        const [title, origin] = REPLIES[departure.reply_source]
        const line = formatLine(
            game.moves[departure.ply].fen, departure.reply.map((move) => move.san))
        parts.push(
            element("p", "", element("strong", "", `${title}: `), line),
            element("p", "muted", `Linia ${origin}.`),
            element("div", "actions", button("show-reply primary", "Pokaż na szachownicy",
                onReply)))
    } else if (game.analysis_state !== "ready") {
        parts.push(element("p", "muted",
            "Najlepsza odpowiedź będzie znana po analizie partii."))
    }
    return parts
}

// Whether the board follows the game, and where it is.
function describePosition(place) {
    if (place.outside !== undefined) {
        const {title} = place.outside
        // Only the first letter: a title can hold a name.
        return `Poza partią: ${title[0].toLowerCase()}${title.slice(1)}. „Wróć do partii” `
            + "wraca do jej przebiegu."
    }
    if (place.explored.length > 0) {
        return "Poza partią: ruchy zagrane na szachownicy. „Wróć do partii” wraca do jej "
            + "przebiegu."
    }
    if (place.index === 0) {
        return "Przebieg partii: pozycja początkowa."
    }
    const move = numberedMove(
        place.line[place.index - 1].fen, place.line[place.index].move.san)
    const end = place.index === place.line.length - 1 ? " To ostatni ruch partii." : ""
    return `Przebieg partii: po ${move}.${end}`
}
