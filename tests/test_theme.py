"""The theme: every colour in theme.css, and text that can be read on its surfaces."""

import re
from pathlib import Path

import pytest

from chess_analysis.move_classification import Category

STATIC = Path(__file__).parents[1] / "src" / "chess_analysis" / "web" / "static"
THEME = STATIC / "theme.css"
# The style sheets of the application; those of vendored libraries are not its own.
STYLE_SHEETS = sorted(
    path for path in STATIC.rglob("*.css") if "vendor" not in path.relative_to(STATIC).parts
)

# The named colours of CSS Color Module Level 4.
NAMED_COLOURS = frozenset(
    """
    aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
    blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue
    cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey
    darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon
    darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet
    deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen
    fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
    hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon
    lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey
    lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey
    lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
    mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
    mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose
    moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
    palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink
    plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon
    sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey
    snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white
    whitesmoke yellow yellowgreen
    """.split()
)
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
STRING = re.compile(r""""[^"]*"|'[^']*'""")
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}(?![-\w])")
COLOUR_FUNCTION = re.compile(r"(?<![-\w])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(", re.I)
# A word that is not part of a longer name, such as `--result-white`, or of a function.
WORD = re.compile(r"(?<![-\w#])[a-zA-Z]+(?![-\w(])")


def declarations(css: str) -> list[tuple[str, str]]:
    """The `(property, value)` pairs of a style sheet, strings left empty."""
    text = STRING.sub('""', COMMENT.sub(" ", css))
    found = []
    for segment, end in re.findall(r"([^{};]*)([{};])", text):
        name, colon, value = segment.partition(":")
        # What stands before a brace is a selector or the head of an at-rule.
        if end != "{" and colon:
            found.append((name.strip(), value.strip()))
    return found


def colour_literals(value: str) -> list[str]:
    named = [word for word in WORD.findall(value) if word.lower() in NAMED_COLOURS]
    return HEX_COLOUR.findall(value) + COLOUR_FUNCTION.findall(value) + named


@pytest.mark.parametrize(
    "css",
    [
        "a { color: #fff; }",
        "a { color: #1F7A55 }",
        "a { box-shadow: 0 0 1px rgba(0, 0, 0, 0.5); }",
        "a { color: hsl(10 20% 30%); }",
        "a { border: 1px solid White; }",
        "@media (max-width: 10px) { a { fill: red; } }",
        "a:hover { --own: var(--other, black); }",
    ],
)
def test_colour_literals_are_found(css):
    assert [value for _, value in declarations(css) if colour_literals(value)]


@pytest.mark.parametrize(
    "css",
    [
        "a { color: var(--result-white); background: transparent; fill: currentColor; }",
        '.results .white::before { content: "red #fff"; white-space: nowrap; }',
        "/* white */ #add { fill: var(--paint) var(--square-light); }",
        'a { mask: url("icons/red.svg") center / contain no-repeat; }',
    ],
)
def test_names_that_are_not_colours_are_not_reported(css):
    assert [value for _, value in declarations(css) if colour_literals(value)] == []


def test_the_application_has_style_sheets_besides_the_theme():
    assert THEME in STYLE_SHEETS
    assert STATIC / "app.css" in STYLE_SHEETS


@pytest.mark.parametrize(
    "sheet", [path for path in STYLE_SHEETS if path != THEME], ids=lambda path: path.name
)
def test_colours_are_written_only_in_the_theme(sheet):
    found = [
        f"{name}: {value}"
        for name, value in declarations(sheet.read_text(encoding="utf-8"))
        if colour_literals(value)
    ]

    assert found == []


def test_the_theme_only_defines_variables():
    names = [name for name, _ in declarations(THEME.read_text(encoding="utf-8"))]

    assert names
    assert [name for name in names if not name.startswith("--")] == []


def test_every_move_category_has_a_colour_of_its_own():
    categories = [
        value
        for name, value in declarations(THEME.read_text(encoding="utf-8"))
        if name.startswith("--category-") and name != "--category-ring"
    ]

    assert len(categories) == len(Category)
    assert len(set(categories)) == len(categories)


def test_every_used_variable_is_defined():
    text = "".join(path.read_text(encoding="utf-8") for path in STYLE_SHEETS)
    defined = {name for name, _ in declarations(text) if name.startswith("--")}

    used = set(re.findall(r"var\(\s*(--[-\w]+)", COMMENT.sub(" ", text)))

    assert used - defined == set()


# ---------- Contrast, WCAG 2.2: relative luminance and contrast ratio ----------

THEME_VALUES = dict(declarations(THEME.read_text(encoding="utf-8")))


def colour(name: str) -> tuple[float, float, float, float]:
    """The variable `--name` of the theme as red, green, blue and opacity, each 0-1."""
    value = THEME_VALUES[f"--{name}"]
    if value.startswith("#"):
        assert len(value) == 7, f"--{name} is not an opaque #rrggbb colour: {value}"
        return (*(int(value[at : at + 2], 16) / 255 for at in (1, 3, 5)), 1.0)
    channels = re.fullmatch(r"rgba\(([^)]*)\)", value)
    assert channels, f"--{name} is not a plain colour: {value}"
    red, green, blue, opacity = (float(part) for part in channels[1].split(","))
    return red / 255, green / 255, blue / 255, opacity


def ground(layers: tuple[str, ...]) -> tuple[float, float, float]:
    """What is seen through `layers`, listed from the top one to the opaque last one."""
    *above, base = layers
    *seen, opacity = colour(base)
    assert opacity == 1, f"--{base} is not opaque"
    for layer in reversed(above):
        *over, opacity = colour(layer)
        seen = [opacity * top + (1 - opacity) * under for top, under in zip(over, seen)]
    return tuple(seen)


def luminance(red: float, green: float, blue: float) -> float:
    linear = [
        part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4
        for part in (red, green, blue)
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(text: str, layers: tuple[str, ...]) -> float:
    *text_colour, opacity = colour(text)
    assert opacity == 1, f"--{text} is not opaque"
    lighter, darker = sorted(
        (luminance(*text_colour), luminance(*ground(layers))), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


# The panels of wood are drawn between two shades; text has to be read on both.
WOOD = [("wood",), ("wood-lit",)]
WOOD_DARK = [("wood-dark",), ("wood-dark-lit",)]
FELT = [("felt",), ("felt-lit",), ("felt-deep",)]


def over(layer: str, grounds: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    return [(layer, *layers) for layers in grounds]


IVORY = [
    ("ivory",),
    ("ivory-shade",),
    ("ivory-field",),
    ("ivory-stripe", "ivory"),
    ("brass-wash", "ivory"),
    ("brass-tint", "ivory"),
]
# Every colour of text with the grounds it is written on. Disabled controls, which
# WCAG exempts, are not listed.
TEXT_ON_GROUNDS = {
    "on-wood": [
        *WOOD,
        *WOOD_DARK,
        *over("inset", WOOD + WOOD_DARK),
        *over("inset-deep", WOOD_DARK),
        *over("brass-wash", WOOD + WOOD_DARK),
        *over("brass-tint", WOOD + WOOD_DARK),
    ],
    "on-wood-soft": [*WOOD, *WOOD_DARK, *over("inset", WOOD), *over("inset-deep", WOOD_DARK)],
    "brass-light": [*WOOD, *WOOD_DARK, *FELT, *over("felt-panel", FELT)],
    "error-on-dark": [
        *WOOD,
        *WOOD_DARK,
        *FELT,
        *over("inset", WOOD),
        *over("brass-tint", WOOD),
        *over("felt-panel", FELT),
    ],
    "on-felt": [
        *FELT,
        *over("felt-panel", FELT),
        *over("felt-control", FELT),
        *over("brass-wash", FELT),
    ],
    "on-felt-soft": [*FELT, *over("felt-panel", FELT)],
    "ink": [*IVORY, ("brass",), ("brass-light",), ("brass-image-shade",)],
    "ink-soft": IVORY,
    "error-on-light": IVORY,
    "off-line-text": IVORY,
    "notice-text": [("notice-background",)],
    "badge-text": [("badge-background",)],
    "badge-positive-text": [("badge-positive-background",)],
    "on-category": [
        (f"category-{name}",)
        for name in (
            "book",
            "brilliant",
            "great",
            "best",
            "excellent",
            "good",
            "mistake",
            "blunder",
            "miss",
        )
    ],
    "on-category-light": [("category-inaccuracy",)],
    "on-piece-mark": [("piece-strong",), ("piece-weak",)],
    "evaluation-on-white": [("evaluation-white",)],
    "evaluation-on-black": [("evaluation-black",)],
    "coordinate-on-light": [("square-light",), ("square-light-grain", "square-light")],
    "coordinate-on-dark": [("square-dark",), ("square-dark-grain", "square-dark")],
}


@pytest.mark.parametrize(
    ("text", "layers"),
    [(text, layers) for text, grounds in TEXT_ON_GROUNDS.items() for layers in grounds],
    ids=lambda value: value if isinstance(value, str) else "+".join(value),
)
def test_text_of_the_theme_reaches_aa_contrast(text, layers):
    # 4.5 is the AA ratio for text of any size; large text would need 3.
    assert contrast(text, layers) >= 4.5


@pytest.mark.parametrize(
    ("text", "layers", "ratio"),
    [("on-category", ("on-category",), 1.0), ("ink", ("on-category",), 16.0)],
)
def test_contrast_is_the_ratio_of_wcag(text, layers, ratio):
    # White on itself is 1:1; the dark ink on white is far above the AA ratio.
    assert contrast(text, layers) == pytest.approx(ratio, rel=0.1)
