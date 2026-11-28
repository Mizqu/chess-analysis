import {pgnDownloadLink} from "./pgn_download.js"
import {Chessboard, COLOR, FEN} from "./vendor/cm-chessboard/src/Chessboard.js"

const COLOR_NAMES = {white: "białe", black: "czarne"}
const BOARD_COLORS = {white: COLOR.white, black: COLOR.black}

const openingList = document.getElementById("openings")
const statusLine = document.getElementById("status")
const board = new Chessboard(document.getElementById("board"), {
    position: FEN.start,
    assetsUrl: "/static/vendor/cm-chessboard/assets/",
})

// The board ignores a turn requested while another one is pending, so updates run in order.
let boardUpdates = Promise.resolve()

function showOnBoard(opening) {
    boardUpdates = boardUpdates.then(async () => {
        await board.setOrientation(BOARD_COLORS[opening.color])
        await board.setPosition(opening.fen, true)
    })
}

// A move list starts at the initial position, so even indexes are White's moves.
function formatMoves(moves) {
    return moves
        .map((move, index) => (index % 2 === 0 ? `${index / 2 + 1}.${move.san}` : move.san))
        .join(" ")
}

function textElement(tag, className, text) {
    const element = document.createElement(tag)
    element.className = className
    element.textContent = text
    return element
}

function openingButton(opening) {
    const button = document.createElement("button")
    button.type = "button"
    button.setAttribute("aria-pressed", "false")
    button.append(
        textElement("span", "opening-name", opening.name),
        textElement("span", "opening-details",
            `${formatMoves(opening.moves)} · ${COLOR_NAMES[opening.color]}`),
    )
    button.addEventListener("click", () => select(button, opening))
    return button
}

function select(selected, opening) {
    for (const button of openingList.querySelectorAll("button")) {
        button.setAttribute("aria-pressed", String(button === selected))
    }
    showOnBoard(opening)
}

async function loadOpenings() {
    const response = await fetch("/api/openings")
    if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
    }
    const {openings} = await response.json()
    const buttons = openings.map(openingButton)
    openingList.replaceChildren(...buttons.map((button, index) => {
        const item = document.createElement("li")
        item.append(button)
        // There is a file to download once the opening is built.
        if (openings[index].repertoire) {
            item.append(pgnDownloadLink(openings[index]))
        }
        return item
    }))
    statusLine.hidden = true
    select(buttons[0], openings[0])
}

loadOpenings().catch((error) => {
    statusLine.textContent = `Nie udało się wczytać debiutów: ${error.message}`
})
