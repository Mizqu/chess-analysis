// The chart of the time that the moves of a game took (games specification 4.11): one
// mark for every move that has its time, in the series of the user and in that of the
// opponent, over the number of the move. The mark of a move is a button: it goes to the
// move, as its row of the list of moves does.

import {formatClock, formatMoveTime} from "./clock_format.js"
import {INITIAL_FEN, numberedMove} from "./formatting.js"
import {element} from "./rendering.js"

const SVG = "http://www.w3.org/2000/svg"

// The size of the drawing in its own units; it is scaled to the width of the card.
const WIDTH = 360
const HEIGHT = 170
const MARGIN = {left: 38, right: 8, top: 10, bottom: 22}
const PLOT_WIDTH = WIDTH - MARGIN.left - MARGIN.right
const PLOT_HEIGHT = HEIGHT - MARGIN.top - MARGIN.bottom

// The seconds that the axis may end at and be marked at, from the shortest. The
// seconds go on the axis as their square root: a move of five minutes does not flatten
// the moves of a few seconds, and every move stays in view with its place true to its
// time. A longer game than the last value ends the axis at a whole number of hours.
const MARKS = [5, 10, 30, 60, 120, 300, 600, 1800, 3600]
const HOUR = 3600
// The least height between two marks of the axis, in units of the drawing.
const MARK_GAP = 14
// The least width between two numbers of the moves, in units of the drawing.
const NUMBER_GAP = 26
const NUMBER_STEPS = [1, 2, 5, 10, 20, 50]

const SERIES = {
    own: {name: "Ty"},
    opponent: {name: "Przeciwnik"},
}

function svg(tag, attributes = {}, ...children) {
    const created = document.createElementNS(SVG, tag)
    for (const [name, value] of Object.entries(attributes)) {
        created.setAttribute(name, String(value))
    }
    created.append(...children)
    return created
}

// The seconds at the top of an axis that has to hold `longest`.
function axisTop(longest) {
    return MARKS.find((mark) => mark >= longest)
        ?? Math.ceil(longest / HOUR) * HOUR
}

// The marks of the axis that ends at `top` as `[seconds, y]`: zero, then the values of
// MARKS that fit and are not crowded, and the end.
function axisMarks(top, place) {
    const wanted = [0, ...MARKS.filter((mark) => mark < top), top]
    const marks = []
    for (const seconds of wanted) {
        const y = place(seconds)
        const last = marks.at(-1)
        if (last === undefined || Math.abs(last[1] - y) >= MARK_GAP) {
            marks.push([seconds, y])
        }
    }
    return marks
}

// What a mark says of its move, for who sees it and for who hears it.
function describe(point) {
    const time = formatMoveTime(point.spent)
    return {
        seen: `${point.name} · ${point.mine ? "Ty" : "przeciwnik"} · ${time}`,
        heard: `${point.name}, ${point.mine ? "Ty" : "przeciwnik"}, ruch ${time}`,
    }
}

// The marks of `game`: its moves that have their time, as
// `{ply, name, spent, mine}`, where `ply` counts the moves of the game from 1.
function pointsOf(game) {
    const points = []
    game.moves.forEach((move, previous) => {
        if (typeof move.spent !== "number") {
            return
        }
        const before = previous === 0 ? INITIAL_FEN : game.moves[previous - 1].fen
        const white = previous % 2 === 0
        points.push({
            ply: previous + 1,
            name: numberedMove(before, move.san),
            spent: move.spent,
            mine: white === (game.color === "white"),
            clock: move.clock,
        })
    })
    return points
}

function marker(series) {
    return series === "own"
        ? svg("circle", {r: 3.6, class: "marker"})
        : svg("rect", {x: -3.2, y: -3.2, width: 6.4, height: 6.4, class: "marker",
            transform: "rotate(45)"})
}

// Fills `container` with the chart of the moves' times of the game it is given; the
// section that holds the chart is `hidden` for a game whose moves have none.
// `onGoTo(ply)` shows the position after `ply` moves of the game.
export function createTimeChart(section, {onGoTo}) {
    const container = section.querySelector("[data-chart]")
    // What the drawing was made from, so that it stays while the game does, and with it
    // the focus of a mark that has been used.
    let drawnFor = null
    // The marks of the drawing, `[point, element]`, and the part of it that tells.
    let marks = []
    let readout = null
    let current = null

    // The text under the chart: the mark that is pointed at, else the move shown,
    // else the longest one.
    function tell(pointed) {
        const shown = pointed
            ?? marks.find(([point]) => point.ply === current)?.[0]
            ?? marks.reduce((longest, [point]) => (
                longest === null || point.spent > longest.spent ? point : longest), null)
        const {seen} = describe(shown)
        const clock = typeof shown.clock === "number"
            ? ` · zostało ${formatClock(shown.clock)}`
            : ""
        readout.textContent = `${seen}${clock}`
    }

    function draw(game, points) {
        const longest = Math.max(...points.map((point) => point.spent))
        const top = axisTop(longest)
        const place = (seconds) => MARGIN.top
            + PLOT_HEIGHT * (1 - Math.sqrt(seconds / top))
        const step = PLOT_WIDTH / game.moves.length
        const across = (ply) => MARGIN.left + (ply - 0.5) * step

        const chart = svg("svg", {
            viewBox: `0 0 ${WIDTH} ${HEIGHT}`,
            class: "time-chart-plot",
            role: "group",
            "aria-label": "Czas na ruch: kropki to ruchy Twoje, romby przeciwnika",
        })
        for (const [seconds, y] of axisMarks(top, place)) {
            chart.append(
                svg("line", {x1: MARGIN.left, x2: WIDTH - MARGIN.right, y1: y, y2: y,
                    class: seconds === 0 ? "axis-base" : "axis-grid"}),
                svg("text", {x: MARGIN.left - 5, y: y + 3.5, class: "axis-label",
                    "text-anchor": "end"}, formatMoveTime(seconds)))
        }
        const every = NUMBER_STEPS.find((count) => count * 2 * step >= NUMBER_GAP)
            ?? NUMBER_STEPS.at(-1)
        for (let number = every; number * 2 - 1 <= game.moves.length + 1;
            number += every) {
            const x = MARGIN.left + (number * 2 - 1) * step
            chart.append(svg("text", {x, y: HEIGHT - 6, class: "axis-label",
                "text-anchor": "middle"}, number))
        }
        for (const name of Object.keys(SERIES)) {
            const own = points.filter((point) => point.mine === (name === "own"))
            if (own.length > 1) {
                chart.append(svg("polyline", {
                    class: `series ${name}`,
                    points: own.map((point) => `${across(point.ply)},${place(point.spent)}`)
                        .join(" "),
                }))
            }
        }
        marks = points.map((point) => {
            const series = point.mine ? "own" : "opponent"
            const {seen, heard} = describe(point)
            const at = svg("g", {
                class: `point ${series}`,
                role: "button",
                tabindex: 0,
                "aria-label": heard,
                "data-ply": point.ply,
                "data-seconds": point.spent,
                transform: `translate(${across(point.ply)} ${place(point.spent)})`,
            }, svg("title", {}, seen), marker(series))
            // The whole column of the move takes the pointer, not only the small mark.
            at.prepend(svg("rect", {
                class: "hit",
                x: -step / 2,
                y: MARGIN.top - place(point.spent),
                width: step,
                height: PLOT_HEIGHT,
            }))
            const go = () => onGoTo(point.ply)
            at.addEventListener("click", go)
            at.addEventListener("keydown", (event) => {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault()
                    go()
                }
            })
            for (const [start, end] of [["mouseenter", "mouseleave"], ["focus", "blur"]]) {
                at.addEventListener(start, () => tell(point))
                at.addEventListener(end, () => tell(null))
            }
            chart.append(at)
            return [point, at]
        })

        readout = element("p", "time-chart-readout")
        container.replaceChildren(chart, readout, element("p", "time-chart-legend muted",
            element("span", "key own"), " Ty ", element("span", "key opponent"),
            " Przeciwnik · pierwiastkowa skala czasu"))
    }

    // Shows the chart of `game`, its moves as the server gives them, with the move
    // that the board shows, see navigation.js, marked.
    return function render(game, place) {
        const points = pointsOf(game)
        section.hidden = points.length === 0
        if (points.length === 0) {
            drawnFor = null
            return
        }
        const key = [game.uuid, game.color,
            ...game.moves.map((move) => `${move.san}:${move.spent}:${move.clock}`)]
            .join("|")
        if (key !== drawnFor) {
            drawnFor = key
            draw(game, points)
        }
        // A move off the game, tried on the board, is not the move of the game.
        current = place.outside === undefined && place.explored.length === 0
            ? place.index
            : null
        for (const [point, at] of marks) {
            const shown = point.ply === current
            at.classList.toggle("current", shown)
            if (shown) {
                at.setAttribute("aria-current", "step")
            } else {
                at.removeAttribute("aria-current")
            }
        }
        tell(null)
    }
}
