// The two clocks of a game beside its board: what each player has left in the shown
// position. They are the record of the game, not a stopwatch: they do not run.

import {formatClock} from "./clock_format.js"
import {element} from "./rendering.js"

const COLORS = ["white", "black"]
const NAMES = {white: "Białe", black: "Czarne"}
// The seconds each player starts with: "600" and "600+5" give 600. A daily game
// ("1/86400") gives the seconds for a move, not for the game, so it has none.
const STARTING_TIME = /^(?<base>\d+(?:\.\d+)?)(?:\+\d+(?:\.\d+)?)?$/

// The seconds each player starts the game with, from its `timeControl`; null when it
// cannot be told.
export function startingSeconds(timeControl) {
    const found = STARTING_TIME.exec(timeControl)
    return found === null ? null : Number(found.groups.base)
}

// The clocks of `game` (the moves with their `clock`, and its `time_control`) after
// `count` of its moves, `{white, black}` in seconds, each null where unknown. A player
// who has not moved yet has the starting time. Null for a game that has no clock at all.
export function clocksAfter(game, count) {
    if (game.moves.every((move) => move.clock === null)) {
        return null
    }
    const starting = startingSeconds(game.time_control)
    const clocks = {white: starting, black: starting}
    game.moves.slice(0, count).forEach((move, index) => {
        clocks[COLORS[index % 2]] = move.clock
    })
    return clocks
}

// Puts a clock above and one below the board of `row`, in the width of the board's
// frame.
export function createBoardClocks(row) {
    const clocks = Object.fromEntries(COLORS.map((color) => [color, makeClock(color)]))
    // The color at the bottom, once the clocks are placed.
    let placed = null

    return {
        // Shows `shown`, `{white, black}` in seconds as clocksAfter gives them, with the
        // player of the color `bottom` at the bottom. A clock that is null is hidden.
        show(bottom, shown) {
            if (placed !== bottom) {
                const [top, low] = bottom === "white" ? ["black", "white"] : ["white", "black"]
                row.before(clocks[top].root)
                row.after(clocks[low].root)
                placed = bottom
            }
            for (const color of COLORS) {
                const {root, value} = clocks[color]
                const seconds = shown[color]
                root.hidden = seconds === null
                if (seconds !== null) {
                    value.textContent = formatClock(seconds)
                }
            }
        },

        hide() {
            for (const {root} of Object.values(clocks)) {
                root.hidden = true
            }
        },
    }
}

function makeClock(color) {
    const value = element("span", "value")
    const root = element("p", `board-clock ${color}`,
        element("span", `side-mark ${color}`), element("span", "muted", NAMES[color]),
        value)
    root.hidden = true
    return {root, value}
}
