// Text for the time of a game: what is left on a player's clock and how long a move took.

const MINUTE = 60
const HOUR = 3600

function pad(number) {
    return String(number).padStart(2, "0")
}

// What a clock shows, from its `seconds`: "9:42", and "1:02:03" from an hour. A clock
// shows whole seconds and does not round up: 9:41.8 reads 9:41.
export function formatClock(seconds) {
    const whole = Math.floor(Math.max(seconds, 0))
    const hours = Math.floor(whole / HOUR)
    const minutes = Math.floor((whole % HOUR) / MINUTE)
    const rest = pad(whole % MINUTE)
    return hours > 0 ? `${hours}:${pad(minutes)}:${rest}` : `${minutes}:${rest}`
}

// How long a move took, from its `seconds`, rounded to whole ones: "12 s" below a
// minute, "1:05" from it (and "1:02:03" from an hour, as a clock).
export function formatMoveTime(seconds) {
    const whole = Math.round(Math.max(seconds, 0))
    return whole < MINUTE ? `${whole} s` : formatClock(whole)
}

// What a move shows of the time: "9:42 · 12 s", where `clock` is the seconds left on
// the mover's clock after the move and `spent` the seconds the move took, each null
// (or missing) where unknown. Empty for a move with neither.
export function formatMoveClock(clock, spent) {
    const parts = []
    if (typeof clock === "number") {
        parts.push(formatClock(clock))
    }
    if (typeof spent === "number") {
        parts.push(formatMoveTime(spent))
    }
    return parts.join(" · ")
}
