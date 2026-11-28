// Building the page's elements.

// An element with a class and, as its children, texts and elements. Texts are
// never read as HTML.
export function element(tag, className, ...children) {
    const created = document.createElement(tag)
    if (className) {
        created.className = className
    }
    created.append(...children)
    return created
}

export function button(className, label, onClick) {
    const created = element("button", className, label)
    created.type = "button"
    created.addEventListener("click", onClick)
    return created
}

// A `render` that runs only when one of its arguments is another value than last
// time, so that a panel is not rebuilt under the user's pointer without a reason.
export function whenChanged(render) {
    let last = null
    return (...values) => {
        if (last !== null && values.every((value, index) => Object.is(value, last[index]))) {
            return
        }
        last = values
        render(...values)
    }
}
