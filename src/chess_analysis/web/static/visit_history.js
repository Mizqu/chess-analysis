// Coming back from where a jump led: the places that the user has jumped from, the
// latest first to return to. The button and the Back button of the browser return one
// jump at a time. Every other way to another address forgets them all, as a reload
// does.
//
// Each place marks its entry in the history of the browser, which tells coming back to
// it from going to its address in any other way.

// `capture()` gives the place that shows, `{name, restore}`: `name` says in the button
// where it leads, and `restore()`, called once the address shows its section again,
// puts the place back and returns, or resolves to, why that cannot be done, or null.
// `button` returns to the latest place, and `notice` says why a place did not come
// back. Made after the sections of the page, so that they follow an address first.
export function createVisitHistory({button, notice, capture}) {
    // The latest last; each also holds the `id` that marks its entry.
    let visits = []
    // The fragment of a jump that has not arrived yet, or null.
    let destination = null
    // Counts the changes of the address.
    let changes = 0
    const reason = notice.querySelector("[data-reason]")

    function draw() {
        const latest = visits.at(-1)
        button.hidden = latest === undefined
        button.disabled = false
        button.textContent = latest === undefined ? "" : `Wróć: ${latest.name}`
    }

    async function arrive() {
        changes += 1
        const change = changes
        notice.hidden = true
        const jumped = location.hash === destination
        destination = null
        if (jumped) {
            draw()
            return
        }
        const latest = visits.at(-1)
        if (latest === undefined || history.state?.visit !== latest.id) {
            visits = []
            draw()
            return
        }
        visits.pop()
        draw()
        const failure = await latest.restore()
        // The user may have gone elsewhere while the place was being put back.
        if (failure !== null && change === changes) {
            notice.hidden = false
            reason.textContent = `Nie można przywrócić poprzedniego miejsca. ${failure}`
        }
    }

    window.addEventListener("hashchange", arrive)
    button.addEventListener("click", () => {
        // A second click before the address changes would go back twice.
        button.disabled = true
        history.back()
    })
    notice.querySelector("button").addEventListener("click", () => {
        notice.hidden = true
    })
    draw()

    return {
        // Goes to the fragment `address`, keeping the place that shows to come back to.
        jump(address) {
            // The place of the page is not that of the address until a jump arrives.
            if (destination !== null) {
                return
            }
            const visit = {id: crypto.randomUUID(), ...capture()}
            history.replaceState({visit: visit.id}, "")
            visits.push(visit)
            destination = `#${address}`
            location.hash = address
        },
    }
}
