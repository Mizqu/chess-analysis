// The sections of the application. The fragment of the address names the shown one,
// so that a reload comes back to it.

// Shows the elements of `page` marked `data-section` one at a time and marks the
// link of the shown one; the first section is shown for an unknown fragment.
export function createSections(page) {
    const sections = [...page.querySelectorAll("[data-section]")]
    const links = [...page.querySelectorAll(".section-links a")]
    const followers = []

    function shown() {
        const wanted = location.hash.slice(1)
        const known = sections.some((section) => section.dataset.section === wanted)
        return known ? wanted : sections[0].dataset.section
    }

    function show() {
        const name = shown()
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
            follower(name)
        }
    }

    // Calls `follower` with the name of the shown section, now and after every change
    // of the address.
    function follow(follower) {
        followers.push(follower)
        follower(shown())
    }

    window.addEventListener("hashchange", show)
    show()

    return {shown, follow}
}
