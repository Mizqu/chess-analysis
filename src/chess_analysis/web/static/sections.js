// The sections of the application. The fragment of the address names the shown one,
// and after a slash what the section shows in particular (`#games/<uuid>`), so that a
// reload comes back to both.

// Shows the elements of `page` marked `data-section` one at a time and marks the
// link of the shown one; the first section is shown for an unknown fragment.
export function createSections(page) {
    const sections = [...page.querySelectorAll("[data-section]")]
    const links = [...page.querySelectorAll(".section-links a")]
    const followers = []

    // `{name, detail}` of the address; `detail` is null where it names none.
    function address() {
        const [wanted, ...rest] = location.hash.slice(1).split("/")
        const known = sections.some((section) => section.dataset.section === wanted)
        return known
            ? {name: wanted, detail: rest.join("/") || null}
            : {name: sections[0].dataset.section, detail: null}
    }

    function shown() {
        return address().name
    }

    function show() {
        const {name, detail} = address()
        for (const section of sections) {
            section.hidden = section.dataset.section !== name
        }
        for (const link of links) {
            if (link.hash === `#${name}`) {
                link.setAttribute("aria-current", "page")
            } else {
                link.removeAttribute("aria-current")
            }
        }
        for (const follower of followers) {
            follower(name, detail)
        }
    }

    // Calls `follower` with the name of the shown section and the detail of the
    // address, now and after every change of the address.
    function follow(follower) {
        followers.push(follower)
        const {name, detail} = address()
        follower(name, detail)
    }

    window.addEventListener("hashchange", show)
    show()

    return {shown, follow}
}
