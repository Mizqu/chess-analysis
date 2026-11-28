// The button that downloads the repertoire of a built opening as a PGN file.
export function pgnDownloadLink(opening) {
    const link = document.createElement("a")
    link.className = "pgn-download"
    link.href = `/api/openings/${opening.id}/pgn`
    // The server names the file.
    link.download = ""
    link.textContent = "Pobierz PGN"
    link.setAttribute("aria-label", `Pobierz PGN: ${opening.name}`)
    return link
}
