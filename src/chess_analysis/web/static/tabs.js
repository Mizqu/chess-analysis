// Panels that share one place; the buttons above them choose the one that shows.

// Each button of `container` with an `aria-controls` shows the panel of that id and
// hides the panels of the others.
export function createTabs(container) {
    const buttons = [...container.querySelectorAll("button[aria-controls]")]

    function show(panelId) {
        for (const button of buttons) {
            const controlled = button.getAttribute("aria-controls")
            button.setAttribute("aria-pressed", String(controlled === panelId))
            document.getElementById(controlled).hidden = controlled !== panelId
        }
    }

    for (const button of buttons) {
        button.addEventListener("click", () => show(button.getAttribute("aria-controls")))
    }

    return {show}
}
